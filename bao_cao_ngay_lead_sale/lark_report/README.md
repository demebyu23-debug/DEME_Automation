# Báo cáo hằng ngày Lead Sale (Team POS + Team Ecom)

Script đọc dữ liệu từ **Lark Base** (bitable) rồi tự cập nhật các bảng trong **tài liệu Lark (docx)**:
bảng mục tiêu, kết quả tích lũy tháng, kết quả ngày của cả team và của từng sale.

Ngày báo cáo = **hôm qua** (chạy ngày 14/12 thì báo cáo đến 13/12).

---

## 1. Cấu trúc file

| File | Vai trò |
|---|---|
| `main.py` | Điểm chạy: đọc tham số, chạy phần POS và/hoặc Ecom |
| `core.py` | Cấu hình, gọi API Lark (có tự thử lại), đọc/ghi sheet, dựng bảng, tiện ích chung |
| `data.py` | Đọc dữ liệu từ Base (chịu lỗi tạm của Lark), các hàm chuyển kiểu (`num`, `text`, `parse_date`) |
| `pos.py` | Báo cáo Team POS |
| `ecom.py` | Báo cáo Team Ecom |

---

## 2. Cài đặt

Yêu cầu Python 3.9+ và thư viện `requests`:

```bash
pip install requests
```

### Biến môi trường

Đặt trong môi trường, file `.env` (script tìm từ thư mục chứa `core.py` ngược lên tối đa 6 cấp), hoặc GitHub Secrets:

| Biến | Bắt buộc | Ý nghĩa |
|---|---|---|
| `LARK_APP_ID` | Có | App ID của ứng dụng Lark |
| `LARK_APP_SECRET` | Có | App Secret |
| `LARK_BASE_APP_TOKEN` | Có | Token của Base sales (dùng chung cho mọi bảng) |
| `LARK_DOC_ID` | Không | ID tài liệu báo cáo (lấy từ link `/docx/<DOC_ID>`), mặc định có sẵn trong `core.py` |
| `LARK_API_BASE` | Không | Mặc định `https://open.larksuite.com/open-apis` |

Ví dụ `.env`:

```
LARK_APP_ID=cli_xxxxxxxx
LARK_APP_SECRET=xxxxxxxx
LARK_BASE_APP_TOKEN=xxxxxxxx
```

> Không đưa `.env` lên GitHub. Thêm `.env` vào `.gitignore`.

### Quyền của ứng dụng Lark

- Đọc Base: `bitable:app:readonly` (đã publish), và app đã được thêm vào Base.
- Đọc/ghi tài liệu docx và sheet nhúng trong tài liệu.

---

## 3. Cách chạy

```bash
python main.py                      # chạy thử cả POS + Ecom (chỉ in ra, không sửa tài liệu)
python main.py --run                # ghi thật cả hai phần
python main.py --phan pos --run     # chỉ Team POS
python main.py --phan ecom --run    # chỉ Team Ecom
python main.py --date 2026-12-09    # coi như chạy vào ngày này (báo cáo đến hôm trước)
python main.py --run --rebuild      # dựng lại cấu trúc mọi bảng (xem mục 5)
python main.py --run --workers 1    # ghi tuần tự, không song song
```

| Tham số | Ý nghĩa |
|---|---|
| `--run` | Ghi thật. Không có thì chỉ chạy thử và in bảng ra màn hình |
| `--date YYYY-MM-DD` | Ngày chạy giả lập, mặc định hôm nay |
| `--phan all/pos/ecom` | Chạy phần nào, mặc định `all` |
| `--rebuild` | Dựng lại gộp ô, độ rộng cột, toàn bộ style của các bảng đã có |
| `--workers N` | Số luồng ghi bảng của từng sale, mặc định 3 (đặt 1 nếu Lark báo giới hạn tốc độ nhiều) |

Nếu một phần bị lỗi, phần còn lại vẫn chạy tiếp, cuối cùng script thoát với mã 1 (để GitHub Actions báo đỏ).

**Nên chạy thử (không `--run`) trước khi ghi thật.**

---

## 4. Nguồn dữ liệu (Base)

| Bảng | ID | Cấu hình ở |
|---|---|---|
| Mục tiêu Sales (tích lũy tháng, POS + ECOM) | `tblXxvrGMedbjYec` | `core.py` → `BASE_TABLE_ID` |
| Báo cáo ngày (POS, từng sale) | `tblfFneLAotNSxmx` | `core.py` → `DAILY_TABLE_ID` |
| Báo cáo team POS theo ngày | `tblsXIlU85so164X` | `pos.py` → `TEAM_DAILY_TABLE` |
| Báo cáo Uniform - Ecom | `tbldX6Q43K3SB32D` | `ecom.py` → `ECOM_TABLE_ID` |

Tất cả dùng chung `LARK_BASE_APP_TOKEN`.

---

## 5. Báo cáo cập nhật những gì

### Team POS (mục `A. Team POS` trong tài liệu)

- **3 bảng chung team**: Mục tiêu team (DU / DBY / Tổng), Mục tiêu từng sale, Kết quả Team POS.
  Sale mới **không** tự vào 3 bảng này, muốn đưa vào thì thêm nhóm 3 dòng của sale đó vào bảng "Mục tiêu từng sale".
- **Kết quả ngày của cả team**: lấy dòng của ngày báo cáo trong bảng team theo ngày. Chưa có dòng của ngày đó thì để trống.
- **Từng sale** (2 bảng mỗi người): Tích lũy tháng và Kết quả ngày. Sale mới trong Base được tự tạo mục mới, chèn trước mục `B. Team Ecom`.

### Team Ecom (mục `B. Team Ecom`)

- Bảng chung: Mục tiêu team, Mục tiêu từng sale, Kết quả Team Ecom, Kết quả ngày team.
- Từng sale: Tích lũy tháng và Kết quả ngày. Sale mới tự tạo mục.
- Có hai chỉ số VPL: **VPL Ecom** = Doanh thu / Lead và **VPL Zalo** = Doanh thu / Lead Zalo tiếp nhận.

### Quy ước hiển thị

- Doanh thu, VPS, VPL ghi **số đồng đầy đủ** (định dạng `#,##0`), không làm tròn sang nghìn hay triệu.
- CR, CR1, CR2... hiển thị dạng %.
- Ô **% đạt** tô vàng khi lệch mục tiêu từ 10% trở lên (>= 110% hoặc <= 90%).
- Tiêu đề dạng `Kết quả dd/mm` được đổi theo ngày báo cáo.

### Khi nào bảng được dựng lại cấu trúc

Chạy thường chỉ **điền số liệu** và tô lại màu ô % đạt (nhanh). Cấu trúc (gộp ô, độ rộng cột, toàn bộ style) chỉ được dựng khi:

1. Tạo bảng mới cho sale mới.
2. Số dòng hoặc số cột bảng trong tài liệu khác bảng code dựng (ví dụ bảng cũ thiếu cột VPL).
3. Chạy với `--rebuild`.

Sau khi đổi layout bảng trong code (thêm bớt cột, đổi tên cột, đổi định dạng số), chạy **một lần** `python main.py --run --rebuild`, các lần sau chạy bình thường.

---

## 6. Tùy chỉnh thường gặp

| Muốn | Sửa ở |
|---|---|
| Tên mục trong tài liệu khác tên sale trong Base | `pos.py` → `SECTION_ALIAS` |
| Bỏ qua một mục không thuộc báo cáo tự động | `pos.py` → `IGNORE_SECTIONS` |
| Bật dòng Đánh giá (bảng POS) | `pos.py` → `DANH_GIA_ON = True` |
| Đổi cột tháng của bảng Ecom | `ecom.py` → `MONTH_FIELD` |
| Đổi Lead Zalo dùng cho VPL Zalo | `ecom.py` → `RDEF_TT["vplz"]` (mặc định `("dt", "lz")`) |
| Đổi màu, định dạng số | `core.py` (phần màu và `FMT_PCT`, `FMT_NUM`) |

---

## 7. Xử lý lỗi thường gặp

| Lỗi | Nguyên nhân và cách xử lý |
|---|---|
| `code=2200 Gateway timeout / Internal Error` khi đọc bảng | Lark quá tải hoặc bảng đang tính lại. Script tự thử lại với trang nhỏ dần. Nếu vẫn lỗi, chờ vài phút rồi chạy lại |
| `Thiếu biến môi trường` | Chưa đặt `LARK_APP_ID`, `LARK_APP_SECRET` hoặc `LARK_BASE_APP_TOKEN` |
| Lỗi quyền khi đọc Base | Kiểm tra `bitable:app:readonly` đã publish và app đã được thêm vào Base |
| `Không tìm thấy mục 'A. Team POS'` / `'B. Team Ecom'` | Tiêu đề mục trong tài liệu bị đổi, cần giữ dạng `A. Team POS`, `B. Team Ecom` |
| Số hiển thị `###` | Cột chưa đủ rộng, chạy `--rebuild` để đặt lại độ rộng |
| Lark báo giới hạn tốc độ | Giảm `--workers` xuống 1 hoặc 2 |
| `Không thấy bảng 'Kết quả ngày' của cả team` | Bảng NGÀY của team phải nằm ngoài các mục cá nhân, dòng đầu có ô `NGÀY` |

---

## 8. Đẩy code lên GitHub

```bash
git add .
git commit -m "Mô tả thay đổi"
git push origin main
```