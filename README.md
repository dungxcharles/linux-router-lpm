# Building a Linux Router and Implementing Longest Prefix Match (LPM)

A complete, reproducible Computer Networks project combining:

1. **Linux Router & Static Routing Infrastructure (`network/`):** A 2-router, 3-subnet virtualized IPv4 network built with Linux Network Namespaces (`ip netns`) and `veth` pairs, static routing, per-namespace IPv4 forwarding (`net.ipv4.ip_forward=1`), end-to-end `ping`/`traceroute` verification, and safe selective/full rollback.
2. **Longest Prefix Match Engine (`lpm/`, `data/`, `tests/`, `benchmark.py`):** Python implementations of **Binary Trie LPM** ($O(W)$, $W = 32$) and **Linear Search LPM** ($O(N)$), scaled to **10,000 overlapping IPv4 CIDR prefixes**, cross-checked against the real Linux kernel FIB (`ip route get fibmatch`) inside router `lrp-r1`, and benchmarked for latency and throughput.

---

## 1. Project Objectives & Network Topology

### Objectives

- Build an isolated 2-router, 3-subnet IPv4 network on a single Linux host without touching host interfaces, default routes, Docker networks, or firewall rules.
- Configure static routes and default gateways, enable IPv4 forwarding strictly inside the router namespaces, and verify end-to-end forwarding with `ping` and `traceroute`.
- Generate 10,000 unique, conflict-free overlapping IPv4 prefixes (`20.0.0.0`–`99.255.255.255`, `/8`–`/32`, `--no-default`), tag them with custom protocol ID `proto 100`, and batch-load them into router `lrp-r1` using `iproute2` (`ip -batch` with `route add` only).
- Verify 100% agreement on matched prefix, prefix length, next hop, and outgoing interface across **Binary Trie**, **Linear Search**, and the **Linux kernel LPC-trie** (`ip -4 route get fibmatch`).
- Benchmark lookup latency and scaling between $O(N)$ Linear Search and $O(W)$ Binary Trie on the same 10,000-prefix dataset and query workload.
- Support safe, idempotent rollback — both **selective rollback** (removing only the 10,000 `proto 100` routes while keeping the topology alive, never using `ip route flush`) and **full topology cleanup**.

### Topology Diagram

```text
   Subnet 1 (LAN 1)               Subnet 2 (P2P Transit)              Subnet 3 (LAN 2)
   192.168.1.0/24                     10.0.0.0/30                      192.168.2.0/24
+-------------------+         +-------------------------+         +-------------------------+         +-------------------+
|  lrp-h1 (Host 1)  |         |    lrp-r1 (Router 1)    |         |    lrp-r2 (Router 2)    |         |  lrp-h2 (Host 2)  |
|  ip_forward = 0   |         |    ip_forward = 1       |         |    ip_forward = 1       |         |  ip_forward = 0   |
|                   |  veth   | eth0: 192.168.1.1/24    |  veth   | eth0: 10.0.0.2/30       |  veth   |                   |
| eth0: 192.168.1.2 +---------+ eth1: 10.0.0.1/30       +---------+ eth1: 192.168.2.1/24    +---------+ eth0: 192.168.2.2 |
|                   |   #1    |                         |   #2    |                         |   #3    |                   |
| GW: 192.168.1.1   |         | Static: 192.168.2.0/24  |         | Static: 192.168.1.0/24  |         | GW: 192.168.2.1   |
|                   |         |         via 10.0.0.2    |         |         via 10.0.0.1    |         |                   |
|                   |         | + 10,000 LPM prefixes   |         |                         |         |                   |
|                   |         |   via 10.0.0.2 proto 100|         |                         |         |                   |
+-------------------+         +-------------------------+         +-------------------------+         +-------------------+
```

### IP Addressing & Baseline Routing Summary

| Node (Namespace) | Role | Interface | IPv4 Address / Prefix | Subnet | Baseline Routes |
|---|---|---|---|---|---|
| `lrp-h1` | Host 1 (`ip_forward=0`) | `eth0` | `192.168.1.2/24` | Subnet 1 | Connected `192.168.1.0/24`; `default via 192.168.1.1 dev eth0` |
| `lrp-r1` | Router 1 (`ip_forward=1`) | `eth0`, `eth1` | `192.168.1.1/24`, `10.0.0.1/30` | Subnet 1, 2 | Connected `192.168.1.0/24`, `10.0.0.0/30`; Static `192.168.2.0/24 via 10.0.0.2 dev eth1` |
| `lrp-r2` | Router 2 (`ip_forward=1`) | `eth0`, `eth1` | `10.0.0.2/30`, `192.168.2.1/24` | Subnet 2, 3 | Connected `10.0.0.0/30`, `192.168.2.0/24`; Static `192.168.1.0/24 via 10.0.0.1 dev eth0` |
| `lrp-h2` | Host 2 (`ip_forward=0`) | `eth0` | `192.168.2.2/24` | Subnet 3 | Connected `192.168.2.0/24`; `default via 192.168.2.1 dev eth0` |

> **Design note:** The `lrp-` prefix isolates all namespaces and temporary `veth` names from existing host or Docker resources. Synthetic LPM prefixes use first octets `20..99` (`--no-default`), guaranteeing zero overlap with the 3 local subnets and loopback `127.0.0.0/8`.

---

## 2. Repository Structure & Components

```text
linux-router-lpm/
├── network/                           # Linux Router infrastructure & integration scripts
│   ├── setup.sh                       # Build 4 namespaces, 3 veth pairs, IPs, routes, ip_forward
│   ├── prepare_routes.py              # Validate CSV (CIDR, duplicates, conflicts) & generate add/del batch files
│   ├── backup_routes.sh               # Save clean pre-load baseline snapshot (TXT + JSON) of lrp-r1
│   ├── load_routes.sh                 # Pre-check proto 100, batch-load 10,000 routes, handle partial errors
│   ├── verify_routes.py               # Verify exact set equality: CSV vs kernel proto 100 routes
│   ├── test_connectivity.sh           # Verify two-way ping & traceroute between lrp-h1 and lrp-h2
│   ├── unload_routes.sh               # Selective rollback of proto 100 routes only (no ip route flush)
│   └── cleanup.sh                     # Full idempotent rollback of lrp-* namespaces and veth links
├── lpm/                               # Core LPM algorithms (unchanged)
│   ├── __init__.py                    # Public exports
│   ├── base.py                        # Route dataclass, CIDR parser, CSV & Linux kernel loaders
│   ├── linear_search.py               # O(N) Linear Search LPM baseline
│   └── binary_trie.py                 # O(W) Binary Trie LPM implementation (W <= 32)
├── data/                              # Datasets, snapshots, and recorded benchmark artifacts
│   ├── generate_routes.py             # Deterministic overlapping IPv4 prefix generator
│   ├── routes.csv                     # Original repository dataset (10,000 prefixes, includes /0)
│   ├── routes_lrp_r1.csv              # Integration dataset for lrp-r1 (10,000 prefixes, 10.0.0.2:eth1, --no-default)
│   ├── lrp_r1_routes_before.txt       # Recorded pre-load baseline snapshot of lrp-r1 (TXT)
│   ├── lrp_r1_routes_before.json      # Recorded pre-load baseline snapshot of lrp-r1 (JSON)
│   ├── benchmark_results.csv          # Recorded benchmark metrics (1k..10k prefixes, 5,000 queries)
│   └── benchmark_latency.png          # Recorded latency scaling chart (Linear vs Binary Trie)
│   # Auto-generated locally by network/prepare_routes.py (git-ignored):
│   #   data/routes_lrp_r1_add.batch   # iproute2 'route add ... proto 100' batch file
│   #   data/routes_lrp_r1_del.batch   # iproute2 'route del ... proto 100' batch file
├── tests/                             # Automated correctness verification
│   ├── test_lpm.py                    # 10 unit tests (edge cases + Linear vs Trie cross-validation)
│   └── verify.py                      # Cross-check Trie & Linear against Linux `ip route get fibmatch`
├── docs/                              # Detailed Vietnamese project guides & execution/integration logs
│   ├── IMPLEMENTATION_GUIDE.md        # Step-by-step Linux router setup guide & course theory mapping
│   ├── EXECUTION_LOG.md               # Recorded Phase 2/3 topology implementation & test evidence
│   ├── INTEGRATION_GUIDE.md           # Final integration architecture, compatibility audit & steps
│   ├── INTEGRATION_LOG.md             # Recorded 10,000-prefix integration, fibmatch & benchmark evidence
│   ├── ROLLBACK_GUIDE.md              # Selective (proto 100) and full rollback documentation
│   └── DEMO_GUIDE.md                  # 8-10 minute presentation script, recovery steps & Q&A
├── benchmark.py                       # Lookup latency & scaling benchmark (Linear vs Binary Trie)
├── REPOSITORY_UPDATE_LOG.md           # Summary of repository packaging, validation, and git changes
└── README.md
```

---

## 3. Prerequisites & Dependencies

- **OS:** Native Linux (Arch Linux, Ubuntu, Debian, etc.) with kernel support for `ip netns`, `veth`, and `ip route get fibmatch` (tested on Arch Linux kernel `7.3.9-arch1-1`).
- **Networking utilities:**
  - `iproute2` (`ip netns`, `ip link`, `ip addr`, `ip route`, `ip -batch`)
  - `iputils` (`ping`)
  - `traceroute` (on Arch Linux: `sudo pacman -S traceroute`; on Debian/Ubuntu: `sudo apt install traceroute`)
  - `procps-ng` (`sysctl`)
- **Python:** Python 3.10+ (standard library only for core LPM, tests, and `network/*.py`).
- **Optional:** `matplotlib` (only needed to regenerate the PNG chart in `benchmark.py --plot`).
- **Privileges:** `sudo` is required only for network namespace creation, route loading/unloading, and querying inside namespaces (`ip netns exec`). Unit tests, route generation, batch preparation, and benchmarks run completely without `sudo`.

---

## 4. Build the Linux Router Topology from Scratch

Run all commands from the repository root (`linux-router-lpm/`):

```bash
# 1. Create the 4 namespaces, 3 veth pairs, IPv4 addresses, static routes, and IPv4 forwarding
sudo bash network/setup.sh

# 2. Verify two-way ping (ttl=62) and traceroute (3 hops) between lrp-h1 and lrp-h2
sudo bash network/test_connectivity.sh --with-links

# 3. Capture a clean pre-load baseline snapshot of lrp-r1 (TXT + JSON)
#    (Refuses to run if proto 100 routes are already loaded or snapshot already exists)
sudo bash network/backup_routes.sh
```

> **Note on existing snapshot:** This repository already includes the recorded baseline snapshot `data/lrp_r1_routes_before.{txt,json}`. On a fresh machine, you can either reuse it for verification or run `sudo bash network/backup_routes.sh --force` **before** loading `proto 100` routes.

---

## 5. Generate, Validate, and Load 10,000 Prefixes into `lrp-r1`

```bash
# 1. Generate 10,000 unique overlapping IPv4 prefixes targeting lrp-r2 (10.0.0.2 via eth1)
python3 data/generate_routes.py \
  -n 10000 \
  -s 42 \
  --next-hops "10.0.0.2:eth1" \
  --no-default \
  -o data/routes_lrp_r1.csv

# 2. Strictly validate CIDR syntax, check for duplicates & subnet conflicts,
#    and generate iproute2 add/del batch files tagged with 'proto 100'
python3 network/prepare_routes.py

# 3. Pre-check proto 100 is unused, load all 10,000 routes via `ip -batch` (route add only),
#    and automatically verify 100% set equality (10,000/10,000) with network/verify_routes.py
sudo bash network/load_routes.sh
```

Optional inspection of route counts and the Linux kernel's internal LPC-trie statistics inside `lrp-r1`:

```bash
sudo ip netns exec lrp-r1 ip -4 route show | wc -l           # Expected: 10003 (3 baseline + 10000 LPM)
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l # Expected: 10000
sudo ip netns exec lrp-r1 cat /proc/net/fib_triestat
```

---

## 6. Testing & Verification (Binary Trie, Linear Search, Linux Kernel)

### 6.1. Unit Tests (No `sudo` required)

```bash
python3 -m unittest tests/test_lpm.py -v
```

### 6.2. Verify Loaded `proto 100` Route Set vs. CSV

```bash
sudo python3 network/verify_routes.py --netns lrp-r1 --csv data/routes_lrp_r1.csv --proto 100
```

### 6.3. Cross-Check Binary Trie & Linear Search Against Linux Kernel (`ip route get fibmatch`)

Batch verification across 500 sampled destination IPs (compares exact **matched prefix**, **prefix length**, **next hop**, and **outgoing interface**):

```bash
sudo python3 tests/verify.py --netns lrp-r1 --csv data/routes_lrp_r1.csv -n 500
```

Single-IP demo on a 6-level overlapping prefix chain (`/8 -> /16 -> /20 -> /24 -> /28 -> /32`), baseline static/connected routes, and a miss (`NO ROUTE`):

```bash
# Overlapping chain in data/routes_lrp_r1.csv (seed 42):
for ip in 20.1.1.1 20.36.128.0 20.36.80.1 20.36.89.128 20.36.89.48 20.36.89.52 192.168.2.2 105.1.1.1; do
    echo -n "[$ip] -> "
    sudo ip netns exec lrp-r1 ip -4 route get fibmatch "$ip" 2>&1 || true
done

# Side-by-side Trie vs Linear vs Kernel printout:
sudo python3 tests/verify.py --netns lrp-r1 --ip 20.36.89.52
sudo python3 tests/verify.py --netns lrp-r1 --ip 192.168.2.2
sudo python3 tests/verify.py --netns lrp-r1 --ip 105.1.1.1
```

### 6.4. Post-Integration End-to-End Regression Test

```bash
sudo bash network/test_connectivity.sh
```

---

## 7. Benchmark & Recorded Results

Run the benchmark (no `sudo` required) on the exact same dataset (`data/routes_lrp_r1.csv`) and 5,000-query workload:

```bash
python3 benchmark.py \
  --csv data/routes_lrp_r1.csv \
  -q 5000 \
  --sizes "1000,2500,5000,7500,10000" \
  --trie-repeats 10 \
  -s 42 \
  --out-csv data/benchmark_results.csv \
  --plot data/benchmark_latency.png
```

### Recorded Results (`data/benchmark_results.csv`)

| Routes ($N$) | Trie Nodes | Linear (µs/lookup) | Binary Trie (µs/lookup) | Speedup | Build Lin / Trie (ms) |
|---:|---:|---:|---:|---:|---:|
| `1,000` | `11,979` | `47.59` | `0.69` | **`69.1×`** | `5.9 / 11.8` |
| `2,500` | `25,855` | `105.75` | `0.96` | **`110.6×`** | `6.1 / 13.2` |
| `5,000` | `45,178` | `221.78` | `1.36` | **`163.1×`** | `17.0 / 31.7` |
| `7,500` | `61,935` | `333.35` | `1.32` | **`252.1×`** | `22.1 / 45.9` |
| `10,000` | `77,693` | **`457.91`** | **`1.14`** | **`400.1×`** | `24.5 / 55.7` |

- **Linear Search ($O(N)$):** Latency scales linearly with routing table size (~9.6× increase from 1k to 10k routes; `2,184` QPS at 10k).
- **Binary Trie ($O(W)$, $W \le 32$):** Lookup latency stays nearly constant around `~1 µs` (`873,730` QPS at 10k), achieving a **`400.1×` speedup** over Linear Search.
- **Linux Kernel LPC-trie comparison:** On the same 10,003-route table in `lrp-r1`, `/proc/net/fib_triestat` shows an average depth of **`2.79`** (max **`7`**) across `4,959` internal nodes (`1,443 kB`) due to level & path compression.

![IPv4 LPM Lookup Latency Comparison](data/benchmark_latency.png)

---

## 8. Safe Rollback (Selective or Full)

All scripts strictly avoid `ip route flush` and `ip -all netns delete`, and never modify host interfaces, Docker networks, firewall rules, or host `net.ipv4.ip_forward`.

### Option A — Selective Rollback: Remove ONLY the 10,000 `proto 100` Routes (Keep Topology Alive)

```bash
# Uses `ip -force -batch data/routes_lrp_r1_del.batch` and verifies against data/lrp_r1_routes_before.txt
sudo bash network/unload_routes.sh
```

If `data/routes_lrp_r1_del.batch` is missing or if an `ip -batch` load failed mid-way leaving partial `proto 100` routes:

```bash
# Inspect partially added routes
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l

# Cleanly remove ONLY proto 100 routes directly from kernel state (still no ip route flush)
sudo bash network/unload_routes.sh --from-kernel
```

### Option B — Full Rollback: Remove the Entire Topology

```bash
# Stops any processes inside lrp-* namespaces, deletes ONLY lrp-h1/lrp-r1/lrp-r2/lrp-h2,
# and removes any leftover lrp-veth-* host links (idempotent)
sudo bash network/cleanup.sh
```

---

## 9. Detailed Guides & Experimental Logs

For full course-theory explanations, step-by-step manual commands, live execution logs, and a 8–10 minute presentation guide, see:

- [docs/IMPLEMENTATION_GUIDE.md](docs/IMPLEMENTATION_GUIDE.md)
- [docs/EXECUTION_LOG.md](docs/EXECUTION_LOG.md)
- [docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md)
- [docs/INTEGRATION_LOG.md](docs/INTEGRATION_LOG.md)
- [docs/ROLLBACK_GUIDE.md](docs/ROLLBACK_GUIDE.md)
- [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md)
- [REPOSITORY_UPDATE_LOG.md](REPOSITORY_UPDATE_LOG.md)

## References

1. J. F. Kurose and K. W. Ross, *Computer Networking: A Top-Down Approach*, 8th ed., Sections 4.2 (*What's Inside a Router?*) and 4.3.2 (*IPv4 Addressing, CIDR, and Longest Prefix Matching*).
2. A. S. Tanenbaum, *Computer Networks*, Sections 5.1, 5.2, and 5.6 (SoICT IT3080/IT3080E Course Lectures).
3. Linux manual pages: `man ip-route`, `man ip-netns`, `man sysctl`.
