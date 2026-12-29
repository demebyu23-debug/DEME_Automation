"""
ĐỒNG BỘ ĐƠN CÓ THẺ VAT: PANCAKE -> LARK (bảng Kế toán 2026)

- 2 chế độ chạy:
    python <file>.py nap 2026-01-01 2026-12-23   -> NẠP LẦN ĐẦU vào bảng trống, KHÔNG tra trùng
    python <file>.py capnhat                     -> cập nhật Trạng thái + thuế của đơn chưa hoàn thành, tạo từ CAP_NHAT_TU đến CAP_NHAT_DEN
- Đơn lấy theo NGÀY TẠO, có thẻ VAT, bỏ đơn hủy/xóa, bỏ đơn không có sản phẩm hoặc Tổng hóa đơn < 50.000
- Số dòng của 1 đơn = số nhóm hàng hóa. "Tên hàng" = tên hàng hóa phân loại theo Mã mẫu mã (giống công thức
  cột "Tên hàng hóa" trên bảng POS). Trong 1 đơn, các sản phẩm CÙNG tên hàng + CÙNG đơn giá được gộp thành 1 dòng:
  tên hàng, tổng số lượng, đơn giá, thành tiền, thuế; cột "Mã hàng" ghi tất cả mã của nhóm, ngăn cách bằng ";" + xuống dòng.
- ID ghi ở MỌI dòng của đơn. Thông tin chung còn lại (ngày tạo, khách, MST, nguồn, kho) và Tổng hóa đơn
  chỉ ghi ở DÒNG ĐẦU của đơn.
- Bỏ hàng có đơn giá = 0, TRỪ sản phẩm có Mã sản phẩm là "Cờ" (đơn giá = 0 vẫn lấy).
- Đơn có giảm giá: thêm 1 dòng CUỐI đơn, Tên hàng = "Sản phẩm tặng", Số lượng = 1,
  Đơn giá / Thành tiền / Tiền thuế = giá trị giảm giá (SỐ ÂM).
- Đơn CHỈ có thẻ "VAT cá nhân" (không có "VAT công ty"): KHÔNG xuất thông tin công ty (MST, Tên công ty, Địa chỉ công ty).
- Thuế suất theo NGÀY NHẬN HÀNG = lúc đơn chuyển sang "Đã nhận" trên Pancake (giờ VN), không theo ngày tạo:
  nhận trước 01/01/2027 là 8%, từ 01/01/2027 là 10% (sửa ở MOC_THUE).
  Sản phẩm trên POS đã khai 10% thì luôn giữ 10%, kể cả nhận trước 01/01/2027.
  Đơn CHƯA nhận: tạm tính theo hôm nay -> đến hết 31/12/2026 là 8%, qua 01/01/2027 mà vẫn chưa nhận thì thành 10%.
  Chế độ capnhat tự sửa lại Thuế suất, Tiền thuế, Tổng hóa đơn của các đơn chưa hoàn thành theo quy tắc này.
- MST bỏ hết khoảng trắng. SĐT giữ nguyên như trên POS"""
import os
import sys
import time
import uuid
import json
import unicodedata
import requests
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Đọc từ biến môi trường (GitHub Secrets) — KHÔNG hardcode trong code
# Cần 5 secret: PANCAKE_API_KEY, PANCAKE_SHOP_ID, LARK_APP_ID, LARK_APP_SECRET, LARK_BASE_APP_TOKEN_KE_TOAN
PANCAKE_API_KEY = os.getenv("PANCAKE_API_KEY", "").strip()
PANCAKE_SHOP_ID = os.getenv("PANCAKE_SHOP_ID", "").strip()

# ================== CẤU HÌNH ==================
# Tham số dòng lệnh: [nap|capnhat] [TU_NGAY] [DEN_NGAY]
THAM_SO = [x for x in sys.argv[1:] if x != "--thu"]
CHE_DO = (THAM_SO[0] if THAM_SO else os.getenv("CHE_DO", "capnhat")).strip().lower()
TU_NGAY = (THAM_SO[1] if len(THAM_SO) > 1 else os.getenv("TU_NGAY", "")).strip()    # YYYY-MM-DD, giờ VN
DEN_NGAY = (THAM_SO[2] if len(THAM_SO) > 2 else os.getenv("DEN_NGAY", "")).strip()  # "" = đến hiện tại
# Chế độ capnhat chỉ xét đơn tạo trong khoảng này (gõ ngày trên dòng lệnh thì ưu tiên dòng lệnh)
CAP_NHAT_TU = "2026-11-15"
CAP_NHAT_DEN = "2026-12-23"
if CHE_DO == "capnhat":
    TU_NGAY = TU_NGAY or CAP_NHAT_TU
    DEN_NGAY = DEN_NGAY or CAP_NHAT_DEN
# Đơn ở các trạng thái này coi là HOÀN THÀNH -> chế độ capnhat không xét lại nữa
TRANG_THAI_HOAN_THANH = {"Đã nhận", "Đã thu tiền", "Đã hoàn", "Đã đổi", "Đã hủy", "Đã xóa"}
DOANH_THU_TOI_THIEU = 50000   # bỏ đơn có Tổng hóa đơn (gồm VAT, sau giảm giá) nhỏ hơn mức này
# Mã trạng thái Pancake -> tên ghi vào cột "Trạng thái"
TEN_TRANG_THAI = {
    0: "Mới", 17: "Chờ xác nhận", 11: "Chờ hàng", 20: "Đã đặt hàng", 1: "Đã xác nhận",
    12: "Chờ in", 13: "Đã in", 8: "Đang đóng hàng", 9: "Chờ chuyển hàng", 2: "Đã gửi hàng",
    3: "Đã nhận", 16: "Đã thu tiền", 4: "Đang hoàn", 15: "Hoàn 1 phần", 5: "Đã hoàn",
    6: "Đã hủy", 7: "Đã xóa",
}
LOC_THE_VAT = True         # True = chỉ lấy đơn có thẻ VAT
VAT_TAG_NAMES = ["VAT", "VAT cá nhân", "VAT công ty"]
TAG_VAT_CA_NHAN = "VAT cá nhân"
TAG_VAT_CONG_TY = "VAT công ty"
# Thuế suất theo ngày nhận hàng (giờ VN): (từ ngày, thuế suất), xếp từ cũ đến mới. Sau này đổi thuế thì thêm 1 dòng.
MOC_THUE = [
    ("2000-01-01", 0.08),
    ("2027-01-01", 0.10),
]
GIA_DA_GOM_VAT = False     # False = giá trên POS là giá chưa VAT, dùng luôn làm đơn giá (không tách VAT)
BO_TRANG_THAI = {6, 7}     # không lấy đơn Đã hủy (6), Đã xóa (7). Muốn lấy hết: BO_TRANG_THAI = set()

# Sản phẩm được giữ lại dù đơn giá = 0 (so khớp theo Mã sản phẩm, không phân biệt hoa thường)
MA_SP_GIU_DU_GIA_0 = ["Cờ"]
# True = so khớp CHỨA từ khóa (vd "Cờ đỏ", "Cờ VN" cũng tính); False = phải khớp chính xác
GIU_THEO_CHUA = False

# Dòng giảm giá ở cuối đơn
TEN_HANG_GIAM_GIA = "Sản phẩm tặng"
# False = đơn giá hàng hóa là GIÁ GỐC, giảm giá chỉ nằm ở dòng âm "Sản phẩm tặng" (tổng hóa đơn đúng, không trừ 2 lần)
# True  = đơn giá hàng hóa đã TRỪ giảm giá như logic cũ (nếu vẫn thêm dòng âm thì giảm giá bị trừ 2 lần)
GIA_TRU_GIAM_GIA = False

DRY_RUN = "--thu" in sys.argv   # thêm --thu vào lệnh = chỉ in ra, không ghi Lark

PAGE_SIZE = 500
SO_TRANG_SONG_SONG = 4

LARK_APP_ID = os.getenv("LARK_APP_ID", "").strip()
LARK_APP_SECRET = os.getenv("LARK_APP_SECRET", "").strip()
LARK_APP_TOKEN = os.getenv("LARK_BASE_APP_TOKEN_KE_TOAN", "").strip()   # base Kế toán, KHÁC base Sale
LARK_TABLE_ID = os.getenv("LARK_TABLE_ID_KE_TOAN", "").strip() or "tblqty0ZO4KEkb6R"
LARK = "https://open.larksuite.com/open-apis"
# Tên cột trên Lark (đúng như bảng Kế toán 2026)
COT = {
    "id": "ID",
    "ngay_tao": "Ngày tạo đơn",
    "ma_kh": "Mã khách hàng",
    "nhan_vien": "Mã nhân viên bán hàng",
    "ten_kh": "Tên khách hàng",
    "dia_chi_kh": "Địa chỉ KH",
    "mst": "MST",
    "ten_ct": "Tên công ty",
    "dia_chi_ct": "Địa chỉ",
    "ma_hang": "Mã hàng",
    "ten_hang": "Tên hàng",
    "so_luong": "Số lượng",
    "don_gia": "Đơn giá",
    "thanh_tien": "Thành tiền trước VAT",
    "thue_suat": "Thuế suất",
    "tien_thue": "Tiền thuế",
    "tong": "Tổng hóa đơn",
    "trang_thai": "Trạng thái",
    "nguon": "Nguồn đơn hàng",
    "kho": "Kho xuất hàng",
}
# ==============================================

# Phân loại "Tên hàng" theo Mã mẫu mã (giống công thức IFS cột "Tên hàng hóa" trên bảng POS).
# Xét từ trên xuống, gặp từ khoá đầu tiên có trong Mã mẫu mã (không phân biệt hoa thường) thì lấy tên đó.
# Không khớp từ khoá nào -> lấy Mã sản phẩm. Thêm / sửa loại hàng: sửa danh sách này.
QUY_TAC_TEN_HANG = [
    (["áo gile"], "Áo gile đồng phục"),
    (["mũ lưỡi trai", "mũ nửa đầu"], "Nón đồng phục"),
    (["tạp dề ngắn xẻ giữa"], "Tạp dề ngắn xẻ giữa"),
    (["mũ"], "Mũ đồng phục"),
    (["nón"], "Nón đồng phục"),
    (["snapfit workwear"], "Tạp dề chống nước có cúc"),
    (["aquatex", "chống nước"], "Tạp dề chống nước"),
    (["đeo vai", "canvastique", "dáng dài"], "Tạp dề dài"),
    (["dáng ngắn"], "Tạp dề ngắn"),
    (["sơ mi"], "Áo sơ mi đồng phục"),
    (["phông", "oversize", "thun"], "Áo phông đồng phục"),
    (["polo", "pique"], "Áo polo đồng phục"),
    (["bếp"], "Áo bếp đồng phục"),
    (["hoodie"], "Áo"),
    (["đồng phục", "uniform", "dongphucdeme"], "Áo đồng phục"),
]

VN_TZ = timezone(timedelta(hours=7))
LOAI_GHI_DUOC = {1, 2, 3, 4, 5, 13}   # văn bản, số, chọn 1, chọn nhiều, ngày, SĐT


def norm(s):
    return " ".join(unicodedata.normalize("NFC", str(s or "")).lower().split())


VAT_TAGS = {norm(x) for x in VAT_TAG_NAMES}
NORM_VAT_CA_NHAN = norm(TAG_VAT_CA_NHAN)
NORM_VAT_CONG_TY = norm(TAG_VAT_CONG_TY)
GIU_GIA_0 = {norm(x) for x in MA_SP_GIU_DU_GIA_0}


def duoc_giu_du_gia_0(ma_san_pham):
    """True nếu sản phẩm (vd Cờ) vẫn được tính dù đơn giá = 0."""
    m = norm(ma_san_pham)
    if not m: return False
    if GIU_THEO_CHUA:
        return any(k in m for k in GIU_GIA_0)
    return m in GIU_GIA_0


def moc_bat_dau():
    """Thời điểm bắt đầu quét (datetime giờ VN)."""
    return datetime.strptime(TU_NGAY, "%Y-%m-%d").replace(tzinfo=VN_TZ)


def moc_ket_thuc():
    """Thời điểm cuối cần quét: 23:59:59 của DEN_NGAY, hoặc hiện tại."""
    if not DEN_NGAY:
        return datetime.now(VN_TZ)
    d = datetime.strptime(DEN_NGAY, "%Y-%m-%d").replace(tzinfo=VN_TZ)
    return d + timedelta(days=1, seconds=-1)


def ten_hang_hoa(ma_mau_ma: str, ma_san_pham: str) -> str:
    m = unicodedata.normalize("NFC", str(ma_mau_ma or "")).lower()
    for tu_khoa, ten in QUY_TAC_TEN_HANG:
        if any(k in m for k in tu_khoa):
            return ten
    return str(ma_san_pham or "")


# ===================== PANCAKE =====================
def to_dt(val):
    if not val: return None
    try:
        if isinstance(val, (int, float)):
            return datetime.fromtimestamp(val / 1000 if val > 1e11 else val, VN_TZ)
        return datetime.strptime(str(val).replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S") \
            .replace(tzinfo=timezone.utc).astimezone(VN_TZ)
    except Exception:
        return None


def tai_trang(page, start_ts, end_ts):
    url = f"https://pos.pages.fm/api/v1/shops/{PANCAKE_SHOP_ID}/orders"
    params = {"api_key": PANCAKE_API_KEY, "page_number": page, "page_size": PAGE_SIZE,
              "status": "-1", "updateStatus": "inserted_at",
              "startDateTime": start_ts, "endDateTime": end_ts}
    for attempt in range(5):
        try:
            r = requests.get(url, params=params, timeout=120)
            if r.status_code == 200:
                return r.json()
            print(f"  trang {page}: HTTP {r.status_code}, thử lại...")
        except requests.exceptions.RequestException as e:
            print(f"  trang {page}: lỗi mạng {type(e).__name__}, thử lại...")
        time.sleep(3 * (attempt + 1))
    raise SystemExit(f"!! Không tải được trang {page} -> dừng để không thiếu dữ liệu, hãy chạy lại")


def tai_don(start_ts, end_ts):
    """Tải trang 1 để biết tổng số trang, rồi tải các trang còn lại song song."""
    first = tai_trang(1, start_ts, end_ts)
    orders = first.get("data") or []
    total = int(first.get("total_pages") or 1)
    if total > 1:
        with ThreadPoolExecutor(max_workers=SO_TRANG_SONG_SONG) as ex:
            for body in ex.map(lambda p: tai_trang(p, start_ts, end_ts), range(2, total + 1)):
                orders.extend(body.get("data") or [])
    tu = datetime.fromtimestamp(start_ts, VN_TZ).strftime("%d/%m/%Y")
    print(f"-> Tải {len(orders)} đơn tạo từ {tu} ({total} trang)")
    return orders


def chuan_mst(mst):
    """Bỏ mọi khoảng trắng (kể cả dấu cách đặc biệt) trong MST."""
    return "".join(str(mst or "").split())


def ngay_nhan_hang(order):
    """Lúc đơn chuyển sang 'Đã nhận' trên Pancake (lấy lần gần nhất). Chưa từng nhận -> None."""
    ds = [to_dt(x.get("updated_at") or x.get("created_at")) for x in order.get("status_history") or []
          if isinstance(x, dict) and str(x.get("status")) == "3"]
    return max((d for d in ds if d), default=None)


def thue_cua_don(order):
    """Thuế suất chung của đơn theo ngày nhận hàng. Chưa nhận -> tạm tính theo hôm nay."""
    d = ngay_nhan_hang(order)
    if not d and trang_thai_don(order) in TRANG_THAI_HOAN_THANH:      # đã đóng mà không có mốc nhận (VD hoàn về)
        ds = [to_dt(x.get("updated_at")) for x in order.get("status_history") or [] if isinstance(x, dict)]
        d = max((x for x in ds if x), default=None) or to_dt(order.get("updated_at"))
    ngay = (d or datetime.now(VN_TZ)).strftime("%Y-%m-%d")
    return [t for tu, t in MOC_THUE if tu <= ngay][-1]


def la_thue_chung(t):
    """True nếu là mức chung (8% / 10%), không phải mức riêng của sản phẩm."""
    return any(abs(t - m) < 1e-9 for _, m in MOC_THUE)


def thue_san_pham(tax_rate, thue_don):
    """Sản phẩm không khai thuế trên POS, hoặc khai mức chung (8% / 10%) -> lấy theo ngày nhận hàng,
    nhưng POS đã khai mức cao hơn (10%) thì giữ theo POS.
    Khai mức khác (VD 0%, 5%) -> giữ mức riêng đó."""
    if tax_rate in (None, ""): return thue_don
    t = float(tax_rate)
    if t >= 1: t /= 100                                  # POS ghi 8 thay vì 0.08
    return max(t, thue_don) if la_thue_chung(t) else t


def nguon_don(order):
    platform = order.get("order_sources_name") or ""
    if platform.lower().startswith("tiktokshop"): return platform
    channel = order.get("account_name") or (order.get("page") or {}).get("name") or ""
    if platform and channel: return f"{platform} / {channel}"
    return channel or platform


def ma_don(order):
    return str(order.get("system_id") or order.get("id") or "")


def trang_thai_don(order):
    s = order.get("status")
    try: return TEN_TRANG_THAI.get(int(s)) or str(order.get("status_name") or s)
    except (TypeError, ValueError): return ""


def tao_dong(orders, tu_dt):
    rows = []
    cac_don = []   # [(ngày tạo, các dòng của đơn)] để sắp xếp trước khi ghi
    so_ca_nhan = 0
    so_duoi_muc = 0
    bo_trang_thai = {str(s) for s in BO_TRANG_THAI}
    for order in orders:
        ngay_tao = to_dt(order.get("inserted_at"))
        if not ngay_tao: continue
        if ngay_tao < tu_dt: continue                    # chỉ đơn tạo từ mốc bắt đầu trở đi
        if str(order.get("status")) in bo_trang_thai: continue
        tags = {norm(t.get("name")) for t in (order.get("tags") or []) if isinstance(t, dict)}
        if LOC_THE_VAT and not (tags & VAT_TAGS): continue

        # Đơn CHỈ có "VAT cá nhân" (không có "VAT công ty") -> không xuất thông tin công ty
        chi_ca_nhan = (NORM_VAT_CA_NHAN in tags) and (NORM_VAT_CONG_TY not in tags)

        customer = order.get("customer") or {}
        shipping = order.get("shipping_address") or {}
        company = {} if chi_ca_nhan else (customer.get("company_info") or {})
        if chi_ca_nhan and (customer.get("company_info") or {}).get("company_name"):
            so_ca_nhan += 1                              # đếm đơn bị bỏ thông tin công ty (để in log)
        phones = customer.get("phone_numbers") or []
        base = {
            "id": ma_don(order),
            "ngay_tao": ngay_tao,
            "ma_kh": str(shipping.get("phone_number") or (phones[0] if phones else "")).strip(),
            "nhan_vien": (order.get("assigning_seller") or {}).get("name") or "",
            "ten_kh": shipping.get("full_name") or customer.get("name") or "",
            "dia_chi_kh": shipping.get("full_address") or "",
            "mst": chuan_mst(company.get("company_tax_id")),
            "ten_ct": company.get("company_name") or "",
            "dia_chi_ct": company.get("company_address") or "",
            "nguon": nguon_don(order),
            "kho": (order.get("warehouse_info") or {}).get("name") or "",
        }
        thue_don = thue_cua_don(order)

        # 1. Tính từng sản phẩm
        items = []
        for it in order.get("items") or []:
            qty = int(it.get("quantity") or 0)
            if qty <= 0: continue
            vi = it.get("variation_info") or {}
            gia = float(vi.get("retail_price") or it.get("retail_price") or 0)
            giam = float(it.get("total_discount") or 0)
            if not giam and it.get("discount_each_product"):
                giam = float(it.get("discount_each_product")) * qty
            thue = thue_san_pham(vi.get("tax_rate"), thue_don)
            he_so = (1 + thue) if GIA_DA_GOM_VAT else 1
            gia_goc = round(gia / he_so)                                   # giá gốc (chưa trừ giảm giá)
            gia_net = round((gia * qty - giam) / qty / he_so)              # giá đã trừ giảm giá (logic cũ)
            don_gia = gia_net if GIA_TRU_GIAM_GIA else gia_goc

            ma_mau_ma = vi.get("display_id") or it.get("display_id") or ""
            ma_san_pham = (vi.get("product_display_id") or it.get("product_display_id")
                           or (it.get("product") or {}).get("display_id") or vi.get("name") or it.get("name") or "")

            # bỏ hàng có đơn giá = 0 (quà tặng...), TRỪ sản phẩm Cờ thì vẫn lấy
            if don_gia <= 0 and not duoc_giu_du_gia_0(ma_san_pham): continue
            if don_gia < 0: don_gia = 0                  # đề phòng giá âm

            items.append({"ma_hang": ma_mau_ma or ma_san_pham, "qty": qty, "don_gia": don_gia, "thue": thue,
                          "giam": giam / he_so, "gia_goc": gia_goc, "gia_net": gia_net,
                          "ten_hang": ten_hang_hoa(ma_mau_ma, ma_san_pham)})

        # 2. Gộp theo (tên hàng, đơn giá, thuế suất), giữ thứ tự xuất hiện; mỗi nhóm các dòng nằm liền nhau
        nhom = {}
        for x in items:
            nhom.setdefault((x["ten_hang"], x["don_gia"], x["thue"]), []).append(x)

        dong_don = []     # các dòng của đơn này
        tong_don = 0      # tổng hóa đơn của cả đơn (thành tiền + tiền thuế của mọi nhóm)
        for (ten, don_gia, thue), ds in nhom.items():
            so_luong = sum(x["qty"] for x in ds)
            thanh_tien = so_luong * don_gia
            tien_thue = round(thanh_tien * thue)
            tong_don += thanh_tien + tien_thue
            # 1 nhóm hàng hóa = 1 dòng; các mã hàng trong nhóm nối bằng ";" + xuống dòng
            ma_hang = ";\n".join(x["ma_hang"] for x in ds)
            dong_don.append({"_id": base["id"], "id": base["id"], "ma_hang": ma_hang, "ten_hang": ten,
                             "so_luong": so_luong, "don_gia": don_gia, "thanh_tien": thanh_tien,
                             "thue_suat": thue, "tien_thue": tien_thue,
                             # giá được coi là "đã có": giá gốc hoặc giá đã trừ giảm giá (dòng cũ trên Lark)
                             "_gia_khop": {don_gia} | {x["gia_net"] for x in ds}})

        # 3. Đơn có giảm giá -> thêm 1 dòng CUỐI đơn: "Sản phẩm tặng", SL 1, tiền = -(tổng giảm giá)
        #    Giảm giá của đơn nằm ở order["total_discount"] (gồm giảm giá cấp đơn + giảm giá từng sản phẩm).
        giam_items = sum(x["giam"] for x in items)                   # giảm giá gắn vào từng sản phẩm
        giam_don = float(order.get("total_discount") or 0)           # tổng giảm giá của đơn
        if GIA_TRU_GIAM_GIA:
            tong_giam = max(0.0, giam_don - giam_items)              # phần giảm giá từng sản phẩm đã trừ vào đơn giá rồi
        else:
            tong_giam = max(giam_don, giam_items)                    # đơn giá là giá gốc -> ghi toàn bộ giảm giá
        # thuế suất của dòng giảm giá = thuế suất bình quân của hàng trong đơn (theo giá trị)
        co_so = sum(x["don_gia"] * x["qty"] for x in items)
        thue_chung = (sum(x["don_gia"] * x["qty"] * x["thue"] for x in items) / co_so) if co_so > 0 else thue_don
        if GIA_DA_GOM_VAT: tong_giam /= (1 + thue_chung)
        if dong_don and round(tong_giam) > 0:
            gia_giam = -round(tong_giam)
            tien_thue_giam = round(gia_giam * thue_chung)
            tong_don += gia_giam + tien_thue_giam
            co_giam = [x for x in items if x["giam"] > 0]
            dong_don.append({"_id": base["id"], "id": base["id"], "ten_hang": TEN_HANG_GIAM_GIA,
                             "so_luong": 1, "don_gia": gia_giam, "thanh_tien": gia_giam,
                             "thue_suat": round(thue_chung, 4), "tien_thue": tien_thue_giam,
                             "giam_gia": True,
                             "_meta": {"goc": {x["gia_goc"] for x in co_giam}, "net": {x["gia_net"] for x in co_giam}}})

        if dong_don and tong_don < DOANH_THU_TOI_THIEU:
            so_duoi_muc += 1
            continue

        if dong_don:                                     # đơn không còn sản phẩm nào thì bỏ
            trang_thai = trang_thai_don(order)
            for d in dong_don:
                d["trang_thai"] = trang_thai
            # ID ghi ở mọi dòng; thông tin chung còn lại (ngày tạo, khách, MST, nguồn, kho...) + Tổng hóa đơn: chỉ ở dòng đầu đơn
            dong_don[0].update(base)
            dong_don[0]["tong"] = tong_don
            cac_don.append((ngay_tao, dong_don))

    if so_duoi_muc:
        print(f"-> Bỏ {so_duoi_muc} đơn có doanh thu < {DOANH_THU_TOI_THIEU:,}")
    if so_ca_nhan:
        print(f"-> {so_ca_nhan} đơn chỉ có thẻ VAT cá nhân: bỏ thông tin công ty (MST, Tên công ty, Địa chỉ công ty)")

    # Sắp xếp theo ngày tạo đơn từ cũ nhất đến mới nhất (các dòng trong 1 đơn giữ nguyên thứ tự)
    cac_don.sort(key=lambda d: d[0])
    for _, dong_don in cac_don:
        rows.extend(dong_don)
    return rows


# ===================== LARK =====================
def lark_headers():
    r = requests.post(f"{LARK}/auth/v3/tenant_access_token/internal",
                      json={"app_id": LARK_APP_ID, "app_secret": LARK_APP_SECRET}, timeout=30).json()
    if r.get("code") != 0:
        raise SystemExit(f"!! Lỗi token Lark: {r}. Kiểm tra LARK_APP_SECRET trong .env")
    return {"Authorization": f"Bearer {r['tenant_access_token']}", "Content-Type": "application/json; charset=utf-8"}


def goi_lark(method, url, **kw):
    """Gọi Lark, tự thử lại khi rớt mạng / quá tải."""
    loi = ""
    for attempt in range(6):
        try:
            r = requests.request(method, url, timeout=90, **kw).json()
            if r.get("code") not in (99991400, 1254290, 1254291, 1255040):   # quá tải / ghi đè đồng thời
                return r
            loi = f"{r.get('code')} {r.get('msg')}"
        except (requests.exceptions.RequestException, ValueError) as e:
            loi = type(e).__name__
        print(f"  Lark lỗi ({loi}), thử lại lần {attempt + 1}...")
        time.sleep(5 * (attempt + 1))
    raise SystemExit(f"!! Lark không phản hồi sau 6 lần: {loi}")


def url_bang(duoi):
    return f"{LARK}/bitable/v1/apps/{LARK_APP_TOKEN}/tables/{LARK_TABLE_ID}/{duoi}"


def loai_cot(h):
    """{tên cột: loại} - 1 lần gọi, để biết cột nào là ngày, số, công thức."""
    r = goi_lark("GET", url_bang("fields"), headers=h, params={"page_size": 100})
    if r.get("code") != 0:
        raise SystemExit(f"!! Không đọc được bảng Lark: {r.get('msg')} -> kiểm tra app đã được thêm vào Base chưa")
    return {f["field_name"]: f.get("type") for f in (r.get("data") or {}).get("items") or []}


def _text(v):
    """Lấy chữ từ giá trị ô Lark (có thể là chuỗi, list, dict)."""
    if isinstance(v, list):
        return "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text", ""))
    return "" if v is None else str(v)


def _so(v):
    """Số trong ô Lark (cột số hoặc công thức). Ô trống / không phải số -> None."""
    if isinstance(v, dict): v = v.get("value", v.get("text"))
    if isinstance(v, list): v = v[0] if v else None
    if isinstance(v, dict): v = v.get("text")
    try: return float(v)
    except (TypeError, ValueError): return None


def doc_bang(h, loc=None, them_cot=()):
    """Đọc ID, Trạng thái, Ngày tạo (và them_cot) của mọi dòng (500 dòng/lần)."""
    body = {"field_names": [COT["id"], COT["trang_thai"], COT["ngay_tao"], *them_cot]}
    if loc: body["filter"] = loc
    token = ""
    while True:
        params = {"page_size": 500}
        if token: params["page_token"] = token
        r = goi_lark("POST", url_bang("records/search"), headers=h, params=params, json=body)
        if r.get("code") != 0:
            raise SystemExit(f"!! Lỗi đọc bảng Lark: {r.get('code')} {r.get('msg')}")
        d = r.get("data") or {}
        yield from d.get("items") or []
        if not d.get("has_more"): break
        token = d.get("page_token")


def bang_co_du_lieu(h):
    """True nếu bảng đã có dòng nào có ID (dòng trống mặc định của Lark không tính)."""
    return any(_text((it.get("fields") or {}).get(COT["id"])).strip() for it in doc_bang(h))


def gia_tri(v, loai):
    if v is None or v == "": return None
    if loai == 5: return int(v.timestamp() * 1000) if isinstance(v, datetime) else None
    if isinstance(v, datetime): v = v.strftime("%Y-%m-%d %H:%M:%S")
    if loai == 2:
        try: return float(v)
        except (TypeError, ValueError): return None
    if loai == 4: return [str(v)]
    return str(v)


def them_moi(h, records):
    """Thêm records theo lô 500. client_token giúp thử lại không bị ghi trùng."""
    ok = 0
    for i in range(0, len(records), 500):
        chunk = records[i:i + 500]
        r = goi_lark("POST", url_bang("records/batch_create"), headers=h,
                     params={"client_token": str(uuid.uuid4())}, json={"records": chunk})
        if r.get("code") != 0:
            raise SystemExit(f"!! Lỗi thêm: {r.get('code')} {r.get('msg')} (đã ghi {ok}/{len(records)} dòng)")
        ok += len(chunk)
        print(f"   đã ghi {ok}/{len(records)}")
    return ok


def cap_nhat(h, records):
    """Sửa records đã có. Trả về số dòng sửa thành công."""
    ok = 0
    for i in range(0, len(records), 500):
        chunk = records[i:i + 500]
        r = goi_lark("POST", url_bang("records/batch_update"), headers=h, json={"records": chunk})
        if r.get("code") != 0:
            raise SystemExit(f"!! Lỗi cập nhật: {r.get('code')} {r.get('msg')} (đã sửa {ok}/{len(records)} dòng)")
        ok += len(chunk)
    return ok


# ===================== MAIN =====================
def nap_lan_dau(h, types):
    """Ghi toàn bộ đơn trong khoảng ngày vào bảng trống, không tra trùng."""
    if not TU_NGAY:
        raise SystemExit("!! Thiếu ngày: python <file>.py nap 2026-01-01 2026-12-23")
    tu_dt, den_dt = moc_bat_dau(), moc_ket_thuc()
    if den_dt < tu_dt:
        raise SystemExit("!! Ngày kết thúc phải sau ngày bắt đầu")
    if bang_co_du_lieu(h):
        raise SystemExit("!! Bảng đã có dữ liệu -> không nạp để tránh trùng. Xóa hết dòng rồi chạy lại, "
                         "hoặc dùng chế độ capnhat.")
    rows = tao_dong(tai_don(int(tu_dt.timestamp()), int(den_dt.timestamp())), tu_dt)
    print(f"-> {len({r['_id'] for r in rows})} đơn VAT, {len(rows)} dòng sản phẩm")
    dem = {}
    for r in rows: dem.setdefault(r["thue_suat"], set()).add(r["_id"])
    print("-> Thuế suất: " + " | ".join(f"{t * 100:.4g}%: {len(ds)} đơn" for t, ds in sorted(dem.items())))
    ghi = {k: (c, types[c]) for k, c in COT.items() if c in types and types[c] in LOAI_GHI_DUOC}
    records = []
    for r in rows:
        f = {}
        for key, (ten, loai) in ghi.items():
            v = gia_tri(r.get(key), loai)
            if v is not None: f[ten] = v
        records.append({"fields": f})
    if DRY_RUN:
        print(f"[DRY_RUN] Chưa ghi: {len(records)} dòng."); return
    print(f"✅ Đã thêm {them_moi(h, records)}/{len(records)} dòng")


def thue_dung(ds, dong_pos):
    """Thuế suất đúng của từng dòng trên Lark, dò theo dòng tính lại từ POS: {record_id: thuế suất}.
    ds: [(record_id, fields)]; dong_pos: các dòng của đơn do tao_dong tính. Không chắc dòng nào thì bỏ qua dòng đó."""
    con, ra = list(dong_pos), {}
    lark = {rid: (norm(_text(f.get(COT["ten_hang"]))), _so(f.get(COT["don_gia"])), _so(f.get(COT["so_luong"]))) for rid, f in ds}
    giong = lambda r, k, du: norm(r["ten_hang"]) == k[0] and (du == 0 or r["don_gia"] == k[1]) and (du < 2 or r["so_luong"] == k[2])
    for rid, k in lark.items():                              # 1. trùng cả tên, đơn giá, số lượng
        # hai dòng giống hệt nhau, khác thuế: ưu tiên dòng đang đúng sẵn mức thuế
        cu = _so(dict(ds)[rid].get(COT["thue_suat"]))
        hop = sorted((r for r in con if giong(r, k, 2)), key=lambda r: abs(r["thue_suat"] - (cu or 0)))
        if hop: ra[rid] = hop[0]["thue_suat"]; con.remove(hop[0])
    for rid, k in lark.items():                              # 2. kế toán đã sửa số lượng / giá: chỉ nhận khi còn đúng 1 mức thuế
        if rid in ra: continue
        for du in (1, 0):
            muc = {r["thue_suat"] for r in dong_pos if giong(r, k, du)}
            if len(muc) == 1: ra[rid] = muc.pop(); break
    return ra


def sua_thue(ds, dong_pos, types):
    """Các ô thuế cần sửa của 1 đơn. ds: [(record_id, fields)]. Trả về {record_id: fields}.
    Chỉ đổi dòng đang ở mức chung 8% / 10% và dòng giảm giá. Tính trên Thành tiền đang có trong bảng."""
    if any(COT[k] not in types for k in ("thanh_tien", "thue_suat", "tien_thue", "ten_hang", "don_gia", "so_luong")): return {}
    dung = thue_dung(ds, dong_pos)
    sua, tong = {}, 0
    for rid, f in ds:
        tien, cu, tien_thue = (_so(f.get(COT[k])) for k in ("thanh_tien", "thue_suat", "tien_thue"))
        thue, la_giam = dung.get(rid), norm(_text(f.get(COT["ten_hang"]))) == norm(TEN_HANG_GIAM_GIA)
        if thue is not None and cu is not None and (la_thue_chung(cu) or la_giam) and abs(cu - thue) > 1e-6:
            if tien is None: return {}                       # thiếu Thành tiền -> không đoán
            tien_thue = round(tien * thue)
            sua[rid] = {"thue_suat": thue, "tien_thue": tien_thue}
        tong += (tien or 0) + (tien_thue or 0)
    if sua:
        for rid, f in ds:                                    # Tổng hóa đơn chỉ nằm ở dòng đầu đơn
            if _so(f.get(COT["tong"])) is not None: sua.setdefault(rid, {})["tong"] = tong
    return {rid: {COT[k]: gia_tri(v, types[COT[k]]) for k, v in x.items() if types.get(COT[k]) in LOAI_GHI_DUOC}
            for rid, x in sua.items()}


def cap_nhat_trang_thai(h, types):
    """Cập nhật Trạng thái và thuế của các đơn chưa hoàn thành đang có trên Lark."""
    dong, ngay, noi_dung = {}, {}, {}
    cot_thue = [COT[k] for k in ("ten_hang", "so_luong", "don_gia", "thanh_tien", "thue_suat", "tien_thue", "tong") if COT[k] in types]
    # Lark lọc sẵn: chỉ trả về dòng chưa hoàn thành
    loc = {"conjunction": "and",
           "conditions": [{"field_name": COT["trang_thai"], "operator": "isNot", "value": [t]}
                          for t in sorted(TRANG_THAI_HOAN_THANH)]}
    tu_dt, den_dt = moc_bat_dau(), moc_ket_thuc()
    for it in doc_bang(h, loc, cot_thue):
        f = it.get("fields") or {}
        oid = _text(f.get(COT["id"])).strip().removesuffix(".0")
        if not oid: continue
        dong.setdefault(oid, []).append((it.get("record_id"), _text(f.get(COT["trang_thai"]))))
        noi_dung[it.get("record_id")] = f
        d = to_dt(f.get(COT["ngay_tao"]))
        if d: ngay[oid] = min(d, ngay.get(oid, d))
    cho = {oid for oid, ds in dong.items()
           if any(tt not in TRANG_THAI_HOAN_THANH for _, tt in ds)
           and oid in ngay and tu_dt <= ngay[oid] <= den_dt}
    print(f"-> Đơn chưa hoàn thành tạo từ {tu_dt:%d/%m/%Y} đến {den_dt:%d/%m/%Y}: {len(cho)}")
    if not cho:
        return
    orders = tai_don(int(tu_dt.timestamp()), int(den_dt.timestamp()))
    moi_nhat = {ma_don(o): trang_thai_don(o) for o in orders}
    theo_id = {ma_don(o): o for o in orders}

    ten_cot, loai = COT["trang_thai"], types[COT["trang_thai"]]
    doi = {rid: {ten_cot: gia_tri(moi_nhat[oid], loai)}
           for oid in cho if moi_nhat.get(oid)
           for rid, cu in dong[oid] if cu != moi_nhat[oid]}
    so_doi_trang_thai, don_doi_thue, dong_pos = len(doi), [], {}
    for r in tao_dong([theo_id[oid] for oid in cho & set(theo_id)], tu_dt): dong_pos.setdefault(r["_id"], []).append(r)
    for oid in sorted(dong_pos):
        x = sua_thue([(rid, noi_dung[rid]) for rid, _ in dong[oid]], dong_pos[oid], types)
        if x:
            muc = sorted({f[COT["thue_suat"]] for f in x.values() if COT["thue_suat"] in f})
            don_doi_thue.append(f"{oid} sang {' và '.join(f'{t * 100:.4g}%' for t in muc)}")
        for rid, f in x.items(): doi.setdefault(rid, {}).update(f)
    sua = [{"record_id": rid, "fields": f} for rid, f in doi.items() if f]
    mat = len(cho - set(moi_nhat))
    if mat: print(f"-> {mat} đơn không còn thấy trên Pancake (giữ nguyên trạng thái)")
    print(f"-> Dòng cần đổi trạng thái: {so_doi_trang_thai}")
    print(f"-> Đơn đổi thuế: {len(don_doi_thue)}" + (f" ({'; '.join(don_doi_thue[:30])}{'...' if len(don_doi_thue) > 30 else ''})" if don_doi_thue else ""))
    if DRY_RUN:
        print("[DRY_RUN] Chưa ghi."); return
    print(f"✅ Đã cập nhật {cap_nhat(h, sua)}/{len(sua)} dòng")


def main():
    t0 = time.time()
    if CHE_DO not in ("nap", "capnhat"):
        raise SystemExit("!! Chế độ phải là 'nap' hoặc 'capnhat'")
    thieu = [k for k, v in {"PANCAKE_API_KEY": PANCAKE_API_KEY, "PANCAKE_SHOP_ID": PANCAKE_SHOP_ID,
                            "LARK_APP_ID": LARK_APP_ID, "LARK_APP_SECRET": LARK_APP_SECRET,
                            "LARK_BASE_APP_TOKEN_KE_TOAN": LARK_APP_TOKEN}.items() if not v]
    if thieu:
        raise SystemExit(f"🛑 Thiếu biến môi trường: {', '.join(thieu)} (kiểm tra secret và phần env trong file yml).")
    h = lark_headers()
    types = loai_cot(h)
    for k in ("id", "ngay_tao", "trang_thai"):
        if COT[k] not in types:
            raise SystemExit(f"!! Bảng Lark chưa có cột '{COT[k]}'")
    thieu = [c for c in COT.values() if c not in types]
    if thieu: print(f"  Bảng Lark không có cột: {', '.join(thieu)} (bỏ qua)")
    print(f"Chế độ: {CHE_DO} | bảng {LARK_TABLE_ID}")
    (nap_lan_dau if CHE_DO == "nap" else cap_nhat_trang_thai)(h, types)
    print(f"Xong (mất {time.time() - t0:.0f} giây)")


if __name__ == "__main__":
    main()