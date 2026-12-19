# Building a Linux Router and Implementing Longest Prefix Match (LPM)

A Computer Networks project combining a virtualized **Linux Router topology** (built with `ip netns`) and a Python implementation of **Longest Prefix Match (LPM)** using **Binary Trie** and **Linear Search**, benchmarked on ~10,000 IPv4 prefixes and verified against the Linux kernel routing table (`ip route get`).

## Project Objectives

1. **Linux Router & Static Routing:** Build a 2-router, 3-subnet topology using Linux Network Namespaces (`ip netns`) and `veth` pairs, enable IPv4 forwarding (`net.ipv4.ip_forward=1`), configure static routes, and verify end-to-end connectivity with `ping` and `traceroute`.
2. **Longest Prefix Match (LPM):** Implement IPv4 LPM using a **Binary Trie** and a **Linear Search** baseline, supporting ~10,000 overlapping CIDR prefixes (`/0` to `/32`).
3. **Performance & Correctness Verification:** Compare lookup latency between Binary Trie and Linear Search, and cross-check lookup results against the Linux kernel via `ip route get fibmatch`.

## Network Topology

```text
   Subnet 1: 10.0.1.0/24        Subnet 2: 10.0.2.0/24        Subnet 3: 10.0.3.0/24
+------+                    +------+                    +------+                    +------+
|  h1  | .10 ------------ .1|  r1  | .1 ------------ .2 |  r2  | .1 ------------ .10|  h2  |
+------+     veth pair      +------+     veth pair      +------+     veth pair      +------+
```

* **Namespaces:** `h1`, `r1`, `r2`, `h2`
* **Routers:** `r1` and `r2` have `net.ipv4.ip_forward = 1` enabled.
* **Synthetic Prefix Range:** `20.0.0.0` – `99.255.255.255` (plus `0.0.0.0/0`), chosen to avoid conflicts with the 3 local subnets and reserved Linux IPv4 ranges.

## Repository Structure

```text
linux-router-lpm/
├── network/
│   ├── setup.sh             # Create namespaces, veth pairs, IPs, static routes, ip_forward
│   ├── load_routes.sh       # Batch-load data/routes.csv into router r1
│   └── cleanup.sh           # Remove all created namespaces and interfaces
├── data/
│   ├── generate_routes.py   # Generate ~10,000 unique overlapping IPv4 prefixes
│   └── routes.csv           # Shared routing table (prefix,next_hop,interface)
├── lpm/
│   ├── __init__.py          # Package exports
│   ├── base.py              # Route dataclass, CIDR utilities, CSV & Linux kernel loaders
│   ├── linear_search.py     # O(N) Linear Search LPM implementation
│   └── binary_trie.py       # O(W) Binary Trie LPM implementation
├── tests/
│   ├── test_lpm.py          # Unit tests (edge cases + Linear vs. Trie cross-validation)
│   └── verify.py            # Verify LPM output against Linux `ip route get fibmatch`
├── benchmark.py             # Lookup latency benchmark and scaling comparison
└── README.md
```

## Prerequisites

* **OS:** Linux (Ubuntu / Arch / Debian VM or native) with `iproute2` (`ip netns`, `ip route`) and `traceroute` installed
* **Python:** Python 3.10+
* **Privileges:** `sudo` access for creating network namespaces and loading kernel routes

## Usage Guide

Run all commands from the repository root (`linux-router-lpm/`).

### 1. Generate the Routing Table (~10,000 Prefixes)

```bash
python3 data/generate_routes.py
```

To customize the route count, seed, or `next_hop:interface` pairs matching your router setup:

```bash
python3 data/generate_routes.py -n 10000 -s 42 --next-hops "10.0.2.2:veth-r1-r2"
```

CSV format (`data/routes.csv`):

```csv
prefix,next_hop,interface
20.10.5.0/24,10.0.2.2,veth-r1-r2
```

### 2. Set Up the Linux Router Topology

```bash
sudo bash network/setup.sh
```

Verify connectivity and routing hops between `h1` and `h2`:

```bash
sudo ip netns exec h1 ping -c 4 10.0.3.10
sudo ip netns exec h1 traceroute -n 10.0.3.10
```

### 3. Load 10,000 Prefixes into Router `r1`

```bash
sudo bash network/load_routes.sh
```

Inspect the kernel's internal LPC-trie statistics on `r1` (optional):

```bash
sudo ip netns exec r1 cat /proc/net/fib_triestat
```

### 4. Run Unit Tests

No `sudo` or Linux namespaces required:

```bash
python3 -m unittest tests/test_lpm.py -v
```

### 5. Verify Against Linux Kernel (`ip route get`)

Batch verification on 500 sampled destination IPs:

```bash
sudo python3 tests/verify.py --netns r1 -n 500
```

Single-IP interactive demo mode:

```bash
sudo python3 tests/verify.py --netns r1 --ip 20.10.5.1
```

### 6. Run Speed Benchmark

```bash
python3 benchmark.py
```

### 7. Clean Up Network Namespaces

```bash
sudo bash network/cleanup.sh
```

## Algorithm Complexity Comparison

| Algorithm | Lookup Complexity | Insert Complexity | Space Complexity | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Linear Search** | $O(N)$ | $O(1)$ | $O(N)$ | Scans every prefix via bitmask AND; latency scales linearly with table size $N$ |
| **Binary Trie** | $O(W)$ | $O(W)$ | $O(N \cdot W)$ | Traverses at most $W = 32$ bits for IPv4; lookup time is independent of $N$ |

## References

1. J. F. Kurose and K. W. Ross, *Computer Networking: A Top-Down Approach*, 8th ed., Sections 4.2 (*What's Inside a Router?*) and 4.3.2 (*IPv4 Addressing, CIDR, and Longest Prefix Matching*).
2. Linux manual pages: `man ip-route`, `man ip-netns`.