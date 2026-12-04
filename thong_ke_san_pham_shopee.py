"""
THỐNG KÊ SỐ KHÁCH VÀO CHAT SHOPEE TỪ TỪNG SẢN PHẨM, THEO NGÀY -> TỰ ĐIỀN VÀO BẢNG LARK (chạy bằng GitHub Actions)

Khi khách bấm "Chat" từ trang sản phẩm Shopee, hội thoại có 1 tin của KHÁCH dạng thẻ sản phẩm
(rich_message.type = shopee_product). Script quét hội thoại của từng shop trong PAGE_IDS, gom các thẻ sản phẩm do khách gửi và đếm theo
(ngày, sản phẩm): Số khách vào từ sản phẩm = số KHÁCH khác nhau gửi thẻ sản phẩm đó trong ngày (1 khách gửi nhiều lần
cùng sản phẩm trong ngày chỉ tính 1; thẻ do shop gửi không tính).

Bảng Lark (LARK_TABLE_ID): Ngày | Tên shop | ID SP | Tên SP | Link SP Shopee | Số khách vào từ sản phẩm
  - Mỗi (ngày, shop, ID SP) chưa có dòng -> TẠO dòng mới và điền ngày
  - Đã có dòng -> chỉ cập nhật khi số liệu thay đổi

Khoảng ngày quét: không chỉ định gì thì chỉ chạy dữ liệu của HÔM NAY (chạy nhiều lần trong ngày thì số liệu hôm nay được cập nhật dần).
Chạy bù / chạy lại ngày khác: biến RUN_DATE_FROM / RUN_DATE_TO (dd/mm/yyyy), hoặc truyền tham số. Chỉ có FROM = chạy đến ngày hiện tại.

Chạy local:   python thong_ke_san_pham_shopee.py                       (chỉ hôm nay)
              python thong_ke_san_pham_shopee.py 2026-11-20             (từ 20/11 đến hôm nay)
              python thong_ke_san_pham_shopee.py 2026-11-20 2026-11-25  (từ 20/11 đến 25/11)
              python thong_ke_san_pham_shopee.py --excel                (CHỈ xuất file Excel xem thử, không đụng Lark; không chỉ định ngày = hôm nay)
Secrets / biến môi trường (file .env khi chạy local): LARK_APP_ID, LARK_APP_SECRET, PAGES_CONFIG_CSV_B64
Cần: pip install requests openpyxl (openpyxl chỉ cần cho --excel)
"""
import os
import io
import re
import csv
import sys
import time
import base64
import datetime
import requests
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ================== CẤU HÌNH ==================
# Các shop Shopee cần quét (page_id trong pages_config_full.csv / PAGES_CONFIG_CSV_B64). Mỗi shop tổng hợp riêng.
# Tên shop điền vào Lark lấy từ 2 cột platform + channel của file cấu hình, dạng "Shopee / Deme Uniform".
PAGE_IDS = ["spo_1286163093", "spo_1887689808"]
MAX_LUOT = 1000                     # tối đa số lần gọi danh sách hội thoại (60 hội thoại / lần)
MAX_LAN_TAI_TIN = 30                # tối đa số lần tải thêm tin cũ / hội thoại (20 tin / lần)
SO_LUONG_TAI_TIN = 6                # số hội thoại tải tin nhắn cùng lúc (giảm nếu hay bị lỗi "không kết nối được")

# Bảng Lark. Token bảng + table id ghi thẳng ở đây; có thể ghi đè bằng biến môi trường nếu cần.
# (KHÔNG dùng biến LARK_BASE_APP_TOKEN vì secret đó là của base khác.)
LARK_BASE_TOKEN = os.getenv("LARK_BASE_TOKEN_SAN_PHAM", "").strip() or "SnylbR7MDaYc0assNp6lZJMfggf"
LARK_TABLE_ID = os.getenv("LARK_TABLE_ID_SAN_PHAM", "").strip() or "tblKASANVEzRqxc1"
FIELD_DATE = "Ngày"                              # cột Ngày (Date)
FIELD_SHOP = "Kênh"                         # cột Tên shop (Single option): "Nền tảng / Tên shop"
FIELD_ID = "ID SP"                               # cột ID SP (Text)
FIELD_TEN = "Tên SP"                             # cột Tên SP (Text)
FIELD_SO_KHACH = "Số khách vào từ sản phẩm"      # cột Số khách vào từ sản phẩm (Number)
FIELD_LINK = "Link SP Shopee"                    # cột Link SP Shopee (kiểu URL / Liên kết)
# ==============================================

LARK_APP_ID = ""
LARK_APP_SECRET = ""
VN_TZ = datetime.timezone(datetime.timedelta(hours=7))
API_V1 = "https://pages.fm/api/public_api/v1/pages"
API_V2 = "https://pages.fm/api/public_api/v2/pages"
LARK_URL = f"https://open.larksuite.com/open-apis/bitable/v1/apps/{LARK_BASE_TOKEN}/tables/{LARK_TABLE_ID}/records"
SESSION = requests.Session()


def log(*a):
    print(*a, flush=True)


def doc_env(path=".env"):
    """Chạy local: đọc file .env. Biến đã có sẵn (GitHub Secrets) không bị ghi đè."""
    for folder in (BASE_DIR, os.getcwd()):
        fp = os.path.join(folder, path)
        if os.path.isfile(fp):
            with open(fp, encoding="utf-8-sig") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip().strip('"').strip("'")
                        if k and not os.environ.get(k):
                            os.environ[k] = v
            return


def lay_token(page_id):
    """(token, tên shop "Nền tảng / Tên shop") của page_id: ưu tiên file pages_config_full.csv (cùng thư mục code), không có thì dùng PAGES_CONFIG_CSV_B64."""
    fp = os.path.join(BASE_DIR, "pages_config_full.csv")
    b64 = os.getenv("PAGES_CONFIG_CSV_B64", "").strip()
    if os.path.exists(fp):
        with open(fp, encoding="utf-8-sig", newline="") as f:
            text = f.read()
    elif b64:
        text = base64.b64decode(b64).decode("utf-8-sig")
    else:
        raise SystemExit("!! Không có file pages_config_full.csv và cũng không có secret PAGES_CONFIG_CSV_B64")
    for r in csv.DictReader(io.StringIO(text)):
        if (r.get("page_id") or "").strip() == page_id and (r.get("access_token") or "").strip():
            ten_shop = f"{(r.get('platform') or '').strip().capitalize()} / {(r.get('channel') or '').strip()}"
            return r["access_token"].strip(), ten_shop
    raise SystemExit(f"!! Không tìm thấy token của page_id {page_id} trong cấu hình kênh")


def to_dt(s):
    """Thời gian Pancake (chuỗi ISO không múi giờ = UTC) -> giờ Việt Nam."""
    try:
        return datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).astimezone(VN_TZ)
    except Exception:
        return None


def get_raw(url, params):
    """(HTTP status, json hoặc text). Thử lại khi lỗi mạng / 429 / 5xx."""
    last = (0, "không kết nối được")
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                try:
                    return 200, r.json()
                except ValueError:
                    return 200, r.text[:300]
            if r.status_code in (400, 401, 403, 404, 405):
                return r.status_code, r.text[:300]
            last = (r.status_code, r.text[:300])
        except requests.exceptions.RequestException as e:
            last = (0, type(e).__name__)
        time.sleep(2 * (attempt + 1))
    return last


# ---------------- PANCAKE: LẤY THẺ SẢN PHẨM ----------------
def lay_ds_hoi_thoai(page_id, token, day_start):
    """Tất cả hội thoại có cập nhật từ day_start đến nay (hội thoại có tin trong khoảng chắc chắn nằm trong nhóm này)."""
    ket_qua, da_xem, last_id, xong = [], set(), None, False
    for luot in range(MAX_LUOT):
        params = {"page_access_token": token}
        if last_id:
            params["last_conversation_id"] = last_id
        st, data = get_raw(f"{API_V2}/{page_id}/conversations", params)
        if st != 200 or not isinstance(data, dict):
            raise SystemExit(f"!! Lỗi lấy danh sách hội thoại: HTTP {st} {str(data)[:150]}")
        moi = [c for c in data.get("conversations") or [] if c.get("id") not in da_xem]
        if not moi:
            break
        for c in moi:
            da_xem.add(c.get("id"))
            cn = to_dt(c.get("updated_at"))
            if cn and cn < day_start:
                xong = True
                continue
            ket_qua.append(c)
        if (luot + 1) % 10 == 0:
            log(f"    ... đã duyệt {len(da_xem)} hội thoại, {len(ket_qua)} hội thoại cần lấy tin nhắn")
        if xong:
            break
        last_id = moi[-1].get("id")
        time.sleep(0.1)
    else:
        raise SystemExit(f"!! Chạm giới hạn MAX_LUOT={MAX_LUOT}, chưa quét hết hội thoại - dừng để không ghi số liệu thiếu")
    return ket_qua


def cac_tin_nhan(page_id, token, conv_id, customer_id, day_start):
    """Tải tin từ mới tới cũ cho tới khi gặp tin cũ hơn day_start (hoặc hết tin). Trả về (list tin, lỗi)."""
    seen = {}
    for _ in range(MAX_LAN_TAI_TIN):
        params = {"page_access_token": token, "customer_id": customer_id}
        if seen:
            params["current_count"] = len(seen)
        st, data = get_raw(f"{API_V1}/{page_id}/conversations/{conv_id}/messages", params)
        if st != 200 or not isinstance(data, dict):
            return None, f"HTTP {st}"
        moi = 0
        for m in data.get("messages") or []:
            k = m.get("id") or f"{m.get('inserted_at')}|{m.get('message')}"
            if k not in seen:
                seen[k] = m
                moi += 1
        if moi == 0:
            break
        gio = [t for t in (to_dt(m.get("inserted_at")) for m in seen.values()) if t]
        if gio and min(gio) < day_start:
            break
    return list(seen.values()), None


def la_cua_shop(m, page_id):
    """Tin do shop / nhân viên gửi: from.id = page_id hoặc có admin_name / admin_id / uid."""
    f = m.get("from") or {}
    return bool(f.get("admin_name") or f.get("admin_id") or f.get("uid")
                or str(f.get("id")) == str(m.get("page_id") or page_id))


def the_san_pham_cua_khach(m, page_id):
    """(ID SP, tên SP, link SP) nếu tin là thẻ sản phẩm Shopee do KHÁCH gửi, ngược lại None."""
    rm = m.get("rich_message")
    if not isinstance(rm, dict) or rm.get("type") != "shopee_product" or la_cua_shop(m, page_id):
        return None
    sp_id = rm.get("shopee_product_id")
    if not sp_id:
        return None
    shop_id = rm.get("shopee_shop_id")
    link = f"https://shopee.vn/product/{shop_id}/{sp_id}" if shop_id else ""
    return str(sp_id), str(rm.get("name") or "").strip(), link


def xu_ly_hoi_thoai(c, page_id, token, day_start, day_end):
    """Trả về (list (ngày, ID SP, tên, link) khách gửi thẻ sản phẩm trong khoảng, lỗi)."""
    cust = next((x for x in (c.get("customers") or []) if isinstance(x, dict)), {})
    customer_id = c.get("customer_id") or cust.get("id")
    if not (c.get("id") and customer_id):
        return [], "thiếu customer_id"
    ds, err = cac_tin_nhan(page_id, token, c["id"], customer_id, day_start)
    if err:
        return [], err
    kq = []
    for m in ds:
        t = to_dt(m.get("inserted_at"))
        the = the_san_pham_cua_khach(m, page_id)
        if t and the and day_start <= t < day_end:
            kq.append((t.date(), *the))
    return kq, None


def thong_ke_san_pham(page_id, token, tu, den):
    """Trả về (list (ngày, ID SP, tên SP, link, số khách) đã sắp xếp, list lỗi)."""
    day_start = datetime.datetime.combine(tu, datetime.time(0, 0, 0), tzinfo=VN_TZ)
    day_end = datetime.datetime.combine(den, datetime.time(0, 0, 0), tzinfo=VN_TZ) + datetime.timedelta(days=1)

    log("1) Lấy danh sách hội thoại ...")
    convs = lay_ds_hoi_thoai(page_id, token, day_start)
    log(f"   -> {len(convs)} hội thoại có hoạt động từ {tu:%d/%m/%Y}\n")

    log("2) Tải tin nhắn, tìm thẻ sản phẩm do khách gửi ...")
    khach_theo = defaultdict(set)          # (ngày, ID SP) -> {khách}
    ten_theo = defaultdict(Counter)        # ID SP -> Counter(tên)
    link_theo = {}                         # ID SP -> link
    loi, xong, tong_the = [], 0, 0
    with ThreadPoolExecutor(max_workers=SO_LUONG_TAI_TIN) as pool:
        futs = {pool.submit(xu_ly_hoi_thoai, c, page_id, token, day_start, day_end): c for c in convs}
        for fut in as_completed(futs):
            c = futs[fut]
            try:
                the_ds, err = fut.result()
            except Exception as e:
                the_ds, err = [], f"{type(e).__name__}: {e}"
            if err:
                loi.append((c.get("id"), err))
            cust = next((x for x in (c.get("customers") or []) if isinstance(x, dict)), {})
            khach = c.get("customer_id") or cust.get("id") or c.get("id")
            for ngay, sp_id, ten, link in the_ds:
                khach_theo[(ngay, sp_id)].add(khach)
                if link:
                    link_theo[sp_id] = link
                ten_theo[sp_id][ten] += 1
                tong_the += 1
            xong += 1
            if xong % 200 == 0:
                log(f"    ... đã xử lý {xong}/{len(convs)} hội thoại, {tong_the} thẻ sản phẩm")
    log(f"   -> {tong_the} thẻ sản phẩm do khách gửi, {len(khach_theo)} dòng (ngày x sản phẩm)\n")

    rows = []
    for (ngay, sp_id), khach in khach_theo.items():
        ten = next((t for t, _ in ten_theo[sp_id].most_common() if t), "")   # tên xuất hiện nhiều nhất của sản phẩm
        rows.append((ngay, sp_id, ten, link_theo.get(sp_id, ""), len(khach)))
    rows.sort(key=lambda r: (r[0], -r[4], r[1]))
    return rows, loi


# ---------------- LARK ----------------
def lark_goi(method, url, **kw):
    """Gọi Lark, thử lại khi quá tải / lỗi mạng. Trả về dict JSON; lỗi thì trả {'code': -1, 'msg': ...}."""
    res = None
    for attempt in range(4):
        try:
            r = SESSION.request(method, url, timeout=60, **kw)
            res = r.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            res = {"code": -1, "msg": type(e).__name__}
            time.sleep(3 * (attempt + 1))
            continue
        if res.get("code") in (1254290, 1254291) or r.status_code == 429:      # quá tải
            time.sleep(2 * (attempt + 1))
            continue
        return res
    return res or {"code": -1, "msg": "không gọi được Lark"}


def lark_get_tenant_token():
    res = lark_goi("POST", "https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal",
                   json={"app_id": LARK_APP_ID, "app_secret": LARK_APP_SECRET})
    if res.get("code") != 0:
        raise SystemExit(f"!! Lấy tenant_access_token thất bại: {res}")
    return res["tenant_access_token"]


def _text(v):
    """Chữ từ giá trị ô Lark (text, số, single select, hoặc list)."""
    if isinstance(v, list):
        return " ".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in v).strip()
    if isinstance(v, dict):
        return str(v.get("text", "")).strip()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v if v is not None else "").strip()


def doc_link(v):
    """Ô Link (kiểu URL của Lark = {'link':..., 'text':...}; kiểu văn bản = chuỗi)."""
    if isinstance(v, dict):
        return str(v.get("link") or v.get("text") or "").strip()
    return _text(v)


def o_link(link):
    """Giá trị ghi vào cột Link SP Shopee (kiểu URL)."""
    return {"link": link, "text": link}


def doc_bang_lark(token):
    """Đọc toàn bộ bảng. Trả về {(dd/mm/yyyy, tên shop, ID SP): {'id': record_id, 'so_khach': số, 'ten': tên}}."""
    headers = {"Authorization": f"Bearer {token}"}
    index, page_token, tong = {}, None, 0
    while True:
        params = {"page_size": 500}
        if page_token:
            params["page_token"] = page_token
        res = lark_goi("GET", LARK_URL, headers=headers, params=params)
        if res.get("code") != 0:
            raise SystemExit(f"!! Lark đọc bảng lỗi: {res} → kiểm tra base token / table ID / quyền của app.")
        for item in res["data"].get("items") or []:
            tong += 1
            f = item.get("fields", {})
            raw = f.get(FIELD_DATE)
            if isinstance(raw, (int, float)):
                d_str = datetime.datetime.fromtimestamp(raw / 1000, tz=VN_TZ).strftime("%d/%m/%Y")
            else:
                d_str = _text(raw)
            sp_id = _text(f.get(FIELD_ID))
            shop = _text(f.get(FIELD_SHOP))
            if d_str and sp_id:
                try:
                    so = float(f.get(FIELD_SO_KHACH)) if f.get(FIELD_SO_KHACH) not in (None, "") else None
                except (TypeError, ValueError):
                    so = None
                index.setdefault((d_str, shop, sp_id), {"id": item["record_id"], "so_khach": so, "ten": _text(f.get(FIELD_TEN)),
                                                      "link": doc_link(f.get(FIELD_LINK)), "shop": shop})
        if not res["data"].get("has_more"):
            break
        page_token = res["data"].get("page_token")
    log(f"✅ Đã đọc {tong} dòng từ bảng Lark.\n")
    return index


def lark_batch(token, action, records):
    """action = 'batch_create' hoặc 'batch_update'. Trả về số dòng ghi thành công."""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    done = 0
    for i in range(0, len(records), 500):
        chunk = records[i:i + 500]
        res = lark_goi("POST", f"{LARK_URL}/{action}", headers=headers, json={"records": chunk})
        if res.get("code") == 0:
            done += len(chunk)
        else:
            log(f"   ❌ Lark {action} lỗi: code={res.get('code')} msg={res.get('msg')}")
    return done


# ---------------- NGÀY CẦN QUÉT ----------------
def doc_ngay(x):
    x = x.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.datetime.strptime(x, fmt).date()
        except ValueError:
            pass
    raise SystemExit(f"!! Ngày không hợp lệ: '{x}' (dùng dd/mm/yyyy hoặc YYYY-MM-DD)")


def lay_khoang_ngay(args):
    """Trả về (từ, đến, lý do). Không chỉ định gì -> chỉ chạy dữ liệu của HÔM NAY."""
    hom_nay = datetime.datetime.now(VN_TZ).date()
    tu_s = args[0] if args else os.getenv("RUN_DATE_FROM", "").strip()
    den_s = args[1] if len(args) > 1 else ("" if args else os.getenv("RUN_DATE_TO", "").strip())
    if tu_s or den_s:                                              # chỉ định tay
        tu = doc_ngay(tu_s) if tu_s else doc_ngay(den_s)
        den = doc_ngay(den_s) if den_s else hom_nay                # chỉ có ngày bắt đầu -> đến ngày hiện tại
        ly_do = "chỉ định"
    else:
        tu = den = hom_nay
        ly_do = "mặc định: hôm nay"
    if tu > den:
        raise SystemExit(f"!! Ngày bắt đầu {tu:%d/%m/%Y} sau ngày kết thúc {den:%d/%m/%Y}")
    return tu, den, ly_do


# ---------------- XUẤT EXCEL (xem thử) ----------------
def xuat_excel(filename, rows):
    header = [FIELD_DATE, FIELD_SHOP, FIELD_ID, FIELD_TEN, FIELD_LINK, FIELD_SO_KHACH]
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        fn = filename.rsplit(".", 1)[0] + ".csv"
        with open(fn, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows([(f"{r[0]:%d/%m/%Y}", r[5], r[1], r[2], r[3], r[4]) for r in rows])
        log(f"!! Chưa cài openpyxl (pip install openpyxl) nên xuất CSV: {fn}")
        return fn
    wb = Workbook()
    ws = wb.active
    ws.title = "Tổng hợp"
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    for ngay, sp_id, ten, link, so_khach, shop in rows:
        ws.append([f"{ngay:%d/%m/%Y}", shop, sp_id, ten, link, so_khach])
        for col in (1, 2, 3, 4, 5):                            # ngày / ID / tên luôn là chữ
            ws.cell(row=ws.max_row, column=col).data_type = "s"
    for col, w in zip("ABCDEF", (14, 26, 18, 70, 45, 26)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    wb.save(filename)
    return filename


# ---------------- MAIN ----------------
def main():
    global LARK_APP_ID, LARK_APP_SECRET
    doc_env()
    args = [a for a in sys.argv[1:] if a != "--excel"]
    che_do_excel = "--excel" in sys.argv[1:]
    LARK_APP_ID = os.getenv("LARK_APP_ID", "").strip()
    LARK_APP_SECRET = os.getenv("LARK_APP_SECRET", "").strip()
    if not che_do_excel and (not LARK_APP_ID or not LARK_APP_SECRET):
        raise SystemExit("🛑 Thiếu LARK_APP_ID / LARK_APP_SECRET trong biến môi trường (kiểm tra secret và phần env trong file yml).")

    shops = [(pid, *lay_token(pid)) for pid in PAGE_IDS]          # (page_id, token, tên shop)
    lark_token, index = None, {}
    if not che_do_excel:
        lark_token = lark_get_tenant_token()
        index = doc_bang_lark(lark_token)

    tu, den, ly_do = lay_khoang_ngay(args)
    log(f"🚀 {len(shops)} shop | quét thẻ sản phẩm khách gửi từ {tu:%d/%m/%Y} đến {den:%d/%m/%Y} ({ly_do})\n")
    rows, loi = [], []
    for pid, tk, ten_shop in shops:
        log(f"════ {ten_shop} ({pid}) ════")
        r_shop, l_shop = thong_ke_san_pham(pid, tk, tu, den)
        rows += [(*x, ten_shop) for x in r_shop]
        loi += [(f"{ten_shop} / {c}", e) for c, e in l_shop]
    rows.sort(key=lambda x: (x[0], x[5], -x[4], x[1]))

    if che_do_excel:
        fn = xuat_excel(os.path.join(BASE_DIR, f"thong_ke_san_pham_shopee_{tu:%Y%m%d}_{den:%Y%m%d}.xlsx"), rows)
        log(f"✅ {len(rows)} dòng | Lưu vào: {fn} (chưa ghi gì vào Lark)")
    else:
        # Có hội thoại lỗi -> số liệu có thể thiếu: chỉ cho phép TĂNG số liệu đã có, không giảm
        to_create, to_update = [], []
        for ngay, sp_id, ten, link, so_khach, shop in rows:
            d_str = f"{ngay:%d/%m/%Y}"
            rec = index.get((d_str, shop, sp_id)) or index.get((d_str, "", sp_id))     # dòng cũ chưa có tên shop -> bổ sung
            if rec is None:
                day_ms = int(datetime.datetime.combine(ngay, datetime.time(0, 0, 0), tzinfo=VN_TZ).timestamp() * 1000)
                fields = {FIELD_DATE: day_ms, FIELD_SHOP: shop, FIELD_ID: sp_id, FIELD_TEN: ten, FIELD_SO_KHACH: so_khach}
                if link:
                    fields[FIELD_LINK] = o_link(link)
                to_create.append({"fields": fields})
                continue
            doi = {}
            if rec["so_khach"] is None or (rec["so_khach"] != so_khach and not (loi and so_khach < rec["so_khach"])):
                doi[FIELD_SO_KHACH] = so_khach
            if rec["shop"] != shop:
                doi[FIELD_SHOP] = shop
            if ten and rec["ten"] != ten:
                doi[FIELD_TEN] = ten
            if link and rec["link"] != link:
                doi[FIELD_LINK] = o_link(link)
            if doi:
                to_update.append({"record_id": rec["id"], "fields": doi})
                log(f"   ✏️ {d_str} | {shop} | {sp_id}: " + ", ".join(
                    f"{k} → {v['link'] if k == FIELD_LINK else v}" for k, v in doi.items()))
        log(f"📝 Cần tạo mới {len(to_create)} dòng, cập nhật {len(to_update)} dòng ({len(rows)} dòng đã tính).")
        created = lark_batch(lark_token, "batch_create", to_create) if to_create else 0
        updated = lark_batch(lark_token, "batch_update", to_update) if to_update else 0
        fail_lark = (len(to_create) - created) + (len(to_update) - updated)
        log(f"🏁 Xong | 🆕 tạo {created} | ✅ cập nhật {updated} | ❌ {fail_lark} ghi Lark thất bại")
        if fail_lark:
            loi.append(("(ghi Lark)", f"{fail_lark} dòng không ghi được"))

    if loi:
        log(f"   !! {len(loi)} lỗi, số liệu có thể thiếu:")
        for cid, e in loi[:10]:
            log(f"      - {cid}: {e}")
        if len(loi) > 10:
            log(f"      ... và {len(loi) - 10} lỗi khác")
        sys.exit(1)               # để GitHub Actions đánh dấu run này là failed


if __name__ == "__main__":
    main()