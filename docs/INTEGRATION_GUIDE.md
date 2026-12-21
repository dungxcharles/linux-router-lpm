# HƯỚNG DẪN TÍCH HỢP CUỐI CÙNG (FINAL INTEGRATION GUIDE)

**Đề tài:** Building a Linux Router and Implementing Longest Prefix Match *(Tích hợp Hạ tầng Linux Router & Thuật toán Binary Trie LPM — 10.000 Prefixes)*  
**Môi trường thực tế:** `Arch Linux` — Kernel `7.3.9-arch1-1 x86_64`, `iproute2-7.3.0`, `Python 3.14.10`, `matplotlib 3.11.2`  
**Repository đã clone:** `linux-router-lpm/` (từ `https://github.com/dungxcharles/linux-router-lpm`, commit `fb1c0a3`)  
**Topology nền đang hoạt động:** `lrp-h1` — `lrp-r1` — `lrp-r2` — `lrp-h2` (chi tiết trong [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md) và [EXECUTION_LOG.md](EXECUTION_LOG.md))

> [!CAUTION]
> **Nguyên tắc an toàn bắt buộc cho giai đoạn Final Integration:**
> 1. **Không sửa đổi hay dựng lại topology đang hoạt động** (`lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`, 3 cặp `veth`, 6 địa chỉ IP, 3 routes gốc trên `lrp-r1`, 3 routes gốc trên `lrp-r2`, default gateways trên 2 hosts).
> 2. **Không thay đổi bất kỳ tài nguyên nào của default namespace trên máy thật** (`wlan0`, Docker bridges/veth, routes, firewall `ufw`, `NetworkManager`, `net.ipv4.ip_forward`).
> 3. **Tuyệt đối không dùng `ip route flush`** — mọi route nạp bổ sung vào `lrp-r1` được gắn nhãn riêng `proto 100` để chỉ xóa đích danh 10.000 routes đó khi rollback chọn lọc.
> 4. **Không sử dụng Docker, máy ảo hay sửa Linux kernel.**
> 5. **Không refactor thuật toán của partner** — toàn bộ mã nguồn `BinaryTrieLPM` và `LinearLPM` đã được kiểm toán sạch sẽ, chính xác và an toàn.

---

## 1. Mục tiêu và Kiến trúc Tích hợp

Giai đoạn **Final Integration** kết nối trực tiếp hai phần của đề tài môn Computer Networks:

1. **Hạ tầng Linux Router đang chạy** (`lrp-h1 --- lrp-r1 --- lrp-r2 --- lrp-h2`): cung cấp Data Plane và Control Plane thực tế trên nhân Linux.
2. **Thuật toán Longest Prefix Match (LPM)** trong `linux-router-lpm/`: cung cấp bộ sinh ~10.000 IPv4 CIDR prefixes có cấu trúc chồng lấn (overlapping), hai cài đặt `BinaryTrieLPM` ($O(W)$, $W=32$) và `LinearLPM` ($O(N)$), bộ kiểm thử đơn vị (`tests/test_lpm.py`), bộ đối chiếu trực tiếp với Linux kernel FIB (`tests/verify.py`), và công cụ đo hiệu năng (`benchmark.py`).

### Mô hình tích hợp trên `lrp-r1`

```text
+--------------------+      +------------------------------------------------------+      +--------------------+      +--------------------+
|      lrp-h1        |      |                        lrp-r1                        |      |      lrp-r2        |      |      lrp-h2        |
|  192.168.1.2/24    |      |  eth0: 192.168.1.1/24      eth1: 10.0.0.1/30         |      |  eth0: 10.0.0.2/30 |      |  192.168.2.2/24    |
|  GW: 192.168.1.1   +------+                                                      +------+  eth1: 192.168.2.1 +------+  GW: 192.168.2.1   |
+--------------------+      |  [Routes gốc — GIỮ NGUYÊN]                           |      +--------------------+      +--------------------+
                            |   - 192.168.1.0/24 dev eth0 (proto kernel)           |
                            |   - 10.0.0.0/30    dev eth1 (proto kernel)           |
                            |   - 192.168.2.0/24 via 10.0.0.2 dev eth1 (proto boot)|
                            |                                                      |
                            |  [Routes LPM tích hợp — NẠP BỔ SUNG]                 |
                            |   - 10.000 prefixes (20.0.0.0..99.255.255.255)       |
                            |     via 10.0.0.2 dev eth1 proto 100                  |
                            +--------------------------+---------------------------+
                                                       |
                             ip -j -4 route show       |  ip -j -4 route get fibmatch <IP>
                             (read-only)               |  (read-only)
                                                       v
                            +------------------------------------------------------+
                            |   Python LPM Engine (linux-router-lpm/)              |
                            |   - BinaryTrieLPM  O(W)  <== đối chiếu 100% ==>      |
                            |   - LinearLPM      O(N)  <== đối chiếu 100% ==>      |
                            |   - Linux Kernel LPC-trie (FIB)                      |
                            +------------------------------------------------------+
```

---

## 2. Kết quả Kiểm toán Repository `linux-router-lpm`

Toàn bộ mã nguồn trong `linux-router-project/linux-router-lpm/` (commit `fb1c0a3`) đã được đọc và kiểm toán từng dòng trước khi chạy bất kỳ lệnh nào:

### 2.1. Kiểm toán từng tập tin và độ an toàn

| Tập tin | Vai trò | Thư viện / Lệnh hệ thống sử dụng | Đánh giá an toàn & chất lượng |
|---|---|---|---|
| `README.md` | Tài liệu mô tả đề tài & cách chạy | Tài liệu Markdown | Nhắc tới `network/setup.sh`, `network/load_routes.sh`, `network/cleanup.sh`, nhưng **thư mục `network/` không tồn tại trong repo** (không có script shell nào can thiệp hệ thống) |
| `lpm/base.py` | Định nghĩa `Route`, `parse_cidr`, `LPMTable`, `load_csv()`, `load_linux()` | Chuẩn Python (`ipaddress`, `csv`, `json`, `subprocess`) | **An toàn (chỉ đọc):** `load_linux(netns)` chỉ gọi `ip netns exec <ns> ip -j -4 route show`, không thay đổi trạng thái mạng |
| `lpm/binary_trie.py` | Cài đặt **Binary Trie LPM** ($O(W)$, tối đa 32 bit) | Thuần Python | Chính xác, xử lý đủ `/0` đến `/32`, hỗ trợ thống kê `routes`, `nodes`, `max_depth`, không cần refactor |
| `lpm/linear_search.py` | Cài đặt **Linear Search LPM** ($O(N)$) làm baseline | Thuần Python | Chính xác, so khớp `(ip_int & mask) == net_int` và chọn `plen` lớn nhất |
| `data/generate_routes.py` | Sinh `N` IPv4 prefixes ngẫu nhiên + ~20% chuỗi chồng lấn (`/16, /20, /24, /28, /32`) | Thuần Python | **An toàn (chỉ ghi CSV):** hỗ trợ đầy đủ `-n`, `-s`, `-o`, `--next-hops`, `--no-default`; sinh octet đầu trong `20..99` |
| `data/routes.csv` | File CSV có sẵn 10.000 routes từ repo | Dữ liệu tĩnh | Đang gắn next hop mặc định `10.0.2.2,veth-r1-r2` (và có `0.0.0.0/0`); **giữ nguyên không ghi đè** |
| `tests/test_lpm.py` | 10 unit tests (edge cases + đối chiếu Trie vs Linear trên CSV + mock `linux_route_lookup`) | `unittest`, `unittest.mock` | **An toàn 100%, không cần `sudo`**, không chạm vào hệ thống mạng |
| `tests/verify.py` | Đối chiếu `BinaryTrieLPM` và `LinearLPM` với Linux kernel bằng `ip route get fibmatch` | `subprocess.run` gọi `ip -j -4 route show` & `ip -j -4 route get fibmatch <ip>` | **An toàn (chỉ đọc 100%):** dù cần `sudo` để `ip netns exec lrp-r1`, script **chỉ đọc** bảng định tuyến và tra cứu FIB, tuyệt đối không thêm/sửa/xóa route hay interface |
| `benchmark.py` | Đo độ trễ tra cứu & thời gian dựng cấu trúc dữ liệu ở các mức `1k, 2.5k, 5k, 7.5k, 10k` | `time.perf_counter`, tùy chọn `matplotlib` | **An toàn 100%, không cần `sudo`**, chạy hoàn toàn trong RAM; hỗ trợ `--out-csv` và `--plot` |

---

## 3. Đánh giá Tương thích & Phân tích Xung đột với Topology hiện tại

### 3.1. Bảng đối chiếu tương thích

| Tham số | Mặc định trong `linux-router-lpm` | Topology thực tế đang chạy | Phương án tích hợp |
|---|---|---|---|
| Namespace Router 1 | `r1` | **`lrp-r1`** | Truyền `--netns lrp-r1` vào `tests/verify.py` và dùng `ip netns exec lrp-r1` |
| Namespace Router 2 | `r2` | **`lrp-r2`** | Giữ nguyên, không sửa gì trên `lrp-r2` |
| Next hop từ R1 → R2 | `10.0.2.2` | **`10.0.0.2`** | Truyền `--next-hops "10.0.0.2:eth1"` khi sinh CSV mới |
| Outgoing interface R1 | `veth-r1-r2` | **`eth1`** | Truyền `--next-hops "10.0.0.2:eth1"` khi sinh CSV mới |
| Các subnets nội bộ | `10.0.1.0/24`, `10.0.2.0/24`, `10.0.3.0/24` | `192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24` | Synthetic prefixes nằm trong `20.0.0.0`–`99.255.255.255` → **0 xung đột** |
| Script nạp routes | `network/load_routes.sh` *(thiếu trong repo)* | Dùng `ip -batch` chuẩn `iproute2` | Sinh file batch `routes_lrp_r1_add.batch` và `routes_lrp_r1_del.batch` gắn nhãn `proto 100` |
| File CSV dữ liệu | `data/routes.csv` (mặc định của repo) | Giữ nguyên `data/routes.csv`; tạo riêng **`data/routes_lrp_r1.csv`** | Không làm bẩn git repo của partner; `test_lpm.py` vẫn chạy nguyên bản |

### 3.2. Phân tích xung đột routes & hai quyết định thiết kế quan trọng

1. **Kiểm tra xung đột với connected & static routes hiện có trên `lrp-r1`:**
   - Ba routes hiện có trên `lrp-r1`:
     - `192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.1` (Subnet 1)
     - `10.0.0.0/30 dev eth1 proto kernel scope link src 10.0.0.1` (Subnet 2)
     - `192.168.2.0/24 via 10.0.0.2 dev eth1` (Subnet 3 — mặc định `proto boot`)
   - Kết quả kiểm toán hàm `random_ip_int()` trong `data/generate_routes.py`: octet đầu luôn sinh trong khoảng `[20, 99]` với prefix length `/8` đến `/32`. Do đó, **không có bất kỳ prefix nào giao (overlap)** với:
     - `192.168.1.0/24`, `192.168.2.0/24` (octet đầu `192`),
     - `10.0.0.0/30` (octet đầu `10`),
     - `127.0.0.0/8` (loopback, octet đầu `127`),
     - hay các dải multicast/reserved (`224.0.0.0/4`, `0.0.0.0/8`).
   - Ngoài ra, ở **Bước 4** ta vẫn chạy một bước kiểm tra bằng Python để khẳng định chắc chắn **0 xung đột** trước khi tạo file batch nạp vào `lrp-r1`.

2. **Quyết định dùng cờ `--no-default` khi sinh `data/routes_lrp_r1.csv`:**
   - Thiết kế gốc trong [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md) cố ý **không đặt `0.0.0.0/0` trên `lrp-r1`** để giữ hành vi chặt chẽ (trả `Network is unreachable` cho các mạng lạ ngoài topology).
   - Dùng `--no-default` giúp:
     - Giữ nguyên 100% triết lý thiết kế gốc trên `lrp-r1` (10.000 routes đều nằm gọn trong `20.0.0.0`–`99.255.255.255`).
     - Khi chạy `tests/verify.py`, cả trường hợp **HIT** (khớp sâu nhất trong chuỗi `/16 → /20 → /24 → /28 → /32` thuộc `20..99`) lẫn trường hợp **MISS** (`NO ROUTE` cho các IP ngẫu nhiên thuộc `100..120` hoặc `8.8.8.8`) đều được kiểm chứng khớp 100% giữa Binary Trie, Linear Search và Linux kernel.
     - Trong khi đó, hành vi `0.0.0.0/0` (default route) vẫn được kiểm thử đầy đủ trong `tests/test_lpm.py` trên `data/routes.csv` gốc.
   - *(Ghi chú: Nếu bạn muốn nạp cả `0.0.0.0/0` vào `lrp-r1` để minh họa `/0` trực tiếp trên kernel, vẫn hoàn toàn an toàn vì `lrp-r2` không có `0.0.0.0/0` nên không thể tạo routing loop và `/24`, `/30` luôn thắng `/0` theo LPM — chỉ cần bỏ cờ `--no-default` ở Bước 3 nếu bạn chọn phương án đó.)*

3. **Cơ chế gắn nhãn `proto 100` + `ip -batch` (Nạp nhanh & Rollback chọn lọc không cần `ip route flush`):**
   - Trong `/usr/share/iproute2/rt_protos`, Linux dùng `proto kernel` (`2`) cho connected routes, `proto boot` (`3`) cho static route mặc định khi không chỉ định `proto` (tuyến `192.168.2.0/24` gốc trên `lrp-r1`), còn mã **`100`** hoàn toàn trống (không trùng bất kỳ daemon định tuyến nào).
   - Gắn `proto 100` cho tất cả 10.000 routes nạp vào `lrp-r1`:
     - **Trong suốt với thuật toán LPM & kernel:** `ip route get fibmatch` và `lpm/base.py` hoàn toàn không bị ảnh hưởng bởi trường `proto`.
     - **Nạp siêu nhanh & an toàn:** dùng `route add` (không dùng `replace` để kernel tự báo lỗi ngay nếu lỡ có trùng lặp) qua một lần gọi `sudo ip netns exec lrp-r1 ip -batch ...` (mất < 0.5 giây cho 10.000 routes).
     - **Kiểm đếm tách biệt rõ ràng:** `ip -4 route show proto 100 | wc -l` ra đúng `10000`; `ip -4 route show | wc -l` ra đúng `10003`.
     - **Rollback chọn lọc 100% không cần `ip route flush`:** chỉ chạy `sudo ip netns exec lrp-r1 ip -force -batch data/routes_lrp_r1_del.batch` để xóa đúng 10.000 routes `proto 100`, giữ nguyên vẹn 3 routes gốc và toàn bộ topology.

---

## 4. Quy trình Tích hợp từng bước (Step-by-Step Integration Plan)

> [!IMPORTANT]
> Toàn bộ các bước dưới đây **chưa được thực thi** ở Giai đoạn 1 và chỉ bắt đầu chạy sau khi bạn phê duyệt tài liệu này. Các file dữ liệu tích hợp sinh thêm sẽ đặt gọn trong `linux-router-lpm/data/` (không ghi đè `data/routes.csv` hay bất kỳ tài liệu nào ở thư mục cha).

---

### Bước 1: Kiểm tra trạng thái Topology & Baseline bảng định tuyến `lrp-r1` trước tích hợp

- **Môi trường thực thi:** Terminal máy thật (chỉ đọc; dùng `sudo` để đọc bên trong `lrp-r1`).
- **Mục đích:** Xác nhận 4 namespaces vẫn đang hoạt động, ghi nhận đúng 3 routes gốc trên `lrp-r1` và xác nhận bảng định tuyến máy thật nguyên vẹn trước khi nạp thêm route.
- **Câu lệnh:**

```bash
ip netns list
sudo ip netns exec lrp-r1 ip -4 route show
sudo ip netns exec lrp-r1 ip -4 route show | wc -l
ip -br addr show
ip route show
```

- **Kết quả dự kiến:**
  - `ip netns list`: đủ `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`.
  - `lrp-r1` có đúng **3** routes (`10.0.0.0/30`, `192.168.1.0/24`, `192.168.2.0/24 via 10.0.0.2 dev eth1`).

---

### Bước 2: Chạy Unit Tests và kiểm chứng Binary Trie vs. Linear Search

- **Môi trường thực thi:** Non-sudo, trong thư mục `linux-router-project/linux-router-lpm/`.
- **Mục đích:** Chạy toàn bộ 10 unit tests của partner để xác minh độ chính xác của `BinaryTrieLPM`, `LinearLPM`, các trường hợp biên (`/0`, `/1`, `/32`, miss, overwrite), và đối chiếu 100% kết quả giữa Binary Trie với Linear Search trên 2.002 IP mẫu từ `data/routes.csv`.
- **Câu lệnh:**

```bash
cd <repo-root>
python3 -m unittest tests/test_lpm.py -v
```

- **Giải thích tham số:**
  - `-m unittest ... -v`: chạy bộ kiểm thử chuẩn Python ở chế độ verbose (in tên và trạng thái `ok`/`FAIL` của từng test case).
- **Kết quả dự kiến:** `Ran 10 tests ... OK` (0 lỗi, 0 bỏ qua).

---

### Bước 3: Sinh 10.000 IPv4 Prefixes tương thích với `lrp-r1`

- **Môi trường thực thi:** Non-sudo, trong `linux-router-project/linux-router-lpm/`.
- **Mục đích:** Dùng chính chương trình `data/generate_routes.py` của partner để sinh 10.000 prefixes duy nhất (có ~20% chuỗi chồng lấn `/16 → /20 → /24 → /28 → /32`) trỏ về next hop thực tế **`10.0.0.2`** qua outgoing interface **`eth1`** của `lrp-r1`, lưu thành file riêng `data/routes_lrp_r1.csv`.
- **Câu lệnh:**

```bash
cd <repo-root>
python3 data/generate_routes.py \
  -n 10000 \
  -s 42 \
  --next-hops "10.0.0.2:eth1" \
  --no-default \
  -o data/routes_lrp_r1.csv
```

- **Giải thích tham số:**
  - `-n 10000`: sinh đúng 10.000 prefixes duy nhất.
  - `-s 42`: cố định seed ngẫu nhiên để kết quả tái lập 100% (reproducible) khi báo cáo.
  - `--next-hops "10.0.0.2:eth1"`: khớp chính xác next hop `lrp-r2:eth0` (`10.0.0.2`) và cổng ra `eth1` của `lrp-r1`.
  - `--no-default`: không sinh `0.0.0.0/0`, giữ nguyên thiết kế bảng định tuyến gốc của `lrp-r1`.
  - `-o data/routes_lrp_r1.csv`: lưu ra file riêng, không ghi đè `data/routes.csv`.
- **Cách kiểm tra kết quả:**

```bash
wc -l data/routes_lrp_r1.csv
head -n 10 data/routes_lrp_r1.csv
```

Kết quả dự kiến: `10001` dòng (1 dòng header + 10.000 routes), tất cả có dạng `<prefix>,10.0.0.2,eth1`.

---

### Bước 4: Kiểm tra xung đột & Tạo file `iproute2` Batch (Nạp & Xóa chọn lọc)

- **Môi trường thực thi:** Non-sudo, trong `linux-router-project/linux-router-lpm/`.
- **Mục đích:**
  1. Xác minh tự động bằng thư viện `ipaddress` rằng **không có bất kỳ prefix nào** trong `data/routes_lrp_r1.csv` trùng hoặc chồng lấn với các mạng đang dùng (`192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24`, `127.0.0.0/8`), không trùng lặp prefix, và tìm sẵn một ví dụ chuỗi prefix chồng lấn sâu nhất (`/16 → /20 → /24 → /28 → /32`) để dùng minh họa trực tiếp ở Bước 6.
  2. Chuyển đổi `data/routes_lrp_r1.csv` thành hai file batch chuẩn của `iproute2` với nhãn `proto 100`:
     - `data/routes_lrp_r1_add.batch`: nạp 10.000 routes.
     - `data/routes_lrp_r1_del.batch`: xóa riêng 10.000 routes khi rollback chọn lọc.
- **Câu lệnh:**

```bash
cd <repo-root>
python3 -c '
import csv, ipaddress
protected = [
    ipaddress.IPv4Network("192.168.1.0/24"),
    ipaddress.IPv4Network("10.0.0.0/30"),
    ipaddress.IPv4Network("192.168.2.0/24"),
    ipaddress.IPv4Network("127.0.0.0/8"),
]
seen = set()
add_lines, del_lines = [], []
with open("data/routes_lrp_r1.csv", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        p = row["prefix"].strip()
        nh = row["next_hop"].strip()
        dev = row["interface"].strip()
        net = ipaddress.IPv4Network(p, strict=True)
        assert p not in seen, f"Duplicate prefix: {p}"
        seen.add(p)
        for prot in protected:
            assert not net.overlaps(prot), f"Conflict: {p} overlaps {prot}"
        add_lines.append(f"route add {p} via {nh} dev {dev} proto 100\n")
        del_lines.append(f"route del {p} via {nh} dev {dev} proto 100\n")
with open("data/routes_lrp_r1_add.batch", "w", encoding="utf-8") as f:
    f.writelines(add_lines)
with open("data/routes_lrp_r1_del.batch", "w", encoding="utf-8") as f:
    f.writelines(del_lines)
print(f"Conflict check PASSED: 0 conflicts, {len(add_lines)} unique routes -> add/del batch files ready.")
'
```

- **Giải thích:**
  - `strict=True`: đảm bảo mọi prefix đều là địa chỉ mạng chuẩn (không còn bit host nào bằng `1`).
  - `not net.overlaps(prot)`: kiểm tra cả chiều chứa lẫn chiều bị chứa với mọi subnet đang hoạt động.
  - `proto 100`: gắn mã giao thức tùy chỉnh cho các route tích hợp để phân biệt tuyệt đối với `proto kernel` và `proto boot`.
- **Cách kiểm tra kết quả:**

```bash
wc -l data/routes_lrp_r1_add.batch data/routes_lrp_r1_del.batch
head -n 5 data/routes_lrp_r1_add.batch
head -n 5 data/routes_lrp_r1_del.batch
```

---

### Bước 5: Nạp 10.000 Prefixes vào Routing Table của `lrp-r1` bằng `iproute2`

- **Môi trường thực thi:** `sudo`, **chỉ** trong namespace **`lrp-r1`**.
- **Mục đích:** Nạp toàn bộ 10.000 prefixes từ `routes_lrp_r1_add.batch` vào bảng định tuyến nhân Linux của `lrp-r1` qua một phiên `ip -batch` duy nhất, sau đó kiểm tra số lượng tuyến và cấu trúc LPC-trie nội bộ của kernel.
- **Câu lệnh:**

```bash
cd <repo-root>

# Nạp 10.000 prefixes vào lrp-r1 (đo luôn thời gian nạp)
time sudo ip netns exec lrp-r1 ip -batch data/routes_lrp_r1_add.batch
```

- **Giải thích tham số:**
  - `ip netns exec lrp-r1`: cô lập hoàn toàn thao tác vào namespace Router 1.
  - `ip -batch <file>`: đọc và gửi tuần tự các lệnh `route add ...` qua Netlink socket tới kernel của `lrp-r1` (nhanh hơn gấp ~100 lần so với gọi lệnh `ip` 10.000 lần rời rạc).
- **Cách kiểm tra kết quả:**

```bash
# Tổng số tuyến trên lrp-r1 (dự kiến: 10003 = 3 gốc + 10000 LPM)
sudo ip netns exec lrp-r1 ip -4 route show | wc -l

# Số tuyến thuộc gói tích hợp proto 100 (dự kiến: 10000)
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l

# Xác nhận 3 tuyến gốc vẫn nguyên vẹn
sudo ip netns exec lrp-r1 ip -4 route show proto kernel
sudo ip netns exec lrp-r1 ip -4 route show proto boot

# Quan sát cấu trúc LPC-trie thực tế trong Linux kernel của lrp-r1
sudo ip netns exec lrp-r1 cat /proc/net/fib_triestat

# Xác nhận máy thật KHÔNG bị thêm route nào
ip -4 route show | wc -l
ip -4 route show
```

---

### Bước 6: Đối chiếu kết quả LPM với Linux Kernel (`ip route get fibmatch`)

- **Môi trường thực thi:** `sudo` (chỉ đọc), trong `linux-router-project/linux-router-lpm/`, trỏ tới `--netns lrp-r1`.
- **Mục đích:** Chứng minh `BinaryTrieLPM` và `LinearLPM` cho kết quả khớp **100%** với thuật toán LPM thực tế của nhân Linux (LPC-trie) trên cùng bảng định tuyến 10.003 routes của `lrp-r1`.
- **Câu lệnh:**

```bash
cd <repo-root>

# 1. Đối chiếu hàng loạt 500 địa chỉ IP mẫu (bao gồm cả HIT chồng lấn và MISS)
sudo python3 tests/verify.py --netns lrp-r1 --csv data/routes_lrp_r1.csv -n 500

# 2. Đối chiếu từng IP cụ thể (chế độ demo)
#    - Static route gốc tới h2 (192.168.2.2)
sudo python3 tests/verify.py --netns lrp-r1 --ip 192.168.2.2
#    - Connected route gốc tới h1 (192.168.1.2)
sudo python3 tests/verify.py --netns lrp-r1 --ip 192.168.1.2
#    - IP không có tuyến (NO ROUTE)
sudo python3 tests/verify.py --netns lrp-r1 --ip 105.1.1.1
#    - IP nằm trong chuỗi prefix chồng lấn /16 -> /20 -> /24 -> /28 -> /32 (chọn từ Bước 4)
sudo python3 tests/verify.py --netns lrp-r1 --ip <OVERLAPPING_SAMPLE_IP>

# 3. Kiểm tra trực tiếp bằng lệnh thuần Linux iproute2
sudo ip netns exec lrp-r1 ip -4 route get fibmatch 192.168.2.2
sudo ip netns exec lrp-r1 ip -4 route get fibmatch <OVERLAPPING_SAMPLE_IP>
```

- **Giải thích tham số:**
  - `ip -4 route get fibmatch <ip>`: yêu cầu nhân Linux trả về **chính xác mục FIB (prefix/mask, next hop, interface)** khớp dài nhất cho `<ip>` (khác với `ip route get` thường chỉ hiển thị IP đích và không in độ dài prefix đã khớp).
  - `--netns lrp-r1`: nạp bảng định tuyến trực tiếp từ `lrp-r1` (`10003` routes) vào `BinaryTrieLPM` và `LinearLPM` để đối chiếu công bằng 1-1 với kernel.
- **Kết quả dự kiến:**
  - `Loaded 10003 routes from netns:lrp-r1`
  - `Verified <K> IPs (...): <K>/<K> MATCHED` (tỉ lệ khớp **100%**, 0 mismatch).

---

### Bước 7: Chạy Benchmark hiệu năng và lưu kết quả thực tế

- **Môi trường thực thi:** Non-sudo, trong `linux-router-project/linux-router-lpm/`.
- **Mục đích:** Đo và so sánh độ trễ tra cứu trung bình ($\mu s$/lookup), thông lượng (QPS), thời gian dựng bảng (ms) và hệ số tăng tốc (speedup) giữa `LinearLPM` ($O(N)$) và `BinaryTrieLPM` ($O(W)$) khi số prefixes tăng từ `1.000` đến `10.000`, đồng thời xuất bảng CSV và biểu đồ PNG minh họa cho báo cáo.
- **Câu lệnh:**

```bash
cd <repo-root>
python3 benchmark.py \
  --csv data/routes_lrp_r1.csv \
  -q 5000 \
  --sizes "1000,2500,5000,7500,10000" \
  --trie-repeats 10 \
  -s 42 \
  --out-csv data/benchmark_results.csv \
  --plot data/benchmark_latency.png
```

- **Giải thích tham số:**
  - `--csv data/routes_lrp_r1.csv`: chạy benchmark trên chính tập 10.000 prefixes vừa nạp vào `lrp-r1`.
  - `-q 5000`: 5.000 truy vấn IPv4 (60% hit trong bảng + 40% ngẫu nhiên).
  - `--sizes "1000,2500,5000,7500,10000"`: khảo sát độ mở rộng (scaling) theo $N$.
  - `--trie-repeats 10`: lặp lại 10 lần cho Binary Trie để đo chính xác độ trễ nhỏ cỡ microsecond.
  - `--out-csv` / `--plot`: lưu bảng số liệu và đồ thị so sánh $O(N)$ vs $O(W)$ (máy đã cài sẵn `matplotlib 3.11.2`).
- **Kết quả dự kiến:**
  - Độ trễ `LinearLPM` tăng tuyến tính theo $N$ (tỉ lệ gần 10× khi $N$ tăng từ 1.000 lên 10.000).
  - Độ trễ `BinaryTrieLPM` gần như **hằng số** (chỉ phụ thuộc độ dài địa chỉ $W \le 32$ bit, không phụ thuộc $N$), đạt tốc độ nhanh hơn hàng chục đến hàng trăm lần ở mức 10.000 prefixes.

---

### Bước 8: Kiểm tra hồi quy (`ping`, `traceroute`) và An toàn Máy thật sau Tích hợp

- **Môi trường thực thi:** `sudo` trong `lrp-h1`, `lrp-h2` + lệnh chỉ đọc trên máy thật.
- **Mục đích:** Xác nhận sau khi bảng định tuyến `lrp-r1` tăng từ 3 routes lên **10.003 routes**, kết nối thực tế giữa hai host `lrp-h1` và `lrp-h2` vẫn hoạt động hoàn hảo, đường đi không đổi, và cấu hình mạng máy thật hoàn toàn nguyên vẹn.
- **Câu lệnh:**

```bash
# End-to-end ping 2 chiều
sudo ip netns exec lrp-h1 ping -c 4 192.168.2.2
sudo ip netns exec lrp-h2 ping -c 4 192.168.1.2

# Traceroute 2 chiều
sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2
sudo ip netns exec lrp-h2 traceroute -n 192.168.1.2

# Kiểm tra an toàn máy thật
ip -br link show
ip -br addr show
ip route show
sysctl net.ipv4.ip_forward
systemctl is-active NetworkManager ufw
```

- **Kết quả dự kiến:**
  - `ping`: `4/4 received, 0% packet loss, ttl=62` ở cả hai chiều.
  - `traceroute -n`: giữ nguyên đúng 3 hops (`192.168.1.1 → 10.0.0.2 → 192.168.2.2` và ngược lại).
  - Máy thật: không thay đổi bất kỳ interface, IP, route hay dịch vụ nào.

---

### Bước 9: Kế hoạch Rollback Chọn lọc (Xóa riêng 10.000 LPM Routes, giữ nguyên Topology)

*(Sẽ được cập nhật đầy đủ vào [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md) ở bước thực thi tích hợp — **không tự động chạy** sau kiểm thử để giữ nguyên hệ thống cho buổi báo cáo.)*

Khi muốn gỡ **chỉ 10.000 routes LPM** trên `lrp-r1` mà vẫn giữ sống nguyên vẹn topology `lrp-h1 --- lrp-r1 --- lrp-r2 --- lrp-h2` (hoàn toàn **không dùng `ip route flush`**):

```bash
# Phương án chuẩn: xóa đích danh từng route từ file batch đã sinh (idempotent với -force)
sudo ip netns exec lrp-r1 ip -force -batch \
  data/routes_lrp_r1_del.batch

# Kiểm tra lại: phải còn đúng 3 routes gốc và 0 route proto 100
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l
sudo ip netns exec lrp-r1 ip -4 route show
```

- **Phương án dự phòng (nếu không còn file `.batch`):** lọc đúng các tuyến mang nhãn `proto 100` và xóa đích danh qua stdin của `ip -force -batch -`:
  ```bash
  sudo ip netns exec lrp-r1 ip -4 route show proto 100 \
    | awk '{print "route del " $0}' \
    | sudo ip netns exec lrp-r1 ip -force -batch -
  ```
- Sau rollback chọn lọc, `lrp-r1` trở lại đúng 3 routes ban đầu (`10.0.0.0/30`, `192.168.1.0/24`, `192.168.2.0/24`) và `ping`/`traceroute` giữa `lrp-h1` và `lrp-h2` vẫn hoạt động bình thường.

---

## 5. Bảng Kế hoạch Kiểm thử Tích hợp (Integration Test Matrix)

| Test ID | Hạng mục kiểm thử | Tiêu chí PASS |
|---|---|---|
| IT-01 | Topology & baseline `lrp-r1` trước tích hợp | Đủ 4 namespaces `lrp-*`, `lrp-r1` có đúng 3 routes gốc |
| IT-02 | Unit tests (`tests/test_lpm.py`) | 10/10 tests PASS (gồm đối chiếu Trie vs Linear trên 2.002 IP mẫu) |
| IT-03 | Sinh 10.000 prefixes cho `lrp-r1` | `data/routes_lrp_r1.csv` có đủ 10.000 prefixes duy nhất, next hop `10.0.0.2`, dev `eth1` |
| IT-04 | Kiểm tra xung đột routes | 0 trùng lặp, 0 overlap với `192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24`, `127.0.0.0/8` |
| IT-05 | Nạp 10.000 routes vào `lrp-r1` (`ip -batch`) | Exit code `0`; `lrp-r1` có đúng `10003` routes (`10000` `proto 100` + `3` routes gốc) |
| IT-06 | Đối chiếu LPM hàng loạt với kernel (`verify.py -n 500`) | 100% MATCHED giữa `BinaryTrieLPM`, `LinearLPM` và `ip route get fibmatch` |
| IT-07 | Đối chiếu LPM đơn lẻ (`--ip`) & `ip route get fibmatch` | Khớp 100% cho IP chồng lấn, IP static `192.168.2.2`, IP connected `192.168.1.2`, và IP miss `105.1.1.1` |
| IT-08 | Benchmark hiệu năng (`benchmark.py`) | Thu được bảng đo đầy đủ 5 kích thước (`1k..10k`), lưu CSV & biểu đồ PNG, Binary Trie ổn định $O(W)$ nhanh hơn rõ rệt Linear Search $O(N)$ |
| IT-09 | Hồi quy `ping` & `traceroute` sau tích hợp | `ping` 2 chiều `0% loss, ttl=62`; `traceroute -n` 2 chiều đúng 3 hops |
| IT-10 | An toàn máy thật | Giao diện `wlan0`, Docker, bảng định tuyến, `ip_forward`, `NetworkManager`/`ufw` trên host không thay đổi |
