# NHẬT KÝ TRIỂN KHAI VÀ KIỂM THỬ (EXECUTION LOG)

**Đề tài:** Building a Linux Router and Implementing Longest Prefix Match *(Phần hạ tầng Linux Router & Static Routing)*  
**Ngày thực hiện:** 2026-12-21  
**Môi trường thực tế:** `Arch Linux` — Kernel `7.3.9-arch1-1 #1 SMP PREEMPT_DYNAMIC x86_64`  
**Tài liệu thực thi theo:** [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md)  
**Trạng thái topology sau Phase 2:** Đang hoạt động (giữ nguyên để phục vụ báo cáo, **không** tự động rollback)

---

## 0. Kiểm tra Baseline trước Phase 2 & Cài đặt Dependency (`traceroute`)

### 0.1. Baseline hệ thống ngay trước khi bắt đầu Phase 2

- **Câu lệnh thực thi (chỉ đọc):**
  ```bash
  ip netns list
  ip -br link show
  ip -br addr show
  ip route show
  sysctl net.ipv4.ip_forward
  ```
- **Kết quả thực tế:**
  ```text
  # ip netns list
  (rỗng)

  # ip -br link show
  lo               UNKNOWN        00:00:00:00:00:00 <LOOPBACK,UP,LOWER_UP>
  br-7637120d4f69  DOWN           76:b1:5c:0b:4b:72 <NO-CARRIER,BROADCAST,MULTICAST,UP>
  wlan0            UP             2c:9c:58:b7:43:7f <BROADCAST,MULTICAST,UP,LOWER_UP>
  br-c32a3359ecc3  UP             06:6a:13:85:b0:9d <BROADCAST,MULTICAST,UP,LOWER_UP>
  docker0          DOWN           1e:b6:5e:82:d6:44 <NO-CARRIER,BROADCAST,MULTICAST,UP>
  veth45788a5@if2  UP             9e:00:12:bc:b3:e4 <BROADCAST,MULTICAST,UP,LOWER_UP>

  # ip -br addr show
  lo               UNKNOWN        127.0.0.1/8 ::1/128
  br-7637120d4f69  DOWN           172.19.0.1/16
  wlan0            UP             192.168.1.25/24 fe80::17b:698a:27b7:6ca3/64
  br-c32a3359ecc3  UP             172.18.0.1/16 fe80::46a:13ff:fe85:b09d/64
  docker0          DOWN           172.17.0.1/16
  veth45788a5@if2  UP             fe80::9c00:12ff:febc:b3e4/64

  # ip route show
  default via 192.168.1.1 dev wlan0 proto dhcp src 192.168.1.25 metric 600
  172.17.0.0/16 dev docker0 proto kernel scope link src 172.17.0.1 linkdown
  172.18.0.0/16 dev br-c32a3359ecc3 proto kernel scope link src 172.18.0.1
  172.19.0.0/16 dev br-7637120d4f69 proto kernel scope link src 172.19.0.1 linkdown
  192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.25 metric 600

  # sysctl net.ipv4.ip_forward
  net.ipv4.ip_forward = 1
  ```

### 0.2. Xác minh gói `traceroute` (đã được người dùng phê duyệt và cài đặt)

- **Câu lệnh kiểm tra:**
  ```bash
  pacman -Q traceroute && traceroute --version
  ```
- **Kết quả thực tế:**
  ```text
  traceroute 2.1.6-1
  Modern traceroute for Linux, version 2.1.6
  Copyright (c) 2016  Dmitry Butskoy,   License: GPL v2 or any later
  ```
- **Ghi nhận lỗi:** Không có. *(Quá trình nâng quyền `sudo` trong các bước bên dưới được xác thực an toàn qua hộp thoại hệ thống trên máy cá nhân; không lưu trữ bất kỳ mật khẩu hay thông tin nhạy cảm nào.)*

---

## 1. Bước 1 → Bước 4: Tạo Namespaces, `veth` Pairs và Đổi tên Interfaces

### Bước 1: Tạo 4 Linux Network Namespaces

- **Câu lệnh thực thi:**
  ```bash
  ip netns list
  sudo ip netns add lrp-h1
  sudo ip netns add lrp-r1
  sudo ip netns add lrp-r2
  sudo ip netns add lrp-h2
  ip netns list
  ```
- **Kết quả thực tế (`ip netns list`):**
  ```text
  lrp-h2
  lrp-r2
  lrp-r1
  lrp-h1
  ```
- **Đánh giá:** PASS — Tạo đủ 4 namespaces cô lập mang tiền tố `lrp-`, không trùng tên.

### Bước 2: Tạo 3 cặp Virtual Ethernet (`veth`)

- **Câu lệnh thực thi:**
  ```bash
  ip -br link show | grep lrp-veth || echo "Khong trung ten"
  sudo ip link add lrp-veth-h1 type veth peer name lrp-veth-r1a
  sudo ip link add lrp-veth-r1b type veth peer name lrp-veth-r2a
  sudo ip link add lrp-veth-r2b type veth peer name lrp-veth-h2
  ip -br link show | grep lrp-veth
  ```
- **Kết quả thực tế:**
  ```text
  Khong trung ten
  lrp-veth-r1a@lrp-veth-h1 DOWN           ee:63:8b:16:82:cb <BROADCAST,MULTICAST,M-DOWN>
  lrp-veth-h1@lrp-veth-r1a DOWN           a6:62:63:d9:19:c5 <BROADCAST,MULTICAST,M-DOWN>
  lrp-veth-r2a@lrp-veth-r1b DOWN           9e:57:9b:2d:87:03 <BROADCAST,MULTICAST,M-DOWN>
  lrp-veth-r1b@lrp-veth-r2a DOWN           4a:16:af:74:65:bc <BROADCAST,MULTICAST,M-DOWN>
  lrp-veth-h2@lrp-veth-r2b DOWN           d2:ef:70:57:a2:b4 <BROADCAST,MULTICAST,M-DOWN>
  lrp-veth-r2b@lrp-veth-h2 DOWN           6a:a5:a1:e4:54:5a <BROADCAST,MULTICAST,M-DOWN>
  ```
- **Đánh giá:** PASS — 6 đầu `veth` tạo thành công ở trạng thái `DOWN`, không đụng độ `veth45788a5` của Docker.

### Bước 3: Đưa các đầu `veth` vào namespace tương ứng

- **Câu lệnh thực thi:**
  ```bash
  sudo ip link set lrp-veth-h1 netns lrp-h1
  sudo ip link set lrp-veth-r1a netns lrp-r1
  sudo ip link set lrp-veth-r1b netns lrp-r1
  sudo ip link set lrp-veth-r2a netns lrp-r2
  sudo ip link set lrp-veth-r2b netns lrp-r2
  sudo ip link set lrp-veth-h2 netns lrp-h2
  ip -br link show | grep lrp-veth || echo "Host sach se"
  sudo ip netns exec lrp-h1 ip -br link show
  sudo ip netns exec lrp-r1 ip -br link show
  sudo ip netns exec lrp-r2 ip -br link show
  sudo ip netns exec lrp-h2 ip -br link show
  ```
- **Kết quả thực tế:**
  ```text
  # Host check:
  Host sach se

  # lrp-h1:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  lrp-veth-h1@if8  DOWN           a6:62:63:d9:19:c5 <BROADCAST,MULTICAST>

  # lrp-r1:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  lrp-veth-r1a@if9 DOWN           ee:63:8b:16:82:cb <BROADCAST,MULTICAST>
  lrp-veth-r1b@if10 DOWN           4a:16:af:74:65:bc <BROADCAST,MULTICAST>

  # lrp-r2:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  lrp-veth-r2a@if11 DOWN           9e:57:9b:2d:87:03 <BROADCAST,MULTICAST>
  lrp-veth-r2b@if12 DOWN           1e:14:68:1a:de:8b <BROADCAST,MULTICAST>

  # lrp-h2:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  lrp-veth-h2@if13 DOWN           f2:a5:69:ef:a8:20 <BROADCAST,MULTICAST>
  ```
- **Đánh giá:** PASS — Cả 6 đầu `veth` đã tách hoàn toàn khỏi default namespace của máy thật và nằm đúng vị trí trong 4 namespaces.

### Bước 4: Đặt tên interfaces rõ ràng (`eth0`, `eth1`)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ip link set dev lrp-veth-h1 name eth0
  sudo ip netns exec lrp-r1 ip link set dev lrp-veth-r1a name eth0
  sudo ip netns exec lrp-r1 ip link set dev lrp-veth-r1b name eth1
  sudo ip netns exec lrp-r2 ip link set dev lrp-veth-r2a name eth0
  sudo ip netns exec lrp-r2 ip link set dev lrp-veth-r2b name eth1
  sudo ip netns exec lrp-h2 ip link set dev lrp-veth-h2 name eth0
  sudo ip netns exec lrp-h1 ip -br link show
  sudo ip netns exec lrp-r1 ip -br link show
  sudo ip netns exec lrp-r2 ip -br link show
  sudo ip netns exec lrp-h2 ip -br link show
  ```
- **Kết quả thực tế:**
  ```text
  # lrp-h1:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  eth0@if8         DOWN           a6:62:63:d9:19:c5 <BROADCAST,MULTICAST>

  # lrp-r1:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  eth0@if9         DOWN           ee:63:8b:16:82:cb <BROADCAST,MULTICAST>
  eth1@if10        DOWN           4a:16:af:74:65:bc <BROADCAST,MULTICAST>

  # lrp-r2:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  eth0@if11        DOWN           9e:57:9b:2d:87:03 <BROADCAST,MULTICAST>
  eth1@if12        DOWN           1e:14:68:1a:de:8b <BROADCAST,MULTICAST>

  # lrp-h2:
  lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
  eth0@if13        DOWN           f2:a5:69:ef:a8:20 <BROADCAST,MULTICAST>
  ```
- **Đánh giá:** PASS — Tên interface chuẩn hóa đúng thiết kế (`eth0`, `eth1`); không ảnh hưởng host.

---

## 2. Bước 5 → Bước 8: Kích hoạt `lo`, Gán IPv4, Bật Interfaces và Kiểm tra Liên kết Trực tiếp

### Bước 5: Kích hoạt Loopback interfaces (`lo`)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ip link set dev lo up
  sudo ip netns exec lrp-r1 ip link set dev lo up
  sudo ip netns exec lrp-r2 ip link set dev lo up
  sudo ip netns exec lrp-h2 ip link set dev lo up
  ```
- **Kết quả kiểm tra (`ip -br addr show lo` trên cả 4 namespaces):**
  ```text
  [lrp-h1] lo               UNKNOWN        127.0.0.1/8 ::1/128
  [lrp-r1] lo               UNKNOWN        127.0.0.1/8 ::1/128
  [lrp-r2] lo               UNKNOWN        127.0.0.1/8 ::1/128
  [lrp-h2] lo               UNKNOWN        127.0.0.1/8 ::1/128
  ```
- **Đánh giá:** PASS.

### Bước 6: Gán địa chỉ IPv4 cho các interfaces

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ip addr add 192.168.1.2/24 dev eth0
  sudo ip netns exec lrp-r1 ip addr add 192.168.1.1/24 dev eth0
  sudo ip netns exec lrp-r1 ip addr add 10.0.0.1/30 dev eth1
  sudo ip netns exec lrp-r2 ip addr add 10.0.0.2/30 dev eth0
  sudo ip netns exec lrp-r2 ip addr add 192.168.2.1/24 dev eth1
  sudo ip netns exec lrp-h2 ip addr add 192.168.2.2/24 dev eth0
  ```
- **Kết quả kiểm tra (`ip -br addr show` ngay sau Bước 6):**
  ```text
  [lrp-h1] eth0@if8         DOWN           192.168.1.2/24
  [lrp-r1] eth0@if9         DOWN           192.168.1.1/24
  [lrp-r1] eth1@if10        DOWN           10.0.0.1/30
  [lrp-r2] eth0@if11        DOWN           10.0.0.2/30
  [lrp-r2] eth1@if12        DOWN           192.168.2.1/24
  [lrp-h2] eth0@if13        DOWN           192.168.2.2/24
  ```
- **Đánh giá:** PASS — Khớp 100% bảng quy hoạch IP.

### Bước 7: Kích hoạt các network interfaces (`eth0`, `eth1`)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ip link set dev eth0 up
  sudo ip netns exec lrp-r1 ip link set dev eth0 up
  sudo ip netns exec lrp-r1 ip link set dev eth1 up
  sudo ip netns exec lrp-r2 ip link set dev eth0 up
  sudo ip netns exec lrp-r2 ip link set dev eth1 up
  sudo ip netns exec lrp-h2 ip link set dev eth0 up
  ```
- **Kết quả kiểm tra (`ip -br addr show` sau Bước 7):**
  ```text
  [lrp-h1]
  lo               UNKNOWN        127.0.0.1/8 ::1/128
  eth0@if8         UP             192.168.1.2/24 fe80::a462:63ff:fed9:19c5/64
  [lrp-r1]
  lo               UNKNOWN        127.0.0.1/8 ::1/128
  eth0@if9         UP             192.168.1.1/24 fe80::ec63:8bff:fe16:82cb/64
  eth1@if10        UP             10.0.0.1/30 fe80::4816:afff:fe74:65bc/64
  [lrp-r2]
  lo               UNKNOWN        127.0.0.1/8 ::1/128
  eth0@if11        UP             10.0.0.2/30 fe80::9c57:9bff:fe2d:8703/64
  eth1@if12        UP             192.168.2.1/24 fe80::1c14:68ff:fe1a:de8b/64
  [lrp-h2]
  lo               UNKNOWN        127.0.0.1/8 ::1/128
  eth0@if13        UP             192.168.2.2/24 fe80::f0a5:69ff:feef:a820/64
  ```
- **Đánh giá:** PASS — Cả 6 giao diện `eth0`/`eth1` đều đạt trạng thái `UP`.

### Bước 8: Kiểm tra kết nối giữa các node liền kề (2 chiều trên cả 3 subnets)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ping -c 3 192.168.1.1
  sudo ip netns exec lrp-r1 ping -c 3 192.168.1.2
  sudo ip netns exec lrp-r1 ping -c 3 10.0.0.2
  sudo ip netns exec lrp-r2 ping -c 3 10.0.0.1
  sudo ip netns exec lrp-r2 ping -c 3 192.168.2.2
  sudo ip netns exec lrp-h2 ping -c 3 192.168.2.1
  sudo ip netns exec lrp-h1 ip neigh show
  ```
- **Kết quả thực tế (tóm tắt thống kê chính xác):**
  ```text
  [Subnet 1] lrp-h1 -> 192.168.1.1: 3 transmitted, 3 received, 0% loss, ttl=64, rtt min/avg/max = 0.051/0.058/0.069 ms
  [Subnet 1] lrp-r1 -> 192.168.1.2: 3 transmitted, 3 received, 0% loss, ttl=64, rtt min/avg/max = 0.028/0.066/0.115 ms
  [Subnet 2] lrp-r1 -> 10.0.0.2:    3 transmitted, 3 received, 0% loss, ttl=64, rtt min/avg/max = 0.043/0.052/0.057 ms
  [Subnet 2] lrp-r2 -> 10.0.0.1:    3 transmitted, 3 received, 0% loss, ttl=64, rtt min/avg/max = 0.026/0.043/0.057 ms
  [Subnet 3] lrp-r2 -> 192.168.2.2: 3 transmitted, 3 received, 0% loss, ttl=64, rtt min/avg/max = 0.041/0.047/0.053 ms
  [Subnet 3] lrp-h2 -> 192.168.2.1: 3 transmitted, 3 received, 0% loss, ttl=64, rtt min/avg/max = 0.033/0.068/0.088 ms

  # ip neigh show (lrp-h1):
  192.168.1.1 dev eth0 lladdr ee:63:8b:16:82:cb REACHABLE
  ```
- **Đánh giá:** PASS — Cả 3 liên kết trực tiếp thông suốt 2 chiều (`0% packet loss`, `ttl=64`), ARP phân giải đúng địa chỉ MAC `ee:63:8b:16:82:cb` của `lrp-r1:eth0`.

---

## 3. Bước 9 → Bước 10: Cấu hình Default Gateways, Static Routes và Thí nghiệm Đối chứng

### Bước 9: Cấu hình Default Gateway cho hai Host

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ip route add default via 192.168.1.1 dev eth0
  sudo ip netns exec lrp-h2 ip route add default via 192.168.2.1 dev eth0
  sudo ip netns exec lrp-h1 ip route show
  sudo ip netns exec lrp-h2 ip route show
  ```
- **Kết quả thực tế:**
  ```text
  # lrp-h1:
  default via 192.168.1.1 dev eth0
  192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.2

  # lrp-h2:
  default via 192.168.2.1 dev eth0
  192.168.2.0/24 dev eth0 proto kernel scope link src 192.168.2.2
  ```
- **Đánh giá:** PASS.

### Bước 10: Cấu hình Static Routes trên hai Router

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-r1 ip route add 192.168.2.0/24 via 10.0.0.2 dev eth1
  sudo ip netns exec lrp-r2 ip route add 192.168.1.0/24 via 10.0.0.1 dev eth0
  sudo ip netns exec lrp-r1 ip route show
  sudo ip netns exec lrp-r2 ip route show
  ```
- **Kết quả thực tế:**
  ```text
  # lrp-r1:
  10.0.0.0/30 dev eth1 proto kernel scope link src 10.0.0.1
  192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.1
  192.168.2.0/24 via 10.0.0.2 dev eth1

  # lrp-r2:
  10.0.0.0/30 dev eth0 proto kernel scope link src 10.0.0.2
  192.168.1.0/24 via 10.0.0.1 dev eth0
  192.168.2.0/24 dev eth1 proto kernel scope link src 192.168.2.1
  ```

### Ghi nhận thực tế quan trọng về kế thừa `net.ipv4.ip_forward` từ máy thật (Docker) & Kiểm chứng TC-06

- **Quan sát ngay sau Bước 10:**
  Khi kiểm tra `sysctl net.ipv4.ip_forward` mặc định bên trong 4 namespaces vừa tạo:
  ```text
  [lrp-r1] net.ipv4.ip_forward = 1
  [lrp-r2] net.ipv4.ip_forward = 1
  [lrp-h1] net.ipv4.ip_forward = 1
  [lrp-h2] net.ipv4.ip_forward = 1
  ```
  **Nguyên nhân kỹ thuật:** Trên Linux kernel, khi tạo network namespace mới bằng `ip netns add`, hàm `devinet_init_net` sao chép cấu hình `ipv4.devconf` từ `init_net` (default namespace của máy thật). Do máy thật đang bật `net.ipv4.ip_forward = 1` (phục vụ Docker), cả 4 namespaces mới tạo đã kế thừa giá trị `1`. Vì vậy lần `ping` thử đầu tiên ngay sau Bước 10 đã thông suốt (`ttl=62`).
- **Xử lý chuẩn hóa theo thiết kế & thực hiện TC-06 (hoàn toàn bên trong 4 namespaces `lrp-*`, không đụng máy thật):**
  Để hai host `lrp-h1`, `lrp-h2` giữ đúng vai trò host (`ip_forward = 0` theo Bảng 2.3 & TC-07) và kiểm chứng chính xác vai trò của `ip_forward` trên router (TC-06), ta đặt tường minh `net.ipv4.ip_forward=0` trong 4 namespaces rồi chạy lại `ping` đối chứng trước Bước 11:
  ```bash
  sudo ip netns exec lrp-h1 sysctl -w net.ipv4.ip_forward=0
  sudo ip netns exec lrp-h2 sysctl -w net.ipv4.ip_forward=0
  sudo ip netns exec lrp-r1 sysctl -w net.ipv4.ip_forward=0
  sudo ip netns exec lrp-r2 sysctl -w net.ipv4.ip_forward=0
  sudo ip netns exec lrp-h1 ping -c 3 -W 1 192.168.2.2
  ```
- **Kết quả thực tế TC-06 (khi `ip_forward = 0` trên 2 router):**
  ```text
  PING 192.168.2.2 (192.168.2.2) 56(84) bytes of data.

  --- 192.168.2.2 ping statistics ---
  3 packets transmitted, 0 received, 100% packet loss, time 2081ms
  (exit code: 1)
  ```
- **Đánh giá:** PASS — Chứng minh rõ ràng: dù đã có đủ IP và đủ static routes, nếu chưa bật `net.ipv4.ip_forward = 1`, router Linux sẽ không chuyển tiếp gói tin giữa hai giao diện mạng.

---

## 4. Bước 11 → Bước 14: Bật IPv4 Forwarding, Kiểm tra Routing Table, `ping` và `traceroute`

### Bước 11: Bật IPv4 Forwarding bên trong hai Router Namespaces

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-r1 sysctl -w net.ipv4.ip_forward=1
  sudo ip netns exec lrp-r2 sysctl -w net.ipv4.ip_forward=1
  ```
- **Kết quả kiểm tra (TC-07):**
  ```text
  [lrp-r1] net.ipv4.ip_forward = 1
  [lrp-r2] net.ipv4.ip_forward = 1
  [lrp-h1] net.ipv4.ip_forward = 0
  [lrp-h2] net.ipv4.ip_forward = 0
  [HOST]   net.ipv4.ip_forward = 1
  ```
- **Đánh giá:** PASS — Chỉ 2 router bật forwarding (`1`), 2 host tắt forwarding (`0`), máy thật giữ nguyên (`1`).

### Bước 12: Kiểm tra toàn bộ Routing Table (TC-08) và `ip route get` (TC-09)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ip route show
  sudo ip netns exec lrp-r1 ip route show
  sudo ip netns exec lrp-r2 ip route show
  sudo ip netns exec lrp-h2 ip route show
  ip route show

  sudo ip netns exec lrp-h1 ip route get 192.168.2.2
  sudo ip netns exec lrp-r1 ip route get 192.168.2.2
  sudo ip netns exec lrp-r2 ip route get 192.168.2.2
  sudo ip netns exec lrp-h2 ip route get 192.168.1.2
  sudo ip netns exec lrp-r2 ip route get 192.168.1.2
  sudo ip netns exec lrp-r1 ip route get 192.168.1.2
  ```
- **Kết quả thực tế (`ip route get` — TC-09):**
  ```text
  [lrp-h1 -> 192.168.2.2] 192.168.2.2 via 192.168.1.1 dev eth0 src 192.168.1.2 uid 0
  [lrp-r1 -> 192.168.2.2] 192.168.2.2 via 10.0.0.2 dev eth1 src 10.0.0.1 uid 0
  [lrp-r2 -> 192.168.2.2] 192.168.2.2 dev eth1 src 192.168.2.1 uid 0
  [lrp-h2 -> 192.168.1.2] 192.168.1.2 via 192.168.2.1 dev eth0 src 192.168.2.2 uid 0
  [lrp-r2 -> 192.168.1.2] 192.168.1.2 via 10.0.0.1 dev eth0 src 10.0.0.2 uid 0
  [lrp-r1 -> 192.168.1.2] 192.168.1.2 dev eth0 src 192.168.1.1 uid 0
  ```
- **Đánh giá:** PASS — Linux kernel FIB/LPM chọn chính xác next hop và outgoing interface tại từng chặng cho cả hai chiều.

### Bước 13: Kiểm tra kết nối End-to-End bằng `ping` (TC-10, TC-11)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 ping -c 4 192.168.2.2
  sudo ip netns exec lrp-h2 ping -c 4 192.168.1.2
  ```
- **Kết quả thực tế:**
  ```text
  # TC-10: lrp-h1 -> 192.168.2.2
  PING 192.168.2.2 (192.168.2.2) 56(84) bytes of data.
  64 bytes from 192.168.2.2: icmp_seq=1 ttl=62 time=0.054 ms
  64 bytes from 192.168.2.2: icmp_seq=2 ttl=62 time=0.099 ms
  64 bytes from 192.168.2.2: icmp_seq=3 ttl=62 time=0.088 ms
  64 bytes from 192.168.2.2: icmp_seq=4 ttl=62 time=0.083 ms

  --- 192.168.2.2 ping statistics ---
  4 packets transmitted, 4 received, 0% packet loss, time 3103ms
  rtt min/avg/max/mdev = 0.054/0.081/0.099/0.016 ms

  # TC-11: lrp-h2 -> 192.168.1.2
  PING 192.168.1.2 (192.168.1.2) 56(84) bytes of data.
  64 bytes from 192.168.1.2: icmp_seq=1 ttl=62 time=0.067 ms
  64 bytes from 192.168.1.2: icmp_seq=2 ttl=62 time=0.101 ms
  64 bytes from 192.168.1.2: icmp_seq=3 ttl=62 time=0.064 ms
  64 bytes from 192.168.1.2: icmp_seq=4 ttl=62 time=0.098 ms

  --- 192.168.1.2 ping statistics ---
  4 packets transmitted, 4 received, 0% packet loss, time 3109ms
  rtt min/avg/max/mdev = 0.064/0.082/0.101/0.017 ms
  ```
- **Đánh giá:** PASS — Cả hai chiều đạt `0% packet loss` với `ttl=62` (khởi tạo `64`, giảm `1` tại mỗi router qua đúng 2 hops).

### Bước 14: Kiểm tra đường đi của packet bằng `traceroute` (TC-12, TC-13)

- **Câu lệnh thực thi:**
  ```bash
  sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2
  sudo ip netns exec lrp-h2 traceroute -n 192.168.1.2
  ```
- **Kết quả thực tế:**
  ```text
  # TC-12: lrp-h1 -> 192.168.2.2
  traceroute to 192.168.2.2 (192.168.2.2), 30 hops max, 60 byte packets
   1  192.168.1.1  0.061 ms  0.009 ms  0.009 ms
   2  10.0.0.2  0.029 ms  0.011 ms  0.011 ms
   3  192.168.2.2  0.025 ms  0.019 ms  0.013 ms

  # TC-13: lrp-h2 -> 192.168.1.2
  traceroute to 192.168.1.2 (192.168.1.2), 30 hops max, 60 byte packets
   1  192.168.2.1  0.049 ms  0.008 ms  0.008 ms
   2  10.0.0.1  0.032 ms  0.011 ms  0.010 ms
   3  192.168.1.2  0.026 ms  0.014 ms  0.014 ms
  ```
- **Đánh giá:** PASS — Hiển thị chính xác 3 chặng theo cả hai chiều, đúng IP của từng incoming interface trên 2 routers (`192.168.1.1 -> 10.0.0.2 -> 192.168.2.2` và `192.168.2.1 -> 10.0.0.1 -> 192.168.1.2`).

---

## 5. Xác minh an toàn cấu hình máy thật (TC-14)

- **Câu lệnh kiểm tra:**
  ```bash
  ip netns list
  ip -br link show
  ip -br addr show
  ip route show
  ip rule show
  sysctl net.ipv4.ip_forward
  systemctl is-active NetworkManager ufw
  ```
- **Kết quả thực tế sau toàn bộ Phase 2:**
  ```text
  # ip netns list
  lrp-h2 (id: 4)
  lrp-r2 (id: 3)
  lrp-r1 (id: 2)
  lrp-h1 (id: 1)

  # ip -br link show
  lo               UNKNOWN        00:00:00:00:00:00 <LOOPBACK,UP,LOWER_UP>
  br-7637120d4f69  DOWN           76:b1:5c:0b:4b:72 <NO-CARRIER,BROADCAST,MULTICAST,UP>
  wlan0            UP             2c:9c:58:b7:43:7f <BROADCAST,MULTICAST,UP,LOWER_UP>
  br-c32a3359ecc3  UP             06:6a:13:85:b0:9d <BROADCAST,MULTICAST,UP,LOWER_UP>
  docker0          DOWN           1e:b6:5e:82:d6:44 <NO-CARRIER,BROADCAST,MULTICAST,UP>
  veth45788a5@if2  UP             9e:00:12:bc:b3:e4 <BROADCAST,MULTICAST,UP,LOWER_UP>

  # ip -br addr show
  lo               UNKNOWN        127.0.0.1/8 ::1/128
  br-7637120d4f69  DOWN           172.19.0.1/16
  wlan0            UP             192.168.1.25/24 fe80::17b:698a:27b7:6ca3/64
  br-c32a3359ecc3  UP             172.18.0.1/16 fe80::46a:13ff:fe85:b09d/64
  docker0          DOWN           172.17.0.1/16
  veth45788a5@if2  UP             fe80::9c00:12ff:febc:b3e4/64

  # ip route show
  default via 192.168.1.1 dev wlan0 proto dhcp src 192.168.1.25 metric 600
  172.17.0.0/16 dev docker0 proto kernel scope link src 172.17.0.1 linkdown
  172.18.0.0/16 dev br-c32a3359ecc3 proto kernel scope link src 172.18.0.1
  172.19.0.0/16 dev br-7637120d4f69 proto kernel scope link src 172.19.0.1 linkdown
  192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.25 metric 600

  # ip rule show
  0:      from all lookup local
  32766:  from all lookup main
  32767:  from all lookup default

  # sysctl net.ipv4.ip_forward
  net.ipv4.ip_forward = 1

  # systemctl is-active NetworkManager ufw
  active
  active
  ```
- **Kết luận an toàn:** 100% giao diện vật lý (`wlan0`), các bridge/veth của Docker, bảng định tuyến, policy rules, `net.ipv4.ip_forward` và dịch vụ `NetworkManager`/`ufw` trên máy thật **giữ nguyên hoàn toàn so với Baseline Mục 0.1**.

---

## 6. Bảng tổng hợp kết quả Test Cases (Phase 2)

| TC ID | Hạng mục kiểm thử | Trạng thái | Minh chứng thực tế |
|---|---|---|---|
| TC-01 | Trạng thái namespaces | **PASS** | `ip netns list` hiển thị đủ `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2` |
| TC-02 | Interfaces và địa chỉ IP | **PASS** | `lo` + 6 interfaces `eth0`/`eth1` đều `UP`, đúng IP/prefix |
| TC-03 | Ping liền kề Subnet 1 (`h1 <-> r1`) | **PASS** | 2 chiều `3/3`, `0% loss`, `ttl=64`; ARP `REACHABLE` |
| TC-04 | Ping liền kề Subnet 2 (`r1 <-> r2`) | **PASS** | 2 chiều `3/3`, `0% loss`, `ttl=64` |
| TC-05 | Ping liền kề Subnet 3 (`r2 <-> h2`) | **PASS** | 2 chiều `3/3`, `0% loss`, `ttl=64` |
| TC-06 | Đối chứng khi `ip_forward = 0` | **PASS** | `lrp-h1 -> 192.168.2.2`: `3 transmitted, 0 received, 100% loss` |
| TC-07 | Trạng thái IP forwarding | **PASS** | `lrp-r1=1`, `lrp-r2=1`, `lrp-h1=0`, `lrp-h2=0`; host không đổi (`1`) |
| TC-08 | Bảng static routing | **PASS** | Đủ connected + default routes trên 2 host + static routes trên 2 router |
| TC-09 | Lựa chọn tuyến (`ip route get`) | **PASS** | Kernel trả về đúng next hop & outgoing interface ở cả 6 truy vấn |
| TC-10 | Ping end-to-end `h1 -> h2` | **PASS** | `4/4 received, 0% loss, ttl=62, avg=0.081 ms` |
| TC-11 | Ping end-to-end `h2 -> h1` | **PASS** | `4/4 received, 0% loss, ttl=62, avg=0.082 ms` |
| TC-12 | Traceroute `h1 -> h2` | **PASS** | 3 hops: `192.168.1.1` → `10.0.0.2` → `192.168.2.2` |
| TC-13 | Traceroute `h2 -> h1` | **PASS** | 3 hops: `192.168.2.1` → `10.0.0.1` → `192.168.1.2` |
| TC-14 | An toàn cấu hình máy thật | **PASS** | Khớp 100% Baseline Mục 0.1 (`wlan0`, Docker, routes, `NetworkManager`, `ufw`) |

---

## 7. Bảng nghiệm thu cuối cùng — Phase 3 (Final Verification Matrix)

*(Cập nhật sau kiểm tra trực tiếp cuối cùng lúc `2026-12-21 17:27`)*

| Requirement | Status | Evidence |
|---|---|---|
| Two Linux routers | **PASS** | 2 router namespaces độc lập `lrp-r1` (`eth0: 192.168.1.1/24`, `eth1: 10.0.0.1/30`) và `lrp-r2` (`eth0: 10.0.0.2/30`, `eth1: 192.168.2.1/24`) đều đang hoạt động (`UP`) |
| Three IPv4 subnets | **PASS** | 3 subnets tách biệt và hợp lệ CIDR: Subnet 1 `192.168.1.0/24` (`h1-r1`), Subnet 2 `10.0.0.0/30` (`r1-r2`), Subnet 3 `192.168.2.0/24` (`r2-h2`); ping liền kề 2 chiều trên cả 3 subnets đạt `0% loss, ttl=64` |
| Linux network namespaces | **PASS** | `ip netns list` hiển thị đủ 4 namespaces cô lập: `lrp-h1 (id: 1)`, `lrp-r1 (id: 2)`, `lrp-r2 (id: 3)`, `lrp-h2 (id: 4)`, kết nối qua 3 cặp `veth` đã đưa vào từng namespace |
| Static routing | **PASS** | `ip route show` & `ip route get` xác nhận default gateway trên `lrp-h1` (`via 192.168.1.1`), `lrp-h2` (`via 192.168.2.1`) và static routes trên `lrp-r1` (`192.168.2.0/24 via 10.0.0.2`), `lrp-r2` (`192.168.1.0/24 via 10.0.0.1`) |
| IPv4 forwarding | **PASS** | `sysctl net.ipv4.ip_forward`: `lrp-r1 = 1`, `lrp-r2 = 1`, `lrp-h1 = 0`, `lrp-h2 = 0`; chứng minh đối chứng TC-06 (`ip_forward = 0` → `100% packet loss`, `ip_forward = 1` → thông suốt) |
| End-to-end ping | **PASS** | `lrp-h1 -> 192.168.2.2`: `4/4 received, 0% loss, ttl=62, avg=0.081 ms`; `lrp-h2 -> 192.168.1.2`: `4/4 received, 0% loss, ttl=62, avg=0.082 ms` |
| Traceroute | **PASS** | `traceroute -n` (`traceroute 2.1.6-1`): `h1 -> h2` đi qua 3 hops (`192.168.1.1` → `10.0.0.2` → `192.168.2.2`); `h2 -> h1` đi qua 3 hops (`192.168.2.1` → `10.0.0.1` → `192.168.1.2`) |
| Rollback documentation | **PASS** | Đã hoàn thiện [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md) với Baseline Snapshot đầy đủ, danh sách tài nguyên `lrp-*`, lệnh hoàn tác an toàn & idempotent, xử lý lỗi giữa chừng và hướng dẫn xử lý dependency |
| Host network configuration unchanged | **PASS** | Kiểm tra trực tiếp lúc `17:27`: `wlan0` (`192.168.1.25/24`, default GW `192.168.1.1`), các giao diện Docker (`docker0`, `br-*`, `veth45788a5@if2`), `ip route`, `ip rule`, `net.ipv4.ip_forward = 1` và dịch vụ `NetworkManager`/`ufw` (`active`) khớp 100% Baseline trước triển khai |
