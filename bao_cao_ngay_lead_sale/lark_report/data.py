# -*- coding: utf-8 -*-
"""data.py - đọc dữ liệu từ Lark Base (bitable)."""
import core
from core import *


def base_token():
    """Dùng chung token app với phần còn lại (cùng 1 app truy cập Base và tài liệu)."""
    return core.TOKEN


def lark_records(url, flt, fields, label):
    """Đọc bản ghi Bitable, chịu lỗi tạm của Lark (code 2200 Internal Error...): thử nhiều kiểu, mỗi kiểu thử lại có chờ.
    Bảng lớn: đọc trang 500 dòng, in tiến độ mỗi 10 trang. Nếu Lark từ chối filter thì tự đọc lại không filter."""
    tok = base_token()

    def fetch(page_size, use_filter, use_fields):
        items, pt, n = [], None, 0
        while True:
            p = {"page_size": page_size}
            if pt:
                p["page_token"] = pt
            if use_filter and flt:
                p["filter"] = flt
            if use_fields and fields:
                p["field_names"] = json.dumps(fields, ensure_ascii=False)
            try:
                r = requests.get(url, params=p, headers={"Authorization": f"Bearer {tok}"}, timeout=90).json()
            except (requests.exceptions.RequestException, ValueError) as e:
                return None, {"code": -1, "msg": type(e).__name__}
            if r.get("code") != 0:
                return None, r
            d = r["data"]
            items += d.get("items") or []
            n += 1
            if n % 10 == 0:
                print(f"      ... {label}: đã đọc {len(items):,} dòng ({n} trang)", flush=True)
            if not d.get("has_more"):
                return items, None
            pt = d["page_token"]
            time.sleep(0.1)

    # trang nhỏ dần (bảng nhiều cột công thức/tra cứu dễ lỗi 2200 khi trang lớn), rồi bỏ filter / bỏ field_names
    tries = [(500, True, True), (200, True, True), (100, True, True), (50, True, True), (20, True, True), (10, True, True),
             (200, False, True), (50, False, True), (10, False, True), (5, False, False)]
    err, skip_filter = None, False
    for size, uf, ufd in tries:
        if uf and skip_filter and flt:
            continue
        for lan in range(2):
            items, err = fetch(size, uf, ufd)
            if items is not None:
                return [{norm(k): v for k, v in it["fields"].items()} for it in items]
            print(f"   (đọc {label} lỗi code={err.get('code')} msg={err.get('msg')}; trang={size}, filter={uf}, lần {lan + 1}/2)")
            if uf and flt and "filter" in str(err.get("msg", "")).lower():
                print("   -> Lark không nhận filter này, đọc lại không filter (chậm hơn nếu bảng lớn)")
                skip_filter = True
                break
            time.sleep(4 * (lan + 1))
    print(f"[LỖI] Đọc {label}: code={err.get('code')} msg={err.get('msg')}")
    print("  Lỗi 2200 = Lark bị lỗi nội bộ/quá tải: chờ vài phút chạy lại, và mở thử bảng này trên Lark xem có đang tính lại/đồng bộ không.")
    print("  Nếu là lỗi quyền: kiểm tra bitable:app:readonly đã publish chưa, app đã được thêm vào Base chưa.")
    sys.exit(1)


def read_base(table_id=None, fields=None, months=None):
    """Đọc bản ghi Base. fields: chỉ lấy các cột này; months: chỉ lấy dòng có Tháng thuộc danh sách."""
    table_id = table_id or BASE_TABLE_ID
    url = f"{BASE}/bitable/v1/apps/{BASE_APP_TOKEN}/tables/{table_id}/records"
    flt = None
    if months:
        conds = ",".join(f'CurrentValue.[Tháng]="{m}"' for m in months)
        flt = f"OR({conds})" if len(months) > 1 else conds
    return lark_records(url, flt, fields, f"bảng {table_id}")


def fval(v):
    if v is None:
        return None
    if isinstance(v, (int, float, str)):
        return v
    if isinstance(v, dict):
        if "value" in v:
            return fval(v["value"])
        return v.get("text") or v.get("name")
    if isinstance(v, list):
        if not v:
            return None
        if all(isinstance(x, dict) and "text" in x for x in v):
            return "".join(x["text"] for x in v)
        return fval(v[0])
    return None


def num(v):
    x = fval(v)
    if isinstance(x, (int, float)):
        return float(x)
    return to_number(x) if x is not None else None


def text(v):
    x = fval(v)
    return "" if x is None else str(x).strip()


def parse_date(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.date() if isinstance(v, dt.datetime) else v
    x = fval(v)
    if isinstance(x, (int, float)):
        ts = x / 1000 if x > 1e11 else x
        return dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=7))).date()
    if isinstance(x, str):
        x = x.strip()[:10]
        for f in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return dt.datetime.strptime(x, f).date()
            except ValueError:
                pass
    return None


def base_formula_fields(table_id):
    """Tên các trường (đã chuẩn hóa) là công thức (type 20) trong Base."""
    tok = base_token()
    out, pt = set(), None
    while True:
        p = {"page_size": 100}
        if pt:
            p["page_token"] = pt
        r = requests.get(f"{BASE}/bitable/v1/apps/{BASE_APP_TOKEN}/tables/{table_id}/fields",
                         params=p, headers={"Authorization": f"Bearer {tok}"}, timeout=60).json()
        if r.get("code") != 0:
            print(f"   [CẢNH BÁO] Không đọc được loại trường Base ({r.get('code')}), dùng mặc định.")
            return None
        for f in r["data"].get("items") or []:
            if f.get("type") == 20:
                out.add(norm(f["field_name"]))
        if not r["data"].get("has_more"):
            return out
        pt = r["data"]["page_token"]


def load_mt(keys):
    """Bảng Mục tiêu Sales của các tháng cần dùng (đọc 1 lần, POS và Ecom dùng chung).
    Lọc theo tháng cho nhẹ; nếu lọc ra rỗng (sai định dạng tháng) thì đọc toàn bộ."""
    def _load():
        recs = read_base(months=sorted(keys))
        return recs or read_base()
    return cached("mt:" + ",".join(sorted(keys)), _load)