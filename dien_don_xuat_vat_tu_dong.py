import os
import sys
import time
import requests
import json
import re
import ast
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

for _s in (sys.stdout, sys.stderr):      # để in được tiếng Việt trên Windows
    if hasattr(_s, "reconfigure"): _s.reconfigure(encoding="utf-8", errors="replace")
load_dotenv()

PHIEN_BAN = "2026-12-29.5"


class _InKemFile:
    """In ra màn hình và lưu luôn vào file log (UTF-8, không lỗi font)."""
    def __init__(self, man_hinh, duong_dan):
        self.man_hinh, self.file = man_hinh, open(duong_dan, "w", encoding="utf-8")
    def write(self, x):
        self.man_hinh.write(x); self.file.write(x); self.file.flush()
        return len(x)
    def flush(self):
        self.man_hinh.flush()
    def __getattr__(self, ten):
        return getattr(self.man_hinh, ten)


if "--thu" in sys.argv:
    FILE_LOG = "log_" + os.path.splitext(os.path.basename(sys.argv[0]))[0] + ".txt"
    sys.stdout = _InKemFile(sys.stdout, FILE_LOG)

# Đọc từ biến môi trường (GitHub Secrets) — KHÔNG hardcode trong code
# Cần 5 secret: PANCAKE_API_KEY, PANCAKE_SHOP_ID, LARK_APP_ID, LARK_APP_SECRET, LARK_BASE_APP_TOKEN
PANCAKE_API_KEY = os.getenv("PANCAKE_API_KEY", "").strip()
PANCAKE_SHOP_ID = os.getenv("PANCAKE_SHOP_ID", "").strip()
LARK_APP_ID = os.getenv("LARK_APP_ID", "").strip()
LARK_APP_SECRET = os.getenv("LARK_APP_SECRET", "").strip()
LARK_APP_TOKEN = os.getenv("LARK_BASE_APP_TOKEN", "").strip()
LARK_TABLE_ID = os.getenv("LARK_TABLE_ID_ORDERS", "").strip() or "tblBzXKFjP0eIy8s"

# Bảng "Thông tin công ty" (webhook ghi vào), cùng Base với bảng đơn. Để trống = chạy như bản cũ, chỉ lấy theo POS.
LARK_APP_TOKEN_CONG_TY = LARK_APP_TOKEN
LARK_TABLE_CONG_TY = os.getenv("LARK_TABLE_ID_CONG_TY", "").strip()
# Chạy thử, chỉ in log, KHÔNG ghi / xóa gì trên Lark:  python dien_don_xuat_vat_tu_dong.py --thu   (hoặc biến CHAY_THU=1)
CHAY_THU = "--thu" in sys.argv or os.getenv("CHAY_THU", "").strip() == "1"
# Mặc định sửa thông tin VAT ở mọi trạng thái. Muốn khóa trạng thái nào (vd đã xuất hóa đơn) thì thêm tên vào đây.
TRANG_THAI_KHOA = set()
NGAY_GOM_DON = 5                   # khách đổi nhiều MST: chỉ chia MST cho các đơn tạo cách đơn cuối không quá 5 ngày
COL_KIEM_TRA = "Cần kiểm tra"      # cột Văn bản trong bảng đơn; chưa có cột thì chỉ in log
CHO_NHAP_XONG_MS = 3 * 60 * 1000   # hồ sơ vừa sửa trong 3 phút: chờ sale nhập xong mới lấy (POS tự lưu từng ô)
SO_NGAY_TIM_LAI = 30               # khách vừa đổi MST: tìm lại cả các đơn tạo trong 30 ngày của khách đó
DOI_MST_GAN_DAY_MS = 30 * 60 * 1000
SO_NGAY_XET_LAI = 3                # MST đổi trong 3 ngày qua mà đơn cũ trên bảng chưa đổi theo (VD lúc đó code không chạy) -> xét lại
MOT_NGAY_MS = 24 * 3600 * 1000
# Đơn đã lâu không cập nhật thì nằm ngoài lần quét, phải tìm lại theo khách. Trên GitHub cứ NHIP ms xét lại mỗi khách 1 lần
# (trong KHUNG ms đầu của mỗi nhịp) để lượt nào cũng chỉ thêm vài khách, không bị chậm. Chạy trên máy thì xét hết luôn.
XET_LAI_NHIP_MS, XET_LAI_KHUNG_MS = 3 * 3600 * 1000, 15 * 60 * 1000
COL_MA_KHACH = "Mã khách"          # có cột này trong bảng đơn thì code tự điền, không có thì bỏ qua
DAU, CUOI = "⚠ ", ". Kiểm tra xong thì gõ ok vào ô này"   # chữ khác (vd "ok") trong cột Cần kiểm tra = người đã xác nhận


# Bảng "Đơn hoàn-huỷ lên lại" (cùng Base với bảng đơn), để biết đơn làm lại nhiều lần: A -> B -> C
LARK_TABLE_LEN_LAI = os.getenv("LARK_TABLE_ID_LEN_LAI", "").strip() or "tbl9JojdcmVFzYQD"

CHU_RAC = {"undefined", "null"}      # POS đôi khi trả về đúng chữ này thay cho ô trống

COL_MUC_ME = "Các mục mẹ"
MAX_RETRIES = 3
MAX_PANCAKE_PAGES = 300
UPDATED_WITHIN_DAYS = 5  # QUÉT CÁC ĐƠN CẬP NHẬT TRONG 5 NGÀY QUA (tính đến lúc chạy)

# ================== TỐC ĐỘ ==================
PANCAKE_PAGE_SIZE = 500     # số đơn / trang khi tải Pancake (trước là 50)
SO_LUONG_SONG_SONG = 3      # số yêu cầu chạy song song (tải Pancake, tìm trên Lark)
LARK_TOI_DA_MOI_GIAY = 5    # giới hạn số lần gọi Lark / giây (chung cho mọi luồng) để không bị TooManyRequest
SO_ID_MOI_LAN_TIM = 20      # số ID gộp trong 1 lần tìm trên Lark (mỗi ID = 2 điều kiện ID / ID mới)
SO_DONG_MOI_LO_GHI = 500    # số dòng / 1 lần ghi Lark (trước là 100)
# BƯỚC 5 dọn mẹ trùng:
#   mặc định  = chỉ dọn trong các đơn vừa quét (nhanh, đủ cho chạy hằng ngày)
#   DON_TOAN_BANG=1 (biến môi trường) = đọc TOÀN BẢNG như trước (chậm, nên chạy định kỳ, vd 1 lần/tuần)
DON_TOAN_BANG = os.getenv("DON_TOAN_BANG", "").strip() == "1"

# BƯỚC 5: Xóa dòng mẹ trùng: 2 dòng mẹ cùng ID chốt (VD dòng 206847 đã ghi ID mới 207884, và 1 dòng 207884 do code tạo
# trước khi ghi ID mới). Giữ dòng nối tay, xóa dòng do code tạo.
XOA_ME_TRUNG = True
# True = dòng mẹ trùng do code tạo ĐÃ CÓ CON vẫn được xóa (xóa cả các dòng con của nó),
#        miễn là các dòng đó không có dữ liệu nhập tay khác với dòng được giữ.
# False = dòng trùng có con chỉ báo để kiểm tra tay (như trước).
XOA_ME_TRUNG_CO_CON = True

# Xóa dòng con thừa ở bảng dùng công thức: đơn có nhiều dòng hơn "Số hàng hóa" (VD đơn cũ vừa huỷ, hoặc đơn bớt hàng).
# Chỉ xóa dòng con đang TRỐNG Hàng hóa và không có dữ liệu nhập tay. False = chỉ báo trong log, không xóa.
XOA_CON_THUA = True

# Các cột do code tự ghi. Dữ liệu ở các cột này không tính là "nhập tay" khi xét xóa dòng trùng.
COT_CODE_GHI = {"ID", "Tên người mua", "CCCD", "MST", "Tên đơn vị", "Địa chỉ", "SĐT",
                "Email nhận hóa đơn", "Ngày điền xuất VAT", COL_MUC_ME, COL_KIEM_TRA, COL_MA_KHACH,
                "Hàng hóa", "Sản phẩm", "Đơn giá thực tế", "Số lượng thực tế",
                "Trạng thái cũ", "Trạng thái mới", "Trạng thái", "Giảm giá", "Doanh thu POS"}
# Loại cột Lark tự tính (công thức, tra cứu, ngày tạo/sửa, người tạo/sửa, số tự tăng): bỏ qua khi xét
LOAI_COT_TU_DONG = {19, 20, 1001, 1002, 1003, 1004, 1005}


def normalize_tag(name):
    # Chuẩn hóa Unicode tiếng Việt, bỏ khoảng trắng thừa, không phân biệt hoa/thường
    return " ".join(unicodedata.normalize("NFC", str(name or "")).lower().split())


def bo_dau(name):
    """Chữ thường, bỏ dấu tiếng Việt, gộp khoảng trắng: 'DNTN Lâm Kỳ Duyên' -> 'dntn lam ky duyen'."""
    x = unicodedata.normalize("NFD", str(name or "").replace("đ", "d").replace("Đ", "D"))
    x = "".join(ch for ch in x if unicodedata.category(ch) != "Mn")
    return " ".join(x.lower().split())


def chuan_mst(mst):
    """Bỏ mọi khoảng trắng trong MST (dấu cách thừa, dấu cách đặc biệt khi copy từ web)."""
    return "".join(str(mst or "").split())


# CHỈ ĐỒNG BỘ ĐƠN CÓ MỘT TRONG CÁC THẺ NÀY
TAG_VAT_CA_NHAN = normalize_tag("VAT cá nhân")
TAG_VAT_CONG_TY = normalize_tag("VAT công ty")
VAT_TAGS = {TAG_VAT_CA_NHAN, TAG_VAT_CONG_TY}
TAG_KHAC_PHUC = normalize_tag("khắc phục")

# CÁC CỘT THÔNG TIN CÔNG TY / XUẤT HÓA ĐƠN
# - Đơn có thẻ "VAT công ty": ghi thông tin công ty từ POS.
# - Đơn CHỈ có thẻ "VAT cá nhân" (không có "VAT công ty"): KHÔNG xuất thông tin công ty,
#   và nếu bản ghi trên Lark đã có thông tin công ty (MST / Tên đơn vị) thì xóa cụm này đi
#   (MST, Tên đơn vị xóa trống; Địa chỉ, SĐT, Email thay bằng thông tin cá nhân từ POS).
# - Đơn không có thông tin công ty ở POS nhưng Lark đã có (sale tự điền tay) và đơn là "VAT công ty":
#   giữ nguyên, không ghi đè bằng dữ liệu cá nhân.
COMPANY_FIELDS = ["MST", "Tên đơn vị", "Địa chỉ", "SĐT", "Email nhận hóa đơn"]

# Thông tin công ty trên POS gắn theo ID KHÁCH, không gắn theo đơn. Khi 1 khách đặt cho 2 công ty khác nhau,
# thông tin công ty 2 sẽ đè lên công ty 1, và đơn 1 khi quét lại sẽ đọc ra thông tin công ty 2.
# -> Trước khi cập nhật cụm công ty cho 1 dòng đã có thông tin công ty trên Lark, kiểm tra xem POS có còn là
#    CÙNG công ty đó không. Cùng công ty (MST trùng, hoặc tên gần như y hệt do sửa lỗi gõ MST / sửa nhẹ thông tin)
#    -> cập nhật bình thường. Khác công ty -> giữ nguyên thông tin đã điền trên Lark, không ghi đè.
NGUONG_TEN_GIONG = 0.9  # độ giống tên đơn vị (0-1) để coi là cùng công ty khi MST khác nhau


def ly_do_cung_cong_ty(lark_fields, pos_fields):
    """Trả về lý do coi là CÙNG công ty (được ghi cụm công ty từ POS), hoặc '' nếu là công ty khác. Kiểm tra theo thứ tự:
    1. 'lark_trong'     : Lark chưa có thông tin công ty
    2. 'cung_mst'       : MST trùng (so 10 số đầu, 13 số là chi nhánh)
    3. 'giong_ten'      : tên đơn vị giống nhau khi BỎ DẤU (>= NGUONG_TEN_GIONG), kể cả khi MST khác hoặc Lark chưa có MST
    4. 'lark_thieu_mst' : Lark có tên đơn vị (khác hẳn tên POS) nhưng CHƯA có MST, POS đã có MST -> điền lại cả cụm"""
    mst_l = chuan_mst(extract_text(lark_fields.get("MST")))
    mst_p = chuan_mst(pos_fields.get("MST"))
    ten_l = bo_dau(extract_text(lark_fields.get("Tên đơn vị")))     # so tên không tính dấu (sale hay gõ thiếu dấu)
    ten_p = bo_dau(pos_fields.get("Tên đơn vị"))

    if not mst_l and not ten_l: return "lark_trong"
    if mst_l and mst_p and mst_l[:10] == mst_p[:10]: return "cung_mst"
    if ten_l and ten_p and SequenceMatcher(None, ten_l, ten_p).ratio() >= NGUONG_TEN_GIONG: return "giong_ten"
    if not mst_l and mst_p: return "lark_thieu_mst"
    return ""


def cung_cong_ty(lark_fields, pos_fields):
    """True nếu cụm công ty trên POS được phép ghi vào dòng Lark này."""
    return bool(ly_do_cung_cong_ty(lark_fields, pos_fields))


_khoa_lark = threading.Lock()
_lan_goi_lark_cuoi = [0.0]


def _cho_luot_lark():
    """Giãn các lần gọi Lark: tối đa LARK_TOI_DA_MOI_GIAY lần / giây, dùng chung cho mọi luồng."""
    with _khoa_lark:
        cho = _lan_goi_lark_cuoi[0] + 1.0 / LARK_TOI_DA_MOI_GIAY - time.time()
        if cho > 0: time.sleep(cho)
        _lan_goi_lark_cuoi[0] = time.time()


def request_with_retry(method, url, **kwargs):
    timeout = kwargs.pop("timeout", 30)
    la_lark = "larksuite.com" in url
    attempt, so_lan_qua_tai = 0, 0
    while attempt < MAX_RETRIES:
        attempt += 1
        try:
            if la_lark: _cho_luot_lark()
            resp = requests.request(method, url, timeout=timeout, **kwargs)
            if resp.status_code == 200:
                try:
                    body = resp.json()
                except ValueError:
                    return resp
                # Lark báo quá tải: chờ 1-2 giây rồi gọi lại, không tính vào số lần thử (tối đa 10 lần)
                if isinstance(body, dict) and body.get("code") in (1254290, 1254291) and so_lan_qua_tai < 10:
                    so_lan_qua_tai += 1; attempt -= 1
                    time.sleep(1 + so_lan_qua_tai * 0.5)
                    continue
                if isinstance(body, dict) and "code" in body and body["code"] != 0:
                    print(f"    [LARK LỖI code={body.get('code')}] {body.get('msg')} - thử lại ({attempt}/{MAX_RETRIES})...")
                else:
                    return resp
            elif resp.status_code == 429 and so_lan_qua_tai < 10:
                so_lan_qua_tai += 1; attempt -= 1
                time.sleep(1 + so_lan_qua_tai * 0.5)
                continue
            else:
                print(f"    [HTTP {resp.status_code}] thử lại ({attempt}/{MAX_RETRIES})...")
        except requests.exceptions.RequestException as e:
            print(f"    [Lỗi mạng] {type(e).__name__} - thử lại ({attempt}/{MAX_RETRIES})...")
        time.sleep(3 * attempt)
    return None


def extract_text(val):
    if val is None or val == "": return ""
    if isinstance(val, bool): return "1" if val else ""          # ô tích: chưa tích = trống
    if isinstance(val, (int, float)): return str(int(val) if val % 1 == 0 else val)
    if isinstance(val, str):
        val = val.strip()
        if (val.startswith("{") and val.endswith("}")) or (val.startswith("[") and val.endswith("]")):
            try: val = json.loads(val.replace("'", '"'))
            except Exception:
                try: val = ast.literal_eval(val)
                except Exception: pass
    if isinstance(val, list):
        if len(val) == 0: return ""
        return extract_text(val[0])
    if isinstance(val, dict):
        for key in ["value", "text", "name", "link", "id"]:
            if key in val: return extract_text(val[key])
        return ""
    return str(val).strip()


def get_number(val):
    try:
        if isinstance(val, (int, float)): return int(val)
        text_val = extract_text(val)
        return int(float(text_val)) if text_val else 1
    except Exception:
        return 1


def get_linked_parent_record_id(raw_muc_me):
    """Lấy record_id của dòng mẹ từ cột 'Các mục mẹ'. Đọc được các dạng Lark trả về:
    {"link_record_ids": [...]}, [{"record_ids": [...]}], ["recxxx"], chuỗi JSON..."""
    v = raw_muc_me
    if not v: return None
    if isinstance(v, str):
        t = v.strip()
        if t in ["", "[]", "{}", "None"]: return None
        try: v = json.loads(t.replace("'", '"'))
        except Exception:
            try: v = ast.literal_eval(t)
            except Exception: return t if t.startswith("rec") else None
    if isinstance(v, dict):
        for k in ("link_record_ids", "record_ids"):
            if v.get(k): return v[k][0]
        return v.get("record_id") or v.get("id")
    if isinstance(v, list):
        for item in v:
            r = get_linked_parent_record_id(item)
            if r: return r
    return None


def an(x):
    """Repo GitHub đang public nên ai cũng đọc được log -> không in MST, tên công ty khi chạy trên GitHub."""
    return "(ẩn)" if x and os.getenv("GITHUB_ACTIONS") else x


def is_root_record(fields):
    """Dòng mẹ = cột 'Các mục mẹ' không trỏ tới dòng nào."""
    return get_linked_parent_record_id(fields.get(COL_MUC_ME)) is None


def get_lark_token():
    url = "https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal"
    resp = request_with_retry("POST", url, json={"app_id": LARK_APP_ID, "app_secret": LARK_APP_SECRET})
    return resp.json().get("tenant_access_token") if resp is not None else None


def _tim_mot_cum(headers, records_url, chunk_ids):
    """Tìm 1 cụm ID trên Lark, đọc hết các trang.
    page_size / page_token phải nằm trên URL (bản cũ để trong body nên Lark bỏ qua, mỗi trang chỉ trả 20 dòng)."""
    conditions = []
    for val in chunk_ids:
        conditions.append({"field_name": "ID", "operator": "is", "value": [val]})
        conditions.append({"field_name": "ID mới", "operator": "is", "value": [val]})
    payload = {"filter": {"conjunction": "or", "conditions": conditions}}
    out, page_token = [], ""
    while True:
        params = {"page_size": 500}
        if page_token: params["page_token"] = page_token
        resp = request_with_retry("POST", f"{records_url}/search", headers=headers, params=params, json=payload)
        if resp is None: break
        data = resp.json().get("data", {}) or {}
        out += data.get("items") or []
        if not data.get("has_more"): break
        page_token = data.get("page_token", "")
    return out


def _search_ids(headers, records_url, id_values, all_items, seen_record_ids):
    """Tìm theo cụm SO_ID_MOI_LAN_TIM ID, các cụm chạy song song."""
    ids = [str(v) for v in id_values]
    cum = [ids[i:i + SO_ID_MOI_LAN_TIM] for i in range(0, len(ids), SO_ID_MOI_LAN_TIM)]
    with ThreadPoolExecutor(max_workers=SO_LUONG_SONG_SONG) as ex:
        for items in ex.map(lambda c: _tim_mot_cum(headers, records_url, c), cum):
            for item in items:
                rid = item.get("record_id")
                if rid not in seen_record_ids:
                    seen_record_ids.add(rid)
                    all_items.append(item)


def search_lark_records_by_ids(headers, records_url, id_values):
    """Tìm các dòng trên Lark theo ID / ID mới.
    Lượt 2: dòng mẹ tìm được qua 'ID mới' nhưng cột 'ID' là số khác (VD mẹ ID 204335, ID mới 206594)
    -> dòng con của nó mang ID 204335 -> tìm thêm theo ID đó để không bỏ sót dòng con."""
    if not id_values: return []
    all_items, seen_record_ids = [], set()
    _search_ids(headers, records_url, list(id_values), all_items, seen_record_ids)

    da_tim = {str(v) for v in id_values}
    id_bo_sung = sorted({extract_text((it.get("fields") or {}).get("ID")) for it in all_items} - da_tim - {""})
    if id_bo_sung:
        _search_ids(headers, records_url, id_bo_sung, all_items, seen_record_ids)
    return all_items


def build_records_map_from_items(all_items):
    lark_roots = []
    sys_id_to_root = {}
    for item in all_items:
        fields = item.get("fields", {})
        rec_id = item.get("record_id")
        if is_root_record(fields):
            sys_id = extract_text(fields.get("ID"))
            id_moi = extract_text(fields.get("ID mới"))
            id_chot = extract_text(fields.get("ID chốt"))
            main_id = id_chot or id_moi or sys_id
            rec_data = {"record_id": rec_id, "fields": fields, "sub_count": 0, "child_records": [], "main_id": main_id}
            lark_roots.append(rec_data)

    # Ưu tiên: số ở 'ID mới' (dòng cũ đã nối tay sang đơn mới) thắng dòng mẹ trùng có cùng số ở 'ID'
    for r in lark_roots:
        id_moi = extract_text(r["fields"].get("ID mới"))
        if id_moi: sys_id_to_root[id_moi] = r
    for r in lark_roots:
        sys_id = extract_text(r["fields"].get("ID"))
        if sys_id: sys_id_to_root.setdefault(sys_id, r)

    record_id_to_data = {p["record_id"]: p for p in lark_roots}
    for item in all_items:
        fields = item.get("fields", {})
        if is_root_record(fields): continue
        child_sys_id = extract_text(fields.get("ID"))
        child_id_chot = extract_text(fields.get("ID chốt"))
        child_id_moi = extract_text(fields.get("ID mới"))
        matched_parent_data = None
        linked_rec_id = get_linked_parent_record_id(fields.get(COL_MUC_ME))
        if linked_rec_id and linked_rec_id in record_id_to_data:
            matched_parent_data = record_id_to_data[linked_rec_id]
        else:
            if child_id_chot and child_id_chot in sys_id_to_root: matched_parent_data = sys_id_to_root[child_id_chot]
            elif child_id_moi and child_id_moi in sys_id_to_root: matched_parent_data = sys_id_to_root[child_id_moi]
            elif child_sys_id and child_sys_id in sys_id_to_root: matched_parent_data = sys_id_to_root[child_sys_id]
        if matched_parent_data:
            child_rec_id = item.get("record_id")
            if child_rec_id not in matched_parent_data["child_records"]:
                matched_parent_data["sub_count"] += 1
                matched_parent_data["child_records"].append(child_rec_id)
    return lark_roots, sys_id_to_root


def chunk_list(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


# ================== GHÉP THÔNG TIN CÔNG TY THEO GIỜ (đọc bảng "Thông tin công ty") ==================
_loi_tai = {"pancake": False}   # tải thiếu trang đơn -> lần chạy này không ghép công ty


def chu(v):
    """Đọc ô văn bản của Lark, nối đủ các đoạn."""
    if isinstance(v, list): return "".join(chu(x) for x in v).strip()
    if isinstance(v, dict): return str(v.get("text") or "").strip()
    return extract_text(v)


def doc_gio_pos(x):
    """Giờ của POS (UTC) -> mili giây. Không đọc được -> None."""
    try:
        d = datetime.fromisoformat(str(x).strip().replace("Z", "+00:00"))
        if d.tzinfo is None: d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp() * 1000)
    except Exception:
        return None


def gio_vn(ms):
    if not ms: return "?"
    return (datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(hours=7)).strftime("%d/%m/%y %H:%M")


def gio_gan_the(order):
    """Giờ gắn thẻ VAT công ty (lần gần nhất trong lịch sử đơn). Gắn ngay lúc tạo đơn thì lấy giờ tạo đơn."""
    co = lambda ds: any(normalize_tag((t or {}).get("name")) == TAG_VAT_CONG_TY for t in ds or [] if isinstance(t, dict))
    gio = [doc_gio_pos(h.get("updated_at")) for h in order.get("histories") or [] if isinstance(h, dict)
           and isinstance(h.get("tags"), dict) and co(h["tags"].get("new")) and not co(h["tags"].get("old"))]
    return max((g for g in gio if g), default=None) or doc_gio_pos(order.get("inserted_at"))


def so_dt(x):
    d = "".join(ch for ch in str(x or "") if ch.isdigit())
    return "0" + d[2:] if d.startswith("84") and len(d) >= 11 else d


def trung_mst(a, b):
    a, b = chuan_mst(a), chuan_mst(b)
    if not a or not b: return False
    return a == b or (a[:10] == b[:10] and 12 not in (len(a), len(b)))   # 12 số = CCCD, phải trùng đủ


def tai_ho_so_cong_ty(headers):
    """{mã khách: [hồ sơ theo thứ tự]}. Trả về None nếu đọc lỗi (không dùng dữ liệu đọc dở)."""
    url = f"https://open.larksuite.com/open-apis/bitable/v1/apps/{LARK_APP_TOKEN_CONG_TY}/tables/{LARK_TABLE_CONG_TY}/records"
    out, page_token = {}, ""
    while True:
        params = {"page_size": 500}
        if page_token: params["page_token"] = page_token
        resp = request_with_retry("GET", url, headers=headers, params=params, timeout=120)
        if resp is None: return None
        d = resp.json().get("data", {}) or {}
        for it in d.get("items") or []:
            f = it.get("fields") or {}
            ma = chu(f.get("Mã khách"))
            if not ma: continue
            so = lambda k: int(float(chu(f.get(k)) or 0))
            tao = so("Tạo lúc")
            # Hồ sơ nạp từ POS: "Tạo lúc" là ngày tạo khách, không phải giờ nhập MST -> coi như có trước mọi đơn
            nap = "Nạp từ POS" in chu(f.get("Lịch sử sửa"))
            out.setdefault(ma, []).append({
                "so": so("Hồ sơ số"), "tao": 0 if nap else tao, "sua": so("Cập nhật lúc") if nap else max(tao, so("Cập nhật lúc")),
                "mst": chuan_mst(chu(f.get("MST"))), "ten": chu(f.get("Tên đơn vị")),
                "da_xoa": chu(f.get("Trạng thái")) == "Đã xoá trên POS",
                "fields": {**{k: chu(f.get(k)) for k in COMPANY_FIELDS}, "MST": chuan_mst(chu(f.get("MST")))},
            })
        if not d.get("has_more"): break
        page_token = d.get("page_token")
    for ds in out.values(): ds.sort(key=lambda h: (h["tao"], h["so"]))
    return out


def gom_cong_ty(ds):
    """Gộp các hồ sơ liền nhau của cùng 1 công ty (trùng MST, hoặc cùng tên do sale sửa lại MST gõ sai)."""
    nhom = []
    for h in ds:
        if nhom:
            c = nhom[-1][-1]
            a, b = bo_dau(c["ten"]), bo_dau(h["ten"])
            if trung_mst(c["mst"], h["mst"]) or (a and b and SequenceMatcher(None, a, b).ratio() >= NGUONG_TEN_GIONG):
                nhom[-1].append(h); continue
        nhom.append([h])
    return nhom


def ma_mat_hang(order):
    """Các mã sản phẩm trong đơn, để biết 2 đơn có phải tách từ 1 đơn không."""
    out = set()
    for it in order.get("items") or []:
        tt = it.get("variation_info") or {}
        ma = it.get("product_id") or tt.get("product_id") or tt.get("name") or it.get("variation_id")
        if ma: out.add(str(ma))
    return out


def la_don_tach(cum):
    """Các đơn tạo trong vòng 1 ngày và sản phẩm giống nhau từ một nửa trở lên."""
    if max(o["tao"] for o in cum) - min(o["tao"] for o in cum) > 24 * 3600 * 1000: return False
    dau = cum[0]["mat_hang"]
    return all(dau and o["mat_hang"] and len(dau & o["mat_hang"]) / len(dau | o["mat_hang"]) >= 0.5 for o in cum[1:])


# ================== HÀNG HÓA (thay các cột công thức tra bảng POS Sản phẩm / Đơn hàng) ==================
# Bảng cũ: TẮT, hàng hóa vẫn do công thức trên Lark tính. File dien_don_vat_bang_moi.py bật lên cho bảng mới.
DUNG_HANG_HOA = False
COT_HANG_HOA = ("Hàng hóa", "Đơn giá thực tế", "Số lượng thực tế")
COT_NHAP_TAY_HANG = ("Nội dung xuất VAT", "Đơn giá xuất VAT", "Số lượng xuất VAT")
DOANH_THU_TOI_THIEU = 50000        # đơn dưới mức này không tạo dòng mới (đơn đã có trong bảng vẫn cập nhật)
TRANG_THAI_POS = {0: "Mới", 2: "Đã gửi hàng", 3: "Đã nhận", 4: "Đang hoàn", 5: "Đã hoàn", 6: "Đã huỷ", 7: "Đã xóa",
                  9: "Chờ chuyển hàng", 13: "Đã in"}
QUY_TAC_TEN = [   # xét từ trên xuống, giống công thức [Tên hàng hóa]
    (("áo gile",), "Áo gile đồng phục"), (("mũ lưỡi trai", "mũ nửa đầu"), "Nón đồng phục"),
    (("tạp dề ngắn xẻ giữa",), "Tạp dề ngắn xẻ giữa"), (("mũ",), "Mũ đồng phục"), (("nón",), "Nón đồng phục"),
    (("snapfit workwear",), "Tạp dề chống nước có cúc"), (("aquatex", "chống nước"), "Tạp dề chống nước"),
    (("đeo vai", "canvastique", "dáng dài"), "Tạp dề dài"), (("dáng ngắn",), "Tạp dề ngắn"),
    (("sơ mi",), "Áo sơ mi đồng phục"), (("phông", "oversize", "thun"), "Áo phông đồng phục"),
    (("polo", "pique"), "Áo polo đồng phục"), (("bếp",), "Áo bếp đồng phục"), (("hoodie",), "Áo"),
    (("đồng phục", "uniform", "dongphucdeme"), "Áo đồng phục")]


def doc_so(v):
    try: return float(extract_text(v).replace("₫", "").replace(",", "") or 0)
    except ValueError: return 0.0


def ten_hang_hoa(mau_ma, ma_sp):
    m = normalize_tag(mau_ma)
    return next((ten for tu, ten in QUY_TAC_TEN if any(t in m for t in tu)), str(ma_sp or "").strip())


def hang_cua_don(order):
    """({(tên hàng, đơn giá): số lượng}, [mẫu mã]). Gộp theo tên + giá, bỏ hàng giá 0 trừ Cờ."""
    hang, mau = {}, []
    for it in (order or {}).get("items") or []:
        tt = it.get("variation_info") or {}
        ma_sp, gia = tt.get("product_display_id") or "", doc_so(tt.get("retail_price"))
        if gia <= 0 and ma_sp != "Cờ": continue
        mm = str(tt.get("display_id") or tt.get("name") or "").strip()
        k = (ten_hang_hoa(mm, ma_sp), gia)
        hang[k] = hang.get(k, 0) + doc_so(it.get("quantity"))
        if mm and mm not in mau: mau.append(mm)
    return hang, mau


def ten_trang_thai(order):
    return TRANG_THAI_POS.get(order.get("status"), "") if order else ""


def chon_don_lay_hang(don_cu, don_moi):
    """Có ID mới: đơn cũ hoàn -> hàng đơn cũ; còn lại -> hàng đơn mới (ID chốt).
    Đơn mới không có trên POS hoặc cũng đã huỷ / hoàn -> hàng đơn cũ."""
    if not don_moi: return don_cu
    if not don_cu: return don_moi
    if "hoàn" in ten_trang_thai(don_cu).lower(): return don_cu
    if don_moi.get("status") in (4, 5, 6, 7): return don_cu
    return don_moi


def tim_don_pos(ma):
    resp = request_with_retry("GET", f"https://pos.pages.fm/api/v1/shops/{PANCAKE_SHOP_ID}/orders", timeout=120, params={
        "api_key": PANCAKE_API_KEY, "search": ma, "page_number": 1, "page_size": 50, "status": "-1"})
    ds = ((resp.json() or {}).get("data") or []) if resp is not None else []
    don = next((o for o in ds if str(o.get("system_id")) == ma), None)
    if not don: print(f"   !! Không tìm được đơn {ma} trên POS (kết quả tìm: {len(ds)} đơn), chưa điền hàng hóa cho đơn này")
    return don


def xep_hang_vao_dong(hang, dong):
    """hang: {(tên, giá): sl}; dong: [(record_id, fields)] dòng mẹ đứng đầu, rồi các dòng con theo STT.
    Trả về ({record_id: (tên, giá, sl)}, [hàng cần tạo thêm dòng], [dòng con thừa]).
    Dòng đang đúng mặt hàng thì giữ nguyên chỗ, để giá / số lượng xuất VAT nhập tay không bị lệch sang hàng khác."""
    con, gan = dict(hang), {}
    ten_gia = lambda f: (extract_text(f.get("Hàng hóa")), doc_so(f.get("Đơn giá thực tế")))
    tay = lambda f: any(extract_text(f.get(c)) for c in COT_NHAP_TAY_HANG)
    for rid, f in dong:                                        # 1. đúng tên + giá
        k = ten_gia(f)
        if k in con: gan[rid] = (*k, con.pop(k))
    for rid, f in dong:                                        # 2. đúng tên, giá đã đổi
        if rid in gan: continue
        k = next((k for k in con if k[0] == ten_gia(f)[0]), None)
        if k: gan[rid] = (*k, con.pop(k))
    for uu_tien in (False, True):                              # 3. hàng mới -> dòng trống trước, dòng mẹ có nhập tay sau
        for i, (rid, f) in enumerate(dong):
            if con and rid not in gan and tay(f) == uu_tien and (not uu_tien or i == 0):
                k = next(iter(con)); gan[rid] = (*k, con.pop(k))
    me = dong[0][0]
    if me not in gan and gan:                                  # 4. dòng mẹ mất hàng -> lấy hàng của dòng con không nhập tay
        for rid, f in reversed(dong[1:]):
            if rid in gan and not tay(f): gan[me] = gan.pop(rid); break
    return gan, [(*k, sl) for k, sl in con.items()], [(rid, f) for rid, f in dong[1:] if rid not in gan]


def can_tim_don_cu(sua, now_ms):
    """Khách sửa MST lúc `sua`: lượt này có cần tìm lại các đơn cũ của khách không."""
    tuoi = now_ms - sua
    if tuoi < DOI_MST_GAN_DAY_MS: return True
    if tuoi >= SO_NGAY_XET_LAI * MOT_NGAY_MS: return False
    return not os.getenv("GITHUB_ACTIONS") or tuoi % XET_LAI_NHIP_MS < XET_LAI_KHUNG_MS


def tim_don_cu(ds_ma, now_s):
    """Đơn tạo trong SO_NGAY_TIM_LAI ngày của các khách vừa đổi MST. API không lọc đơn theo mã khách được, nên tìm theo SĐT khách;
    khách nào tìm SĐT không ra thì tải đơn của cả khoảng ngày rồi tự lọc. Trả về (đơn, {khách đã thấy đủ đơn})."""
    goc = f"https://pos.pages.fm/api/v1/shops/{PANCAKE_SHOP_ID}"
    tu = now_s - SO_NGAY_TIM_LAI * 86400
    cua = lambda o, ma: ma in ((o.get("customer") or {}).get("id"), (o.get("customer") or {}).get("customer_id"))

    def lay(duong, **q):
        resp = request_with_retry("GET", f"{goc}/{duong}", params={"api_key": PANCAKE_API_KEY, **q}, timeout=120)
        return (resp.json() or {}) if resp is not None else {}

    don, du, con_lai = [], set(), []
    def tim_1_khach(ma):
        ds_kh = lay("customers", customer_ids=ma).get("data") or []
        # mã khách trong đơn có thể khác mã POS trả về (khách gộp nhiều kênh) -> POS trả đúng 1 khách thì lấy luôn khách đó
        kh = next((c for c in ds_kh if ma in (str(c.get("id")), str(c.get("customer_id")))), ds_kh[0] if len(ds_kh) == 1 else {})
        if not kh.get("phone_numbers"): print(f"   khách {ma[:8]}: POS trả {len(ds_kh)} khách, không có SĐT để tìm")
        thay, day_du = {}, True
        for sdt in {so_dt(p) for p in kh.get("phone_numbers") or [] if p}:
            b = lay("orders", search=sdt, page_number=1, page_size=100, status="-1")
            print(f"   tìm SĐT khách {ma[:8]}: {len(b.get('data') or [])} đơn, {b.get('total_pages')} trang, "
                  f"{sum(cua(o, ma) for o in b.get('data') or [])} đơn đúng khách")
            if int(b.get("total_pages") or 1) > 1: day_du = False
            thay.update({str(o.get("system_id")): o for o in b.get("data") or [] if cua(o, ma)})
        return ma, thay, day_du

    with ThreadPoolExecutor(max_workers=SO_LUONG_SONG_SONG) as ex: ket_qua = list(ex.map(tim_1_khach, ds_ma))
    for ma, thay, day_du in ket_qua:
        if thay and day_du:
            du.add(ma)
            don += [o for o in thay.values() if (doc_gio_pos(o.get("inserted_at")) or 0) >= tu * 1000]
        else: con_lai.append(ma)
    if con_lai:
        trang, tong = 1, 1
        while trang <= min(tong, 40):
            b = lay("orders", page_number=trang, page_size=PANCAKE_PAGE_SIZE, status="-1", updateStatus="inserted_at",
                    startDateTime=tu, endDateTime=now_s)
            if not b.get("data"): break
            tong = int(b.get("total_pages") or 1)
            don += [o for o in b["data"] if any(cua(o, ma) for ma in con_lai)]
            trang += 1
        if trang > tong: du |= set(con_lai)
    print(f"-> {len(ds_ma)} khách vừa đổi MST: tìm theo SĐT được {len(ds_ma) - len(con_lai)} khách, {len(con_lai)} khách phải quét {SO_NGAY_TIM_LAI} ngày")
    return don, du


def gan_ho_so_vao_don(orders, ho_so, start_ms, du_don=(), da_khoa=()):
    """Gắn cho mỗi đơn công ty: hồ sơ của khách, và đơn công ty kế tiếp của cùng khách."""
    theo_khach = {}
    for o in orders:
        if o["chi_ca_nhan"]: continue
        ma = next((m for m in o["ma_khach"] if m in ho_so), None)
        o["ho_so"] = ho_so.get(ma)
        o["lau"] = bool(o["tao"] and o["tao"] < start_ms)
        o["qua_cu"] = o["lau"] and ma not in du_don            # có thể thiếu đơn kế tiếp vì nằm ngoài khoảng quét
        if ma and o["tao"] and not o["has_khac_phuc"] and not o["da_huy"]: theo_khach.setdefault(ma, []).append(o)
    for ds in theo_khach.values():
        ds.sort(key=lambda o: (o["tao"], o["system_id"]))
        for i, o in enumerate(ds):
            o["sau"] = ds[i + 1] if i + 1 < len(ds) else None
        # Các đơn tạo liền nhau rồi mới nhập MST -> ghép theo giờ gắn thẻ
        cum = []
        for o in ds:
            cum.append(o)
            if nhom_cua_don(o) or not o["sau"]:
                con = [x for x in cum if x["system_id"] not in da_khoa]      # đơn đã xuất hóa đơn không tính
                if len(con) >= 2: ghep_nhieu_don(con, nhom_cua_don(o))
                cum = []


def ngay_vn(ms):
    return (ms + 7 * 3600 * 1000) // MOT_NGAY_MS


def ghep_nhieu_don(cum, nhom):
    """cum: các đơn tạo trước khi có MST mới; nhom: các công ty nhập sau đó, theo thứ tự nhập.
    1. Giờ gắn thẻ xen kẽ với giờ nhập MST -> ghép chắc chắn
    2. Đơn tách (cùng ngày, sản phẩm giống nhau) -> điền lần lượt
    3. Số MST = số đơn -> điền lần lượt. Ít MST hơn số đơn -> các đơn tạo sát giờ nhau dùng chung 1 MST
    Chỉ cảnh báo khi phải đoán giữa các đơn CÙNG NGÀY; đơn khác ngày thì không."""
    cum = [o for o in cum if cum[-1]["tao"] - o["tao"] <= NGAY_GOM_DON * MOT_NGAY_MS]   # đơn cũ hơn: giữ MST đang có
    if len(cum) < 2 or not nhom or any(o["qua_cu"] or not o["gan_the"] for o in cum): return
    cum = sorted(cum, key=lambda o: (ngay_vn(o["tao"]), o["gan_the"], o["tao"]))
    ngay_cuoi = [o for o in cum if ngay_vn(o["tao"]) == ngay_vn(cum[-1]["tao"])]
    gio = [g[0]["tao"] for g in nhom]

    if len(nhom) == 1:
        # Khác ngày: MST mới chỉ của đợt đơn cuối, đơn các ngày trước giữ MST đang có
        if len(ngay_cuoi) < 2: return
        if ngay_cuoi[-1]["gan_the"] > gio[0] and ngay_cuoi[-1]["gan_the"] > ngay_cuoi[-1]["tao"]:
            for o in ngay_cuoi: o["ghep_the"] = nhom[0][-1]
        elif la_don_tach(ngay_cuoi): dien_lan_luot(ngay_cuoi, nhom)
        else: dien_tam([(o, nhom[0][-1]) for o in ngay_cuoi], nhom)
        return

    if len(nhom) == len(cum):
        the = [o["gan_the"] for o in cum]
        if all(gio[i] < the[i + 1] and the[i] < gio[i + 1] for i in range(len(cum) - 1)):
            for o, g in zip(cum, nhom): o["ghep_the"] = g[-1]
            return
    # Đợt cuối là đơn tách và đủ MST cho đợt đó -> MST mới là của riêng đợt đó
    if 2 <= len(ngay_cuoi) and len(nhom) <= len(ngay_cuoi) and la_don_tach(ngay_cuoi): return dien_lan_luot(ngay_cuoi, nhom)

    ro_rang = True
    if len(nhom) > len(cum):
        cap, ro_rang = list(zip(cum, nhom[-len(cum):])), False       # dư MST: lấy các MST nhập sau cùng
    elif len(nhom) == len(cum):
        cap = list(zip(cum, nhom))
    else:
        # Cắt ở các khoảng cách thời gian lớn nhất giữa 2 đơn liền nhau
        cum = sorted(cum, key=lambda o: o["tao"])
        cach = [cum[i + 1]["tao"] - cum[i]["tao"] for i in range(len(cum) - 1)]
        cat = sorted(range(len(cach)), key=lambda i: -cach[i])
        chon, con_lai = cat[:len(nhom) - 1], cat[len(nhom) - 1:]
        ro_rang = min(cach[i] for i in chon) >= 2 * max(cach[i] for i in con_lai)   # các đơn cách đều nhau -> không rõ
        cap, k = [], 0
        for i, o in enumerate(cum):
            cap.append((o, nhom[k]))
            if i in chon: k += 1
    cung_ngay = len({ngay_vn(o["tao"]) for o in cum}) < len(cum)
    cap = [(o, g[-1]) for o, g in cap]
    if ro_rang and not cung_ngay:
        for o, h in cap: o["ghep_the"] = h
    else: dien_tam(cap, nhom)


def dien_lan_luot(cum, nhom):
    for i, o in enumerate(cum):
        if i < len(nhom): o["ghep_the"] = nhom[i][-1]
        else: o["cho_mst"] = f"Đơn tách hóa đơn, chưa có MST thứ {i + 1} (khách mới nhập {len(nhom)} MST cho {len(cum)} đơn)"


def dien_tam(cap, nhom):
    cb = "ĐIỀN TẠM theo thứ tự: " + "; ".join(f"đơn {o['system_id']} = {h['mst']}" for o, h in cap) \
         + ". Sai thì sửa lại MST"
    for o, h in cap: o["ghep_tam"] = (h, cb, nhom)


def nhom_cua_don(o):
    """Các công ty được nhập từ lúc tạo đơn đến trước khi khách có đơn công ty tiếp theo."""
    het = o["sau"]["tao"] if o.get("sau") else float("inf")
    return gom_cong_ty([h for h in o["ho_so"] if h["mst"] and o["tao"] <= h["tao"] < het])


def chon_cong_ty(o, lark_mst, now_ms, lark_cb=""):
    """Trả về (kiểu, hồ sơ, cảnh báo). Kiểu:
    pos     : khách chưa có hồ sơ -> làm như bản cũ, lấy theo POS
    cho     : hồ sơ đang được nhập dở -> lần này chưa đụng tới
    chac    : ghi hồ sơ này vào đơn, kể cả khi đơn đang có công ty khác
    ke_thua : dùng lại công ty gần nhất trước đơn, chỉ ghi khi đơn trống hoặc đang là cùng công ty
    giu     : không ghi công ty, giữ nguyên những gì đang có"""
    ds = o.get("ho_so")
    if not ds: return "pos", None, ""
    if any(now_ms - h["sua"] < CHO_NHAP_XONG_MS for h in ds): return "cho", None, ""
    co_mst = [h for h in ds if h["mst"]]

    # 0. Người đã kiểm tra và gõ ok -> giữ MST đang có, chỉ lấy tên / địa chỉ theo MST đó
    if lark_cb and not lark_cb.startswith(DAU):
        h = next((h for h in reversed(co_mst) if trung_mst(h["mst"], lark_mst)), None)
        return ("chac", h, "") if h else ("giu", None, "")

    # 1. Sale ghi "MST: ..." trong ghi chú đơn -> ưu tiên cao nhất
    if o["mst_ghi_chu"]:
        h = next((h for h in reversed(co_mst) if trung_mst(h["mst"], o["mst_ghi_chu"])), None)
        if h: return "chac", h, ""
        if trung_mst(lark_mst, o["mst_ghi_chu"]): return "giu", None, ""
        return "giu", None, f"Ghi chú đơn có MST {o['mst_ghi_chu']} nhưng khách chưa có hồ sơ công ty này"
    if not o["tao"]: return "giu", None, "Không đọc được giờ tạo đơn"

    if o["da_huy"]: return "giu", None, ""     # đơn đã hủy / xóa: không cần ghép

    # 2. Đơn tạo cùng lúc: ghép theo giờ gắn thẻ
    if o.get("ghep_the"): return "chac", o["ghep_the"], ""
    if o.get("cho_mst"): return "giu", None, o["cho_mst"]
    if o.get("ghep_tam"):
        h, cb, nhom = o["ghep_tam"]
        g = next((g for g in nhom if any(trung_mst(x["mst"], lark_mst) for x in g)), None)
        if lark_cb == DAU + cb + CUOI and lark_mst and not trung_mst(lark_mst, h["mst"]):   # người đã sửa MST khác bản điền tạm
            return ("chac", g[-1], cb) if g else ("giu", None, cb)
        return "chac", h, cb

    # 3. Ghép theo giờ
    nhom, sau = nhom_cua_don(o), o.get("sau")
    trong = lambda g: any(trung_mst(h["mst"], lark_mst) for h in g)
    truoc = [h for h in co_mst if h["tao"] < o["tao"]]
    # Sale luôn tạo đơn trước rồi mới nhập MST -> MST nhập trong khoảng này là của đơn này; nhập nhiều lần thì lấy lần cuối
    if nhom:
        h = nhom[-1][-1]
        if o["qua_cu"]:       # không chắc đã thấy hết các đơn sau của khách
            if not lark_mst: return "chac", h, f"Đơn tạo quá {UPDATED_WITHIN_DAYS} ngày mới có MST, kiểm tra lại có đúng của đơn này không"
            return ("chac", h, "") if any(trong(g) for g in nhom) else ("giu", None, "")
        return "chac", h, ""
    ke = lambda gs: ", ".join(f"{g[-1]['mst']} ({g[-1]['ten']})" for g in gs)
    x = sau
    while x and not nhom_cua_don(x): x = x.get("sau")
    nhom_sau = nhom_cua_don(x) if x else []      # MST mới nhập sau khi đã có các đơn tiếp theo
    cb = f"MST nhập sau khi khách đã có đơn tiếp theo, kiểm tra có dùng cho đơn này không: {ke(nhom_sau)}"
    if truoc:
        if truoc[-1]["da_xoa"] and truoc[-1]["sua"] < o["tao"]: return "giu", None, ""
        return "ke_thua", truoc[-1], ""
    return "giu", None, cb if nhom_sau and not lark_mst else ""


def batch_execute_lark(headers, records_url, items, action="create", ket_qua=None):
    """Ghi theo lô SO_DONG_MOI_LO_GHI dòng.
    ket_qua (list): nếu truyền vào, thêm {record_id, fields} của các dòng ghi thành công (để bước sau khỏi tìm lại)."""
    if CHAY_THU:
        ten = "TẠO" if action == "create" else "SỬA"
        for it in items: print(f"   [CHẠY THỬ - {ten}] {it.get('record_id', '')} {json.dumps(it['fields'], ensure_ascii=False)}")
        return 0
    count = 0
    endpoint = f"{records_url}/batch_create" if action == "create" else f"{records_url}/batch_update"
    for chunk in chunk_list(items, SO_DONG_MOI_LO_GHI):
        resp = request_with_retry("POST", endpoint, headers=headers, json={"records": chunk}, timeout=120)
        if resp is not None:
            recs = resp.json().get("data", {}).get("records", []) or []
            count += len(recs)
            if ket_qua is not None:
                for goc, rec in zip(chunk, recs):
                    if rec.get("record_id"):
                        ket_qua.append({"record_id": rec["record_id"], "fields": dict(goc.get("fields") or {})})
    return count


def lay_vai_cot(headers, records_url, cot):
    """Như lay_toan_bang nhưng chỉ lấy vài cột: bảng nhiều cột công thức / tra cứu thì nhanh hơn hẳn. Lỗi -> None."""
    items, page_token = [], ""
    while True:
        params = {"page_size": 500}
        if page_token: params["page_token"] = page_token
        resp = request_with_retry("POST", f"{records_url}/search", headers=headers, params=params, json={"field_names": cot}, timeout=120)
        if resp is None: return None
        d = resp.json().get("data", {}) or {}
        items += d.get("items") or []
        if not d.get("has_more"): return items
        page_token = d.get("page_token")


def lay_toan_bang(headers, records_url):
    items, page_token = [], ""
    while True:
        params = {"page_size": 500}
        if page_token: params["page_token"] = page_token
        resp = request_with_retry("GET", records_url, headers=headers, params=params, timeout=120)
        if resp is None: break
        d = resp.json().get("data", {}) or {}
        items += d.get("items") or []
        if not d.get("has_more"): break
        page_token = d.get("page_token")
    return items


def lay_loai_cot(headers, records_url):
    """{tên cột: loại cột} của bảng, để phân biệt cột nhập tay với cột công thức / tra cứu."""
    url = records_url.rsplit("/records", 1)[0] + "/fields"
    loai, page_token = {}, ""
    while True:
        params = {"page_size": 100}
        if page_token: params["page_token"] = page_token
        resp = request_with_retry("GET", url, headers=headers, params=params)
        if resp is None: break
        d = resp.json().get("data", {}) or {}
        for f in d.get("items") or []:
            loai[f.get("field_name")] = f.get("type")
        if not d.get("has_more"): break
        page_token = d.get("page_token")
    return loai


def so_o_co_du_lieu(fields):
    return sum(1 for v in (fields or {}).values() if extract_text(v))


def gia_tri_nhap_tay(fields, loai_cot):
    """{cột: giá trị} các ô có dữ liệu ở cột nhập tay (không phải cột code ghi, không phải công thức / tra cứu)."""
    out = {}
    for col, v in (fields or {}).items():
        if col in COT_CODE_GHI or loai_cot.get(col) in LOAI_COT_TU_DONG:
            continue
        t = extract_text(v)
        if t: out[col] = t
    return out


def xoa_records(headers, records_url, ids):
    if CHAY_THU:
        print(f"   [CHẠY THỬ - XÓA] {ids}")
        return 0
    n = 0
    for chunk in chunk_list(ids, 500):
        resp = request_with_retry("POST", f"{records_url}/batch_delete", headers=headers, json={"records": chunk})
        if resp is not None: n += len(chunk)
    return n


def xoa_con_thua(headers, records_url, items, roots, loai_cot, bo_qua=()):
    """Xóa dòng con thừa so với cột "Số hàng hóa". Trả về các record_id đã xóa.
    Chỉ xóa khi số dòng đang có hàng hóa đúng bằng "Số hàng hóa", tức là chắc chắn các dòng trống kia là dư.
    Không khớp (Lark chưa tính xong công thức, bảng sản phẩm bị thiếu...) thì để nguyên, lượt sau xét lại."""
    theo_rec = {it.get("record_id"): it.get("fields") or {} for it in items}
    xoa, tay = [], []
    for r in roots:
        n = int(doc_so(r["fields"].get("Số hàng hóa")))
        dong = [r["record_id"], *r["child_records"]]
        if n < 1 or len(dong) <= n or r["record_id"] in bo_qua: continue
        co_hang = [x for x in dong if extract_text((theo_rec.get(x) or {}).get("Hàng hóa"))]
        if len(co_hang) != n or r["record_id"] not in co_hang: continue
        giu = {}
        for x in co_hang:
            for c, v in gia_tri_nhap_tay(theo_rec.get(x), loai_cot).items(): giu.setdefault(c, set()).add(v)
        for x in dong:
            f = theo_rec.get(x) or {}
            if x in co_hang or get_linked_parent_record_id(f.get(COL_MUC_ME)) != r["record_id"]: continue
            rieng = {c for c, v in gia_tri_nhap_tay(f, loai_cot).items() if c in COT_NHAP_TAY_HANG or v not in giu.get(c, set())}
            if rieng: tay.append(f"{extract_text(f.get('ID'))} ({', '.join(sorted(rieng))})")
            else: xoa.append((x, extract_text(f.get("ID"))))
    if tay: print(f"   !! Dòng con thừa nhưng có dữ liệu nhập tay, không xóa: {'; '.join(tay)}")
    if not xoa: return []
    dem = {}
    for _, i in xoa: dem[i] = dem.get(i, 0) + 1
    print("   Dòng con thừa, trống hàng hóa: " + ", ".join(f"đơn {i}: {k} dòng" for i, k in dem.items()))
    if not XOA_CON_THUA: return []
    ids = [x for x, _ in xoa]
    print(f"-> Xóa {xoa_records(headers, records_url, ids)}/{len(ids)} dòng con thừa")
    return ids


def chon_me_chinh(ds, main_id):
    """Trong các dòng mẹ cùng ID chốt: ưu tiên dòng có ID mới nối tay, rồi nhiều con, rồi nhiều dữ liệu."""
    def diem(r):
        noi_tay = 1 if extract_text(r["fields"].get("ID")) != main_id else 0
        return (noi_tay, r["sub_count"], so_o_co_du_lieu(r["fields"]))
    return sorted(ds, key=diem, reverse=True)


def doc_don_len_lai(headers, records_url):
    """{ID gốc: {ID lên lại lần kế tiếp}}"""
    url = f"{records_url.rsplit('/tables/', 1)[0]}/tables/{LARK_TABLE_LEN_LAI}/records"
    ke, t = {}, time.time()
    co = lay_loai_cot(headers, url)
    cot = [c for c in ("ID gốc", "ID gốc_raw", "ID mới 1", "ID mới 1_raw") if c in co]
    dong = lay_vai_cot(headers, url, cot) if cot else None
    if dong is None: dong = lay_toan_bang(headers, url)
    print(f"   đọc bảng Đơn hoàn-huỷ lên lại: {len(dong)} dòng ({time.time() - t:.0f} giây)")
    for it in dong:
        f = it.get("fields") or {}
        a, b = (extract_text(f.get(f"{c}_raw")) or extract_text(f.get(c)) for c in ("ID gốc", "ID mới 1"))
        a, b = a.replace(" ", ""), b.replace(" ", "")
        if a and b and a != b: ke.setdefault(a, set()).add(b)
    return ke


def cac_don_sau(ke, goc):
    """Mọi đơn được làm lại từ đơn goc (trực tiếp hoặc qua nhiều lần)."""
    thay, cho = set(), [goc]
    while cho:
        for b in ke.get(cho.pop(), ()):
            if b not in thay: thay.add(b); cho.append(b)
    return thay


def bo_don_da_co_dong(headers, records_url, moi, items):
    """Đơn A -> B -> C đã có 1 dòng trong bảng (dòng A, ID chốt C) thì không tạo thêm dòng cho B,
    nếu không mỗi lượt lại tạo ra rồi xóa đi. moi: các dòng mẹ sắp tạo. Trả về các dòng thật sự cần tạo."""
    if not moi: return moi
    ke = doc_don_len_lai(headers, records_url)
    truoc = {}
    for a, ds in ke.items():
        for b in ds: truoc.setdefault(b, set()).add(a)
    sau = {x: cac_don_sau(ke, x) for x in (m["fields"]["ID"] for m in moi)}
    lien_quan = {x: sau[x] | cac_don_sau(truoc, x) for x in sau}
    can_tim = set().union(*lien_quan.values())
    if not can_tim: return moi
    trong_quet = {it.get("record_id") for it in items}
    tim = [it for it in search_lark_records_by_ids(headers, records_url, sorted(can_tim)) if it.get("record_id") not in trong_quet]
    loai_cot, ds_item = lay_loai_cot(headers, records_url), list(items) + tim
    theo_rec = {it.get("record_id"): it.get("fields") or {} for it in ds_item}
    dong, _ = build_records_map_from_items(ds_item)

    def dong_dang_giu(x):
        for d in dong:
            i = extract_text(d["fields"].get("ID"))
            if i == x or i not in lien_quan[x]: continue
            if x in cac_don_sau(ke, i) and d["main_id"] in sau[x]: return i          # x nằm giữa chuỗi, dòng đầu đã có
            if i in sau[x] and (d["record_id"] not in trong_quet or any(
                    gia_tri_nhap_tay(theo_rec.get(c), loai_cot) for c in [d["record_id"]] + d["child_records"])): return i
        return ""
    giu_lai = []
    for m in moi:
        i = dong_dang_giu(m["fields"]["ID"])
        if i: print(f"   [KHÔNG TẠO] Đơn {m['fields']['ID']}: đã có dòng {i} của cùng đơn làm lại.")
        else: giu_lai.append(m)
    return giu_lai


def don_dep_toan_bang(headers, records_url, items=None):
    """BƯỚC 5: xử lý dòng mẹ trùng ID chốt.
    items = None -> đọc toàn bảng (như trước); có items -> chỉ xét các dòng của các đơn vừa quét.
    - Giữ dòng 'chính' (có ID mới nối tay / nhiều con / nhiều dữ liệu).
    - Chép MST, Tên đơn vị... sang dòng chính nếu dòng chính còn trống.
    - Xóa dòng trùng KHÔNG có con (như trước).
    - Dòng trùng CÓ con (VD code tạo dòng 207884 + con trước khi sale ghi ID mới vào dòng 206847):
      nếu dòng trùng do code tạo (cột ID = ID chốt) và cả dòng mẹ lẫn các dòng con của nó không có dữ liệu
      nhập tay nào khác với dòng được giữ -> xóa cả mẹ trùng và các con của nó.
      Ngược lại -> chỉ báo để kiểm tra tay, nêu rõ cột nào đang có dữ liệu riêng."""
    if items is None:
        print("\n--- BƯỚC 5: DỌN TOÀN BẢNG (mẹ trùng ID chốt) ---")
        items = lay_toan_bang(headers, records_url)
    else:
        print("\n--- BƯỚC 5: DỌN MẸ TRÙNG TRONG CÁC ĐƠN VỪA QUÉT ---")
    loai_cot = lay_loai_cot(headers, records_url)
    fields_theo_rec = {it.get("record_id"): it.get("fields") or {} for it in items}
    roots, _ = build_records_map_from_items(items)
    print(f"-> Xét {len(items)} dòng, {len(roots)} dòng mẹ")

    theo_id_chot = {}
    for r in roots:
        if r.get("main_id"): theo_id_chot.setdefault(r["main_id"], []).append(r)

    me_xoa, con_xoa, cap_nhat, can_kiem_tra = [], [], [], []
    ke, id_cua = None, lambda r: extract_text(r["fields"].get("ID"))
    dong_cua = lambda r: [r["record_id"]] + r["child_records"]
    so_nhap_tay = lambda r: sum(len(gia_tri_nhap_tay(fields_theo_rec.get(x), loai_cot)) for x in dong_cua(r))
    for main_id, ds in theo_id_chot.items():
        if len(ds) < 2: continue
        ds = chon_me_chinh(ds, main_id)
        # Một đơn làm lại nhiều lần (A -> B -> C): A và B cùng ra ID chốt C -> chỉ giữ 1 dòng.
        # Ưu tiên dòng có dữ liệu nhập tay, rồi tới đơn đầu tiên (A).
        chuoi = set()
        if sum(id_cua(r) != main_id for r in ds) >= 2:
            if ke is None: ke = doc_don_len_lai(headers, records_url)
            sau = {id_cua(r): cac_don_sau(ke, id_cua(r)) for r in ds}
            dau = [a for a in sau if a != main_id and a not in sau[a] and all(b == a or b in sau[a] for b in sau)]
            if len(dau) == 1:
                chuoi = set(sau)
                ds.sort(key=lambda r: (id_cua(r) != main_id, so_nhap_tay(r) > 0, id_cua(r) == dau[0]), reverse=True)
        giu, trung = ds[0], ds[1:]

        # Dữ liệu nhập tay đang có ở dòng được giữ (mẹ + con), để so với dòng trùng
        da_co_o_giu = {}
        for rec in [giu["record_id"]] + giu["child_records"]:
            for col, t in gia_tri_nhap_tay(fields_theo_rec.get(rec), loai_cot).items():
                da_co_o_giu.setdefault(col, set()).add(t)

        bo_sung = {}
        so_xoa = 0
        for t in trung:
            for col in COMPANY_FIELDS:
                v_giu, v_t = extract_text(giu["fields"].get(col)), extract_text(t["fields"].get(col))
                if not v_giu and v_t and col not in bo_sung:
                    bo_sung[col] = chuan_mst(v_t) if col == "MST" else v_t

            id_dong = extract_text(t["fields"].get("ID"))
            if t["sub_count"] == 0:
                me_xoa.append(t["record_id"]); so_xoa += 1
                continue

            # Dòng trùng có con
            do_code_tao = id_dong == main_id or id_dong in chuoi
            cot_rieng = set()
            for rec in [t["record_id"]] + t["child_records"]:
                for col, val in gia_tri_nhap_tay(fields_theo_rec.get(rec), loai_cot).items():
                    if val not in da_co_o_giu.get(col, set()):
                        cot_rieng.add(col)

            if XOA_ME_TRUNG_CO_CON and do_code_tao and not cot_rieng:
                me_xoa.append(t["record_id"]); con_xoa += t["child_records"]; so_xoa += 1
            else:
                ly_do = ("2 đơn khác nhau cùng nối sang 1 đơn, xem có phải khách gộp đơn không" if not do_code_tao
                         else f"có dữ liệu nhập tay riêng ở cột: {', '.join(sorted(cot_rieng))}" if cot_rieng
                         else "đang tắt XOA_ME_TRUNG_CO_CON")
                can_kiem_tra.append(f"{main_id} (dòng ID {id_dong}, {t['sub_count']} con: {ly_do})")

        if bo_sung:
            cap_nhat.append({"record_id": giu["record_id"], "fields": bo_sung})
            for c in giu["child_records"]:
                cap_nhat.append({"record_id": c, "fields": bo_sung})
        print(f"   ID chốt {main_id}: giữ dòng ID {id_cua(giu)}, xóa {so_xoa} dòng mẹ trùng"
              + (f" (đơn làm lại nhiều lần: {', '.join(id_cua(t) for t in trung)})" if chuoi else ""))
    if can_kiem_tra:
        print("   !! Dòng mẹ trùng cần kiểm tra tay: " + "; ".join(can_kiem_tra))

    if cap_nhat: batch_execute_lark(headers, records_url, cap_nhat, action="update")
    if not XOA_ME_TRUNG:
        if me_xoa: print(f"   (Đang tắt xóa: chỉ báo {len(me_xoa)} dòng mẹ trùng, không xóa)")
        return 0
    # Xóa con trước, rồi mới xóa mẹ
    xoa_con = xoa_records(headers, records_url, con_xoa) if con_xoa else 0
    xoa_me = xoa_records(headers, records_url, me_xoa) if me_xoa else 0
    print(f"-> Xóa {xoa_me} dòng mẹ trùng, {xoa_con} dòng con của mẹ trùng")
    return xoa_me


def tai_don_pancake(start_ts, end_ts):
    """Tải trang 1 để biết tổng số trang, rồi tải các trang còn lại song song. Trả về list đơn theo thứ tự trang."""
    url = f"https://pos.pages.fm/api/v1/shops/{PANCAKE_SHOP_ID}/orders"

    def tai_trang(page):
        params = {"api_key": PANCAKE_API_KEY, "page_number": page, "page_size": PANCAKE_PAGE_SIZE,
                  "status": "-1", "updateStatus": "updated_at",
                  "startDateTime": start_ts, "endDateTime": end_ts}
        resp = request_with_retry("GET", url, params=params, timeout=120)
        if resp is None:
            print(f"    !! Bỏ qua trang {page} sau {MAX_RETRIES} lần lỗi")
            _loi_tai["pancake"] = True
            return {}
        return resp.json() or {}

    trang_1 = tai_trang(1)
    tong_trang = min(int(trang_1.get("total_pages") or 1), MAX_PANCAKE_PAGES)
    orders = list(trang_1.get("data") or [])
    if tong_trang > 1:
        with ThreadPoolExecutor(max_workers=SO_LUONG_SONG_SONG) as ex:
            for body in ex.map(tai_trang, range(2, tong_trang + 1)):
                orders.extend(body.get("data") or [])
    print(f"-> Tải {len(orders)} đơn ({tong_trang} trang)")
    return orders


def main():
    t0 = time.time()
    thieu = [k for k, v in {"PANCAKE_API_KEY": PANCAKE_API_KEY, "PANCAKE_SHOP_ID": PANCAKE_SHOP_ID,
                            "LARK_APP_ID": LARK_APP_ID, "LARK_APP_SECRET": LARK_APP_SECRET,
                            "LARK_BASE_APP_TOKEN": LARK_APP_TOKEN}.items() if not v]
    if thieu:
        raise SystemExit(f"🛑 Thiếu biến môi trường: {', '.join(thieu)} (kiểm tra secret và phần env trong file yml).")
    if CHAY_THU:
        print(f"=== CHẠY THỬ (bản {PHIEN_BAN}): không ghi gì vào Lark, log lưu ở file log_....txt ===")
        if not LARK_TABLE_CONG_TY: raise SystemExit("🛑 File .env chưa có LARK_TABLE_ID_CONG_TY (ID bảng Thông tin công ty).")
    lark_token = get_lark_token()
    if not lark_token:
        raise SystemExit("🛑 Lấy Lark token thất bại — kiểm tra LARK_APP_ID / LARK_APP_SECRET.")
    headers = {"Authorization": f"Bearer {lark_token}", "Content-Type": "application/json"}
    records_url = f"https://open.larksuite.com/open-apis/bitable/v1/apps/{LARK_APP_TOKEN}/tables/{LARK_TABLE_ID}/records"

    # XỬ LÝ TIMEZONE CHO GITHUB ACTIONS: Dùng timestamp tuyệt đối và giờ VN (UTC+7)
    end_ts = int(time.time())
    start_ts = end_ts - (UPDATED_WITHIN_DAYS * 24 * 3600)

    vn_time = datetime.now(timezone.utc) + timedelta(hours=7)
    today_str = vn_time.strftime("%Y/%m/%d")

    print(f"\n--- BƯỚC 1: TẢI ĐƠN PANCAKE (Cập nhật trong {UPDATED_WITHIN_DAYS} ngày qua) ---")

    don_pos = tai_don_pancake(start_ts, end_ts)

    # Đọc bảng Thông tin công ty SAU khi tải đơn. Khách vừa đổi MST -> tìm thêm đơn cũ của khách
    # (nhập MST không làm đơn đổi giờ cập nhật, nên đơn tạo lâu sẽ không nằm trong lần quét)
    dung_bang, ho_so, du_don, id_tim_them = bool(LARK_TABLE_CONG_TY), None, set(), set()
    if dung_bang:
        ho_so = tai_ho_so_cong_ty(headers)
        vua_doi = [ma for ma, ds in (ho_so or {}).items() if any(can_tim_don_cu(h["sua"], end_ts * 1000) for h in ds)]
        da_tai = {str(o.get("system_id")) for o in don_pos}
        if vua_doi:
            ds, du_don = tim_don_cu(vua_doi, end_ts)
            for o in ds:
                if str(o.get("system_id")) in da_tai: continue
                da_tai.add(str(o.get("system_id"))); id_tim_them.add(str(o.get("system_id"))); don_pos.append(o)
        if vua_doi: print(f"   thêm {len(id_tim_them)} đơn cũ nằm ngoài lần quét")

    id_doanh_thu_thap = set()
    def doc_don(ds):
        ra = []
        for order in ds:
            # LỌC THẺ: chỉ lấy đơn có "VAT cá nhân" hoặc "VAT công ty"
            tags = order.get("tags") or []
            tag_names = {normalize_tag(t.get("name")) for t in tags if isinstance(t, dict)}
            has_vat = bool(tag_names & VAT_TAGS)
            has_khac_phuc = TAG_KHAC_PHUC in tag_names

            if not has_vat: continue

            # CHỈ "VAT cá nhân" (không có "VAT công ty") -> không xuất thông tin công ty
            chi_ca_nhan = (TAG_VAT_CA_NHAN in tag_names) and (TAG_VAT_CONG_TY not in tag_names)

            system_id = str(order.get("system_id") or "").strip()
            if not system_id: continue

            items = order.get("items") or []
            total_qty = sum(int(it.get("quantity") or 0) for it in items)
            if DUNG_HANG_HOA and doc_so(order.get("total_price")) < DOANH_THU_TOI_THIEU: id_doanh_thu_thap.add(system_id)
            if total_qty <= 0: continue

            customer = order.get("customer") or {}
            shipping = order.get("shipping_address") or {}
            company = customer.get("company_info") or {}

            phones = customer.get("phone_numbers") or []
            cust_phone = phones[0] if phones else ""
            ship_phone = shipping.get("phone_number") or ""
            comp_phone = company.get("company_phone") if company else ""

            customer_phone = str(ship_phone).strip() if str(ship_phone).strip() else str(cust_phone).strip()
            company_phone = "" if chi_ca_nhan else str(comp_phone or "").strip()

            if not customer_phone and not company_phone: continue

            cust_emails = customer.get("emails") or []
            order_email = order.get("bill_email") or (cust_emails[0] if cust_emails else "")

            desired_fields = {
                "Tên người mua": shipping.get("full_name") or customer.get("name") or "",
                "CCCD": customer.get("identity_code") or "",
            }

            # Đơn chỉ "VAT cá nhân": bỏ qua company_info của POS dù khách có lưu thông tin công ty
            pos_has_company = bool(company and company.get("company_name")) and not chi_ca_nhan
            # Dùng khi chưa có công ty chắc chắn cho đơn: để trống MST / Tên đơn vị, lấy thông tin giao hàng
            khong_cong_ty = {"MST": "", "Tên đơn vị": "", "Địa chỉ": shipping.get("full_address") or "",
                             "SĐT": customer_phone or company_phone, "Email nhận hóa đơn": order_email or ""}
            ghi_chu = " ".join(str(order.get(k) or "") for k in ("note", "note_print"))
            tim_mst = re.search(r"(?:MST|mã số thuế)\s*[:：]?\s*(\d(?:[ .]?\d){9,12}(?:-\d{3})?)(?!\d)", ghi_chu, re.I)

            if pos_has_company:
                desired_fields["MST"] = chuan_mst(company.get("company_tax_id"))
                desired_fields["Tên đơn vị"] = company.get("company_name") or ""
                desired_fields["Địa chỉ"] = company.get("company_address") or ""
                desired_fields["SĐT"] = company_phone if company_phone else customer_phone
                desired_fields["Email nhận hóa đơn"] = company.get("company_email") or order_email or ""
            else:
                desired_fields["Địa chỉ"] = shipping.get("full_address") or ""
                desired_fields["SĐT"] = customer_phone if customer_phone else company_phone
                desired_fields["MST"] = ""
                desired_fields["Tên đơn vị"] = ""
                desired_fields["Email nhận hóa đơn"] = order_email or ""

            for f in (desired_fields, khong_cong_ty):
                for c, v in f.items():
                    if str(v).strip().lower() in CHU_RAC: f[c] = ""

            ra.append({
                "system_id": system_id,
                "fields": desired_fields,
                "has_khac_phuc": has_khac_phuc,
                "has_company": pos_has_company,
                "chi_ca_nhan": chi_ca_nhan,
                "khong_cong_ty": khong_cong_ty,
                "ma_khach": [str(m) for m in (customer.get("id"), customer.get("customer_id"), order.get("customer_id")) if m],
                "tao": doc_gio_pos(order.get("inserted_at")),
                "gan_the": gio_gan_the(order),
                "sdt_khach": {so_dt(p) for p in phones if p}, "sdt_don": customer_phone, "sdt_ct": so_dt(comp_phone),
                "mat_hang": ma_mat_hang(order),
                "da_huy": str(order.get("status")) in ("6", "7"),
                "mst_ghi_chu": re.sub(r"[ .]", "", tim_mst.group(1)) if tim_mst else ""
            })
        return ra

    all_valid_orders = doc_don(don_pos)
    all_valid_orders.reverse()
    pancake_data_map = {item["system_id"]: item for item in all_valid_orders}
    system_ids_to_fetch = list(pancake_data_map.keys())

    print(f"-> Đã gom được {len(all_valid_orders)} đơn đạt chuẩn từ Pancake. ({time.time() - t0:.0f} giây)")

    now_ms = int(time.time() * 1000)

    def ap_dung_cong_ty(don, lark_mst="", lark_cb=""):
        """Trả về (đơn đã thay cụm công ty, kiểu, cảnh báo)."""
        if not dung_bang or don["chi_ca_nhan"]: return don, "pos", ""
        kieu, h, cb = chon_cong_ty(don, lark_mst, now_ms, lark_cb) if doc_duoc_bang else ("cho", None, "")
        if kieu == "pos": return don, kieu, cb
        if cb: cb = DAU + cb + CUOI
        elif lark_cb and not lark_cb.startswith(DAU): cb = lark_cb
        if CHAY_THU or cb:
            print(f"   [GHÉP] Đơn {don['system_id']} (tạo {gio_vn(don['tao'])}, gắn thẻ {gio_vn(don['gan_the'])}, MST trên bảng: {an(lark_mst) or 'trống'}) -> {kieu}"
                  + (f": {an(h['mst'])} {an(h['ten'])} ({'nhập ' + gio_vn(h['tao']) if h['tao'] else 'có sẵn trên POS'})" if h else "") + (f" | {an(cb)}" if cb else ""))
        don = {**don, "has_company": h is not None,
               "fields": {**don["fields"], **(h["fields"] if h else don["khong_cong_ty"])}}
        # Công ty không có SĐT riêng (hồ sơ đang lưu SĐT của khách) -> dùng SĐT trên đơn, như trước giờ
        # (trừ khi ô SĐT công ty trên POS đang ghi đúng số đó)
        sdt_h = so_dt(h["fields"]["SĐT"]) if h else ""
        if h and don["sdt_don"] and (not sdt_h or (sdt_h in don["sdt_khach"] and sdt_h != don["sdt_ct"])):
            don["fields"]["SĐT"] = don["sdt_don"]
        return don, kieu, cb

    cac_cot = lay_loai_cot(headers, records_url)
    ghi_ngay_dien = cac_cot.get("Ngày điền xuất VAT") not in LOAI_COT_TU_DONG   # cột loại "Ngày tạo" thì Lark tự điền
    cot_thuong = {c for c, loai in cac_cot.items() if loai not in LOAI_COT_TU_DONG}
    code_dien_hang = DUNG_HANG_HOA and all(c in cot_thuong for c in COT_HANG_HOA)
    print("-> Hàng hóa: " + ("code tự điền từ POS." if code_dien_hang else "đang dùng công thức trên Lark."))
    co_cot_kiem_tra = dung_bang and COL_KIEM_TRA in cac_cot
    if dung_bang and not co_cot_kiem_tra: print(f"!! Bảng đơn chưa có cột '{COL_KIEM_TRA}', cảnh báo chỉ nằm trong log.")
    if dung_bang and COL_MA_KHACH in cac_cot:
        for o in all_valid_orders:
            if o["ma_khach"]: o["fields"][COL_MA_KHACH] = o["ma_khach"][0]

    print(f"\n--- BƯỚC 2: TRA CỨU ID LIÊN QUAN TRÊN LARK ---")
    matched_items = search_lark_records_by_ids(headers, records_url, system_ids_to_fetch)
    lark_roots, sys_id_to_root = build_records_map_from_items(matched_items)
    print(f"-> Tìm thấy {len(matched_items)} bản ghi có liên quan trên Lark. ({time.time() - t0:.0f} giây)")

    doc_duoc_bang = False
    if dung_bang:
        doc_duoc_bang = ho_so is not None and not _loi_tai["pancake"]
        da_khoa = {r["main_id"] for r in lark_roots
                   if extract_text(r["fields"].get("Trạng thái")) in TRANG_THAI_KHOA}
        if doc_duoc_bang:
            # Khách nhập MST mới mà đơn cũ trên bảng vẫn là MST khác -> xem hết đơn của khách rồi mới quyết định
            xet_lai = set()
            for o in all_valid_orders:
                ma = next((m for m in o["ma_khach"] if m in ho_so), None)
                if o["chi_ca_nhan"] or o["da_huy"] or not ma or ma in du_don or not o["tao"] or o["tao"] >= start_ts * 1000: continue
                f = (sys_id_to_root.get(o["system_id"]) or {}).get("fields") or {}
                cb = extract_text(f.get(COL_KIEM_TRA))
                if cb and not cb.startswith(DAU): continue                      # đã gõ ok
                moi = [h for h in ho_so[ma] if h["mst"] and h["tao"] >= o["tao"]]
                if moi and now_ms - max(h["sua"] for h in moi) < SO_NGAY_XET_LAI * MOT_NGAY_MS \
                        and not any(trung_mst(h["mst"], extract_text(f.get("MST"))) for h in moi): xet_lai.add(ma)
            them = []
            if xet_lai:
                ds, du2 = tim_don_cu(sorted(xet_lai), end_ts)
                da_co = {o["system_id"] for o in all_valid_orders}
                them = doc_don({str(o.get("system_id")): o for o in ds if str(o.get("system_id")) not in da_co}.values())
                du_don = set(du_don) | set(du2)
            gan_ho_so_vao_don(all_valid_orders + them, ho_so, start_ts * 1000, du_don, da_khoa)   # them: chỉ để biết thứ tự đơn, không ghi
            don_ct = [o for o in all_valid_orders if not o["chi_ca_nhan"]]
            print(f"-> Bảng công ty: {sum(map(len, ho_so.values()))} hồ sơ của {len(ho_so)} khách. "
                  f"{sum(1 for o in don_ct if o.get('ho_so'))}/{len(don_ct)} đơn công ty khớp mã khách.")
        else:
            print("!! Tải thiếu đơn hoặc không đọc được bảng công ty -> lần này không ghi thông tin công ty.")

    print("\n--- BƯỚC 3: PHÂN LOẠI & CẬP NHẬT/TẠO MỚI ---")
    moms_to_create = []
    records_to_update = []
    trang_thai = {it.get("record_id"): extract_text((it.get("fields") or {}).get("Trạng thái")) for it in matched_items}
    so_xoa_cong_ty = 0
    so_dien_lai_mst = 0

    for lark_record in lark_roots:
        main_id = lark_record.get("main_id")
        if main_id in pancake_data_map:
            lark_fields = lark_record["fields"]
            if dung_bang and trang_thai.get(lark_record["record_id"], "") in TRANG_THAI_KHOA: continue
            pos_order, kieu, canh_bao = ap_dung_cong_ty(pancake_data_map[main_id],
                                                        chuan_mst(extract_text(lark_fields.get("MST"))),
                                                        chu(lark_fields.get(COL_KIEM_TRA)))
            fields_to_apply = pos_order["fields"]
            chi_ca_nhan = pos_order["chi_ca_nhan"]

            # Trên Lark đã có thông tin công ty (thường là tự điền tay)?
            lark_has_company = bool(extract_text(lark_fields.get("MST")) or extract_text(lark_fields.get("Tên đơn vị")))

            # POS đang trả về công ty KHÁC với công ty đã điền trên Lark (khách đặt tiếp cho công ty thứ 2)
            # -> bỏ qua cả cụm công ty, giữ nguyên dữ liệu đơn này
            ly_do_cung = ly_do_cung_cong_ty(lark_fields, fields_to_apply) if pos_order["has_company"] else ""
            if kieu == "chac": ly_do_cung = ly_do_cung or "ghep_theo_gio"
            bo_qua_cong_ty = pos_order["has_company"] and not ly_do_cung
            # Gắn công ty mới vào đơn -> ghi cả ô trống, để không sót địa chỉ / email của công ty cũ hoặc địa chỉ giao hàng
            ten_l, ten_p = bo_dau(extract_text(lark_fields.get("Tên đơn vị"))), bo_dau(fields_to_apply.get("Tên đơn vị"))
            doi_cong_ty = kieu in ("chac", "ke_thua") and not bo_qua_cong_ty and (
                not trung_mst(extract_text(lark_fields.get("MST")), fields_to_apply.get("MST"))
                or bool(ten_l and ten_p and SequenceMatcher(None, ten_l, ten_p).ratio() < NGUONG_TEN_GIONG))
            if bo_qua_cong_ty:
                print(f"   [GIỮ NGUYÊN] Đơn {main_id}: POS đang là công ty khác "
                      f"(POS: {an(fields_to_apply.get('MST'))} / Lark: {an(extract_text(lark_fields.get('MST')))}), không ghi đè.")

            dien_lai_mst = (pos_order["has_company"] and lark_has_company and not bo_qua_cong_ty
                            and not chuan_mst(extract_text(lark_fields.get("MST"))) and bool(fields_to_apply.get("MST")))
            update_payload = {}
            for key, val in fields_to_apply.items():
                if bo_qua_cong_ty and key in COMPANY_FIELDS: continue
                new_val = str(val or "").strip()

                # 0. Đơn chỉ "VAT cá nhân" mà Lark đang có thông tin công ty -> xóa cụm công ty:
                #    MST / Tên đơn vị về trống; Địa chỉ / SĐT / Email thay bằng thông tin cá nhân (kể cả trống)
                if chi_ca_nhan and lark_has_company and key in COMPANY_FIELDS:
                    current_val = extract_text(lark_fields.get(key))
                    if str(current_val) != new_val:
                        update_payload[key] = new_val
                    continue

                # 1. Không ghi ô trống đè lên dữ liệu trên Lark (trừ khi gắn công ty mới vào đơn)
                if (not new_val and not (doi_cong_ty and key in COMPANY_FIELDS)
                        and extract_text(lark_fields.get(key)).lower() not in CHU_RAC): continue

                # 2. POS không có thông tin công ty nhưng Lark đã có -> giữ nguyên cụm thông tin công ty trên Lark
                #    (chỉ áp dụng cho đơn "VAT công ty"; đơn chỉ "VAT cá nhân" đã được xử lý ở mục 0)
                if not pos_order["has_company"] and lark_has_company and key in COMPANY_FIELDS: continue

                current_val = extract_text(lark_fields.get(key))
                if str(current_val) != new_val:
                    update_payload[key] = new_val

            if chi_ca_nhan and lark_has_company and update_payload:
                so_xoa_cong_ty += 1
            if dien_lai_mst and update_payload.get("MST"):
                so_dien_lai_mst += 1
                ly_do_txt = {"giong_ten": f"tên giống POS khi bỏ dấu ('{an(fields_to_apply.get('Tên đơn vị'))}')",
                             "lark_thieu_mst": "tên khác POS nhưng Lark chưa có MST"}.get(ly_do_cung, ly_do_cung)
                print(f"   [ĐIỀN LẠI MST] Đơn {main_id}: Lark có tên đơn vị "
                      f"'{an(extract_text(lark_fields.get('Tên đơn vị')))}' nhưng chưa có MST -> điền MST {an(update_payload['MST'])} "
                      f"và cập nhật lại thông tin công ty từ POS. Lý do coi là cùng công ty: {ly_do_txt}.")

            # 3. MST sale tự điền trên Lark có khoảng trắng -> làm sạch
            mst_lark = extract_text(lark_fields.get("MST"))
            if "MST" not in update_payload and mst_lark and mst_lark != chuan_mst(mst_lark):
                update_payload["MST"] = chuan_mst(mst_lark)

            # 4. Cột "Cần kiểm tra": ghi khi có cảnh báo, xóa khi đã rõ
            if co_cot_kiem_tra and kieu not in ("pos", "cho") or (co_cot_kiem_tra and pos_order["chi_ca_nhan"]):
                if chu(lark_fields.get(COL_KIEM_TRA)) != canh_bao: update_payload[COL_KIEM_TRA] = canh_bao

            if update_payload:
                records_to_update.append({"record_id": lark_record["record_id"], "fields": update_payload})
                for child_id in lark_record.get("child_records", []):
                    if dung_bang and trang_thai.get(child_id, "") in TRANG_THAI_KHOA: continue
                    records_to_update.append({"record_id": child_id, "fields": update_payload})
                lark_record["fields"].update(update_payload)

    for order_data in all_valid_orders:
        system_id = order_data["system_id"]
        desired_fields = order_data["fields"]
        has_khac_phuc = order_data["has_khac_phuc"]

        if system_id not in sys_id_to_root and system_id not in id_tim_them and system_id not in id_doanh_thu_thap:   # đơn cũ tìm thêm: chỉ sửa, không tạo dòng
            if has_khac_phuc: continue
            else:
                don, kieu, canh_bao = ap_dung_cong_ty(order_data)
                desired_fields = {**don["fields"], **({COL_KIEM_TRA: canh_bao} if co_cot_kiem_tra else {})}
                desired_fields = {k: v for k, v in desired_fields.items() if str(v or "").strip()}
                desired_fields["ID"] = system_id
                if ghi_ngay_dien: desired_fields["Ngày điền xuất VAT"] = today_str
                moms_to_create.append({"fields": desired_fields})
                sys_id_to_root[system_id] = True

    moms_to_create = bo_don_da_co_dong(headers, records_url, moms_to_create, matched_items)
    print(f"-> Chuẩn bị cập nhật {len(records_to_update)} dòng và tạo mới {len(moms_to_create)} đơn mẹ...")
    if so_xoa_cong_ty:
        print(f"-> Trong đó {so_xoa_cong_ty} đơn mẹ chỉ có thẻ VAT cá nhân sẽ bị xóa thông tin công ty.")
    if so_dien_lai_mst:
        print(f"-> Điền lại MST / thông tin công ty cho {so_dien_lai_mst} đơn mẹ (Lark có tên đơn vị nhưng chưa có MST).")
    updated_count = batch_execute_lark(headers, records_url, records_to_update, action="update") if records_to_update else 0
    added_moms_count = batch_execute_lark(headers, records_url, moms_to_create, action="create") if moms_to_create else 0
    print(f"   ({time.time() - t0:.0f} giây)")

    print("\n--- BƯỚC 4: KIỂM TRA & TẠO BẢN GHI CON THIẾU ---")
    # Không tìm lại toàn bộ: dữ liệu bước 2 đã có (đã cập nhật trong bộ nhớ ở bước 3).
    # Chỉ tìm lại các đơn mẹ vừa tạo, để Lark tính xong cột "Số hàng hóa" cho chúng.
    fresh_items = list(matched_items)
    if moms_to_create:
        id_me_moi = [m["fields"]["ID"] for m in moms_to_create]
        da_co = {it.get("record_id") for it in fresh_items}
        for it in search_lark_records_by_ids(headers, records_url, id_me_moi):
            if it.get("record_id") not in da_co:
                da_co.add(it.get("record_id"))
                fresh_items.append(it)
    fresh_lark_roots, _ = build_records_map_from_items(fresh_items)

    seen_rec_ids = set()
    subs_to_create = []
    sua_hang, xoa_du = [], []
    don_theo_id = {str(o.get("system_id")): o for o in don_pos}
    theo_rec = {it.get("record_id"): it.get("fields") or {} for it in fresh_items}

    def lay_don(ma):
        if ma and ma not in don_theo_id: don_theo_id[ma] = tim_don_pos(ma)
        return don_theo_id.get(ma)

    def dinh_dang(fields):
        """Chỉ giữ cột ghi được; cột số ghi số, cột chữ ghi chữ."""
        return {c: (float(v) if cac_cot[c] == 2 else str(int(v) if isinstance(v, float) and v % 1 == 0 else v))
                for c, v in fields.items() if c in cot_thuong}

    def can_sua(rid, moi):
        cu = theo_rec.get(rid) or {}
        khac = {c: v for c, v in dinh_dang(moi).items()
                if (doc_so(cu.get(c)) != v or not extract_text(cu.get(c)) if isinstance(v, float) else extract_text(cu.get(c)) != v.strip())}
        if khac: sua_hang.append({"record_id": rid, "fields": khac})

    # Dòng mẹ trùng ID chốt: chỉ tạo con cho dòng chính, dòng trùng để bước 5 xử lý
    nhom_me = {}
    for r in fresh_lark_roots:
        if r.get("main_id"): nhom_me.setdefault(r["main_id"], []).append(r)
    me_trung = {t["record_id"] for k, ds in nhom_me.items() if len(ds) > 1 for t in chon_me_chinh(ds, k)[1:]}

    for parent_info in fresh_lark_roots:
        rec_id = parent_info["record_id"]
        if rec_id in seen_rec_ids or rec_id in me_trung: continue
        seen_rec_ids.add(rec_id)

        old_fields = parent_info["fields"]
        hang_them = []
        if code_dien_hang:
            id_cu = extract_text(old_fields.get("ID"))
            id_chot = extract_text(old_fields.get("ID chốt")) or extract_text(old_fields.get("ID mới")) or id_cu
            don_cu = lay_don(id_cu)
            don_moi = lay_don(id_chot) if id_chot != id_cu else None
            don_chot = don_moi or don_cu
            don_hang = chon_don_lay_hang(don_cu, don_moi)
            if not don_hang or (id_chot != id_cu and not don_moi): continue    # chưa đọc đủ đơn -> lần sau làm
            hang, mau = hang_cua_don(don_hang)
            giam = doc_so(don_chot.get("total_discount"))
            if giam > 0: hang[("Sản phẩm tặng", -giam)] = 1.0
            if not hang: continue                                             # đơn không còn hàng tính tiền -> giữ nguyên
            tt_cu, tt_moi = ten_trang_thai(don_cu), ten_trang_thai(don_moi)
            chung = {"Sản phẩm": ";\n".join(mau), "Giảm giá": giam}
            if tt_cu: chung["Trạng thái cũ"] = tt_cu
            if tt_moi or not don_moi: chung["Trạng thái mới"] = tt_moi
            tt = tt_cu if (tt_moi or tt_cu) == "Đã huỷ" else (tt_moi or tt_cu)
            if tt: chung["Trạng thái"] = tt
            con = sorted(parent_info["child_records"], key=lambda c: doc_so((theo_rec.get(c) or {}).get("STT")))
            gan, them, thua = xep_hang_vao_dong(hang, [(rec_id, old_fields)] + [(c, theo_rec.get(c) or {}) for c in con])
            gia_tri = lambda h: {"Hàng hóa": h[0], "Đơn giá thực tế": float(h[1]), "Số lượng thực tế": float(h[2]), **chung}
            for rid, h in gan.items(): can_sua(rid, gia_tri(h))
            for rid, f in thua:
                if any(extract_text(f.get(c)) for c in COT_NHAP_TAY_HANG):
                    ten = extract_text(f.get("Hàng hóa"))
                    if not ten.startswith("⚠"): ten = f"⚠ Đã bỏ khỏi đơn: {ten}"
                    can_sua(rid, {"Hàng hóa": ten, "Số lượng thực tế": 0.0})
                else: xoa_du.append(rid)
            hang_them = [dinh_dang(gia_tri(h)) for h in them]
        so_hang_hoa = get_number(old_fields.get("Số hàng hóa"))
        needed_subs = len(hang_them) if code_dien_hang else max(0, so_hang_hoa - 1) - parent_info["sub_count"]

        if needed_subs > 0:
            safe_sub_fields = {COL_MUC_ME: [rec_id]}
            parent_id_value = extract_text(old_fields.get("ID")) or parent_info.get("main_id")
            if parent_id_value: safe_sub_fields["ID"] = parent_id_value
            for col in ["Tên người mua", "CCCD", "MST", "Tên đơn vị", "Địa chỉ", "SĐT", "Email nhận hóa đơn", "Ngày điền xuất VAT", COL_MA_KHACH]:
                val = extract_text(old_fields.get(col))
                if col == "MST": val = chuan_mst(val)
                if col == "Ngày điền xuất VAT" and not ghi_ngay_dien: continue
                if val: safe_sub_fields[col] = val
            for k in range(needed_subs):
                subs_to_create.append({"fields": {**safe_sub_fields, **(hang_them[k] if code_dien_hang else {})}})

    con_moi = []
    added_subs_count = batch_execute_lark(headers, records_url, subs_to_create, action="create",
                                          ket_qua=con_moi) if subs_to_create else 0
    if sua_hang: print(f"-> Sửa hàng hóa / trạng thái: {batch_execute_lark(headers, records_url, sua_hang, action='update')} dòng")
    if xoa_du:
        print(f"-> Xóa {xoa_records(headers, records_url, xoa_du)} dòng con thừa (đơn đã bớt hàng)")
        fresh_items = [it for it in fresh_items if it.get("record_id") not in set(xoa_du)]
    if not code_dien_hang:
        da_xoa = set(xoa_con_thua(headers, records_url, fresh_items, fresh_lark_roots, cac_cot, me_trung))
        fresh_items = [it for it in fresh_items if it.get("record_id") not in da_xoa]
    fresh_items += con_moi   # dòng con vừa tạo -> đưa vào để bước 5 tính đúng số con

    print(f"-> Thêm con: {added_subs_count} ({time.time() - t0:.0f} giây)")

    if DON_TOAN_BANG:
        xoa_me = don_dep_toan_bang(headers, records_url)
    else:
        xoa_me = don_dep_toan_bang(headers, records_url, items=fresh_items)
    print(f"\n✅ HOÀN TẤT TOÀN BỘ sau {time.time() - t0:.0f} giây! Thêm mẹ: {added_moms_count} | Cập nhật dòng: {updated_count} "
          f"| Thêm con: {added_subs_count} | Xóa mẹ trùng: {xoa_me}.")


if __name__ == "__main__":
    main()