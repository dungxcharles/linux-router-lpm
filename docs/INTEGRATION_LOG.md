# NHẬT KÝ TÍCH HỢP VÀ KIỂM THỬ CUỐI CÙNG (INTEGRATION LOG)

**Đề tài:** Building a Linux Router and Implementing Longest Prefix Match *(Final Integration — 10.000 Prefixes + Binary Trie LPM trên `lrp-r1`)*  
**Ngày thực hiện:** 2026-12-21  
**Môi trường thực tế:** `Arch Linux` — Kernel `7.3.9-arch1-1 x86_64`, `iproute2-7.3.0`, `Python 3.14.10`, `matplotlib 3.11.2`  
**Repository tích hợp:** `linux-router-lpm/` (commit `fb1c0a3`, không chỉnh sửa/refactor thuật toán gốc của partner)  
**Tài liệu quy trình:** [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md)  
**Trạng thái hiện tại:** Topology (4 namespaces) + **10.000 routes `proto 100` trên `lrp-r1`** (tổng `10.003` routes) **đang được giữ nguyên** để phục vụ báo cáo (chưa rollback).

---

## 0. Giải thích các câu lệnh mới sử dụng trong giai đoạn Final Integration

| Câu lệnh / Tham số mới | Mục đích & Ý nghĩa trong Computer Networks / Linux |
|---|---|
| `python3 -m unittest tests/test_lpm.py -v` | Chạy bộ kiểm thử đơn vị Python (`-v` in chi tiết từng test) để xác minh logic Binary Trie, Linear Search và các trường hợp biên trước khi đụng tới kernel |
| `python3 data/generate_routes.py -n 10000 -s 42 --next-hops "10.0.0.2:eth1" --no-default -o data/routes_lrp_r1.csv` | Sinh 10.000 IPv4 CIDR prefixes duy nhất (octet đầu `20..99`, có ~20% chuỗi chồng lấn `/16 → /20 → /24 → /28 → /32`) hướng về next hop `10.0.0.2` qua `eth1`, bỏ `0.0.0.0/0` (`--no-default`) |
| `proto 100` | Gắn mã giao thức định tuyến tùy chỉnh (`100`, chưa gán trong `/usr/share/iproute2/rt_protos`) cho 10.000 routes tích hợp để tách biệt tuyệt đối với `proto kernel` (connected) và `proto boot` (static gốc) |
| `sudo ip netns exec lrp-r1 ip -batch <file>` | Đọc hàng loạt lệnh `route add ...` từ tập tin và gửi qua một Netlink socket duy nhất vào bảng định tuyến của `lrp-r1` (nhanh gấp ~100 lần so với gọi lệnh `ip` rời rạc) |
| `sudo ip netns exec lrp-r1 ip -4 route get fibmatch <IP>` | Truy vấn trực tiếp **FIB (Forwarding Information Base)** của Linux kernel để trả về chính xác **prefix/mask dài nhất khớp với `<IP>`** (khác `ip route get` thường chỉ hiển thị IP đích mà không in độ dài prefix khớp) |
| `sudo ip netns exec lrp-r1 cat /proc/net/fib_triestat` | Đọc thống kê cấu trúc **LPC-trie (Level- & Path-Compressed Trie)** nội bộ mà nhân Linux dùng để lưu trữ và tra cứu bảng định tuyến của `lrp-r1` |
| `sudo python3 tests/verify.py --netns lrp-r1 --csv data/routes_lrp_r1.csv -n 500` | Đọc toàn bộ 10.003 routes từ `lrp-r1` vào `BinaryTrieLPM` và `LinearLPM`, rồi đối chiếu kết quả tra cứu (`prefix`, `/prefixlen`, `next_hop`, `interface`) với `ip -j -4 route get fibmatch` của Linux kernel |
| `python3 benchmark.py --csv data/routes_lrp_r1.csv ...` | Đo thời gian dựng bảng, độ trễ trung bình ($\mu s$/lookup), thông lượng (QPS) và hệ số tăng tốc (speedup) của `BinaryTrieLPM` ($O(W)$) so với `LinearLPM` ($O(N)$) trên cùng tập dữ liệu và tập truy vấn |

---

## 1. Unit Tests & Kiểm chứng Binary Trie vs. Linear Search (IT-02)

- **Câu lệnh thực thi (non-sudo):**
  ```bash
  cd <repo-root>
  python3 -m unittest tests/test_lpm.py -v
  ```
- **Kết quả thực tế:**
  ```text
  test_bit_boundaries (tests.test_lpm.TestLPMAlgorithms.test_bit_boundaries) ... ok
  test_cross_validate_on_routes_csv (tests.test_lpm.TestLPMAlgorithms.test_cross_validate_on_routes_csv) ... ok
  test_empty_table (tests.test_lpm.TestLPMAlgorithms.test_empty_table) ... ok
  test_no_default_miss (tests.test_lpm.TestLPMAlgorithms.test_no_default_miss) ... ok
  test_overlapping_prefixes_and_default (tests.test_lpm.TestLPMAlgorithms.test_overlapping_prefixes_and_default) ... ok
  test_overwrite_preserves_count (tests.test_lpm.TestLPMAlgorithms.test_overwrite_preserves_count) ... ok
  test_command_error_raises_runtime_error (tests.test_lpm.TestVerifyLinuxLookup.test_command_error_raises_runtime_error) ... ok
  test_skip_local_and_broadcast_routes (tests.test_lpm.TestVerifyLinuxLookup.test_skip_local_and_broadcast_routes) ... ok
  test_unicast_default_and_host_routes (tests.test_lpm.TestVerifyLinuxLookup.test_unicast_default_and_host_routes) ... ok
  test_unreachable_returns_no_route (tests.test_lpm.TestVerifyLinuxLookup.test_unreachable_returns_no_route) ... ok

  ----------------------------------------------------------------------
  Ran 10 tests in 1.452s

  OK
  ```
- **Đánh giá:** **PASS (10/10)** — Bao gồm các test biên (`/0`, `/1`, `/32`, `0.0.0.0`, `127.255.255.255`, `128.0.0.0`, `255.255.255.255`, bảng rỗng, miss không có default, ghi đè prefix) và đối chiếu 100% giữa `BinaryTrieLPM` với `LinearLPM` trên 2.002 IP mẫu.

---

## 2. Sinh 10.000 Prefixes, Kiểm tra Xung đột và Tạo Batch Files (IT-03, IT-04)

- **Câu lệnh sinh dữ liệu:**
  ```bash
  python3 data/generate_routes.py \
    -n 10000 \
    -s 42 \
    --next-hops "10.0.0.2:eth1" \
    --no-default \
    -o data/routes_lrp_r1.csv
  ```
- **Kết quả thực tế & Kiểm toán xung đột:**
  ```text
  Generated 10000 unique routes -> data/routes_lrp_r1.csv
  10001 data/routes_lrp_r1.csv (1 header + 10000 routes)

  Conflict check PASSED: 0 conflicts, 10000 unique prefixes.
  Prefix length range: /8 .. /32 (default /0 count: 0)
  Top 8 prefix lengths: [(24, 1352), (21, 1002), (22, 934), (23, 922), (16, 766), (20, 743), (28, 612), (32, 563)]

  10000 data/routes_lrp_r1_add.batch   (100% sử dụng "route add ... proto 100", 0 replace, 0 flush)
  10000 data/routes_lrp_r1_del.batch   (100% sử dụng "route del ... proto 100")
  ```
- **Mẫu 4 dòng đầu của các file batch:**
  ```text
  # data/routes_lrp_r1_add.batch
  route add 55.179.0.0/16 via 10.0.0.2 dev eth1 proto 100
  route add 85.204.162.160/28 via 10.0.0.2 dev eth1 proto 100
  route add 94.37.196.0/22 via 10.0.0.2 dev eth1 proto 100
  route add 63.55.45.192/27 via 10.0.0.2 dev eth1 proto 100

  # data/routes_lrp_r1_del.batch
  route del 55.179.0.0/16 via 10.0.0.2 dev eth1 proto 100
  route del 85.204.162.160/28 via 10.0.0.2 dev eth1 proto 100
  route del 94.37.196.0/22 via 10.0.0.2 dev eth1 proto 100
  route del 63.55.45.192/27 via 10.0.0.2 dev eth1 proto 100
  ```
- **Đánh giá:** **PASS** — **0 xung đột** với `192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24`, `127.0.0.0/8`; **0 trùng lặp**; toàn bộ batch chỉ dùng `route add`.

---

## 3. Kiểm tra `proto 100`, Lưu Snapshot và Nạp 10.000 Routes vào `lrp-r1` (IT-01, IT-05)

### 3.1. Kiểm tra `proto 100` chưa sử dụng & Snapshot bảng định tuyến trước khi nạp

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l
  sudo ip netns exec lrp-r1 ip -4 route show > data/lrp_r1_routes_before.txt
  sudo ip netns exec lrp-r1 ip -j -4 route show > data/lrp_r1_routes_before.json
  ```
- **Kết quả thực tế:**
  ```text
  proto 100 routes before load: 0

  # Snapshot data/lrp_r1_routes_before.txt (3 routes gốc của lrp-r1):
  10.0.0.0/30 dev eth1 proto kernel scope link src 10.0.0.1
  192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.1
  192.168.2.0/24 via 10.0.0.2 dev eth1
  ```

### 3.2. Nạp 10.000 prefixes bằng `ip -batch` (chỉ dùng `route add`) và xác minh tập hợp

- **Câu lệnh thực thi:**
  ```bash
  time sudo ip netns exec lrp-r1 ip -batch data/routes_lrp_r1_add.batch
  ```
- **Kết quả thực tế:**
  ```text
  real    0m0.167s
  user    0m0.008s
  sys     0m0.009s
  Batch exit code: 0

  Total IPv4 routes in lrp-r1: 10003
  proto 100 routes in lrp-r1:  10000

  # Original proto kernel routes (nguyên vẹn):
  10.0.0.0/30 dev eth1 scope link src 10.0.0.1
  192.168.1.0/24 dev eth0 scope link src 192.168.1.1

  # Original proto boot routes (nguyên vẹn):
  192.168.2.0/24 via 10.0.0.2 dev eth1

  # Đối chiếu tập hợp 1-1 giữa routes_lrp_r1.csv và ip -j -4 route show proto 100:
  CSV routes: 10000 | Kernel proto 100 routes: 10000 | Missing: 0 | Extra: 0
  EXACT SET MATCH: 10000/10000 prefixes verified in lrp-r1!
  ```

### 3.3. Thống kê cấu trúc LPC-trie nội bộ của Linux Kernel (`/proc/net/fib_triestat`)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-r1 cat /proc/net/fib_triestat
  ```
- **Kết quả thực tế (bảng `Main`):**
  ```text
  Basic info: size of leaf: 48 bytes, size of tnode: 40 bytes.
  Main:
      Aver depth:     2.79
      Max depth:      7
      Leaves:         9766
      Prefixes:       10010
      Internal nodes: 4959
      Pointers:       31218
      Null ptrs:      16494
      Total size:     1443 kB
  ```
- **Nhận xét học thuật:** So với `BinaryTrieLPM` thuần túy không nén (`77.746` nodes, `max_depth = 32` cho `10.003` routes), nhân Linux dùng **LPC-trie (Level-Compressed & Path-Compressed Trie)** nén nhiều bit liên tiếp vào một internal node nên chỉ cần `4.959` internal nodes với độ sâu trung bình **`2.79`** (tối đa **`7`**) và tốn `1.443 kB` RAM!

---

## 4. Đối chiếu LPM với Linux Kernel (`ip route get fibmatch`) — So sánh Prefix & Prefix Length (IT-06, IT-07)

### 4.1. Đối chiếu hàng loạt 500 IP mẫu (`tests/verify.py`)

- **Câu lệnh thực thi:**
  ```bash
  sudo python3 tests/verify.py --netns lrp-r1 --csv data/routes_lrp_r1.csv -n 500
  ```
- **Kết quả thực tế:**
  ```text
  Loaded 10003 routes from netns:lrp-r1 | Trie stats: {'routes': 10003, 'nodes': 77746, 'max_depth': 32}
  Verified 500 IPs (skipped 0 special): 500/500 MATCHED
  ```
  *(Trong `tests/verify.py`, phép so sánh `trie_res == linux_res and linear_res == linux_res` so khớp đồng thời 3 trường `Route(prefix, next_hop, interface)` — tức kiểm tra chính xác cả địa chỉ mạng, độ dài prefix `/plen`, next hop và outgoing interface.)*

### 4.2. Kiểm chứng tường minh chuỗi 6 tầng Overlapping (`/8 → /16 → /20 → /24 → /28 → /32`), HIT, MISS và Biên

Tất cả 16 trường hợp dưới đây được đối chiếu đồng thời giữa `BinaryTrieLPM`, `LinearLPM` và `ip -j -4 route get fibmatch` trên `lrp-r1`, kiểm tra riêng từng trường **Matched Prefix**, **Prefix Length (`/len`)**, **Next Hop** và **Interface**:

| Destination IP | Phân loại kiểm thử | Matched Prefix | Prefix Len | Next Hop | Interface | Trie == Linear == Kernel |
|---|---|---|---|---|---|---|
| `20.1.1.1` | Overlapping tầng 1 (`/8`) | `20.0.0.0/8` | `/8` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `20.36.128.0` | Overlapping tầng 2 (`/16`) | `20.36.0.0/16` | `/16` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `20.36.80.1` | Overlapping tầng 3 (`/20`) | `20.36.80.0/20` | `/20` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `20.36.89.128` | Overlapping tầng 4 (`/24`) | `20.36.89.0/24` | `/24` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `20.36.89.48` | Overlapping tầng 5 (`/28`) | `20.36.89.48/28` | `/28` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `20.36.89.52` | Overlapping tầng 6 (`/32`) | `20.36.89.52/32` | `/32` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `192.168.2.2` | Static route gốc HIT (`/24`) | `192.168.2.0/24` | `/24` | `10.0.0.2` | `eth1` | **MATCH (100%)** |
| `192.168.1.2` | Connected Subnet 1 HIT (`/24`) | `192.168.1.0/24` | `/24` | `direct` | `eth0` | **MATCH (100%)** |
| `10.0.0.2` | Connected Subnet 2 HIT (`/30`) | `10.0.0.0/30` | `/30` | `direct` | `eth1` | **MATCH (100%)** |
| `19.255.255.255` | Boundary MISS (sát dưới `20.0.0.0`) | `NO ROUTE` | `-` | `-` | `-` | **MATCH (100%)** |
| `100.0.0.1` | Boundary MISS (sát trên `99.255.255.255`) | `NO ROUTE` | `-` | `-` | `-` | **MATCH (100%)** |
| `105.1.1.1` | Random MISS | `NO ROUTE` | `-` | `-` | `-` | **MATCH (100%)** |
| `8.8.8.8` | Public IP MISS | `NO ROUTE` | `-` | `-` | `-` | **MATCH (100%)** |
| `192.168.1.1` | Biên: IP local của chính `lrp-r1:eth0` | *(table `local`)* | — | — | — | **SKIPPED (`local`)** |
| `192.168.1.255` | Biên: Broadcast Subnet 1 | *(table `local`)* | — | — | — | **SKIPPED (`broadcast`)** |
| `10.0.0.3` | Biên: Broadcast Subnet 2 `/30` | *(table `local`)* | — | — | — | **SKIPPED (`broadcast`)** |

### 4.3. Đầu ra trực tiếp từ lệnh thuần Linux `ip -4 route get fibmatch` trên `lrp-r1`

```text
[20.1.1.1]     -> 20.0.0.0/8 via 10.0.0.2 dev eth1 proto 100
[20.36.128.0]  -> 20.36.0.0/16 via 10.0.0.2 dev eth1 proto 100
[20.36.80.1]   -> 20.36.80.0/20 via 10.0.0.2 dev eth1 proto 100
[20.36.89.128] -> 20.36.89.0/24 via 10.0.0.2 dev eth1 proto 100
[20.36.89.48]  -> 20.36.89.48/28 via 10.0.0.2 dev eth1 proto 100
[20.36.89.52]  -> 20.36.89.52 via 10.0.0.2 dev eth1 proto 100
[192.168.2.2]  -> 192.168.2.0/24 via 10.0.0.2 dev eth1
[105.1.1.1]    -> RTNETLINK answers: Network is unreachable
```

*(Lưu ý: `iproute2` in host route `/32` không kèm hậu tố `/32` — ví dụ `20.36.89.52` — và `parse_cidr()` trong `lpm/base.py` tự chuẩn hóa về `20.36.89.52/32`; còn `192.168.2.2` không có `proto 100` chứng tỏ tuyến static gốc được giữ nguyên vẹn.)*

---

## 5. Kết quả Benchmark Hiệu năng: Linear Search vs. Binary Trie (IT-08)

- **Câu lệnh thực thi (non-sudo — dùng chung 1 tập dữ liệu `data/routes_lrp_r1.csv` và chung 1 tập `5.000` IP truy vấn cho cả hai thuật toán):**
  ```bash
  MPLCONFIGDIR=/tmp/mpl python3 benchmark.py \
    --csv data/routes_lrp_r1.csv \
    -q 5000 \
    --sizes "1000,2500,5000,7500,10000" \
    --trie-repeats 10 \
    -s 42 \
    --out-csv data/benchmark_results.csv \
    --plot data/benchmark_latency.png
  ```
- **Bảng số liệu thực tế đo được:**

| Routes ($N$) | Trie Nodes | Max Depth | Linear (µs/lookup) | Binary Trie (µs/lookup) | Linear QPS | Binary Trie QPS | Speedup | Build Linear / Trie (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `1.000` | `11.979` | `32` | `47.59` | `0.69` | `21.012` | `1.451.176` | **`69.1×`** | `5.9 / 11.8` |
| `2.500` | `25.855` | `32` | `105.75` | `0.96` | `9.456` | `1.045.768` | **`110.6×`** | `6.1 / 13.2` |
| `5.000` | `45.178` | `32` | `221.78` | `1.36` | `4.509` | `735.464` | **`163.1×`** | `17.0 / 31.7` |
| `7.500` | `61.935` | `32` | `333.35` | `1.32` | `3.000` | `756.393` | **`252.1×`** | `22.1 / 45.9` |
| `10.000` | `77.693` | `32` | **`457.91`** | **`1.14`** | `2.184` | **`873.730`** | **`400.1×`** | `24.5 / 55.7` |

- **Tập tin kết quả đã lưu:**
  - Số liệu CSV: [benchmark_results.csv](../data/benchmark_results.csv)
  - Biểu đồ so sánh độ trễ: [benchmark_latency.png](../data/benchmark_latency.png)
- **Phân tích kết quả:**
  - Khi $N$ tăng 10 lần (`1.000 → 10.000`), độ trễ `LinearLPM` tăng tuyến tính gần **9,6×** (`47.59 µs → 457.91 µs`), đúng với độ phức tạp lý thuyết $O(N)$.
  - Độ trễ `BinaryTrieLPM` giữ ổn định quanh **`0.69 – 1.36 µs`** (độc lập với $N$, chỉ phụ thuộc độ dài bit $W \le 32$), đạt mức tăng tốc **`400.1×`** ở `10.000` prefixes (`873.730` lookups/giây).
  - Đổi lại, thời gian xây dựng bảng (`55.7 ms` vs `24.5 ms`) và bộ nhớ (`77.693` nodes) của Binary Trie lớn hơn — sự đánh đổi kinh điển giữa bộ nhớ/build time và tốc độ tra cứu thời gian thực của router.

---

## 6. Kiểm tra Hồi quy `ping`, `traceroute` và An toàn Máy thật sau Tích hợp (IT-09, IT-10)

### 6.1. End-to-End `ping` 2 chiều (sau khi `lrp-r1` có `10.003` routes)

```text
# sudo ip netns exec lrp-h1 ping -c 4 192.168.2.2
4 packets transmitted, 4 received, 0% packet loss, time 3058ms
ttl=62 | rtt min/avg/max/mdev = 0.052/0.072/0.089/0.013 ms

# sudo ip netns exec lrp-h2 ping -c 4 192.168.1.2
4 packets transmitted, 4 received, 0% packet loss, time 3112ms
ttl=62 | rtt min/avg/max/mdev = 0.050/0.067/0.083/0.015 ms
```

### 6.2. `traceroute -n` 2 chiều (sau khi `lrp-r1` có `10.003` routes)

```text
# sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2
 1  192.168.1.1  0.035 ms  0.008 ms  0.011 ms
 2  10.0.0.2     0.020 ms  0.013 ms  0.010 ms
 3  192.168.2.2  0.017 ms  0.011 ms  0.012 ms

# sudo ip netns exec lrp-h2 traceroute -n 192.168.1.2
 1  192.168.2.1  0.046 ms  0.010 ms  0.008 ms
 2  10.0.0.1     0.023 ms  0.013 ms  0.011 ms
 3  192.168.1.2  0.026 ms  0.014 ms  0.014 ms
```

### 6.3. Xác minh An toàn Cấu hình Máy thật (Default Namespace)

- `ip netns list`: `lrp-h1 (id: 1)`, `lrp-r1 (id: 2)`, `lrp-r2 (id: 3)`, `lrp-h2 (id: 4)` (đủ 4 namespaces, không phát sinh thừa).
- `lrp-r1`: `10003` routes (`10000` `proto 100` + `3` routes gốc); `lrp-r2`: `3` routes (không đổi).
- Máy thật (`default namespace`):
  - `wlan0`: `UP`, `192.168.1.25/24`, `default via 192.168.1.1 dev wlan0` (nguyên vẹn).
  - Docker (`docker0`, `br-7637120d4f69`, `br-c32a3359ecc3`, `veth45788a5@if2`): nguyên vẹn.
  - Bảng định tuyến host: đúng **5 routes** như trước tích hợp (0 route `proto 100`, 0 route `20..99`).
  - `ip rule show`, `sysctl net.ipv4.ip_forward = 1`, `NetworkManager` (`active`), `ufw` (`active`): nguyên vẹn 100%.

---

## 7. Bảng Tổng hợp Nghiệm thu Final Integration

| Test ID | Hạng mục kiểm thử | Trạng thái | Minh chứng thực tế |
|---|---|---|---|
| IT-01 | Kiểm tra `proto 100` trống & lưu snapshot `lrp-r1` | **PASS** | `proto 100` trước nạp = `0`; snapshot lưu tại `data/lrp_r1_routes_before.txt` (`3` routes gốc) |
| IT-02 | Unit tests (`tests/test_lpm.py`) | **PASS** | `10/10` tests OK trong `1.452s` (gồm đối chiếu Trie vs Linear trên 2.002 IP mẫu) |
| IT-03 | Sinh 10.000 prefixes cho `lrp-r1` | **PASS** | `data/routes_lrp_r1.csv`: `10.000` prefixes duy nhất, `10.0.0.2:eth1`, `--no-default` |
| IT-04 | Kiểm tra xung đột & batch chỉ dùng `route add` | **PASS** | `0` xung đột với connected/static/loopback; `0` trùng lặp; `0` `replace`/`flush` |
| IT-05 | Nạp 10.000 routes vào `lrp-r1` (`ip -batch`) | **PASS** | Exit code `0` trong `0.167s`; đối chiếu tập hợp khớp **`10.000/10.000`** (`0` thiếu, `0` thừa; tổng `10.003` routes) |
| IT-06 | Đối chiếu LPM hàng loạt với kernel (`verify.py -n 500`) | **PASS** | **`500/500 MATCHED`** giữa Binary Trie, Linear Search và `ip route get fibmatch` |
| IT-07 | Đối chiếu tường minh Prefix & Prefix Len (Overlapping, HIT, MISS, Biên) | **PASS** | `13/13 MATCH (100%)` trên chuỗi 6 tầng `/8 → /32`, static/connected HIT, boundary MISS + `3/3` `local`/`broadcast` bỏ qua chuẩn xác |
| IT-08 | Benchmark (`benchmark.py`, cùng dataset & query set) | **PASS** | Tại `10.000` routes: Linear `457.91 µs` vs Binary Trie `1.14 µs` → **`400.1×` speedup**; đã lưu CSV & biểu đồ PNG |
| IT-09 | Hồi quy `ping` & `traceroute` sau tích hợp | **PASS** | `ping` 2 chiều `4/4, 0% loss, ttl=62`; `traceroute -n` 2 chiều đúng 3 hops |
| IT-10 | An toàn cấu hình mạng máy thật | **PASS** | `wlan0`, Docker, `5` routes host, `ip_forward`, `NetworkManager`/`ufw` không đổi 100% |
