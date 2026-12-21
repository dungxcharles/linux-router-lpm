# HƯỚNG DẪN TRIỂN KHAI (IMPLEMENTATION GUIDE)

**Đề tài:** Building a Linux Router and Implementing Longest Prefix Match *(Phần hạ tầng Linux Router & Static Routing)*  
**Môi trường mục tiêu:** Arch Linux cá nhân (Kernel `7.3.9-arch1-1`, kiến trúc `x86_64`)  
**Tài liệu tham chiếu:** `Chapter 4 - Internet Layer.pdf` (Lecture 6 & 7, SoICT — IT3080/IT3080E), `Lab3_IT3080E_Student.pdf`, `Lab_IT3080_Mang_may_tinh_v20250516-new Router.pdf`

> [!CAUTION]
> **Nguyên tắc an toàn bắt buộc trên máy Arch Linux cá nhân:**
> - Toàn bộ cấu hình IP, bảng định tuyến (routing table) và IPv4 forwarding **CHỈ** được thực hiện bên trong 4 Linux Network Namespaces riêng biệt (`lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`).
> - **TUYỆT ĐỐI KHÔNG** chỉnh sửa `wlan0`, các bridge/veth của Docker (`docker0`, `br-*`, `veth991b11a`), default route của máy thật, DNS, `NetworkManager`, `ufw`, các file trong `/etc`, hoặc `net.ipv4.ip_forward` trên default namespace của máy thật.
> - **Cảnh báo quan trọng về dải địa chỉ `192.168.1.0/24`:** Giao diện Wi-Fi (`wlan0`) của máy thật hiện đang sử dụng địa chỉ `192.168.1.116/24` (default gateway `192.168.1.1`). Nhờ cơ chế cô lập hoàn toàn của Linux Network Namespace, việc dùng `192.168.1.0/24` bên trong `lrp-h1` và `lrp-r1` **không gây xung đột** với `wlan0`. Tuy nhiên, khi gõ lệnh gán IP hay thêm route cho Subnet 1, **bắt buộc luôn kiểm tra kỹ đã có tiền tố `sudo ip netns exec lrp-...`** để tránh thao tác nhầm lên default namespace của máy thật.

---

## 1. Tổng quan dự án (Project Overview)

### 1.1. Mục tiêu

Xây dựng một mô hình mạng giả lập hoàn chỉnh ngay trên một máy tính chạy Arch Linux bằng Linux Network Namespaces (`ip netns`) và Virtual Ethernet (`veth`), gồm **2 Linux routers**, **2 hosts** và **3 IPv4 subnets**, đảm bảo:

1. Biến hai Linux network namespaces (`lrp-r1`, `lrp-r2`) thành hai **software routers** thực thụ bằng static routing và kernel IPv4 forwarding.
2. Cho phép hai host ở hai mạng con tách biệt (`192.168.1.0/24` và `192.168.2.0/24`) truyền thông hai chiều xuyên qua 2 router trung gian.
3. Kiểm chứng đường đi và hoạt động chuyển tiếp gói tin ở tầng Network (Layer 3) bằng `ping`, `traceroute` và `ip route get`.
4. Giữ nguyên 100% trạng thái mạng của máy thật và có quy trình hoàn tác sạch sẽ (chi tiết trong [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md)).

### 1.2. Phạm vi công việc

- **Thuộc phạm vi phần việc này:**
  - Xây dựng topology gồm 2 routers (`lrp-r1`, `lrp-r2`), 2 hosts (`lrp-h1`, `lrp-h2`) và 3 subnets bằng `ip netns` và `veth`.
  - Gán địa chỉ IPv4 theo thiết kế CIDR/subnetting.
  - Cấu hình default gateway trên hai hosts và static routes trên hai routers.
  - Bật IPv4 forwarding bên trong hai router namespaces.
  - Kiểm thử và giải thích cơ chế hoạt động bằng `ping`, `traceroute`, `ip route`, `ip route get`.
- **Nằm ngoài phạm vi phần việc này (do thành viên khác phụ trách):**
  - Lập trình thuật toán Longest Prefix Match (LPM) bằng cấu trúc dữ liệu Binary Trie.
  - Sinh bảng định tuyến 10.000 prefixes và thực hiện benchmark hiệu năng thuật toán.

### 1.3. Tiêu chí cần đạt

| STT | Tiêu chí | Yêu cầu nghiệm thu |
|---|---|---|
| 1 | Two Linux routers | 2 router namespaces (`lrp-r1`, `lrp-r2`), mỗi router có 2 interface thuộc 2 subnet khác nhau |
| 2 | Three IPv4 subnets | `192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24` tách biệt, quy hoạch hợp lệ |
| 3 | Linux network namespaces | 4 namespaces riêng biệt (`lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`) kết nối qua 3 cặp `veth` |
| 4 | Static routing | Default routes trên 2 hosts; static routes tới mạng ở xa trên 2 routers |
| 5 | IPv4 forwarding | `net.ipv4.ip_forward = 1` trong `lrp-r1` và `lrp-r2`; bằng `0` trong `lrp-h1` và `lrp-h2` |
| 6 | End-to-end ping | `lrp-h1` ping thành công `lrp-h2` và ngược lại (0% packet loss, TTL giảm đúng 2 hop) |
| 7 | Traceroute | `traceroute -n` từ `lrp-h1` đến `lrp-h2` và ngược lại hiển thị chính xác 3 chặng (hops) |
| 8 | Rollback documentation | Có tài liệu hoàn tác đầy đủ, an toàn, có khả năng chạy lại (idempotent) |
| 9 | Host network unchanged | Giao diện vật lý, Docker bridges/veth, routes, firewall, DNS của máy thật không bị thay đổi |

### 1.4. Kiến thức lý thuyết liên quan (bám sát tài liệu môn học)

Các khái niệm cốt lõi được đối chiếu trực tiếp từ `Chapter 4 - Internet Layer.pdf` (Lecture 6 & Lecture 7) và `Lab 3: Static Routing in IP Networks`:

1. **IPv4 Addressing & Interfaces (Lecture 6, slide 9–19):**
   - Địa chỉ IPv4 dài **32 bit** (biểu diễn dạng 4 octet thập phân cách nhau bởi dấu chấm), gắn với **network interface** chứ không phải gắn chung với thiết bị. Một host thường có 1 interface (ngoài loopback `lo`), còn một **router có ít nhất 2 interfaces** thuộc các subnet khác nhau.
   - Mỗi địa chỉ IP gồm 2 phần: **Network ID** (các bit bên trái) và **Host ID** (các bit bên phải).
   - Ba loại địa chỉ đặc biệt trong một subnet:
     - **Network address:** toàn bộ phần Host ID bằng `0` (ví dụ `192.168.1.0`, `10.0.0.0`).
     - **Broadcast address:** toàn bộ phần Host ID bằng `1` (ví dụ `192.168.1.255`, `10.0.0.3`).
     - **Host (Unicast) address:** các địa chỉ còn lại dùng gán cho interface; số host tối đa với prefix `/n` là $2^{32-n} - 2$.
   - **Private IPv4 addresses (RFC 1918, slide 29):** `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` — dùng cho mạng nội bộ/thực hành.

2. **CIDR và Subnetting (Lecture 6, slide 15–28):**
   - **CIDR (Classless Inter-Domain Routing)** loại bỏ giới hạn chia lớp cứng (Class A/B/C), sử dụng ký hiệu `a.b.c.d/n` với `n` là độ dài Network Mask (số bit `1` liên tiếp bên trái).
   - Xác định địa chỉ mạng bằng phép toán bitwise **AND**: `Network ID = IP_address AND Netmask`.
   - Một **subnet** là tập hợp các interface có cùng Network Prefix và có thể giao tiếp trực tiếp ở tầng Data Link (Layer 2) mà không cần router trung gian.

3. **Routing vs. Forwarding (Lecture 6, slide 4–7 & Lecture 7, slide 50–54):**
   - **Routing (Định tuyến — Control Plane):** quá trình xác định đường đi tối ưu từ nguồn đến đích và điền thông tin đường đi đó vào **Routing Table** (bằng cấu hình thủ công — *static routing*, hoặc tự động — *dynamic routing* như RIP, OSPF, BGP).
   - **Forwarding (Chuyển tiếp — Data Plane):** hành động cục bộ tại mỗi router khi có gói tin đến một cổng vào (incoming interface): tra cứu **Forwarding Table** dựa trên Destination IP để đẩy gói tin ra cổng ra (outgoing interface) hướng về **next hop**.
   - **Nguyên tắc vàng (slide 54–55):** *"No routes, no reachability!"* — router chỉ chuyển tiếp được gói tin nếu bảng định tuyến có tuyến phù hợp cho cả chiều đi lẫn chiều về.

4. **Routing Table, Static Routing, Default Gateway & Next Hop (Lecture 7, slide 51–61, 83–88):**
   - Mỗi dòng trong bảng định tuyến gồm: `Destination Network/Mask`, `Next Hop` (hoặc `Direct` nếu kết nối trực tiếp), `Outgoing Interface` (và `Metric`).
   - **Static Routing:** quản trị viên nhập thủ công từng tuyến đường. Ưu điểm: ổn định, bảo mật, nhẹ tài nguyên, dễ kiểm soát trong mạng nhỏ. Nhược điểm: không tự động chuyển sang đường dự phòng khi có sự cố, khó quản trị ở mạng lớn.
   - **Default Route (`0.0.0.0/0`) & Default Gateway:** tuyến mặc định khớp với mọi địa chỉ đích không trùng với tuyến cụ thể nào trong bảng định tuyến. Trên các host (`lrp-h1`, `lrp-h2`), mọi lưu lượng ra ngoài LAN đều đi qua một cổng duy nhất là router biên, nên cấu hình **default gateway** là giải pháp chuẩn và gọn nhất.

5. **Longest Prefix Match (LPM) ở mức lý thuyết (Lecture 7, slide 62–65):**
   - Khi nhận gói tin có địa chỉ đích `D`, router kiểm tra từng mục `Prefix/n` trong bảng định tuyến bằng cách so khớp `n` bit đầu của `D` với `Prefix` (tương đương `(D AND mask_n) == Prefix`).
   - Nếu **nhiều mục cùng khớp** (ví dụ `192.168.2.0/24` và `0.0.0.0/0`, hoặc `/24`, `/16`, `/8`), router luôn chọn mục có **prefix dài nhất (`n` lớn nhất — cụ thể nhất)**.
   - Trong thực tế, Linux kernel thực thi thuật toán LPM ngay trong bảng FIB (Forwarding Information Base, sử dụng cấu trúc LPC-trie) mỗi khi chuyển tiếp gói tin hoặc khi ta kiểm tra bằng `ip route get`.

6. **IPv4 Header, TTL, ICMP, `ping` và `traceroute` (Lecture 6, slide 32–37 & Lecture 7, slide 65, 70–82):**
   - **TTL (Time To Live — 8 bit):** số hop tối đa gói tin được phép đi qua (Linux khởi tạo mặc định `TTL = 64`). Mỗi router khi chuyển tiếp sẽ **giảm TTL đi 1** (và tính lại IP header checksum). Nếu `TTL` giảm về `0` (tức gói tin đến router với `TTL = 1` và không phải gửi cho chính router đó), router **hủy gói tin** và gửi lại bản tin lỗi **ICMP Time Exceeded (Type 11, Code 0)** về nguồn.
   - **ICMP (Protocol = 1):** giao thức báo lỗi và chẩn đoán nằm trong tầng Network (đóng gói trong IP packet).
   - **`ping`:** gửi **ICMP Echo Request (Type 8, Code 0)** và chờ đích phản hồi **ICMP Echo Reply (Type 0, Code 0)**; đo được RTT (Round-Trip Time) và quan sát TTL còn lại.
   - **`traceroute`:** gửi lần lượt các gói thăm dò (mặc định trên Linux là UDP gửi tới cổng cao `33434+`, hoặc ICMP Echo nếu dùng cờ `-I`) với `TTL = 1, 2, 3, ...`. Router ở hop thứ $k$ giảm TTL về 0 và trả về **ICMP Time Exceeded (Type 11, Code 0)** kèm địa chỉ IP của chính nó. Khi gói thăm dò đến đích cuối, đích trả về **ICMP Port Unreachable (Type 3, Code 3)** (với UDP probe) hoặc **ICMP Echo Reply (Type 0, Code 0)** (với ICMP probe) để kết thúc quá trình dò đường.

7. **ARP và cơ chế truyền khung Layer 2 qua Router (Lecture 7, slide 136–141):**
   - Trên mỗi chặng (link giữa 2 thiết bị trong cùng subnet), bên gửi cần địa chỉ **MAC** của đích cùng subnet (hoặc của **next-hop router** nếu đích ở subnet khác). Giao thức **ARP** ánh xạ IP → MAC (broadcast *ARP Request*, unicast *ARP Reply*).
   - Khi gói tin đi qua router: **Source IP và Destination IP được giữ nguyên từ đầu đến cuối**, trong khi **Source MAC và Destination MAC được thay mới ở từng chặng** (Layer 2 encapsulation lại tại mỗi router).

#### Đối chiếu công cụ trong tài liệu môn học và kiến thức bổ sung trong project

Trong giáo trình thực hành Lab 3 (`Lab_IT3080_Mang_may_tinh_v20250516-new Router.pdf` và đề thi thực hành), bài học sử dụng router vật lý (hoặc máy Linux với bộ lệnh cũ `net-tools` như `ifconfig`, `route`). Trên Arch Linux hiện đại, bộ công cụ chuẩn là **`iproute2`** (đã được đề cập một phần trong bài thi thực hành với `ip route add`, `ip route list`) kết hợp với cơ chế ảo hóa mạng tích hợp sẵn trong Linux kernel:

| Mục đích | Lệnh trong tài liệu Lab 3 (cũ / router cứng) | Lệnh dùng trong project (`iproute2` / Arch Linux) | Ghi chú bổ sung ngoài tài liệu |
|---|---|---|---|
| Tạo máy / router độc lập | PC vật lý + Router Mikrotik riêng | `ip netns add <ns>` | **Bổ sung:** *Linux Network Namespace* tạo ngăn xếp mạng (NIC, IP, routing table, ARP, firewall) cô lập hoàn toàn ngay trên 1 máy Linux |
| Dây cáp Ethernet nối 2 thiết bị | Cáp UTP Cat5e / Switch | `ip link add <a1> type veth peer name <a2>` | **Bổ sung:** *Virtual Ethernet (`veth`)* là cặp cổng ảo nối thẳng nhau ở Layer 2 (gói tin đi vào đầu này sẽ ra ngay đầu kia) |
| Xem giao diện & IP | `ifconfig` | `ip link show`, `ip addr show` | `iproute2` thay thế `net-tools` (đã lỗi thời và không cài sẵn trên Arch Linux) |
| Gán IP & bật interface | `ifconfig eth0 <ip> netmask <mask> up` | `ip addr add <ip/prefix> dev eth0` + `ip link set eth0 up` | Tách rõ bước gán địa chỉ Layer 3 và kích hoạt liên kết Layer 2 |
| Xem bảng định tuyến | `route -n` hoặc `ip route list` | `ip route show` | Tương đương trực tiếp với `ip route list` trong tài liệu môn học |
| Thêm default gateway | `route add default gw <ip>` | `ip route add default via <ip> dev eth0` | Cú pháp chuẩn `iproute2`, biểu diễn `0.0.0.0/0` |
| Thêm static route | `route add -net <net> netmask <mask> gw <nh>` hoặc `ip route add <net/m> via <nh>` | `ip route add <net/m> via <nh> dev <if>` | Trùng khớp cú pháp `ip route add` trong tài liệu thi thực hành |
| Bật chức năng Router | `sysctl -w net.ipv4.ip_forward=1` | `ip netns exec <r> sysctl -w net.ipv4.ip_forward=1` | Trùng khớp 100% lệnh trong tài liệu, nhưng chạy **bên trong namespace router** để không ảnh hưởng máy thật |
| Tra cứu LPM trực tiếp | *(chưa có trong Lab 3)* | `ip route get <dst_ip>` | **Bổ sung:** hỏi trực tiếp Linux kernel kết quả tra cứu LPM (next hop, outgoing interface, source IP) |
| Kiểm tra kết nối & đường đi | `ping`, `traceroute -n ...` | `ip netns exec <ns> ping`, `ip netns exec <ns> traceroute -n` | Trùng khớp công cụ chẩn đoán trong Lecture 7 & Lab 3 |

---

## 2. Thiết kế mạng (Network Design)

### 2.1. Sơ đồ Topology

```text
+-----------------------+                       +-------------------------------+                       +-------------------------------+                       +-----------------------+
|   Namespace: lrp-h1   |                       |       Namespace: lrp-r1       |                       |       Namespace: lrp-r2       |                       |   Namespace: lrp-h2   |
|       (Host 1)        |                       |          (Router 1)           |                       |          (Router 2)           |                       |       (Host 2)        |
|                       |    Subnet 1 (LAN 1)   |    net.ipv4.ip_forward = 1    |   Subnet 2 (P2P Link) |    net.ipv4.ip_forward = 1    |    Subnet 3 (LAN 2)   |                       |
|  lo: 127.0.0.1/8      |    192.168.1.0/24     |       lo: 127.0.0.1/8         |      10.0.0.0/30      |       lo: 127.0.0.1/8         |    192.168.2.0/24     |  lo: 127.0.0.1/8      |
|                       |                       |                               |                       |                               |                       |                       |
|  eth0: 192.168.1.2/24 +======= veth #1 =======+ eth0: 192.168.1.1/24          |                       |          eth0: 10.0.0.2/30    |                       |  eth0: 192.168.2.2/24 |
|                       |                       |          eth1: 10.0.0.1/30    +======= veth #2 =======+                               |                       |                       |
|  Default GW:          |                       |                               |                       |          eth1: 192.168.2.1/24 +======= veth #3 =======+  Default GW:          |
|  192.168.1.1          |                       |  Static route:                |                       |  Static route:                |                       |  192.168.2.1          |
|                       |                       |  192.168.2.0/24 via 10.0.0.2  |                       |  192.168.1.0/24 via 10.0.0.1  |                       |                       |
+-----------------------+                       +-------------------------------+                       +-------------------------------+                       +-----------------------+
```

### 2.2. Quy hoạch 3 IPv4 Subnets

| Subnet | Vai trò | Network Address | Subnet Mask | Broadcast Address | Dải IP khả dụng (Usable Hosts) | Số IP khả dụng | Kết nối |
|---|---|---|---|---|---|---|---|
| Subnet 1 | LAN 1 | `192.168.1.0/24` | `255.255.255.0` | `192.168.1.255` | `192.168.1.1` – `192.168.1.254` | $2^8 - 2 = 254$ | `lrp-h1` — `lrp-r1` |
| Subnet 2 | Transit / P2P Link | `10.0.0.0/30` | `255.255.255.252` | `10.0.0.3` | `10.0.0.1` – `10.0.0.2` | $2^2 - 2 = 2$ | `lrp-r1` — `lrp-r2` |
| Subnet 3 | LAN 2 | `192.168.2.0/24` | `255.255.255.0` | `192.168.2.255` | `192.168.2.1` – `192.168.2.254` | $2^8 - 2 = 254$ | `lrp-r2` — `lrp-h2` |

### 2.3. Bảng địa chỉ IP và danh sách Interfaces

Tất cả các namespace sử dụng tiền tố **`lrp-`** (*Linux Router Project*) và các interface `veth` lúc mới tạo trên default namespace sử dụng tiền tố **`lrp-veth-`** (tối đa 12 ký tự, nằm gọn trong giới hạn 15 ký tự của Linux) để tuyệt đối không nhầm lẫn với tài nguyên của hệ thống hay Docker (`veth991b11a`). Sau khi di chuyển vào từng namespace, mỗi interface được đổi tên về chuẩn `eth0`, `eth1` tương đồng với tài liệu Lab 3.

| Node (Namespace) | Vai trò | Tên `veth` tạm (khi tạo) | Cặp `veth` | Tên Interface cuối | Địa chỉ IPv4 / Prefix | Subnet | Trạng thái `ip_forward` |
|---|---|---|---|---|---|---|---|
| `lrp-h1` | Host 1 | *(tích hợp sẵn)* | — | `lo` | `127.0.0.1/8` | Loopback | `0` (Host) |
| `lrp-h1` | Host 1 | `lrp-veth-h1` | veth #1 | `eth0` | `192.168.1.2/24` | Subnet 1 | `0` (Host) |
| `lrp-r1` | Router 1 | *(tích hợp sẵn)* | — | `lo` | `127.0.0.1/8` | Loopback | `1` (Router) |
| `lrp-r1` | Router 1 | `lrp-veth-r1a` | veth #1 | `eth0` | `192.168.1.1/24` | Subnet 1 | `1` (Router) |
| `lrp-r1` | Router 1 | `lrp-veth-r1b` | veth #2 | `eth1` | `10.0.0.1/30` | Subnet 2 | `1` (Router) |
| `lrp-r2` | Router 2 | *(tích hợp sẵn)* | — | `lo` | `127.0.0.1/8` | Loopback | `1` (Router) |
| `lrp-r2` | Router 2 | `lrp-veth-r2a` | veth #2 | `eth0` | `10.0.0.2/30` | Subnet 2 | `1` (Router) |
| `lrp-r2` | Router 2 | `lrp-veth-r2b` | veth #3 | `eth1` | `192.168.2.1/24` | Subnet 3 | `1` (Router) |
| `lrp-h2` | Host 2 | *(tích hợp sẵn)* | — | `lo` | `127.0.0.1/8` | Loopback | `0` (Host) |
| `lrp-h2` | Host 2 | `lrp-veth-h2` | veth #3 | `eth0` | `192.168.2.2/24` | Subnet 3 | `0` (Host) |

### 2.4. Default Gateway của hai Host

| Host (Namespace) | IP của Host | Default Gateway | Outgoing Interface | Giải thích |
|---|---|---|---|---|
| `lrp-h1` | `192.168.1.2/24` | `192.168.1.1` (`lrp-r1:eth0`) | `eth0` | Mọi gói tin có đích ngoài `192.168.1.0/24` (như `10.0.0.0/30` hay `192.168.2.0/24`) đều gửi tới Router 1 |
| `lrp-h2` | `192.168.2.2/24` | `192.168.2.1` (`lrp-r2:eth1`) | `eth0` | Mọi gói tin có đích ngoài `192.168.2.0/24` (như `10.0.0.0/30` hay `192.168.1.0/24`) đều gửi tới Router 2 |

### 2.5. Bảng định tuyến dự kiến (Routing Tables)

#### Node `lrp-h1` (Host 1)
| Destination Prefix | Next Hop | Outgoing Interface | Nguồn gốc (Type) |
|---|---|---|---|
| `192.168.1.0/24` | Direct (on-link) | `eth0` | Connected (kernel tự tạo) |
| `0.0.0.0/0` (`default`) | `192.168.1.1` | `eth0` | Static (Default Gateway) |

#### Node `lrp-r1` (Router 1)
| Destination Prefix | Next Hop | Outgoing Interface | Nguồn gốc (Type) |
|---|---|---|---|
| `192.168.1.0/24` | Direct (on-link) | `eth0` | Connected (kernel tự tạo) |
| `10.0.0.0/30` | Direct (on-link) | `eth1` | Connected (kernel tự tạo) |
| `192.168.2.0/24` | `10.0.0.2` | `eth1` | Static Route (cấu hình thủ công) |

#### Node `lrp-r2` (Router 2)
| Destination Prefix | Next Hop | Outgoing Interface | Nguồn gốc (Type) |
|---|---|---|---|
| `10.0.0.0/30` | Direct (on-link) | `eth0` | Connected (kernel tự tạo) |
| `192.168.2.0/24` | Direct (on-link) | `eth1` | Connected (kernel tự tạo) |
| `192.168.1.0/24` | `10.0.0.1` | `eth0` | Static Route (cấu hình thủ công) |

#### Node `lrp-h2` (Host 2)
| Destination Prefix | Next Hop | Outgoing Interface | Nguồn gốc (Type) |
|---|---|---|---|
| `192.168.2.0/24` | Direct (on-link) | `eth0` | Connected (kernel tự tạo) |
| `0.0.0.0/0` (`default`) | `192.168.2.1` | `eth0` | Static (Default Gateway) |

> [!NOTE]
> **Vì sao `lrp-r1` và `lrp-r2` dùng static route cụ thể (`192.168.2.0/24`, `192.168.1.0/24`) thay vì default route `0.0.0.0/0`?**  
> Nếu cả hai router đều trỏ `default route` về nhau trong một mạng khép kín, bất kỳ gói tin nào gửi tới một địa chỉ IP không tồn tại (ví dụ `8.8.8.8`) sẽ bị đẩy qua lại giữa `r1` và `r2` tạo ra **routing loop** cho đến khi `TTL` giảm về `0`. Việc cấu hình static route cụ thể cho từng subnet đích giúp ngăn chặn hoàn toàn routing loop và buộc router trả về `ICMP Network Unreachable` ngay lập tức nếu gặp mạng lạ.

### 2.6. Giải thích lý do lựa chọn các subnet và thiết kế

1. **Tuân thủ RFC 1918 (Private IPv4):** cả ba subnet đều nằm trong dải địa chỉ riêng (`192.168.0.0/16` và `10.0.0.0/8`) đã học trong `Chapter 4` slide 29, không trùng với địa chỉ public Internet.
2. **Subnet 1 (`192.168.1.0/24`) và Subnet 3 (`192.168.2.0/24`) dùng `/24`:** là kích thước LAN phổ biến (254 địa chỉ host), giống hệt quy ước trong Lab 3 (`192.168.x.1/24` cho router LAN gateway, `192.168.x.2/24` cho host), dễ đọc, dễ nhớ khi trình bày báo cáo.
3. **Subnet 2 (`10.0.0.0/30`) dùng `/30`:** liên kết giữa hai router là kết nối điểm-nối-điểm (point-to-point) chỉ cần đúng **2 địa chỉ IP** (`10.0.0.1` và `10.0.0.2`). Dùng mask `/30` ($2^{32-30} - 2 = 2$ hosts) thể hiện tư duy CIDR/VLSM tiết kiệm không gian địa chỉ tối đa — khác với việc dùng `/16` hay `/24` gây lãng phí.
4. **Tính an toàn so với mạng hiện tại của máy thật:** máy thật đang dùng `192.168.1.0/24` trên `wlan0` và `172.17.0.0/16`–`172.19.0.0/16` cho Docker. Vì các namespace `lrp-*` hoàn toàn cô lập và **không nối cầu (bridge) hay định tuyến ra host**, dải `192.168.1.0/24` bên trong `lrp-h1`/`lrp-r1` hoàn toàn không xung đột với `wlan0`. Việc giữ đúng quy hoạch `192.168.1.0/24`, `10.0.0.0/30`, `192.168.2.0/24` đảm bảo bám sát 100% đề xuất ban đầu của project *(nếu muốn giảm thiểu tuyệt đối rủi ro gõ nhầm lệnh thiếu `ip netns exec`, có thể cân nhắc đổi Subnet 1 sang `192.168.10.0/24` trước khi bước sang Phase 2)*.

---

## 3. Chuẩn bị môi trường (Environment Preparation)

### 3.1. Các câu lệnh kiểm tra chỉ đọc (Read-only Inspection)

Trước khi thực hiện bất kỳ thay đổi nào, chạy các câu lệnh chỉ đọc sau để khảo sát môi trường và ghi nhận trạng thái ban đầu:

```bash
# 1. Kiểm tra hệ điều hành và phiên bản Linux kernel
uname -a
cat /etc/os-release

# 2. Kiểm tra sự hiện diện và phiên bản của các công cụ mạng cần thiết
command -v ip ping traceroute sysctl sudo tracepath
ip -V
ping -V
traceroute --version
sysctl --version

# 3. Kiểm tra các gói (packages) liên quan đã cài trên Arch Linux
pacman -Q iproute2 iputils procps-ng traceroute

# 4. Kiểm tra các network namespaces đang tồn tại (phải tránh trùng tên)
ip netns list
ls -la /run/netns

# 5. Kiểm tra các network interfaces, địa chỉ IP và bảng định tuyến hiện tại của máy thật
ip -br link show
ip -br addr show
ip route show
ip rule show

# 6. Kiểm tra trạng thái IPv4 forwarding và các dịch vụ mạng/firewall trên máy thật
sysctl net.ipv4.ip_forward
systemctl is-active NetworkManager systemd-networkd nftables iptables firewalld ufw
```

### 3.2. Kết quả khảo sát thực tế trên máy Arch Linux (Phase 1)

| Hạng mục | Kết quả thực tế trên máy | Đánh giá & lưu ý |
|---|---|---|
| Hệ điều hành | `Arch Linux` (rolling) | Đạt yêu cầu |
| Kernel | `Linux archlinux 7.3.9-arch1-1 x86_64` | Hỗ trợ đầy đủ `ip netns`, `veth`, IPv4 forwarding |
| `ip` (`iproute2`) | `/usr/bin/ip` — `iproute2 7.3.0-1` | Đã cài đặt |
| `ping`, `tracepath` (`iputils`) | `/usr/bin/ping`, `/usr/bin/tracepath` — `iputils 20250605-1` | Đã cài đặt |
| `sysctl` (`procps-ng`) | `/usr/bin/sysctl` — `procps-ng 4.0.8-1` | Đã cài đặt |
| `sudo` | `/usr/bin/sudo` | Đã cài đặt |
| **`traceroute`** | **CHƯA CÀI ĐẶT** (`package 'traceroute' was not found`) | **Thiếu dependency — cần xin phép trước khi cài** |
| Network namespaces hiện có | Rỗng (`/run/netns` chưa tồn tại) | Không xung đột tên `lrp-*` |
| Giao diện mạng máy thật | `lo`, `wlan0` (`192.168.1.116/24`), `docker0` (`172.17.0.1/16`), `br-7637120d4f69` (`172.19.0.1/16`), `br-c32a3359ecc3` (`172.18.0.1/16`), `veth991b11a@if2` | **Có sẵn Docker & Wi-Fi trên `192.168.1.0/24` — tuyệt đối không động vào** |
| Host default route | `default via 192.168.1.1 dev wlan0 proto dhcp src 192.168.1.116 metric 600` | Không thay đổi |
| Host `net.ipv4.ip_forward` | `1` (đã bật sẵn do Docker) | **Không thay đổi** (kể cả lúc rollback) |
| Dịch vụ mạng & Firewall | `NetworkManager`: active, `ufw`: active (các dịch vụ khác inactive) | Netfilter/`ufw` cô lập theo từng namespace nên **không chặn** lưu lượng trong `lrp-*`; không sửa `NetworkManager`/`ufw` |

### 3.3. Dependency còn thiếu và yêu cầu xin phép cài đặt

> [!IMPORTANT]
> **Thiếu gói `traceroute` trên Arch Linux:**
> - **Mục đích của package `traceroute`:** cung cấp lệnh `traceroute` dùng để gửi các gói thăm dò với giá trị `TTL` tăng dần (`1, 2, 3, ...`), ghi nhận bản tin `ICMP Time Exceeded (Type 11, Code 0)` từ từng router trung gian và xác định chính xác từng chặng (hop) giữa `lrp-h1` và `lrp-h2`. Đây là tiêu chí bắt buộc của project (*"Test with ping and traceroute"*) và trùng khớp với bài thực hành Lab 3.
> - **Ghi chú về công cụ có sẵn:** Hệ thống hiện đã có sẵn `tracepath` (nằm trong gói `iputils`), tuy nhiên `tracepath` có cú pháp và định dạng đầu ra hơi khác (kèm dò PMTU) và không thay thế trực tiếp lệnh `traceroute` trong yêu cầu kiểm thử/báo cáo.
> - **Câu lệnh cài đặt dự kiến (CHỈ thực hiện ở Phase 2 sau khi bạn phê duyệt):**
>   ```bash
>   sudo pacman -S traceroute
>   ```
>   *(Chỉ cài đúng 1 package nhẹ `traceroute` từ repository chính thức `extra`, không nâng cấp hệ thống `pacman -Syu`.)*

---

## 4. Triển khai từng bước (Step-by-Step Implementation)

> [!NOTE]
> Toàn bộ các bước dưới đây chỉ được chạy ở **Phase 2**, sau khi bạn đã duyệt tài liệu này và [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md). Không sử dụng script ẩn bước; mỗi câu lệnh cần chạy trực tiếp và kiểm tra kết quả ngay sau khi thực thi.

---

### Bước 1: Tạo 4 Linux Network Namespaces

- **Môi trường thực thi:** Default namespace (terminal máy thật, với quyền `sudo`).
- **Mục đích:** Tạo 4 ngăn xếp mạng hoàn toàn cô lập đại diện cho 2 host (`lrp-h1`, `lrp-h2`) và 2 router (`lrp-r1`, `lrp-r2`), sau khi đã kiểm tra chắc chắn tên không bị trùng.
- **Câu lệnh:**

```bash
# Kiểm tra chưa tồn tại namespace trùng tên
ip netns list

# Tạo 4 network namespaces với tiền tố lrp-
sudo ip netns add lrp-h1
sudo ip netns add lrp-r1
sudo ip netns add lrp-r2
sudo ip netns add lrp-h2
```

- **Giải thích tham số quan trọng:**
  - `ip netns add <name>`: gọi system call tạo một Linux network namespace mới và gắn (bind-mount) một handle quản lý tại `/run/netns/<name>`.
  - `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`: tên có tiền tố `lrp-` giúp phân biệt tuyệt đối tài nguyên của project.
- **Kết quả dự kiến:** Các lệnh `add` kết thúc với exit code `0` và không in thông báo lỗi.
- **Cách kiểm tra kết quả:**

```bash
ip netns list
```

Kết quả mong đợi hiển thị đúng 4 dòng: `lrp-h1`, `lrp-h2`, `lrp-r1`, `lrp-r2` (thứ tự có thể khác nhau).

---

### Bước 2: Tạo 3 cặp Virtual Ethernet (`veth`)

- **Môi trường thực thi:** Default namespace (tạo tạm thời ở trạng thái `DOWN`, sẽ di chuyển ngay ở Bước 3).
- **Mục đích:** Tạo 3 "sợi cáp Ethernet ảo" đại diện cho 3 liên kết vật lý của 3 subnet (`h1-r1`, `r1-r2`, `r2-h2`).
- **Câu lệnh:**

```bash
# Kiểm tra không có interface nào trên host trùng tên lrp-veth-*
ip -br link show | grep lrp-veth || echo "Khong trung ten"

# Tạo 3 cặp veth (mặc định ở trạng thái DOWN)
sudo ip link add lrp-veth-h1 type veth peer name lrp-veth-r1a
sudo ip link add lrp-veth-r1b type veth peer name lrp-veth-r2a
sudo ip link add lrp-veth-r2b type veth peer name lrp-veth-h2
```

- **Giải thích tham số quan trọng:**
  - `ip link add <if1> type veth peer name <if2>`: tạo một cặp interface ảo loại `veth` kết nối song công trực tiếp nhau ở Layer 2; mọi frame gửi ra `<if1>` sẽ đi vào `<if2>` và ngược lại.
  - Vì không bật `up` trên default namespace, các interface này hoàn toàn không nhận IP hay gây ảnh hưởng đến bảng định tuyến của máy thật.
- **Kết quả dự kiến:** 6 đầu interface mới (`lrp-veth-h1`, `lrp-veth-r1a`, `lrp-veth-r1b`, `lrp-veth-r2a`, `lrp-veth-r2b`, `lrp-veth-h2`) xuất hiện tạm thời ở trạng thái `DOWN`.
- **Cách kiểm tra kết quả:**

```bash
ip -br link show | grep lrp-veth
```

Kết quả mong đợi: thấy đủ 6 dòng tương ứng 3 cặp `lrp-veth-*@lrp-veth-*` ở trạng thái `DOWN`.

---

### Bước 3: Đưa các đầu `veth` vào namespace tương ứng

- **Môi trường thực thi:** Default namespace.
- **Mục đích:** Gắn từng đầu dây `veth` vào đúng host hoặc router namespace. Ngay sau bước này, 6 đầu `veth` biến mất hoàn toàn khỏi default namespace của máy thật.
- **Câu lệnh:**

```bash
# Subnet 1: nối lrp-h1 --- lrp-r1
sudo ip link set lrp-veth-h1 netns lrp-h1
sudo ip link set lrp-veth-r1a netns lrp-r1

# Subnet 2: nối lrp-r1 --- lrp-r2
sudo ip link set lrp-veth-r1b netns lrp-r1
sudo ip link set lrp-veth-r2a netns lrp-r2

# Subnet 3: nối lrp-r2 --- lrp-h2
sudo ip link set lrp-veth-r2b netns lrp-r2
sudo ip link set lrp-veth-h2 netns lrp-h2
```

- **Giải thích tham số quan trọng:**
  - `ip link set <dev> netns <ns>`: di chuyển network interface `<dev>` từ default namespace vào network namespace `<ns>`. Hai đầu của một cặp `veth` nằm ở hai namespace khác nhau tạo thành đường ống xuyên namespace (cross-namespace link).
- **Kết quả dự kiến:** Toàn bộ 6 interface `lrp-veth-*` biến mất khỏi danh sách interface của máy thật và xuất hiện trong các namespace tương ứng.
- **Cách kiểm tra kết quả:**

```bash
# Xác nhận trên máy thật KHÔNG còn giao diện lrp-veth-* nào
ip -br link show | grep lrp-veth || echo "Host sach se"

# Kiểm tra giao diện bên trong từng namespace
sudo ip netns exec lrp-h1 ip -br link show
sudo ip netns exec lrp-r1 ip -br link show
sudo ip netns exec lrp-r2 ip -br link show
sudo ip netns exec lrp-h2 ip -br link show
```

Kết quả mong đợi: `lrp-h1` có `lo` + `lrp-veth-h1`; `lrp-r1` có `lo` + `lrp-veth-r1a` + `lrp-veth-r1b`; `lrp-r2` có `lo` + `lrp-veth-r2a` + `lrp-veth-r2b`; `lrp-h2` có `lo` + `lrp-veth-h2`.

---

### Bước 4: Đặt tên interfaces rõ ràng (`eth0`, `eth1`)

- **Môi trường thực thi:** Bên trong từng namespace `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2` thông qua `ip netns exec`.
- **Mục đích:** Chuẩn hóa tên giao diện mạng về `eth0` và `eth1` theo đúng bảng thiết kế và quy ước trong tài liệu Lab 3. *(Lưu ý: chỉ đổi tên được khi interface đang ở trạng thái `DOWN`.)*
- **Câu lệnh:**

```bash
# Host 1
sudo ip netns exec lrp-h1 ip link set dev lrp-veth-h1 name eth0

# Router 1
sudo ip netns exec lrp-r1 ip link set dev lrp-veth-r1a name eth0
sudo ip netns exec lrp-r1 ip link set dev lrp-veth-r1b name eth1

# Router 2
sudo ip netns exec lrp-r2 ip link set dev lrp-veth-r2a name eth0
sudo ip netns exec lrp-r2 ip link set dev lrp-veth-r2b name eth1

# Host 2
sudo ip netns exec lrp-h2 ip link set dev lrp-veth-h2 name eth0
```

- **Giải thích tham số quan trọng:**
  - `ip netns exec <ns> <cmd>`: thực thi câu lệnh `<cmd>` hoàn toàn trong ngữ cảnh mạng của namespace `<ns>`.
  - `ip link set dev <old_name> name <new_name>`: đổi tên interface nội bộ trong namespace đó (không ảnh hưởng bất kỳ tên interface nào của máy thật).
- **Kết quả dự kiến:** Các interface được đổi tên sạch sẽ thành `eth0` (và `eth1` trên 2 router).
- **Cách kiểm tra kết quả:**

```bash
sudo ip netns exec lrp-h1 ip -br link show
sudo ip netns exec lrp-r1 ip -br link show
sudo ip netns exec lrp-r2 ip -br link show
sudo ip netns exec lrp-h2 ip -br link show
```

Kết quả mong đợi: mỗi host có `lo`, `eth0`; mỗi router có `lo`, `eth0`, `eth1` (tất cả đang `DOWN`).

---

### Bước 5: Kích hoạt Loopback interfaces (`lo`)

- **Môi trường thực thi:** Bên trong từng namespace `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`.
- **Mục đích:** Bật giao diện nội bộ `lo` (`127.0.0.1/8`) trong mỗi namespace mới tạo (mặc định kernel để `lo` ở trạng thái `DOWN` khi mới khởi tạo namespace), đảm bảo ngăn xếp TCP/IP cục bộ của từng node hoạt động chuẩn.
- **Câu lệnh:**

```bash
sudo ip netns exec lrp-h1 ip link set dev lo up
sudo ip netns exec lrp-r1 ip link set dev lo up
sudo ip netns exec lrp-r2 ip link set dev lo up
sudo ip netns exec lrp-h2 ip link set dev lo up
```

- **Giải thích tham số quan trọng:**
  - `dev lo up`: chuyển trạng thái hành chính (administrative state) của loopback interface từ `DOWN` sang `UP`.
- **Kết quả dự kiến:** `lo` trên cả 4 namespaces chuyển sang trạng thái `UNKNOWN` với cờ `<LOOPBACK,UP,LOWER_UP>` và tự có địa chỉ `127.0.0.1/8`.
- **Cách kiểm tra kết quả:**

```bash
sudo ip netns exec lrp-h1 ip -br addr show lo
sudo ip netns exec lrp-r1 ip -br addr show lo
sudo ip netns exec lrp-r2 ip -br addr show lo
sudo ip netns exec lrp-h2 ip -br addr show lo
```

Kết quả mong đợi: mỗi lệnh in ra `lo UNKNOWN 127.0.0.1/8 ::1/128`.

---

### Bước 6: Gán địa chỉ IPv4 cho các interfaces

- **Môi trường thực thi:** Bên trong từng namespace `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`.
- **Mục đích:** Gán chính xác địa chỉ IPv4 kèm độ dài prefix CIDR cho 6 giao diện thuộc 3 subnets theo Bảng 2.3.
- **Câu lệnh:**

```bash
# Subnet 1 (192.168.1.0/24): lrp-h1 --- lrp-r1
sudo ip netns exec lrp-h1 ip addr add 192.168.1.2/24 dev eth0
sudo ip netns exec lrp-r1 ip addr add 192.168.1.1/24 dev eth0

# Subnet 2 (10.0.0.0/30): lrp-r1 --- lrp-r2
sudo ip netns exec lrp-r1 ip addr add 10.0.0.1/30 dev eth1
sudo ip netns exec lrp-r2 ip addr add 10.0.0.2/30 dev eth0

# Subnet 3 (192.168.2.0/24): lrp-r2 --- lrp-h2
sudo ip netns exec lrp-r2 ip addr add 192.168.2.1/24 dev eth1
sudo ip netns exec lrp-h2 ip addr add 192.168.2.2/24 dev eth0
```

- **Giải thích tham số quan trọng:**
  - `ip addr add <IP>/<prefix_len> dev <interface>`: gán địa chỉ IPv4 và subnet mask ở dạng CIDR. Kernel sẽ tự động tính địa chỉ broadcast (`192.168.1.255`, `10.0.0.3`, `192.168.2.255`) và khi link lên `UP` sẽ tự sinh tuyến kết nối trực tiếp (connected route) trong bảng định tuyến.
- **Kết quả dự kiến:** 6 interface nhận đúng địa chỉ IPv4 tương ứng (vẫn đang `DOWN` cho đến Bước 7).
- **Cách kiểm tra kết quả:**

```bash
sudo ip netns exec lrp-h1 ip -br addr show
sudo ip netns exec lrp-r1 ip -br addr show
sudo ip netns exec lrp-r2 ip -br addr show
sudo ip netns exec lrp-h2 ip -br addr show
```

Kết quả mong đợi: đối chiếu từng IP/prefix khớp chính xác Bảng 2.3.

---

### Bước 7: Kích hoạt các network interfaces (`eth0`, `eth1`)

- **Môi trường thực thi:** Bên trong từng namespace `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2`.
- **Mục đích:** Bật trạng thái hoạt động (`UP`) cho tất cả 6 giao diện `veth`. Khi cả hai đầu của một cặp `veth` đều `UP`, liên kết Layer 2 được thiết lập (`LOWER_UP`) và kernel tự động thêm connected route cho từng subnet.
- **Câu lệnh:**

```bash
sudo ip netns exec lrp-h1 ip link set dev eth0 up
sudo ip netns exec lrp-r1 ip link set dev eth0 up
sudo ip netns exec lrp-r1 ip link set dev eth1 up
sudo ip netns exec lrp-r2 ip link set dev eth0 up
sudo ip netns exec lrp-r2 ip link set dev eth1 up
sudo ip netns exec lrp-h2 ip link set dev eth0 up
```

- **Giải thích tham số quan trọng:**
  - `ip link set dev <if> up`: kích hoạt cổng mạng. Lưu ý một đầu `veth` chỉ đạt trạng thái `UP` hoàn toàn (`LOWER_UP`) khi đầu peer bên kia cũng được `up`.
- **Kết quả dự kiến:** Cả 6 giao diện `eth0`/`eth1` chuyển sang trạng thái `UP`.
- **Cách kiểm tra kết quả:**

```bash
sudo ip netns exec lrp-h1 ip -br addr show
sudo ip netns exec lrp-r1 ip -br addr show
sudo ip netns exec lrp-r2 ip -br addr show
sudo ip netns exec lrp-h2 ip -br addr show
```

Kết quả mong đợi: tất cả `eth0`, `eth1` hiển thị cột trạng thái `UP` kèm đúng địa chỉ IPv4 đã gán.

---

### Bước 8: Kiểm tra kết nối giữa các node liền kề (Direct Link Verification)

- **Môi trường thực thi:** Bên trong `lrp-h1`, `lrp-r1`, `lrp-r2` (và có thể kiểm chiều ngược).
- **Mục đích:** Xác nhận kết nối trực tiếp ở Layer 2 + Layer 3 (ARP + ICMP) trên từng subnet độc lập trước khi cấu hình định tuyến liên mạng. Bước này tương ứng với câu hỏi kiểm tra kết nối LAN trong Lab 3.
- **Câu lệnh:**

```bash
# Kiểm tra Subnet 1: lrp-h1 <-> lrp-r1
sudo ip netns exec lrp-h1 ping -c 3 192.168.1.1

# Kiểm tra Subnet 2: lrp-r1 <-> lrp-r2
sudo ip netns exec lrp-r1 ping -c 3 10.0.0.2

# Kiểm tra Subnet 3: lrp-r2 <-> lrp-h2
sudo ip netns exec lrp-r2 ping -c 3 192.168.2.2
```

- **Giải thích tham số quan trọng:**
  - `ping -c 3 <dst_ip>`: gửi đúng 3 gói `ICMP Echo Request` tới `<dst_ip>` rồi tự dừng (tránh chạy vô hạn trên Linux).
- **Kết quả dự kiến:** Cả 3 lệnh đều trả về `3 packets transmitted, 3 received, 0% packet loss`, với `ttl=64` (vì đi trực tiếp trong cùng subnet, chưa qua hop router nào).
- **Cách kiểm tra kết quả:** Quan sát thống kê `0% packet loss` và kiểm tra bảng ARP vừa học được (tùy chọn):

```bash
sudo ip netns exec lrp-h1 ip neigh show
```

Kết quả mong đợi: thấy bản ghi `192.168.1.1 dev eth0 lladdr <MAC_r1_eth0> REACHABLE`.

---

### Bước 9: Cấu hình Default Gateway cho hai Host

- **Môi trường thực thi:** Bên trong `lrp-h1` và `lrp-h2`.
- **Mục đích:** Khai báo tuyến mặc định (`0.0.0.0/0`) để mỗi host biết chuyển toàn bộ gói tin đi ra ngoài subnet nội bộ tới router kết nối trực tiếp với mình.
- **Câu lệnh:**

```bash
# Host 1: default gateway là eth0 của Router 1 (192.168.1.1)
sudo ip netns exec lrp-h1 ip route add default via 192.168.1.1 dev eth0

# Host 2: default gateway là eth1 của Router 2 (192.168.2.1)
sudo ip netns exec lrp-h2 ip route add default via 192.168.2.1 dev eth0
```

- **Giải thích tham số quan trọng:**
  - `ip route add default`: tương đương thêm tuyến cho mạng `0.0.0.0/0` (khớp mọi địa chỉ IPv4 khi không có tuyến cụ thể hơn).
  - `via <gateway_ip>`: chỉ định địa chỉ IP của **next hop** (phải nằm trong cùng subnet trực tiếp với host).
  - `dev eth0`: chỉ định rõ **outgoing interface** dùng để đẩy gói tin đi.
- **Kết quả dự kiến:** Bảng định tuyến của `lrp-h1` và `lrp-h2` có thêm dòng `default via ... dev eth0`.
- **Cách kiểm tra kết quả:**

```bash
sudo ip netns exec lrp-h1 ip route show
sudo ip netns exec lrp-h2 ip route show
```

Kết quả mong đợi:
- Trên `lrp-h1`: có `default via 192.168.1.1 dev eth0` và `192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.2`.
- Trên `lrp-h2`: có `default via 192.168.2.1 dev eth0` và `192.168.2.0/24 dev eth0 proto kernel scope link src 192.168.2.2`.

---

### Bước 10: Cấu hình Static Routes trên hai Router *(kèm kiểm thử trước khi bật IP Forwarding)*

- **Môi trường thực thi:** Bên trong `lrp-r1` và `lrp-r2`.
- **Mục đích:** Thêm tuyến định tuyến tĩnh để mỗi router biết đường đi tới subnet LAN ở đầu bên kia xuyên qua liên kết transit `10.0.0.0/30`.
- **Câu lệnh:**

```bash
# Router 1: đường tới Subnet 3 (192.168.2.0/24) đi qua next hop Router 2 (10.0.0.2) trên eth1
sudo ip netns exec lrp-r1 ip route add 192.168.2.0/24 via 10.0.0.2 dev eth1

# Router 2: đường tới Subnet 1 (192.168.1.0/24) đi qua next hop Router 1 (10.0.0.1) trên eth0
sudo ip netns exec lrp-r2 ip route add 192.168.1.0/24 via 10.0.0.1 dev eth0
```

- **Giải thích tham số quan trọng:**
  - `192.168.2.0/24` / `192.168.1.0/24`: mạng đích ở xa (Destination Network/Mask).
  - `via 10.0.0.2` / `via 10.0.0.1`: địa chỉ IP của router kế tiếp (**next hop**) trên subnet chung `10.0.0.0/30`.
  - `dev eth1` / `dev eth0`: cổng ra hướng về router kế tiếp.
- **Kết quả dự kiến:** Hai router đã có đầy đủ bảng định tuyến cho cả 3 subnets.
- **Cách kiểm tra kết quả (và kiểm thử minh họa khi `ip_forward = 0`):**

```bash
# Kiểm tra bảng định tuyến của 2 router
sudo ip netns exec lrp-r1 ip route show
sudo ip netns exec lrp-r2 ip route show

# Kiểm tra trạng thái IP forwarding mặc định bên trong 2 router (dự kiến = 0)
sudo ip netns exec lrp-r1 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-r2 sysctl net.ipv4.ip_forward

# Thử ping từ lrp-h1 đến lrp-h2 TRƯỚC khi bật IP forwarding (kỳ vọng THẤT BẠI)
sudo ip netns exec lrp-h1 ping -c 3 -W 1 192.168.2.2
```

- **Kết quả mong đợi của thí nghiệm đối chứng (trước Bước 11):**
  - Dù cả 4 node đã có đủ địa chỉ IP và đầy đủ tuyến định tuyến, lệnh `ping` từ `lrp-h1` đến `lrp-h2` vẫn **thất bại (`100% packet loss`)** khi `net.ipv4.ip_forward = 0` trên `lrp-r1` và `lrp-r2`.
  - **Ý nghĩa:** Minh họa trực tiếp sự khác biệt giữa **Routing** (đã có bảng đường đi) và **Forwarding** (chức năng chuyển tiếp gói tin giữa hai giao diện mạng của Linux kernel chưa được bật, nên `lrp-r1` vẫn hành xử như một host thông thường và loại bỏ gói tin không gửi cho chính nó).

---

### Bước 11: Bật IPv4 Forwarding bên trong hai Router Namespaces

- **Môi trường thực thi:** **CHỈ** bên trong `lrp-r1` và `lrp-r2` thông qua `ip netns exec`. **TUYỆT ĐỐI KHÔNG** chạy trực tiếp trên host và **KHÔNG** bật trên `lrp-h1`, `lrp-h2`.
- **Mục đích:** Kích hoạt tính năng chuyển tiếp gói tin IPv4 trong nhân Linux của hai router namespaces, biến chúng thành các Linux software router thực thụ.
- **Câu lệnh:**

```bash
sudo ip netns exec lrp-r1 sysctl -w net.ipv4.ip_forward=1
sudo ip netns exec lrp-r2 sysctl -w net.ipv4.ip_forward=1
```

- **Giải thích tham số quan trọng:**
  - `sysctl -w <key>=<value>`: thay đổi tham số kernel tại runtime (chỉ lưu trong RAM, không sửa `/etc/sysctl.conf`, tự mất khi xóa namespace hoặc reboot).
  - `net.ipv4.ip_forward=1`: cho phép ngăn xếp IPv4 của namespace hiện tại chuyển tiếp (forward) các gói tin đến một interface mà Destination IP không thuộc máy cục bộ sang một interface khác theo bảng định tuyến.
- **Kết quả dự kiến:** Mỗi lệnh in ra `net.ipv4.ip_forward = 1`.
- **Cách kiểm tra kết quả:**

```bash
sudo ip netns exec lrp-r1 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-r2 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-h1 sysctl net.ipv4.ip_forward
sudo ip netns exec lrp-h2 sysctl net.ipv4.ip_forward
```

Kết quả mong đợi: `lrp-r1` = `1`, `lrp-r2` = `1`, `lrp-h1` = `0`, `lrp-h2` = `0`.

---

### Bước 12: Kiểm tra toàn bộ Routing Table (và đối chiếu Host)

- **Môi trường thực thi:** Tất cả 4 namespaces + kiểm tra chỉ đọc trên default namespace của máy thật.
- **Mục đích:** Xác nhận bảng định tuyến trên cả 4 node khớp đúng thiết kế Mục 2.5 và xác minh bảng định tuyến của máy thật hoàn toàn nguyên vẹn.
- **Câu lệnh:**

```bash
echo "=== lrp-h1 ===" && sudo ip netns exec lrp-h1 ip route show
echo "=== lrp-r1 ===" && sudo ip netns exec lrp-r1 ip route show
echo "=== lrp-r2 ===" && sudo ip netns exec lrp-r2 ip route show
echo "=== lrp-h2 ===" && sudo ip netns exec lrp-h2 ip route show
echo "=== HOST (unchanged check) ===" && ip route show
```

- **Giải thích tham số quan trọng:**
  - `ip route show`: hiển thị toàn bộ bảng định tuyến `main` (bao gồm các tuyến `proto kernel` tự sinh và các tuyến static/default ta vừa thêm).
- **Kết quả dự kiến:**
  - `lrp-h1`: 2 dòng (`default via 192.168.1.1 dev eth0` và `192.168.1.0/24 dev eth0 ...`).
  - `lrp-r1`: 3 dòng (`10.0.0.0/30 dev eth1 ...`, `192.168.1.0/24 dev eth0 ...`, `192.168.2.0/24 via 10.0.0.2 dev eth1`).
  - `lrp-r2`: 3 dòng (`10.0.0.0/30 dev eth0 ...`, `192.168.1.0/24 via 10.0.0.1 dev eth0`, `192.168.2.0/24 dev eth1 ...`).
  - `lrp-h2`: 2 dòng (`default via 192.168.2.1 dev eth0` và `192.168.2.0/24 dev eth0 ...`).
  - `HOST`: giống hệt Baseline trước khi triển khai (`default via 192.168.1.1 dev wlan0 ...`, các subnet Docker `172.17/18/19`, `192.168.1.0/24 dev wlan0`).
- **Cách kiểm tra kết quả:** Ngoài `ip route show`, kiểm tra trực tiếp quyết định chọn đường của kernel bằng `ip route get`:

```bash
sudo ip netns exec lrp-h1 ip route get 192.168.2.2
sudo ip netns exec lrp-r1 ip route get 192.168.2.2
sudo ip netns exec lrp-r2 ip route get 192.168.2.2
sudo ip netns exec lrp-h2 ip route get 192.168.1.2
sudo ip netns exec lrp-r2 ip route get 192.168.1.2
sudo ip netns exec lrp-r1 ip route get 192.168.1.2
```

---

### Bước 13: Kiểm tra kết nối End-to-End bằng `ping`

- **Môi trường thực thi:** Bên trong `lrp-h1` và `lrp-h2`.
- **Mục đích:** Xác nhận truyền thông IPv4 hai chiều thông suốt từ đầu cuối này sang đầu cuối kia qua cả 2 Linux routers và 3 subnets.
- **Câu lệnh:**

```bash
# Chiều đi: Host 1 -> Host 2
sudo ip netns exec lrp-h1 ping -c 4 192.168.2.2

# Chiều về: Host 2 -> Host 1
sudo ip netns exec lrp-h2 ping -c 4 192.168.1.2
```

- **Giải thích tham số quan trọng:**
  - `-c 4`: gửi 4 gói `ICMP Echo Request`, chờ 4 gói `ICMP Echo Reply`, sau đó in bảng thống kê độ trễ (min/avg/max RTT) và tỉ lệ mất gói.
- **Kết quả dự kiến:**
  - Cả hai chiều đạt `4 packets transmitted, 4 received, 0% packet loss`.
  - Trường `ttl` trong gói phản hồi là **`ttl=62`** (Linux khởi tạo `TTL = 64`, giảm 1 khi qua `lrp-r2` còn `63`, giảm thêm 1 khi qua `lrp-r1` còn `62` — bằng chứng trực quan gói tin đã đi qua đúng 2 routers!).
- **Cách kiểm tra kết quả:** Kiểm tra đủ 3 thông số trong đầu ra `ping`: địa chỉ phản hồi đúng (`192.168.2.2` / `192.168.1.2`), `ttl=62`, và `0% packet loss`.

---

### Bước 14: Kiểm tra đường đi của packet bằng `traceroute`

- **Môi trường thực thi:** Bên trong `lrp-h1` và `lrp-h2`. *(Yêu cầu gói `traceroute` đã được bạn đồng ý cài đặt trước ở đầu Phase 2.)*
- **Mục đích:** Xác minh trực quan từng chặng (hop-by-hop) mà gói tin đi qua theo cả hai chiều, đối chiếu địa chỉ IP của từng router trung gian.
- **Câu lệnh:**

```bash
# Đường đi từ Host 1 đến Host 2
sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2

# Đường đi từ Host 2 đến Host 1
sudo ip netns exec lrp-h2 traceroute -n 192.168.1.2
```

- **Giải thích tham số quan trọng:**
  - `traceroute`: gửi các gói thăm dò (mặc định 3 probe mỗi giá trị `TTL = 1, 2, 3, ...`) để phát hiện IP từng router trên đường đi.
  - `-n`: không phân giải tên miền ngược (disable reverse DNS lookup). Tùy chọn này rất quan trọng (giống Lab 3) vì các namespace cô lập không có DNS server; dùng `-n` giúp hiển thị địa chỉ IP trực tiếp và hoàn thành ngay lập tức không bị chờ timeout.
- **Kết quả dự kiến:**
  - Từ `lrp-h1` đến `192.168.2.2`:
    ```text
    traceroute to 192.168.2.2 (192.168.2.2), 30 hops max, 60 byte packets
     1  192.168.1.1  <RTT> ms  <RTT> ms  <RTT> ms
     2  10.0.0.2     <RTT> ms  <RTT> ms  <RTT> ms
     3  192.168.2.2  <RTT> ms  <RTT> ms  <RTT> ms
    ```
  - Từ `lrp-h2` đến `192.168.1.2`:
    ```text
    traceroute to 192.168.1.2 (192.168.1.2), 30 hops max, 60 byte packets
     1  192.168.2.1  <RTT> ms  <RTT> ms  <RTT> ms
     2  10.0.0.1     <RTT> ms  <RTT> ms  <RTT> ms
     3  192.168.1.2  <RTT> ms  <RTT> ms  <RTT> ms
    ```
- **Cách kiểm tra kết quả:** Xác nhận đúng 3 hops, không có dấu `* * *`, và địa chỉ IP của hop 1 và hop 2 là **IP của giao diện nhận gói tin (incoming interface)** trên `lrp-r1` và `lrp-r2` theo từng chiều.

---

## 5. Kiểm thử và giải thích cơ chế hoạt động (Testing & Verification)

### 5.1. Bảng Test Cases đầy đủ

| TC ID | Hạng mục kiểm thử | Câu lệnh thực thi | Kết quả kỳ vọng | Tiêu chí kiểm chứng |
|---|---|---|---|---|
| TC-01 | Trạng thái namespaces | `ip netns list` | Đủ 4 namespaces: `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2` | Cô lập đúng 4 node |
| TC-02 | Interfaces và địa chỉ IP | `sudo ip netns exec <ns> ip -br addr show` (trên 4 ns) | `lo` UP; `eth0`/`eth1` UP với đúng 6 IP theo Bảng 2.3 | Đúng IP/prefix & trạng thái link |
| TC-03 | Ping liền kề Subnet 1 (`h1 <-> r1`) | `sudo ip netns exec lrp-h1 ping -c 3 192.168.1.1` và chiều ngược | `0% packet loss`, `ttl=64` | Kết nối trực tiếp Subnet 1 |
| TC-04 | Ping liền kề Subnet 2 (`r1 <-> r2`) | `sudo ip netns exec lrp-r1 ping -c 3 10.0.0.2` và chiều ngược | `0% packet loss`, `ttl=64` | Kết nối trực tiếp Subnet 2 (`/30`) |
| TC-05 | Ping liền kề Subnet 3 (`r2 <-> h2`) | `sudo ip netns exec lrp-r2 ping -c 3 192.168.2.2` và chiều ngược | `0% packet loss`, `ttl=64` | Kết nối trực tiếp Subnet 3 |
| TC-06 | Đối chứng TRƯỚC khi bật IP forwarding | `sudo ip netns exec lrp-h1 ping -c 3 -W 1 192.168.2.2` (khi `ip_forward=0`) | `100% packet loss` (thất bại có chủ đích) | Chứng minh cần bật `ip_forward=1` mới chuyển tiếp được |
| TC-07 | Trạng thái IP forwarding | `sudo ip netns exec <ns> sysctl net.ipv4.ip_forward` (4 ns) + `sysctl net.ipv4.ip_forward` (host) | `lrp-r1=1`, `lrp-r2=1`, `lrp-h1=0`, `lrp-h2=0`; host không đổi (`1`) | Chỉ bật forwarding trong 2 router namespaces |
| TC-08 | Kiểm tra bảng static routing | `sudo ip netns exec <ns> ip route show` (trên 4 ns) | Đủ connected routes, default routes trên 2 host, static routes trên 2 router | Khớp 100% Mục 2.5 |
| TC-09 | Lựa chọn tuyến bằng `ip route get` | `sudo ip netns exec lrp-r1 ip route get 192.168.2.2` (và trên `lrp-h1`, `lrp-r2`, `lrp-h2`) | `lrp-h1`: via `192.168.1.1 dev eth0`; `lrp-r1`: via `10.0.0.2 dev eth1`; `lrp-r2`: `dev eth1` (direct) | Xác minh kernel LPM chọn đúng next hop & outgoing interface |
| TC-10 | Ping end-to-end `h1 -> h2` | `sudo ip netns exec lrp-h1 ping -c 4 192.168.2.2` | `4 received, 0% packet loss`, `ttl=62` | Thông suốt 3 subnets qua 2 router |
| TC-11 | Ping end-to-end `h2 -> h1` | `sudo ip netns exec lrp-h2 ping -c 4 192.168.1.2` | `4 received, 0% packet loss`, `ttl=62` | Đối xứng 2 chiều |
| TC-12 | Traceroute `h1 -> h2` | `sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2` | 3 hops: `192.168.1.1` → `10.0.0.2` → `192.168.2.2` | Đúng thứ tự các hop chiều đi |
| TC-13 | Traceroute `h2 -> h1` | `sudo ip netns exec lrp-h2 traceroute -n 192.168.1.2` | 3 hops: `192.168.2.1` → `10.0.0.1` → `192.168.1.2` | Đúng thứ tự các hop chiều về |
| TC-14 | An toàn cấu hình máy thật | `ip -br addr show`, `ip route show`, `systemctl is-active NetworkManager ufw` | Không thay đổi bất kỳ interface, IP, route, dịch vụ nào của máy thật | Tuân thủ tuyệt đối nguyên tắc an toàn |

### 5.2. Giải thích chi tiết quá trình di chuyển của gói tin qua từng Router

Xét trường hợp **`lrp-h1` (`192.168.1.2`) chạy `ping 192.168.2.2` (`lrp-h2`)**:

#### Chiều đi: `ICMP Echo Request` (`Src IP = 192.168.1.2`, `Dst IP = 192.168.2.2`)

1. **Tại `lrp-h1` (Host 1 — Nguồn):**
   - Khởi tạo gói tin IPv4 mang tải `ICMP Echo Request (Type 8, Code 0)` với `Src IP = 192.168.1.2`, `Dst IP = 192.168.2.2`, `TTL = 64`.
   - **Routing table lookup:**
     - Thử khớp `192.168.1.0/24`: `192.168.2.2 AND 255.255.255.0 = 192.168.2.0 ≠ 192.168.1.0` → không khớp (đích không cùng LAN).
     - Thử khớp `0.0.0.0/0` (`default`): khớp (độ dài prefix = 0) → chọn **Next hop = `192.168.1.1`**, **Outgoing interface = `eth0`**.
   - `lrp-h1` dùng **ARP** tìm địa chỉ MAC của `192.168.1.1` (`lrp-r1:eth0`), đóng gói IP packet vào Ethernet frame (`Src MAC = h1:eth0`, `Dst MAC = r1:eth0`) và gửi qua cặp `veth #1`.

2. **Tại `lrp-r1` (Router 1 — Hop 1):**
   - Nhận frame trên `eth0`, kiểm tra `Dst MAC` khớp mình, gỡ header Layer 2 để lấy gói IP.
   - Kiểm tra `Dst IP = 192.168.2.2` không phải IP của chính `lrp-r1` → cần chuyển tiếp (**Forwarding**).
   - Kiểm tra cờ kernel `net.ipv4.ip_forward`:
     - Nếu `= 0`: hủy gói tin ngay tại đây.
     - Vì `= 1`: kiểm tra `TTL = 64 > 1`, giảm **`TTL` xuống `63`** và tính lại IPv4 header checksum.
   - **Routing table lookup (Longest Prefix Match):**
     - `192.168.1.0/24` → không khớp.
     - `10.0.0.0/30` → không khớp.
     - `192.168.2.0/24` → `192.168.2.2 AND 255.255.255.0 = 192.168.2.0` → **khớp (`/24`)** → chọn **Next hop = `10.0.0.2`**, **Outgoing interface = `eth1`**.
   - Dùng ARP trên Subnet 2 tìm MAC của `10.0.0.2` (`lrp-r2:eth0`), đóng gói frame mới (`Src MAC = r1:eth1`, `Dst MAC = r2:eth0`) — lưu ý **`Src IP` và `Dst IP` vẫn giữ nguyên** — rồi đẩy ra `eth1` qua `veth #2`.

3. **Tại `lrp-r2` (Router 2 — Hop 2):**
   - Nhận frame trên `eth0`, gỡ header Layer 2, kiểm tra `Dst IP = 192.168.2.2` không thuộc `lrp-r2`, kiểm tra `net.ipv4.ip_forward = 1`, giảm **`TTL` từ `63` xuống `62`**.
   - **Routing table lookup (Longest Prefix Match):**
     - `192.168.2.0/24` → **khớp (`/24`, Directly Connected)** → không cần next-hop router nữa, đích nằm ngay trên **Outgoing interface = `eth1`**.
   - Dùng ARP trên Subnet 3 tìm MAC của `192.168.2.2` (`lrp-h2:eth0`), đóng gói frame mới (`Src MAC = r2:eth1`, `Dst MAC = h2:eth0`) và đẩy ra `eth1` qua `veth #3`.

4. **Tại `lrp-h2` (Host 2 — Đích):**
   - Nhận frame trên `eth0`, thấy `Dst IP = 192.168.2.2` khớp chính mình, chấp nhận gói tin với `TTL = 62`.
   - Giao cho tầng xử lý ICMP tạo bản tin phản hồi **`ICMP Echo Reply (Type 0, Code 0)`** với `Src IP = 192.168.2.2`, `Dst IP = 192.168.1.2`, khởi tạo mới **`TTL = 64`**.

#### Chiều về: `ICMP Echo Reply` (`Src IP = 192.168.2.2`, `Dst IP = 192.168.1.2`)

- Quá trình diễn ra đối xứng hoàn toàn: `lrp-h2` (`TTL=64`, default via `192.168.2.1`) → `lrp-r2` (khớp static route `192.168.1.0/24 via 10.0.0.1 dev eth0`, giảm `TTL=63`) → `lrp-r1` (khớp connected route `192.168.1.0/24 dev eth0`, giảm `TTL=62`) → `lrp-h1` nhận gói phản hồi và hiển thị **`ttl=62`**.

#### Cơ chế `traceroute -n 192.168.2.2` từ `lrp-h1`

- **Lượt 1 (`TTL = 1`):** Gói thăm dò đến `lrp-r1:eth0`. Vì `TTL` bằng `1`, khi giảm 1 sẽ thành `0`, `lrp-r1` hủy gói tin và gửi về `lrp-h1` bản tin **`ICMP Time Exceeded (Type 11, Code 0)`** với `Src IP = 192.168.1.1` → `traceroute` ghi nhận **Hop 1 = `192.168.1.1`**.
- **Lượt 2 (`TTL = 2`):** `lrp-r1` giảm `TTL` còn `1` và chuyển tiếp sang `lrp-r2:eth0`. Tại `lrp-r2`, `TTL` hết hạn (về `0`), `lrp-r2` hủy gói tin và gửi **`ICMP Time Exceeded (Type 11, Code 0)`** với `Src IP = 10.0.0.2` → `traceroute` ghi nhận **Hop 2 = `10.0.0.2`**.
- **Lượt 3 (`TTL = 3`):** Qua `lrp-r1` (`TTL=2`), qua `lrp-r2` (`TTL=1`), đến thẳng đích `lrp-h2` (`192.168.2.2`). Do `traceroute` trên Linux mặc định gửi gói UDP đến một cổng đích cao không có tiến trình lắng nghe (`33434+`), `lrp-h2` trả về **`ICMP Destination Unreachable — Port Unreachable (Type 3, Code 3)`** với `Src IP = 192.168.2.2` → `traceroute` ghi nhận **Hop 3 = `192.168.2.2`** và kết thúc.

#### Tóm tắt sự khác biệt giữa Routing và Forwarding trong bài toán này

| Khía cạnh | Routing (Control Plane) | Forwarding (Data Plane) |
|---|---|---|
| **Bản chất** | Tính toán/xây dựng đường đi toàn cục hoặc cục bộ và điền vào **Routing Table** | Đẩy từng gói tin cụ thể từ cổng vào sang cổng ra theo **Forwarding Table** |
| **Cách thực hiện trong project** | Cấu hình thủ công bằng lệnh `ip route add ...` (Bước 9 & Bước 10) | Nhân Linux tự thực hiện cho từng gói tin khi `net.ipv4.ip_forward = 1` (Bước 11) |
| **Thuật toán/Quy tắc chính** | Quản trị viên thiết kế tĩnh (hoặc giao thức RIP/OSPF/BGP trong mạng động) | **Longest Prefix Match (LPM)** trên `Destination IP`, giảm `TTL`, phân giải ARP |
| **Chứng minh thực nghiệm** | Kiểm tra bằng `ip route show` và `ip route get` | Chứng minh bằng TC-06 (`ip_forward=0` → rơi gói) vs TC-10 (`ip_forward=1` → thông suốt) |
