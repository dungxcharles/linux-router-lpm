# HƯỚNG DẪN TRÌNH DIỄN BÁO CÁO TOÀN DỰ ÁN (DEMO GUIDE)

**Đề tài:** Building a Linux Router and Implementing Longest Prefix Match  
**Phạm vi trình diễn:** Toàn bộ hệ thống tích hợp — **Hạ tầng Linux Router (2 routers, 3 subnets, `ip netns`) + 10.000 IPv4 Prefixes trên `lrp-r1` + Thuật toán Binary Trie LPM vs. Linear Search + Đối chiếu Linux Kernel (`ip route get fibmatch`) + Benchmark**  
**Thời lượng mục tiêu:** **8 – 10 phút**

```text
  [lrp-h1]               [lrp-r1] (+10.000 routes proto 100)       [lrp-r2]               [lrp-h2]
192.168.1.2/24 --- 192.168.1.1/24 | 10.0.0.1/30 ------------- 10.0.0.2/30 | 192.168.2.1/24 --- 192.168.2.2/24
    eth0                 eth0         eth1                        eth0           eth1                 eth0
  (Host: fwd=0)       (Router 1: fwd=1, 10003 routes)         (Router 2: fwd=1, 3 routes)       (Host: fwd=0)
  GW: 192.168.1.1      Static: 192.168.2.0/24 via 10.0.0.2    Static: 192.168.1.0/24 via 10.0.0.1  GW: 192.168.2.1
                       LPM: 10.000 prefixes (20..99) proto 100
```

---

## 1. Kiểm tra nhanh trước khi lên báo cáo (30 giây)

Chạy sẵn ở chỗ ngồi để xác thực phiên `sudo` và đảm bảo cả topology lẫn 10.000 routes trên `lrp-r1` đều sẵn sàng:

```bash
cd <repo-root>
sudo -v
ip netns list
sudo ip netns exec lrp-r1 ip -4 route show | wc -l          # Kỳ vọng: 10003
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l # Kỳ vọng: 10000
sudo ip netns exec lrp-h1 ping -c 2 192.168.2.2              # Kỳ vọng: 0% loss, ttl=62
```

- Nếu `ip netns list` rỗng (máy vừa khởi động lại), chạy ngay **Mục 2** bên dưới (~30 giây để dựng lại toàn bộ topology + nạp lại 10.000 routes).

---

## 2. Khôi phục nhanh toàn bộ hệ thống nếu máy đã khởi động lại

*(Gói `traceroute` và các file `data/routes_lrp_r1.csv`, `data/routes_lrp_r1_add.batch`, `data/routes_lrp_r1_del.batch` đã nằm trên ổ cứng nên không cần cài lại hay sinh lại.)*

```bash
# 1. Dựng lại 4 namespaces & 3 cặp veth
sudo ip netns add lrp-h1 && sudo ip netns add lrp-r1 && sudo ip netns add lrp-r2 && sudo ip netns add lrp-h2
sudo ip link add lrp-veth-h1 type veth peer name lrp-veth-r1a
sudo ip link add lrp-veth-r1b type veth peer name lrp-veth-r2a
sudo ip link add lrp-veth-r2b type veth peer name lrp-veth-h2
sudo ip link set lrp-veth-h1 netns lrp-h1 && sudo ip link set lrp-veth-r1a netns lrp-r1
sudo ip link set lrp-veth-r1b netns lrp-r1 && sudo ip link set lrp-veth-r2a netns lrp-r2
sudo ip link set lrp-veth-r2b netns lrp-r2 && sudo ip link set lrp-veth-h2 netns lrp-h2

# 2. Đổi tên eth0/eth1, bật lo, gán IPv4, bật interfaces
sudo ip netns exec lrp-h1 ip link set dev lrp-veth-h1 name eth0
sudo ip netns exec lrp-r1 ip link set dev lrp-veth-r1a name eth0
sudo ip netns exec lrp-r1 ip link set dev lrp-veth-r1b name eth1
sudo ip netns exec lrp-r2 ip link set dev lrp-veth-r2a name eth0
sudo ip netns exec lrp-r2 ip link set dev lrp-veth-r2b name eth1
sudo ip netns exec lrp-h2 ip link set dev lrp-veth-h2 name eth0

for ns in lrp-h1 lrp-r1 lrp-r2 lrp-h2; do sudo ip netns exec "$ns" ip link set dev lo up; done

sudo ip netns exec lrp-h1 ip addr add 192.168.1.2/24 dev eth0
sudo ip netns exec lrp-r1 ip addr add 192.168.1.1/24 dev eth0
sudo ip netns exec lrp-r1 ip addr add 10.0.0.1/30 dev eth1
sudo ip netns exec lrp-r2 ip addr add 10.0.0.2/30 dev eth0
sudo ip netns exec lrp-r2 ip addr add 192.168.2.1/24 dev eth1
sudo ip netns exec lrp-h2 ip addr add 192.168.2.2/24 dev eth0

sudo ip netns exec lrp-h1 ip link set dev eth0 up
sudo ip netns exec lrp-r1 ip link set dev eth0 up && sudo ip netns exec lrp-r1 ip link set dev eth1 up
sudo ip netns exec lrp-r2 ip link set dev eth0 up && sudo ip netns exec lrp-r2 ip link set dev eth1 up
sudo ip netns exec lrp-h2 ip link set dev eth0 up

# 3. Cấu hình Default Gateway, Static Routes và IPv4 Forwarding
sudo ip netns exec lrp-h1 ip route add default via 192.168.1.1 dev eth0
sudo ip netns exec lrp-h2 ip route add default via 192.168.2.1 dev eth0
sudo ip netns exec lrp-r1 ip route add 192.168.2.0/24 via 10.0.0.2 dev eth1
sudo ip netns exec lrp-r2 ip route add 192.168.1.0/24 via 10.0.0.1 dev eth0

sudo ip netns exec lrp-h1 sysctl -w net.ipv4.ip_forward=0
sudo ip netns exec lrp-h2 sysctl -w net.ipv4.ip_forward=0
sudo ip netns exec lrp-r1 sysctl -w net.ipv4.ip_forward=1
sudo ip netns exec lrp-r2 sysctl -w net.ipv4.ip_forward=1

# 4. Nạp lại 10.000 LPM prefixes (proto 100) vào lrp-r1 trong ~0.17s
sudo ip netns exec lrp-r1 ip -batch \
  data/routes_lrp_r1_add.batch
```

---

## 3. Kịch bản trình diễn trực tiếp (8 – 10 phút)

Chạy từ thư mục `linux-router-project/linux-router-lpm/`:

### Phần 1: Hạ tầng 2 Linux Routers, 3 Subnets & Static Routing (2 phút)

```bash
# 1. Hiển thị 4 network namespaces & địa chỉ IP
ip netns list
sudo ip netns exec lrp-h1 ip -br addr show
sudo ip netns exec lrp-r1 ip -br addr show
sudo ip netns exec lrp-r2 ip -br addr show
sudo ip netns exec lrp-h2 ip -br addr show

# 2. Hiển thị routes nền (tách riêng proto kernel & proto boot trên lrp-r1 để không bị trôi màn hình bởi 10.000 routes)
sudo ip netns exec lrp-h1 ip route show
sudo ip netns exec lrp-r1 ip -4 route show proto kernel
sudo ip netns exec lrp-r1 ip -4 route show proto boot
sudo ip netns exec lrp-r2 ip route show
sudo ip netns exec lrp-h2 ip route show
```

**Điểm cần giải thích:**
- Mỗi router (`lrp-r1`, `lrp-r2`) có 2 cổng thuộc 2 subnets khác nhau; Subnet 2 (`10.0.0.0/30`) dùng `/30` cho đúng 2 IP khả dụng để tiết kiệm không gian địa chỉ; 2 hosts dùng default gateway, 2 routers dùng static route cụ thể tránh routing loop.

---

### Phần 2: IPv4 Forwarding, `ping` & `traceroute` End-to-End (2 phút)

```bash
# 1. Trạng thái IPv4 forwarding (routers = 1, hosts = 0)
sudo ip netns exec lrp-r1 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-r2 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-h1 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-h2 sysctl net.ipv4.ip_forward

# 2. Ping 2 chiều (chỉ rõ ttl=62 = 64 - 2 hops)
sudo ip netns exec lrp-h1 ping -c 3 192.168.2.2
sudo ip netns exec lrp-h2 ping -c 3 192.168.1.2

# 3. Traceroute 2 chiều (chỉ rõ đúng 3 hops, cờ -n tắt reverse DNS)
sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2
sudo ip netns exec lrp-h2 traceroute -n 192.168.1.2
```

*(Tùy chọn tạo điểm nhấn 15 giây nếu giảng viên hỏi về Routing vs. Forwarding: tạm tắt `sudo ip netns exec lrp-r1 sysctl -w net.ipv4.ip_forward=0` → `ping` rơi gói `100%` → bật lại `=1`.)*

---

### Phần 3: Tích hợp 10.000 Prefixes trên `lrp-r1` & Đối chiếu LPM với Linux Kernel (2.5 phút)

```bash
# 1. Chứng minh lrp-r1 đang mang 10.003 routes (3 gốc + 10.000 LPM gắn nhãn proto 100)
sudo ip netns exec lrp-r1 ip -4 route show | wc -l
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l

# 2. Xem thống kê cấu trúc LPC-trie thực tế bên trong Linux kernel
sudo ip netns exec lrp-r1 cat /proc/net/fib_triestat | head -n 12

# 3. Minh họa chuỗi 6 tầng Overlapping (/8 -> /16 -> /20 -> /24 -> /28 -> /32) bằng ip route get fibmatch
for ip in 20.1.1.1 20.36.128.0 20.36.80.1 20.36.89.128 20.36.89.48 20.36.89.52 192.168.2.2 105.1.1.1; do
    echo -n "[$ip] -> "
    sudo ip netns exec lrp-r1 ip -4 route get fibmatch "$ip" 2>&1 || true
done

# 4. Đối chiếu tự động Binary Trie & Linear Search với Linux kernel (500 IP mẫu + 1 IP chồng lấn /32)
sudo python3 tests/verify.py --netns lrp-r1 --ip 20.36.89.52
sudo python3 tests/verify.py --netns lrp-r1 --csv data/routes_lrp_r1.csv -n 500
```

**Điểm cần giải thích:**
- **Tại sao dùng `ip route get fibmatch`?** Vì `fibmatch` trả về chính xác **prefix và độ dài mặt nạ (`/plen`)** khớp dài nhất trong bảng FIB (không chỉ next hop), giúp kiểm chứng trực tiếp quy tắc Longest Prefix Match!
- **Chỉ thẳng vào chuỗi 6 tầng `20.36.89.52`:** cùng nằm trong `20.0.0.0/8`, nhưng tùy từng bit địa chỉ đích, cả Binary Trie, Linear Search và Linux kernel đều chọn chính xác prefix dài nhất tương ứng (`/8 → /16 → /20 → /24 → /28 → /32`).
- **Kết quả đối chiếu:** **`500/500 MATCHED`**, `10.003` routes khớp tuyệt đối cả prefix, prefix length, next hop và interface.

---

### Phần 4: Unit Tests & Benchmark Hiệu năng $O(W)$ vs. $O(N)$ (1.5 phút)

```bash
# 1. Chạy 10 unit tests (không cần sudo)
python3 -m unittest tests/test_lpm.py -v

# 2. Chạy benchmark thực tế (hoặc mở nhanh bảng số liệu + biểu đồ PNG đã lưu)
python3 benchmark.py --csv data/routes_lrp_r1.csv -q 5000 --sizes "1000,2500,5000,7500,10000" --trie-repeats 10 -s 42
```

*(Mở song song biểu đồ [benchmark_latency.png](../data/benchmark_latency.png) để giảng viên nhìn rõ đường thẳng $O(N)$ của Linear Search so với đường nằm ngang $O(W)$ của Binary Trie.)*

**Điểm cần giải thích:**
- Ở mức **10.000 prefixes**: `LinearLPM` tốn **`457.91 µs`/lookup** (`2.184 QPS`, tăng tuyến tính gần 10× khi $N$ tăng từ 1k → 10k), trong khi `BinaryTrieLPM` giữ ổn định quanh **`1.14 µs`/lookup** (`873.730 QPS`) → **nhanh hơn `400.1×`**.
- **Liên hệ thực tế với `/proc/net/fib_triestat`:** Binary Trie thuần trong Python có `77.746` nodes và độ sâu tối đa `32`; Linux kernel tối ưu tiếp bằng **LPC-trie** nén nhánh nên độ sâu trung bình chỉ còn **`2.79`** (max **`7`**) trên cùng 10.003 routes!

---

### Phần 5: An toàn Máy thật & Chiến lược Rollback Chọn lọc (1 phút)

```bash
# Chứng minh máy thật không bị ảnh hưởng (chỉ đúng 5 routes gốc, không có proto 100 hay lrp-*)
ip -br addr show
ip route show
```

**Điểm cần giải thích:**
- Nhờ cô lập hoàn toàn trong `ip netns`, máy Arch Linux thật (`wlan0`, Docker, `ufw`, `NetworkManager`) không thay đổi bất kỳ dòng nào dù `lrp-r1` đang chứa 10.003 routes.
- Nhờ gắn nhãn **`proto 100`**, khi cần gỡ riêng 10.000 routes LPM chỉ cần chạy `ip -force -batch data/routes_lrp_r1_del.batch` — **không dùng `ip route flush`**, topology gốc vẫn sống nguyên vẹn ([ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md)).

---

## 4. Câu hỏi giảng viên có thể đặt ra & Câu trả lời ngắn gọn

| STT | Câu hỏi giảng viên | Câu trả lời ngắn gọn, đúng trọng tâm |
|---|---|---|
| 1 | **Routing và Forwarding khác nhau thế nào trong bài này?** | **Routing** (Control Plane) là xây dựng bảng định tuyến (`ip route add` / `ip -batch`). **Forwarding** (Data Plane) là tra cứu bảng định tuyến theo LPM và chuyển từng gói tin từ cổng vào sang cổng ra (bật bởi `net.ipv4.ip_forward = 1`). |
| 2 | **Tại sao Subnet 2 (`r1 — r2`) chọn `/30` thay vì `/24`?** | Đường nối điểm-điểm giữa 2 router chỉ cần đúng 2 địa chỉ IP (`10.0.0.1`, `10.0.0.2`). Dùng `/30` ($2^{32-30}-2 = 2$ hosts) tối ưu không gian địa chỉ theo CIDR/VLSM. |
| 3 | **Tại sao `r1` và `r2` không đặt default route `0.0.0.0/0` trỏ nhau, và vì sao dùng `--no-default` khi sinh 10.000 routes?** | Đặt `0.0.0.0/0` trỏ qua lại giữa `r1` và `r2` tạo **routing loop** cho IP không tồn tại. Dùng `--no-default` giữ nguyên thiết kế chặt chẽ của `lrp-r1` (trả `Network is unreachable` cho mạng ngoài `20..99`), đồng thời cho phép `verify.py` kiểm chứng cả **HIT** lẫn **MISS (`NO ROUTE`)** với kernel (còn `/0` vẫn được kiểm thử đầy đủ trong unit tests). |
| 4 | **Khi gói tin đi từ `h1` sang `h2`, IP và MAC thay đổi thế nào? Vì sao `ping` hiện `ttl=62`?** | **Source/Dest IP giữ nguyên** từ đầu đến cuối; **Source/Dest MAC thay đổi ở từng hop** qua ARP. Linux khởi tạo `TTL = 64`, mỗi router giảm 1 khi chuyển tiếp nên đi qua 2 routers (`r2`, `r1`) còn `62`. |
| 5 | **Cơ chế `traceroute -n` là gì? Vì sao Hop 2 hai chiều khác IP (`10.0.0.2` vs `10.0.0.1`)?** | `traceroute` tăng dần `TTL = 1, 2, 3`; mỗi router giảm TTL về 0 sẽ trả `ICMP Time Exceeded (Type 11, Code 0)` từ IP cổng nhận gói (`r2:eth0 = 10.0.0.2` chiều đi; `r1:eth1 = 10.0.0.1` chiều về); đích trả `ICMP Port Unreachable (Type 3, Code 3)`. Cờ `-n` tắt reverse DNS tránh chờ timeout. |
| 6 | **Tại sao dùng `ip route get fibmatch` thay vì `ip route get` thường khi kiểm chứng LPM?** | `ip route get <ip>` chỉ trả về IP đích và next hop mà **không** hiển thị prefix nào đã khớp. Cờ `fibmatch` buộc kernel trả về đúng **mục FIB (`prefix/mask`)** dài nhất vừa khớp, cho phép so sánh trực tiếp cả **matched prefix lẫn prefix length** với Binary Trie và Linear Search. |
| 7 | **Vì sao Binary Trie nhanh gấp ~400× Linear Search ở 10.000 prefixes? Đánh đổi là gì?** | Linear Search phải quét toàn bộ $N = 10.000$ mục nên độ phức tạp $O(N)$ (`457.91 µs`). Binary Trie chỉ đi theo từng bit của địa chỉ IPv4 nên tối đa $W = 32$ bước ($O(W)$, `1.14 µs`), không phụ thuộc $N$. Đánh đổi là bộ nhớ (`77.693` nodes) và thời gian dựng cây (`55.7 ms` vs `24.5 ms`) lớn hơn. |
| 8 | **Binary Trie của nhóm khác gì với cấu trúc thực tế trong Linux kernel?** | Binary Trie của nhóm rẽ nhánh 1 bit/bước nên độ sâu tối đa là `32` (`77.746` nodes). Nhân Linux dùng **LPC-trie (Level- & Path-Compressed Trie)** nén nhiều bit trên mỗi nút, nên trong `/proc/net/fib_triestat` của `lrp-r1` độ sâu trung bình chỉ còn `2.79` (tối đa `7`) và chỉ cần `4.959` nút nội bộ (`1.443 kB`). |
| 9 | **Tại sao nạp 10.000 routes bằng `ip -batch` với `route add` + `proto 100` mà không dùng vòng lặp `ip route add` hay `ip route flush`?** | (1) `ip -batch` gửi qua 1 Netlink socket nên nạp 10.000 routes chỉ mất **`0.167s`**; (2) dùng `route add` (không `replace`) giúp kernel báo lỗi ngay nếu lỡ trùng với route gốc; (3) gắn `proto 100` (mã trống trong `rt_protos`) cho phép kiểm đếm chính xác (`10.000`) và xóa chọn lọc bằng `ip -force -batch` mà tuyệt đối không dùng `ip route flush`. |
| 10 | **Làm sao đảm bảo 10.000 routes không xung đột với mạng đang chạy của lab và máy thật?** | Hai lớp bảo vệ: (1) tất cả chạy trong namespace cô lập `lrp-r1`, không đụng `wlan0` hay Docker trên máy thật; (2) 10.000 prefixes chỉ nằm trong `20.0.0.0`–`99.255.255.255` và đã chạy kiểm tra `net.overlaps()` xác nhận **0 xung đột** với `192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24`, `127.0.0.0/8`. |
| 11 | **Tại sao trên máy thật có Docker lại phải đặt `net.ipv4.ip_forward = 0` cho `lrp-h1`, `lrp-h2`?** | Vì máy thật bật sẵn `ip_forward = 1` cho Docker; khi `ip netns add` tạo namespace mới, Linux kernel sao chép giá trị này từ `init_net` nên cả 4 namespaces ban đầu đều có `= 1`. Đặt tường minh `0` cho `lrp-h1`, `lrp-h2` giúp 2 host giữ đúng vai trò end-host. |
| 12 | **Nếu muốn gỡ riêng 10.000 routes LPM hoặc gỡ toàn bộ project thì làm thế nào?** | Gỡ riêng 10.000 routes: `sudo ip netns exec lrp-r1 ip -force -batch data/routes_lrp_r1_del.batch` (`lrp-r1` quay về đúng 3 routes gốc, `ping`/`traceroute` vẫn chạy). Gỡ toàn bộ: xóa đích danh 4 namespaces `lrp-*` theo [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md) hoặc reboot máy. |
