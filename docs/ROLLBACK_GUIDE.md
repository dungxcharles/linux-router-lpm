# HƯỚNG DẪN HOÀN TÁC (ROLLBACK GUIDE)

**Đề tài:** Building a Linux Router and Implementing Longest Prefix Match *(Hạ tầng Linux Router + Tích hợp 10.000 LPM Prefixes)*  
**Môi trường mục tiêu:** Arch Linux cá nhân (`Linux archlinux 7.3.9-arch1-1 x86_64`)

> [!IMPORTANT]
> **Nguyên tắc thực hiện Rollback:**
> 1. **KHÔNG tự động rollback** sau khi triển khai và kiểm thử thành công — cả topology 4 namespaces lẫn 10.000 routes `proto 100` trên `lrp-r1` cần được giữ nguyên để phục vụ buổi báo cáo. Chỉ chạy quy trình này khi bạn chủ động yêu cầu.
> 2. **Hỗ trợ hai mức hoàn tác độc lập:**
>    - **Mức 1 (Rollback chọn lọc — Mục 4A):** **CHỈ xóa riêng 10.000 LPM routes (`proto 100`) trên `lrp-r1`**, giữ nguyên 100% topology 2 routers / 3 subnets và 3 routes gốc để tiếp tục kiểm thử hoặc demo phần hạ tầng cơ bản.
>    - **Mức 2 (Rollback toàn phần — Mục 4B):** Xóa sạch toàn bộ 4 namespaces `lrp-*` và mọi tài nguyên mạng ảo của project.
> 3. **TUYỆT ĐỐI KHÔNG dùng `ip route flush` hay `ip -all netns delete`** — mọi thao tác xóa đều nhắm đích danh tài nguyên thuộc project (`proto 100`, `lrp-*`, `lrp-veth-*`), tuyệt đối không chạm tới `wlan0`, các giao diện Docker (`docker0`, `br-*`, `veth*`), hay `net.ipv4.ip_forward = 1` trên máy thật.
> 4. Mọi câu lệnh hoàn tác đều được thiết kế **idempotent** (chạy lại nhiều lần hoặc chạy khi quá trình nạp bị dừng giữa chừng đều an toàn).

---

## 1. Danh sách tài nguyên do project tạo ra

| Loại tài nguyên | Tên chính xác thuộc project | Nơi tồn tại | Tính bền vững (Persistence) |
|---|---|---|---|
| Network Namespaces (4) | `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2` | Kernel runtime + `/run/netns/lrp-*` | Tạm thời (mất khi xóa hoặc reboot) |
| Virtual Ethernet Pairs (3 cặp = 6 đầu) | Tên tạm trên host: `lrp-veth-h1` ↔ `lrp-veth-r1a`, `lrp-veth-r1b` ↔ `lrp-veth-r2a`, `lrp-veth-r2b` ↔ `lrp-veth-h2`<br>Tên cuối trong namespace: `eth0`, `eth1` | Bên trong 4 namespaces `lrp-*` | Tạm thời (tự bị kernel hủy khi xóa namespace hoặc reboot) |
| Địa chỉ IPv4 & Loopback | `192.168.1.2/24`, `192.168.1.1/24`, `10.0.0.1/30`, `10.0.0.2/30`, `192.168.2.1/24`, `192.168.2.2/24`, `lo` (`127.0.0.1/8`) | Bên trong 4 namespaces `lrp-*` | Tạm thời |
| Routes nền ban đầu | Default gateway trên `lrp-h1`, `lrp-h2`; 2 connected routes (`proto kernel`) + 1 static route (`proto boot`) trên `lrp-r1` và `lrp-r2` | Bên trong 4 namespaces `lrp-*` | Tạm thời |
| **10.000 LPM Routes tích hợp** | 10.000 prefixes trong dải `20.0.0.0`–`99.255.255.255` (`via 10.0.0.2 dev eth1 proto 100`) | **Chỉ bên trong `lrp-r1`** (gắn nhãn `proto 100`) | Tạm thời (xóa riêng được ở Mục 4A hoặc mất cùng `lrp-r1`) |
| Tham số Kernel (`sysctl`) | `net.ipv4.ip_forward = 1` (`lrp-r1`, `lrp-r2`); `= 0` (`lrp-h1`, `lrp-h2`) | Chỉ bên trong 4 namespaces `lrp-*` | Tạm thời (không ghi vào `/etc/sysctl*`) |
| Package cài thêm *(đã phê duyệt)* | `traceroute` (`2.1.6-1`, Arch `extra` repo) | Hệ thống gói `pacman` (`/usr/bin/traceroute`) | Bền vững (chỉ gỡ khi bạn đồng ý ở Mục 4B.6) |
| Repository & dữ liệu tích hợp | `linux-router-project/linux-router-lpm/` và các file sinh trong `linux-router-lpm/data/` (`routes_lrp_r1.csv`, `routes_lrp_r1_add.batch`, `routes_lrp_r1_del.batch`, `lrp_r1_routes_before.*`, `benchmark_results.csv`, `benchmark_latency.png`) | Hệ thống tập tin workspace | Bền vững (giữ lại làm tư liệu báo cáo; không cần xóa khi rollback mạng) |

---

## 2. Trạng thái ban đầu trước khi triển khai (Baseline Snapshot)

### 2.1. Hệ điều hành, Kernel và Packages ban đầu
- **OS:** `Arch Linux` (`rolling`)
- **Kernel:** `Linux archlinux 7.3.9-arch1-1 #1 SMP PREEMPT_DYNAMIC Mon, 14 Dec 2026 17:35:41 +0000 x86_64 GNU/Linux`
- **Các gói đã có sẵn:** `iproute2 7.3.0-1`, `iputils 20250605-1`, `procps-ng 4.0.8-1`
- **Gói được cài thêm ở Phase 2 (đã xin phép):** `traceroute 2.1.6-1`

### 2.2. Network Namespaces & Interfaces ban đầu trên máy thật
- `ip netns list` ban đầu: **rỗng** (`/run/netns` chưa tồn tại).
- Giao diện máy thật cần giữ nguyên 100%: `lo`, `wlan0` (Wi-Fi DHCP trên `192.168.1.0/24`, default gateway `192.168.1.1`), cùng các giao diện Docker (`docker0` = `172.17.0.1/16`, `br-c32a3359ecc3` = `172.18.0.1/16`, `br-7637120d4f69` = `172.19.0.1/16`, và `veth*` container Docker).
- `sysctl net.ipv4.ip_forward` trên máy thật ban đầu: **`1`** (do Docker — **tuyệt đối không đổi về `0`**).
- Dịch vụ máy thật ban đầu: `NetworkManager` = `active`, `ufw` = `active`.

### 2.3. Snapshot bảng định tuyến `lrp-r1` trước khi nạp 10.000 LPM Routes
*(Lưu tại `linux-router-lpm/data/lrp_r1_routes_before.txt` — trạng thái đích cần quay về khi chạy Rollback chọn lọc Mục 4A):*

```text
10.0.0.0/30 dev eth1 proto kernel scope link src 10.0.0.1
192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.1
192.168.2.0/24 via 10.0.0.2 dev eth1
```

---

## 3. Những thay đổi thực hiện trên hệ thống

- **Trong phạm vi 4 namespaces `lrp-*`:** tạo 4 namespaces, 3 cặp `veth`, 6 địa chỉ IPv4, routes nền, `ip_forward`, và nạp 10.000 LPM routes mang nhãn `proto 100` vào riêng `lrp-r1`.
- **Trên máy thật (default namespace):** chỉ cài thêm duy nhất gói `traceroute` (đã phê duyệt); **0 thay đổi** đối với `wlan0`, Docker, bảng định tuyến host, `ip rule`, `net.ipv4.ip_forward`, `NetworkManager`, `ufw`, hay `/etc/`.

---

## 4A. Mức 1 — Hoàn tác Chọn lọc: CHỈ xóa 10.000 LPM Routes trên `lrp-r1` (Giữ nguyên Topology)

Sử dụng quy trình này khi bạn muốn gỡ sạch 10.000 prefixes bổ sung của giai đoạn Final Integration nhưng **vẫn giữ nguyên 4 namespaces, 3 subnets và kết nối `ping`/`traceroute` giữa `lrp-h1` và `lrp-h2`**.

### Bước 4A.1: Kiểm tra số lượng routes `proto 100` hiện có trên `lrp-r1`

```bash
sudo ip netns exec lrp-r1 ip -4 route show | wc -l
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l
```

### Bước 4A.2: Xóa đích danh 10.000 routes `proto 100` bằng `ip -force -batch` *(KHÔNG dùng `ip route flush`)*

- **Cách 1 (khuyến nghị — dùng file batch `routes_lrp_r1_del.batch` đã sinh sẵn):**

```bash
sudo ip netns exec lrp-r1 ip -force -batch \
  data/routes_lrp_r1_del.batch
```

  - **Giải thích tham số mới:**
    - `-force`: cho phép `ip -batch` tiếp tục chạy nếu gặp một dòng route đã bị xóa từ trước (`No such process`), giúp lệnh **idempotent** (chạy lại nhiều lần hoặc dọn khi nạp dở dang đều an toàn).
    - `-batch <file>`: gửi danh sách lệnh `route del <prefix> via 10.0.0.2 dev eth1 proto 100` qua Netlink mà hoàn toàn không dùng `ip route flush`.

- **Cách 2 (dự phòng nếu file `.batch` không còn — lọc đúng `proto 100` từ chính `lrp-r1`):**

```bash
sudo ip netns exec lrp-r1 ip -4 route show proto 100 \
  | awk '{print "route del " $0 " proto 100"}' \
  | sudo ip netns exec lrp-r1 ip -force -batch -
```

  *(Ghi chú: khi chạy `ip -4 route show proto 100`, `iproute2` tự ẩn chuỗi `proto 100` ở mỗi dòng kết quả vì ta đã lọc theo nó, nên thêm lại `proto 100` trong `awk` giúp lệnh `route del` khớp tuyệt đối chỉ đúng các tuyến `proto 100`.)*

### Bước 4A.3: Kiểm tra và đối chiếu với Snapshot trước tích hợp

```bash
# 1. Xác nhận 0 còn tuyến proto 100 và tổng số tuyến quay về đúng 3
sudo ip netns exec lrp-r1 ip -4 route show proto 100 | wc -l
sudo ip netns exec lrp-r1 ip -4 route show | wc -l
sudo ip netns exec lrp-r1 ip -4 route show

# 2. So sánh trực tiếp với snapshot đã lưu trước khi nạp
diff -u \
  data/lrp_r1_routes_before.txt \
  <(sudo ip netns exec lrp-r1 ip -4 route show) && echo "KHOP 100% SNAPSHOT GOC!"

# 3. Xác nhận topology cơ bản vẫn hoạt động bình thường
sudo ip netns exec lrp-h1 ping -c 3 192.168.2.2
sudo ip netns exec lrp-h1 traceroute -n 192.168.2.2
```

- **Kết quả kỳ vọng:** `proto 100` = `0`, tổng routes `lrp-r1` = `3` (khớp 100% `lrp_r1_routes_before.txt`), `ping` `0% loss` (`ttl=62`) và `traceroute -n` giữ nguyên 3 hops.

---

## 4B. Mức 2 — Hoàn tác Toàn phần: Xóa sạch toàn bộ Topology Project

Thực hiện lần lượt từ Bước 4B.1 đến Bước 4B.6 khi bạn muốn dọn sạch hoàn toàn toàn bộ 4 namespaces, 3 cặp `veth`, 10.000 LPM routes và đưa máy về trạng thái trước project.

### Bước 4B.1: Kiểm tra và dừng tiến trình còn chạy bên trong 4 namespaces `lrp-*`

```bash
for ns in lrp-h1 lrp-r1 lrp-r2 lrp-h2; do
    if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        pids=$(sudo ip netns pids "$ns")
        echo "Namespace $ns PIDs: ${pids:-none}"
    fi
done
```

Nếu phát hiện còn PID thuộc một namespace `lrp-*`:

```bash
for ns in lrp-h1 lrp-r1 lrp-r2 lrp-h2; do
    if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        pids=$(sudo ip netns pids "$ns")
        if [ -n "$pids" ]; then
            sudo kill -TERM $pids
        fi
    fi
done
```

### Bước 4B.2: Xóa chính xác 4 network namespaces thuộc project

Khi xóa `lrp-r1`, nhân Linux tự động giải phóng toàn bộ `10.003` routes (bao gồm 10.000 routes `proto 100`), địa chỉ IP, `sysctl` và các đầu `veth` gắn với nó:

```bash
for ns in lrp-h1 lrp-r1 lrp-r2 lrp-h2; do
    if ip netns list | awk '{print $1}' | grep -Fxq "$ns"; then
        sudo ip netns del "$ns"
        echo "Da xoa namespace: $ns"
    else
        echo "Namespace $ns khong ton tai (bo qua)"
    fi
done
```

### Bước 4B.3: Xóa các `veth` thuộc project nếu còn sót lại trên host

Chỉ kiểm tra và xóa đích danh 6 tên `lrp-veth-*` (tuyệt đối không chạm `veth*` của Docker):

```bash
for iface in lrp-veth-h1 lrp-veth-r1a lrp-veth-r1b lrp-veth-r2a lrp-veth-r2b lrp-veth-h2; do
    if ip link show dev "$iface" >/dev/null 2>&1; then
        sudo ip link del dev "$iface"
        echo "Da xoa veth sot lai: $iface"
    fi
done
```

### Bước 4B.4: Kiểm tra trạng thái mạng của máy thật sau Rollback

```bash
ip netns list
ip -br link show
ip -br addr show
ip route show
ip rule show
sysctl net.ipv4.ip_forward
systemctl is-active NetworkManager ufw
```

### Bước 4B.5: Bảng đối chiếu trạng thái sau Rollback Toàn phần

| Hạng mục kiểm tra | Lệnh kiểm chứng | Trạng thái cần đạt |
|---|---|---|
| Namespaces thuộc project | `ip netns list` | Không còn `lrp-h1`, `lrp-r1`, `lrp-r2`, `lrp-h2` |
| Interfaces `lrp-*` trên host | `ip -br link show \| grep lrp-` | Không có kết quả |
| Giao diện máy thật & Docker | `ip -br addr show` | `lo`, `wlan0`, `docker0`, `br-*`, `veth*` Docker nguyên vẹn |
| Bảng định tuyến máy thật | `ip route show` | Còn nguyên `default via 192.168.1.1 dev wlan0` và các tuyến Docker `172.17/18/19` |
| Host `ip_forward` | `sysctl net.ipv4.ip_forward` | Vẫn là `1` (không bị thay đổi) |
| Dịch vụ hệ thống | `systemctl is-active NetworkManager ufw` | Cả hai đều `active` |

### Bước 4B.6: Xử lý package `traceroute` — CHỈ KHI CÓ SỰ ĐỒNG Ý

1. Kiểm tra phụ thuộc ngược (`Required By` và `Optional For` phải là `None`):
   ```bash
   pacman -Qi traceroute
   ```
2. Chỉ gỡ bỏ sau khi bạn xác nhận đồng ý:
   ```bash
   sudo pacman -Rs traceroute
   ```

---

## 5. Xử lý trường hợp triển khai dở dang hoặc gặp lỗi giữa chừng (Partial Rollback)

| Tình huống dừng / gặp lỗi | Cách kiểm tra & xử lý an toàn |
|---|---|
| `ip -batch routes_lrp_r1_add.batch` thất bại giữa chừng (chỉ nạp được một phần trong 10.000 routes) | 1. Xác định chính xác số lượng và danh sách routes đã thêm: `sudo ip netns exec lrp-r1 ip -4 route show proto 100 \| wc -l` và xem chi tiết bằng `ip -4 route show proto 100`.<br>2. Chạy **Bước 4A.2** (`ip -force -batch routes_lrp_r1_del.batch`) để gỡ sạch phần routes `proto 100` đã nạp mà vẫn giữ nguyên topology nền. |
| Lỗi giữa chừng khi dựng topology (Bước 1–4 của `IMPLEMENTATION_GUIDE.md`) | Chạy **Bước 4B.2** rồi **Bước 4B.3** để xóa hết namespaces và các đầu `lrp-veth-*` còn sót trên host. |
| Lỡ gõ nhầm lệnh thêm route trên default namespace máy thật (thiếu `ip netns exec lrp-r1`) | **Dừng ngay**, kiểm tra bằng `ip -4 route show proto 100` trên host; nếu có route `proto 100` lạc trên host, xóa đích danh bằng `ip -force -batch` với `routes_lrp_r1_del.batch` trên default namespace (tuyệt đối không dùng `ip route flush`!). |
| Khởi động lại máy tính (Reboot) | Toàn bộ `ip netns`, `veth`, 6 IP, routes nền và 10.000 routes `proto 100` lưu trong RAM nên tự động sạch 100% sau reboot (chỉ các file `.csv`/`.batch`/`.md` trong workspace và gói `traceroute` được giữ lại). |
