# Project: Sổ Giá Của Mẹ (Family Price Tracker)

## Bối cảnh & Kiến trúc triển khai
- Mục tiêu: Web app tối ưu cho điện thoại giúp tra cứu nhanh lịch sử giá các món hàng gia đình đã mua và ghi nhận giá mới.
- Môi trường code & test: Windows 11 (ổ D), Python 3.11+.
- Môi trường production: Azure VM Ubuntu 1 GB RAM (domain: https://bidendev.duckdns.org/, chỉ mở cổng 22, 80, 443), deploy từ WSL bằng Ansible, chạy dịch vụ qua systemd (không Docker trên VM).
- Giám sát: Prometheus + Grafana chạy trên máy cá nhân kéo `/metrics` qua SSH Tunnel; UptimeRobot gọi `/health`.

## Công nghệ bắt buộc (KHÔNG tự ý thay đổi)
- Backend: Python 3.11+, FastAPI, Uvicorn.
- Observability: `prometheus-fastapi-instrumentator` để xuất `/metrics`.
- Database: Thư viện `sqlite3` chuẩn của Python (tuyệt đối KHÔNG dùng SQLAlchemy, Tortoise hay bất kỳ ORM nào).
- Frontend: 1 file duy nhất `static/index.html` dùng HTML5 + CSS thuần + Vanilla JavaScript (KHÔNG dùng React, Vue, Vite, Tailwind build step).
- Quét mã vạch: Thư viện open-source `html5-qrcode` nạp qua CDN, giải mã hoàn toàn trên trình duyệt điện thoại (KHÔNG gửi ảnh về server xử lý).
- Testing: `pytest` + `httpx` (dùng FastAPI `TestClient`).

## Quy tắc kỹ thuật nghiêm ngặt
1. **Tương thích Windows 11 & Linux:**
   - Luôn dùng `pathlib.Path` cho mọi đường dẫn (không hardcode `\` hoặc `/`).
   - File DB mặc định nằm tại `data/prices.db` (tự tạo thư mục `data/` nếu chưa có), cho phép ghi đè qua biến môi trường `DB_PATH` để tiện chạy test.
   - Đóng kết nối SQLite (`conn.close()`) rõ ràng trong `finally` để tránh lỗi khóa file khi chạy `pytest` trên Windows.
2. **An toàn & Tối ưu SQLite:**
   - Bật `PRAGMA journal_mode=WAL;`, `PRAGMA foreign_keys=ON;`, và `PRAGMA busy_timeout=5000;`.
   - Mọi câu lệnh SQL bắt buộc dùng parameterized query (`?`) để chống SQL Injection.
   - Lưu thời gian theo giờ Việt Nam (`UTC+7`, định dạng `YYYY-MM-DD HH:MM:SS`).
3. **Nghiệp vụ thực tế:**
   - Hỗ trợ cả hàng siêu thị (có mã vạch, cột `barcode` là `UNIQUE` và cho phép `NULL`) lẫn đồ chợ như rau củ/thịt cá (không có mã vạch).
   - Hỗ trợ tìm kiếm tiếng Việt không dấu (ví dụ gõ `trung ga` vẫn tìm ra `Trứng gà ta`) bằng cách chuẩn hóa chuỗi trong Python (`unicodedata`) và lưu thêm cột `name_normalized`.
   - Camera quét mã vạch ưu tiên camera sau (`facingMode: "environment"`), và **bắt buộc dừng quét ngay lập tức** sau khi đọc được mã để tránh gửi trùng request.
4. **Tối ưu tài nguyên & Dễ đọc:**
   - Tách riêng `requirements.txt` (chỉ gồm các gói chạy production trên Azure 1 GB) và `requirements-dev.txt` (chứa `pytest`, `httpx`).
   - Giữ code Python gọn, rõ ràng, dễ giải thích khi phỏng vấn.
   - Tạo `.gitignore` loại trừ `data/`, `*.db`, `*.db-wal`, `*.db-shm`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `ansible/inventory.ini`.