# NHẬT KÝ CẬP NHẬT REPOSITORY (REPOSITORY UPDATE LOG)

**Repository:** `linux-router-lpm`  
**Nhánh Git làm việc:** `feat/router-network-and-integration` *(tạo từ `main` tại commit `fb1c0a3`, chưa merge, chưa push)*  
**Ngày thực hiện:** 2026-12-21  
**Nguyên tắc an toàn đã tuân thủ:** Không chạy `sudo`, không thực thi `setup.sh`/`load_routes.sh`/`unload_routes.sh`/`cleanup.sh` lên topology đang chạy, không sửa thuật toán của partner, không ghi đè dữ liệu thực nghiệm/snapshot/benchmark, không dùng `ip route flush`, không hardcode đường dẫn cá nhân.

---

## 1. Các tập tin có sẵn của partner (Giữ nguyên 100%, không refactor)

| Tập tin | Vai trò | Trạng thái |
|---|---|---|
| `lpm/__init__.py` | Export các lớp & hàm LPM | **Giữ nguyên** |
| `lpm/base.py` | `Route`, `parse_cidr`, `LPMTable`, `load_csv()`, `load_linux()` | **Giữ nguyên** |
| `lpm/binary_trie.py` | Thuật toán Binary Trie LPM ($O(W)$, $W \le 32$) | **Giữ nguyên** |
| `lpm/linear_search.py` | Thuật toán Linear Search LPM ($O(N)$) | **Giữ nguyên** |
| `data/generate_routes.py` | Bộ sinh IPv4 CIDR prefixes chồng lấn | **Giữ nguyên** |
| `data/routes.csv` | Dữ liệu 10.000 routes gốc của repo (có `/0`, dùng cho `tests/test_lpm.py`) | **Giữ nguyên** |
| `tests/test_lpm.py` | Bộ 10 unit tests | **Giữ nguyên** |
| `tests/verify.py` | Công cụ đối chiếu Trie & Linear với Linux kernel (`ip route get fibmatch`) | **Giữ nguyên** |
| `benchmark.py` | Chương trình đo độ trễ, QPS, speedup và vẽ biểu đồ | **Giữ nguyên** |

*(Tập tin duy nhất của partner được cập nhật là `README.md` theo yêu cầu Mục 5 để phản ánh đầy đủ hệ thống tích hợp của cả hai thành viên.)*

---

## 2. Các tập tin được bổ sung và tổ chức lại

### 2.1. Thư mục `network/` (8 scripts đóng gói mới)
- `network/setup.sh`
- `network/prepare_routes.py`
- `network/backup_routes.sh`
- `network/load_routes.sh`
- `network/verify_routes.py`
- `network/test_connectivity.sh`
- `network/unload_routes.sh`
- `network/cleanup.sh`

### 2.2. Cấu hình Git, tài liệu chi tiết & dữ liệu thực nghiệm
- `.gitignore`: Loại trừ `__pycache__/`, `*.py[cod]` và các file batch sinh tự động (`data/*_add.batch`, `data/*_del.batch` — có thể tái tạo tức thì bằng `network/prepare_routes.py`), đồng thời giữ lại nguyên vẹn các file cục bộ trên đĩa và cho phép track dữ liệu đầu vào + minh chứng thực nghiệm.
- `README.md`: Cập nhật đầy đủ 8 mục theo yêu cầu (mục tiêu & sơ đồ topology `lrp-*`, cấu trúc mã nguồn, dependencies, dựng topology từ đầu, sinh/nạp 10.000 prefixes, kiểm thử Trie/Linear/Kernel, benchmark kèm số liệu & biểu đồ, rollback chọn lọc và toàn phần).
- `docs/` (bản sao đã loại bỏ đường dẫn cá nhân từ 6 tài liệu chi tiết):
  - `docs/IMPLEMENTATION_GUIDE.md`
  - `docs/EXECUTION_LOG.md`
  - `docs/INTEGRATION_GUIDE.md`
  - `docs/INTEGRATION_LOG.md`
  - `docs/ROLLBACK_GUIDE.md`
  - `docs/DEMO_GUIDE.md`
- `data/` (minh chứng thực nghiệm giữ nguyên 100%, không ghi đè):
  - `data/routes_lrp_r1.csv` (10.000 prefixes cho `lrp-r1`, `seed=42`, `--no-default`, `10.0.0.2:eth1`)
  - `data/lrp_r1_routes_before.txt`, `data/lrp_r1_routes_before.json` (snapshot nền 3 routes gốc)
  - `data/benchmark_results.csv`, `data/benchmark_latency.png` (kết quả đo `400.1×` speedup)
  - *(Giữ nguyên cục bộ trên đĩa, git-ignored: `data/routes_lrp_r1_add.batch`, `data/routes_lrp_r1_del.batch`)*
- `REPOSITORY_UPDATE_LOG.md` (file này).

---

## 3. Nguồn gốc của từng đoạn code được đóng gói

| Script mới trong `network/` | Nguồn gốc từ các giai đoạn Implementation & Final Integration |
|---|---|
| `network/setup.sh` | Đóng gói các Bước 1–7 và Bước 9–11 từ `IMPLEMENTATION_GUIDE.md` & `EXECUTION_LOG.md` (tạo 4 namespaces `lrp-*`, 3 cặp `lrp-veth-*`, đổi tên `eth0`/`eth1`, bật `lo`, gán 6 IPv4, bật interfaces, cấu hình default gateways/static routes, đặt tường minh `ip_forward=0` trên 2 hosts và `=1` trên 2 routers), bổ sung pre-check chống trùng tên namespace/veth. |
| `network/prepare_routes.py` | Chuyển đoạn Python inline ở Bước 4 của `INTEGRATION_GUIDE.md` & `INTEGRATION_LOG.md` thành script CLI độc lập; bổ sung kiểm tra strict CIDR, cấm `/0` trừ khi `--allow-default`, kiểm tra trùng prefix, chồng lấn với các subnets bảo vệ, kiểm tra `next_hop`/`interface` và cấm mã `proto` dành riêng (`0, 2, 3`). |
| `network/backup_routes.sh` | Đóng gói lệnh lưu snapshot `ip -4 route show` và `ip -j -4 route show` trước khi nạp routes trong Giai đoạn 2 Final Integration (`INTEGRATION_LOG.md` Mục 3.1), bổ sung chốt chặn từ chối chạy nếu `lrp-r1` đã có tuyến `proto 100` hoặc file snapshot đã tồn tại (tránh ghi đè baseline bằng bảng đã tích hợp). |
| `network/load_routes.sh` | Đóng gói quy trình kiểm tra `proto 100 == 0`, kiểm tra batch chỉ dùng `route add`, nạp 10.000 routes qua `ip -batch` (`INTEGRATION_LOG.md` Mục 3.2), bổ sung kiểm tra giao diện `eth1` UP + subnet `10.0.0.0/30`, xử lý lỗi nạp dở dang giữa chừng (in số lượng/mẫu route đã nạp và hướng dẫn gỡ sạch bằng `unload_routes.sh --from-kernel`), và tự gọi `verify_routes.py`. |
| `network/verify_routes.py` | Chuyển đoạn Python đối chiếu 100% tập hợp `CSV` vs `ip -j -4 route show proto 100` ở `INTEGRATION_LOG.md` Mục 3.2 thành script độc lập; chuẩn hóa host route `/32` và bổ sung cờ `--kernel-json` để kiểm thử offline không cần `sudo`. |
| `network/test_connectivity.sh` | Đóng gói Bước 8, Bước 13, Bước 14 của `IMPLEMENTATION_GUIDE.md` và Mục 6 của `INTEGRATION_LOG.md` (kiểm tra `ip_forward`, `ping` 2 chiều, `traceroute -n` 2 chiều, tùy chọn `--with-links` cho 3 subnets liền kề). |
| `network/unload_routes.sh` | Đóng gói Mục 4A của `ROLLBACK_GUIDE.md`: xóa riêng các tuyến `proto 100` bằng `ip -force -batch` (tuyệt đối không dùng `ip route flush`), hỗ trợ chế độ `--from-kernel` khi thiếu file batch hoặc phục hồi sau nạp dở dang, và tự đối chiếu `diff -u` với `lrp_r1_routes_before.txt`. |
| `network/cleanup.sh` | Đóng gói Mục 4B của `ROLLBACK_GUIDE.md`: dừng nhẹ tiến trình trong từng namespace `lrp-*`, xóa đích danh 4 namespaces `lrp-h1`/`lrp-r1`/`lrp-r2`/`lrp-h2` và dọn `lrp-veth-*` sót lại (idempotent, không dùng `ip -all netns delete`, không chạm host/Docker). |

---

## 4. Vai trò, tham số và cách sử dụng từng script

| Script | Quyền | Tham số chính (có giá trị mặc định chuẩn) | Cách dùng nhanh |
|---|---|---|---|
| `network/setup.sh` | `sudo` | `-h, --help` | `sudo bash network/setup.sh` |
| `network/prepare_routes.py` | Thường | `--csv`, `--add-batch`, `--del-batch`, `--expected-next-hop 10.0.0.2`, `--expected-interface eth1`, `--proto 100`, `--protected ...`, `--allow-default` | `python3 network/prepare_routes.py` |
| `network/backup_routes.sh` | `sudo` | `--netns lrp-r1`, `--proto 100`, `--txt`, `--json`, `--force` | `sudo bash network/backup_routes.sh` |
| `network/load_routes.sh` | `sudo` | `--netns lrp-r1`, `--proto 100`, `--batch`, `--csv`, `--snapshot-txt`, `--snapshot-json`, `--skip-verify` | `sudo bash network/load_routes.sh` |
| `network/verify_routes.py` | `sudo` *(hoặc thường nếu dùng `--kernel-json`)* | `--netns lrp-r1`, `--csv`, `--proto 100`, `--kernel-json <file>` | `sudo python3 network/verify_routes.py` |
| `network/test_connectivity.sh` | `sudo` | `-c/--count 4`, `--with-links` | `sudo bash network/test_connectivity.sh` |
| `network/unload_routes.sh` | `sudo` | `--netns lrp-r1`, `--proto 100`, `--del-batch`, `--snapshot-txt`, `--from-kernel` | `sudo bash network/unload_routes.sh` |
| `network/cleanup.sh` | `sudo` | `-h, --help` | `sudo bash network/cleanup.sh` |

---

## 5. Kết quả kiểm tra (100% Non-Sudo, không đụng topology đang chạy)

| Hạng mục kiểm tra | Câu lệnh / Kịch bản | Kết quả |
|---|---|---|
| Cú pháp Bash (`bash -n`) | 6/6 file `network/*.sh` | **PASS** (0 lỗi cú pháp) |
| Cú pháp Python (`py_compile`) | `network/*.py`, `lpm/*.py`, `data/generate_routes.py`, `tests/*.py`, `benchmark.py` | **PASS** (biên dịch sạch) |
| Giao diện CLI (`--help`) | 8/8 script trong `network/` | **PASS** (exit code `0`) |
| Chốt bảo vệ quyền `root` | Chạy không `sudo` với 6 script `network/*.sh` | **PASS** (6/6 từ chối chạy với exit code `1`) |
| Kiểm tra đường dẫn cá nhân | Quét toàn bộ repo tìm đường dẫn `/home/...` | **PASS** (`0` kết quả) |
| Unit tests của partner | `python3 -m unittest tests/test_lpm.py -v` | **PASS** (`10/10 OK` trong `1.077s`) |
| Kiểm thử `prepare_routes.py` (dữ liệu thực xuất ra `/tmp`) | So sánh `diff -u` với `data/routes_lrp_r1_{add,del}.batch` (10.000 dòng) | **PASS** (khớp **100% từng byte**) |
| Kiểm thử case lỗi `prepare_routes.py` (`/tmp`) | 9 kịch bản lỗi: non-strict CIDR (`20.1.2.3/24`), trùng prefix, xung đột `192.168.1.0/24`, xung đột `10.0.0.0/30`, chứa `0.0.0.0/0`, sai `next_hop`, sai `interface`, `proto=2`, `proto=3` | **PASS** (9/9 bị từ chối và không ghi file rác) |
| Kiểm thử `verify_routes.py` (`--kernel-json` trên `/tmp`) | 5 kịch bản: khớp chính xác kèm chuẩn hóa `/32`, thiếu route, thừa route, sai `next_hop`, sai `interface` | **PASS** (5/5 phát hiện đúng) |

---

## 6. Các thay đổi và quyết định tổ chức so với Implementation & Integration ban đầu

1. **Giải quyết đường dẫn động (`REPO_ROOT`):** Toàn bộ 8 script trong `network/` tự xác định thư mục gốc của repository từ vị trí file script (`BASH_SOURCE[0]` / `Path(__file__).resolve().parent.parent`), loại bỏ hoàn toàn đường dẫn máy cá nhân để chạy được trên bất kỳ máy Linux nào.
2. **Bổ sung thư mục `docs/` trong repository:** Sao chép 6 tài liệu hướng dẫn & nhật ký chi tiết vào `docs/` (đã chuẩn hóa lại các liên kết tương đối sang `../data/...` và bỏ đường dẫn cá nhân) để repository hoàn chỉnh và tự đứng độc lập khi clone sang máy khác, đồng thời giữ nguyên 6 file gốc ở thư mục cha.
3. **Phân tách dữ liệu đầu vào, minh chứng và file sinh tự động qua `.gitignore`:**
   - Giữ tracked trong Git: dữ liệu đầu vào (`data/routes.csv`, `data/routes_lrp_r1.csv`) và minh chứng thực nghiệm (`data/lrp_r1_routes_before.{txt,json}`, `data/benchmark_results.csv`, `data/benchmark_latency.png`).
   - Đưa vào `.gitignore`: `data/*_add.batch`, `data/*_del.batch` (file trung gian 1,1 MB được tái sinh tức thì bằng `python3 network/prepare_routes.py`) và `__pycache__/`, nhưng **không xóa hay ghi đè** các file đang có sẵn trên đĩa phục vụ demo/rollback.
4. **Cơ chế an toàn nâng cao trong script:**
   - `backup_routes.sh` kiểm tra `proto 100 == 0` trước khi ghi snapshot và từ chối ghi đè snapshot cũ nếu không có `--force`.
   - `load_routes.sh` kiểm tra batch file chỉ chứa `route add ... proto 100` (từ chối tuyệt đối `replace`/`flush`/`del`), và nếu `ip -batch` lỗi giữa chừng sẽ in chính xác số lượng/danh sách route đã lọt vào kernel kèm lệnh khôi phục `unload_routes.sh --from-kernel`.
   - `verify_routes.py` hỗ trợ thêm `--kernel-json` giúp chạy kiểm thử tự động hoàn toàn không cần `sudo`.
