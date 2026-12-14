# -*- coding: utf-8 -*-
"""vanhanh.py - Báo cáo vận hành theo từng sale.

Tính 7 chỉ số của dashboard "BÁO CÁO VẬN HÀNH" từ các bảng nguồn trên Base (lọc theo Tên sales),
vẽ ảnh thẻ số liệu cho từng sale (giống dashboard, không phải chụp màn hình) rồi chèn ảnh ngay DƯỚI các bảng
của sale đó trong tài liệu (mục POS và mục Ecom). Chỉ số không có dữ liệu thì ghi 0.

  python main.py --phan vanhanh          # chạy thử: in số liệu, lưu ảnh vào vanhanh_img/, cho biết ảnh sẽ vào mục nào
  python main.py --phan vanhanh --run    # chèn / thay ảnh trong tài liệu
"""
import calendar
import datetime as dt
import io
import json
import os

import core
import pos
from core import *
from data import *

IMG_DIR = "vanhanh_img"

# Cột chứa tên sale: bảng có cột tên chứa chữ "sale" thì dùng cột đó; bảng không có thì dùng cột "TK LARK".
# Bảng không có cả hai (vd. Ticket) thì dò theo SALE_HINTS, chọn cột có nhiều giá trị khớp tên sale nhất.
# Muốn cố định cho 1 bảng thì thêm  sale="Tên cột"  vào SOURCES.
SALE_FIELDS = ["Tên sales", "Sales", "Sale", "Tên sale", "Nhân viên sale"]
SALE_HINTS = ["sale", "nguoi", "ten ", "lap", "tiep nhan", "xu ly", "phu trach", "nhan vien", "tk lark"]

# Tên sale ở bảng nguồn viết khác tên trong bảng Mục tiêu Sales (khác hẳn, không tự khớp được) thì khai báo ở đây:
#   "tên trong bảng nguồn": "tên sale chuẩn (như bảng Mục tiêu Sales)"
# Tên chỉ viết thiếu/đảo từ (vd "Thảo" -> "Trần Thảo", "Nguyễn Minh Anh" <-> "Minh Anh Nguyễn") thì tự khớp.
SALE_ALIAS = {
    # "Cam Ly": "Nguyễn Ly",
}

# Thứ tự và tên hiển thị của 7 chỉ số (đúng thứ tự dashboard)
METRICS = [("dp", "Đồng phục chưa note phiếu"), ("ao", "Áo in chưa order"), ("theu", "Thêu lẻ chưa order"),
           ("thu_dem", "Đơn thu thiếu"), ("ticket", "Ticket vận hành"), ("gap", "Gấp chậm chưa đi"),
           ("thu_tien", "Giá trị thu thiếu")]


# ---------------------------------------------------------------- định nghĩa nguồn dữ liệu
# need: vai trò -> (danh sách tên cột chính xác, tiền tố tên cột nếu không khớp, ...)
# Nếu báo "nhiều cột trùng tiền tố" thì ghi tên cột chính xác vào danh sách tên (phần tử đầu tiên của bộ).
def _thu(r, F, today):                       # Thu thiếu: KT Duyệt is not "Duyệt"
    if norm(text(r.get(norm(F["kt"])))) == "duyet":
        return None
    return {"thu_dem": 1, "thu_tien": num(r.get(norm(F["thu"]))) or 0}


def _ticket(r, F, today):                    # Ticket: Trạng thái không phải done và không phải cancel
    if norm(text(r.get(norm(F["tt"])))) in ("done", "cancel"):
        return None
    return {"ticket": 1}


def _gap(r, F, today):                       # Đồng phục Gấp chậm: 4 điều kiện (khớp tất cả)
    if text(r.get(norm(F["tt"]))) != "":                       # Trạng thái ... is empty
        return None
    if norm(text(r.get(norm(F["md"])))) != "gap":              # Mức độ is "Gấp"
        return None
    d = parse_date(r.get(norm(F["ng"])))                       # Ngày xuất dự kiến is before today
    if not d or not d < today:
        return None
    if num(r.get(norm(F["stt"]))) != 1:                        # STT (ID) is 1
        return None
    return {"gap": 1}


SOURCES = [
    dict(id="dp", name="Đơn ĐP chưa note phiếu SX", table="tblO7iqZBpRzyLKL", need={},
         fn=lambda r, F, td: {"dp": 1}),
    dict(id="ao", name="Áo in chưa Order", table="tblWEuXSMT3g0LhI", need={},
         fn=lambda r, F, td: {"ao": 1}),
    dict(id="theu", name="Thêu lẻ chưa order", table="tblLzsOXfSgBLVOA", need={},
         fn=lambda r, F, td: {"theu": 1}),
    dict(id="thu", name="Thu thiếu", table="tbl2uvqPOhco1Ea6",
         need={"kt": (["KT Duyệt"], "KT"), "thu": (["Thu"], None)}, fn=_thu),
    dict(id="ticket", name="Ticket", table="tblzy40UPBV1vTRI", sale="Lập ticket",
         need={"tt": (["Trạng thái"], None)}, fn=_ticket),
    # Bảng này có nhiều cột "Trạng thái ...": mặc định dùng "Trạng thái gửi hàng" (chưa đi = trống).
    # probe: in thử số kết quả của từng cột "Trạng thái ..." để bạn chọn cột cho ra đúng số trên dashboard.
    dict(id="gap", name="Đồng phục Gấp chậm", table="tblAyOOD2zp5ZcvS", probe=("tt", "Trạng thái"),
         filter='CurrentValue.[Mức độ]="Gấp"',          # lọc ngay phía Lark cho nhẹ (bảng lớn); Lark từ chối thì tự đọc đủ bảng

         need={"tt": (["Trạng thái gửi hàng"], "Trạng thái"), "md": (["Mức độ"], None),
               "ng": (["Ngày xuất dự kiến"], None), "stt": (["STT (ID)", "STT"], None)}, fn=_gap),
]


class FieldError(Exception):
    pass


def names_of(v):
    """Mọi chuỗi tên trong 1 ô. Cột lookup / liên kết / người dùng trả về list hoặc dict lồng nhau
    ({"type":..,"value":[{"text":..}]}, [{"id":..,"name":..}], ["A","B"], text_arr...) nên duyệt đệ quy."""
    out = []

    def walk(x):
        if isinstance(x, str):
            if x.strip():
                out.append(x.strip())
        elif isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            if "value" in x:
                walk(x["value"])
            elif x.get("text_arr"):
                walk(x["text_arr"])
            elif x.get("users"):                         # lookup cột người dùng: [{"users": [{"name":..,"enName":..}]}]
                walk(x["users"])
            else:
                found = False
                for k in ("text", "name", "en_name", "enName", "full_name"):
                    if x.get(k):
                        walk(x[k])
                        found = True
                        break
                if not found:                            # dạng lạ: duyệt các giá trị lồng bên trong
                    for sub in x.values():
                        if isinstance(sub, (list, dict)):
                            walk(sub)

    walk(v)
    return out


def sale_of(r, col, matcher):
    """(sale chuẩn khớp được | None, tên thô đầu tiên trong ô)."""
    names = names_of(r.get(norm(col)))
    for n in names:
        m = matcher.match(n)
        if m:
            return m, n
    return None, (names[0] if names else "")


def table_fields(tid):
    out, pt = [], None
    while True:
        p = {"page_size": 100}
        if pt:
            p["page_token"] = pt
        d = call("GET", f"/bitable/v1/apps/{BASE_APP_TOKEN}/tables/{tid}/fields", params=p)
        out += [(f["field_name"], f.get("type")) for f in d.get("items") or []]
        if not d.get("has_more"):
            return out
        pt = d["page_token"]


def pick(fields, exact, prefix, what):
    """Tìm tên cột thật: khớp chính xác trước, rồi khớp theo tiền tố (phải duy nhất)."""
    ne = [norm(x) for x in exact]
    for n, _ in fields:
        if norm(n) in ne:
            return n
    if prefix:
        c = [n for n, _ in fields if norm(n).startswith(norm(prefix))]
        if len(c) == 1:
            return c[0]
        if len(c) > 1:
            raise FieldError(f"cột '{what}': có nhiều cột bắt đầu bằng '{prefix}': {c} -> ghi tên chính xác vào SOURCES")
    raise FieldError(f"không thấy cột '{what}' (đã tìm: {exact or prefix}). Các cột của bảng: {[n for n, _ in fields]}")


# ---------------------------------------------------------------- khớp tên sale
class Matcher:
    """Đổi tên sale ghi ở bảng nguồn về tên sale chuẩn: bảng SALE_ALIAS, trùng tên, thiếu/đảo từ (nếu chỉ khớp 1 người)."""

    def __init__(self, sales):
        self.sales = {norm(s): s for s in sales}
        self.toks = {k: set(k.split()) for k in self.sales}
        self.alias = {}
        for a, b in SALE_ALIAS.items():
            if norm(b) in self.sales:
                self.alias[norm(a)] = norm(b)
            else:
                print(f"   [CẢNH BÁO] SALE_ALIAS: '{b}' không có trong danh sách sale tháng này -> bỏ qua '{a}'")
        self.cache = {}

    def match(self, raw):
        k = norm(raw or "")
        if not k:
            return None
        if k not in self.cache:
            self.cache[k] = self._match(k)
        return self.cache[k]

    def _match(self, k):
        if k in self.alias:
            return self.alias[k]
        if k in self.sales:
            return k
        t = set(k.split())
        hit = [s for s, ts in self.toks.items() if t <= ts or ts <= t]      # thiếu từ / đảo từ / thừa từ
        return hit[0] if len(hit) == 1 else None


def sale_candidates(fields, src):
    """Cột tên sale của bảng. Thứ tự: cột ghim sale="..." trong SOURCES -> cột có chữ "sale" (bỏ cột ngày/order)
    -> cột "TK LARK" -> (không có) các cột gợi ý để dò theo giá trị."""
    names = [n for n, _ in fields]
    if src.get("sale") in names:
        return [src["sale"]]
    sale_cols = [n for n, t in fields if "sale" in norm(n) and t != 5
                 and not any(x in norm(n) for x in ("ngay", "order", "thoi diem"))]
    if sale_cols:
        pref = [n for n in sale_cols if norm(n) in {norm(x) for x in SALE_FIELDS}]
        return pref + [n for n in sale_cols if n not in pref]
    tk = [n for n in names if norm(n) == "tk lark"]
    if tk:
        return tk
    return [n for n, t in fields if t != 5 and any(h in norm(n) for h in SALE_HINTS)
            and not norm(n).startswith(("ngay", "thoi diem", "trang thai", "id", "ma "))]


def read_source(src, today, matcher):
    """Đọc 1 bảng nguồn -> ({sale_norm: {metric: số}}, tổng toàn bảng, {tên lạ: số dòng})."""
    fields = table_fields(src["table"])
    F = {role: pick(fields, ex, pre, role) for role, (ex, pre) in src["need"].items()}
    cands = sale_candidates(fields, src)
    if not cands:
        raise FieldError(f"không có cột nào giống cột tên sale. Các cột: {[n for n, _ in fields]} -> thêm sale=\"Tên cột\" vào SOURCES")
    probe_on = bool(os.environ.get("VANHANH_PROBE"))                 # đặt VANHANH_PROBE=1 để in thử từng cột "Trạng thái ..."
    probe_cols = [n for n, _ in fields if probe_on and src.get("probe") and norm(n).startswith(norm(src["probe"][1]))]
    names = list(dict.fromkeys(cands + list(F.values()) + probe_cols))
    url = f"{BASE}/bitable/v1/apps/{BASE_APP_TOKEN}/tables/{src['table']}/records"
    flt = None if os.environ.get("VANHANH_NO_FILTER") else src.get("filter")
    print(f"   đang đọc bảng {src['name']}" + (f" (lọc phía Lark: {flt})" if flt else "") + " ...", flush=True)
    recs = lark_records(url, flt, names, f"bảng {src['name']}")

    # chọn cột sale: cột có nhiều dòng khớp tên sale nhất (hòa thì giữ thứ tự ưu tiên)
    scores = [(sum(1 for r in recs if sale_of(r, c, matcher)[0]), c) for c in cands]
    best, sf = max(scores, key=lambda x: x[0])
    if best == 0 and recs:
        sample = {c: sorted({n for r in recs for n in names_of(r.get(norm(c)))})[:4] for c in cands}
        raw = {c: [r.get(norm(c)) for r in recs if r.get(norm(c)) not in (None, "", [])][:2] for c in cands}
        co = {c: sum(1 for r in recs if norm(c) in r) for c in cands}
        raise FieldError(f"không cột nào có tên khớp sale. Tên đọc được: {sample} | giá trị thô mẫu: "
                         f"{json.dumps(raw, ensure_ascii=False)[:600]} | số dòng có cột: {co}/{len(recs)} "
                         f"-> thêm sale=\"Tên cột\" vào SOURCES hoặc khai báo SALE_ALIAS")
    by_sale, total, strange = {}, {}, {}
    for r in recs:
        out = src["fn"](r, F, today)
        if not out:
            continue
        s, raw = sale_of(r, sf, matcher)
        if s is None:
            strange[raw or "(trống)"] = strange.get(raw or "(trống)", 0) + 1
        for k, v in out.items():
            total[k] = total.get(k, 0) + v
            if s is not None:
                by_sale.setdefault(s, {})
                by_sale[s][k] = by_sale[s].get(k, 0) + v
    alt = [f"{c}={n}" for n, c in scores if c != sf and n]
    print(f"   {src['name']:28} {len(recs):>6} dòng | cột sale='{sf}' ({best} dòng khớp)"
          + (f" | cột khác cũng khớp: {', '.join(alt)}" if alt else "") + " | " +
          ", ".join(f"{k}={v:,.0f}" for k, v in total.items()))
    if probe_on and src.get("probe"):                               # thử từng cột trạng thái để đối chiếu dashboard
        role = src["probe"][0]
        for c in probe_cols:
            n = sum(1 for r in recs if src["fn"](r, dict(F, **{role: c}), today))
            print(f"      thử cột '{c}'{' (đang dùng)' if c == F[role] else ''}: {n}")
    return by_sale, total, strange


def collect(today, sales, matcher=None):
    """{sale_norm: {metric: số}}. Chỉ số không có dữ liệu (kể cả bảng nguồn đọc lỗi) = 0."""
    matcher = matcher or Matcher(sales)
    sale_keys = set(matcher.sales)
    res = {k: {} for k in sale_keys}
    totals, strange, failed = {}, {}, []
    for src in SOURCES:
        try:
            by_sale, total, odd = read_source(src, today, matcher)
        except (FieldError, RuntimeError, SystemExit) as e:
            msg = e.code if isinstance(e, SystemExit) else e
            print(f"   [LỖI] {src['name']}: {msg}")
            failed.append(src["name"])
            continue
        totals.update(total)
        for s in sale_keys:
            for m in _metrics_of(src):
                res[s][m] = by_sale.get(s, {}).get(m, 0)
        for n, c in odd.items():
            strange[n] = strange.get(n, 0) + c
    for s in sale_keys:                                   # nguồn lỗi / không có dữ liệu -> 0
        for m, _ in METRICS:
            res[s].setdefault(m, 0)
    if failed:
        print(f"   [CHÚ Ý] Bảng đọc lỗi nên các chỉ số của chúng đang hiển thị 0: {', '.join(failed)}")
    return res, totals, strange


def _metrics_of(src):
    return {"dp": {"dp"}, "ao": {"ao"}, "theu": {"theu"}, "thu": {"thu_dem", "thu_tien"},
            "ticket": {"ticket"}, "gap": {"gap"}}[src["id"]]


# ---------------------------------------------------------------- ảnh thẻ số liệu (vẽ giống dashboard)
_FONT_DIRS = [
    "fonts", os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts"),
    "C:/Windows/Fonts", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/noto",
    "/usr/share/fonts/truetype/liberation", "/Library/Fonts", "/System/Library/Fonts/Supplemental",
]
_FONT_REG = ["BeVietnamPro-Regular.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans.ttf", "NotoSans-Regular.ttf",
             "LiberationSans-Regular.ttf", "Arial.ttf"]
_FONT_BOLD = ["BeVietnamPro-Bold.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "NotoSans-Bold.ttf",
              "LiberationSans-Bold.ttf", "Arial Bold.ttf"]


def _font(bold, size):
    from PIL import ImageFont
    env = os.environ.get("VANHANH_FONT_BOLD" if bold else "VANHANH_FONT")
    cands = ([env] if env else []) + [os.path.join(d, f) for f in (_FONT_BOLD if bold else _FONT_REG) for d in _FONT_DIRS]
    for p in cands:
        if p and os.path.exists(p):
            return ImageFont.truetype(p, size)
    print("   [CẢNH BÁO] Không tìm thấy font hỗ trợ tiếng Việt -> chữ trong ảnh có thể lỗi. "
          "Đặt VANHANH_FONT / VANHANH_FONT_BOLD hoặc chép font .ttf vào thư mục fonts/")
    return ImageFont.load_default()


def fmt_val(v):
    return f"{(v or 0):,.0f}"


def render_image(sale, vals, date_str):
    """Ảnh PNG: tiêu đề + tên sale + 7 thẻ số liệu (2 cột)."""
    from PIL import Image, ImageDraw
    W, pad, gap = 1100, 28, 16
    card_w, card_h = (W - 2 * pad - gap) // 2, 120
    rows = (len(METRICS) + 1) // 2
    head_h, strip_h = 84, 70
    H = pad + head_h + gap + strip_h + gap + rows * (card_h + gap) + 34
    img = Image.new("RGB", (W, H), "#F3F4FF")
    d = ImageDraw.Draw(img)
    f_title, f_lab, f_val, f_small = _font(True, 40), _font(False, 24), _font(True, 56), _font(False, 20)
    d.rounded_rectangle((pad, pad, W - pad, pad + head_h), 18, fill="#E1E8FF")
    tw = d.textlength("BÁO CÁO VẬN HÀNH", font=f_title)
    d.text(((W - tw) / 2, pad + 20), "BÁO CÁO VẬN HÀNH", font=f_title, fill="#1F5FDE")
    y = pad + head_h + gap
    d.rounded_rectangle((pad, y, W - pad, y + strip_h), 18, fill="#E8F8F5")
    d.text((pad + 24, y + 22), "Tên sales", font=f_lab, fill="#111111")
    d.text((pad + 24 + d.textlength("Tên sales  ", font=f_lab), y + 18), sale, font=_font(True, 28), fill="#1F5FDE")
    y += strip_h + gap
    for i, (key, label) in enumerate(METRICS):
        x = pad + (i % 2) * (card_w + gap)
        yy = y + (i // 2) * (card_h + gap)
        d.rounded_rectangle((x, yy, x + card_w, yy + card_h), 18, fill="#E1E8FF")
        d.text((x + 24, yy + 18), label, font=f_lab, fill="#333333")
        d.text((x + 24, yy + 50), fmt_val(vals.get(key)), font=f_val, fill="#2B2B2B")
    d.text((pad, H - 30), f"Số liệu tính đến {date_str}", font=f_small, fill="#777777")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- bảng số liệu của từng sale
def build_table(sale, vals, date_str):
    t = Table(1 + len(METRICS), 2, label_w=230, w=150)
    t.put(1, 1, f"Vận hành - {sale}", S("#005F7F", WHITE, True, h=0))
    t.put(1, 2, f"Đến {date_str}", S("#005F7F", WHITE, True))
    for i, (key, label) in enumerate(METRICS, 2):
        t.put(i, 1, label, S(h=0))
        v = vals.get(key) or 0
        t.put(i, 2, round(v), S(bold=True, h=2, fmt=NUM))
    return t


# ---------------------------------------------------------------- tài liệu
def find_sale_sections(blocks, matcher):
    """{sale_norm: {'sheet': bảng cuối của mục, 'image': ảnh nằm ngay sau bảng đó | None}}.
    Mục của sale = từ tiêu đề dạng 'Tên sale ->' tới tiêu đề kế tiếp (cả mục POS và mục Ecom)."""
    alias = getattr(pos, "SECTION_ALIAS", {})
    out, cur = {}, None
    for b in blocks:
        if is_heading(b):
            t = block_text(b).strip()
            cur = None
            if "->" in t:
                raw = norm(t.split("->")[0])
                cur = matcher.match(alias.get(raw, raw))
                if cur:
                    out.setdefault(cur, {"sheet": None, "image": None})
            continue
        if cur is None:
            continue
        if b["block_type"] == 30:
            out[cur]["sheet"], out[cur]["image"] = b, None         # ảnh phải nằm sau bảng cuối cùng
        elif b["block_type"] == 27 and out[cur]["sheet"] and not out[cur]["image"]:
            out[cur]["image"] = b
    return {k: v for k, v in out.items() if v["sheet"]}


def upload_image(doc_id, block_id, png, name):
    """Tải ảnh lên làm nội dung của block ảnh (parent_type=docx_image). Trả về file_token."""
    r = SESSION.post(BASE + "/drive/v1/medias/upload_all", timeout=120,
                     headers={"Authorization": f"Bearer {core.TOKEN}"},
                     data={"file_name": name, "parent_type": "docx_image", "parent_node": block_id,
                           "size": str(len(png)), "extra": json.dumps({"drive_route_token": doc_id})},
                     files={"file": (name, png, "image/png")})
    d = r.json()
    if d.get("code") != 0:
        raise RuntimeError(f"upload ảnh code={d.get('code')} msg={d.get('msg')}")
    return d["data"]["file_token"]


def put_image(doc_id, parent, index, png, name, block_id=None):
    """Tạo block ảnh (nếu chưa có) rồi gắn ảnh vào. Trả về block_id."""
    if block_id is None:
        d = call("POST", f"/docx/v1/documents/{doc_id}/blocks/{parent}/children",
                 params={"document_revision_id": -1},
                 body={"index": index, "children": [{"block_type": 27, "image": {}}]})
        block_id = d["children"][0]["block_id"]
    tok = upload_image(doc_id, block_id, png, name)
    call("PATCH", f"/docx/v1/documents/{doc_id}/blocks/{block_id}",
         params={"document_revision_id": -1}, body={"replace_image": {"token": tok}})
    return block_id


def write_doc(sales, matcher, run):
    doc_id, blocks = load_doc()                                   # đọc mới (POS/Ecom có thể vừa tạo mục)
    byid = {b["block_id"]: b for b in blocks}
    pos_of = {b["block_id"]: i for i, b in enumerate(blocks)}
    secs = find_sale_sections(blocks, matcher)
    for s in sales:
        if matcher.match(s) not in secs:
            print(f"   [CHÚ Ý] {s}: chưa có mục trong báo cáo (tiêu đề 'Tên ->' kèm bảng) -> bỏ qua ảnh. "
                  f"Chạy phần POS/Ecom trước để tạo mục.")
    # làm từ dưới lên trên để chèn ảnh ở mục trên không làm lệch vị trí các mục dưới
    todo = sorted(((matcher.match(s), s) for s in sales if matcher.match(s) in secs),
                  key=lambda x: -pos_of[secs[x[0]]["sheet"]["block_id"]])
    img_ok = True
    for k, s in todo:
        e = secs[k]
        action = "thay ảnh có sẵn" if e["image"] else "chèn ảnh mới"
        if not run:
            print(f"   {s}: sẽ {action} dưới bảng cuối của mục")
            continue
        if not img_ok:
            break
        png = open(os.path.join(IMG_DIR, f"{_safe(s)}.png"), "rb").read()
        sh = e["sheet"]
        parent = sh["parent_id"]
        kids = byid[parent].get("children") or []
        idx = kids.index(sh["block_id"]) + 1 if sh["block_id"] in kids else len(kids)
        try:
            put_image(doc_id, parent, idx, png, f"{_safe(s)}.png", e["image"]["block_id"] if e["image"] else None)
            print(f"   {s}: đã {action}")
        except RuntimeError as ex:
            img_ok = False
            print(f"   [LỖI] Không tải được ảnh ({ex}). Kiểm tra app Lark đã có quyền tải tệp lên tài liệu "
                  f"(drive:file:upload hoặc docs:document.media:upload) và đã publish phiên bản.")


def _safe(s):
    return re.sub(r"[^0-9A-Za-z_-]+", "_", norm(s)).strip("_") or "sale"


# ---------------------------------------------------------------- chạy
def main_vanhanh(run, run_day):
    rep = run_day - dt.timedelta(days=1)
    keys = {f"{rep.month}{rep.year}", f"{rep.month:02d}{rep.year}"}
    print(f"Ngày chạy: {run_day:%d/%m/%Y} | số liệu vận hành tính đến: {run_day:%d/%m/%Y}")
    mt = [r for r in load_mt(keys) if text(r.get("thang")) in keys]
    sales, seen = [], set()
    for r in mt:
        n = text(r.get("sales"))
        if n and norm(n) not in seen:
            seen.add(norm(n))
            sales.append(n)
    if not sales:
        sys.exit("[LỖI] Bảng Mục tiêu Sales không có sale nào cho tháng này.")
    print(f"Sale ({len(sales)}): {', '.join(sales)}\n")
    print("Đọc các bảng nguồn vận hành:")
    matcher = Matcher(sales)
    res, totals, strange = collect(run_day, sales, matcher)
    print("\n   Tổng toàn bộ (đối chiếu với dashboard khi không chọn sale): " +
          ", ".join(f"{label}={fmt_val(totals.get(k))}" for k, label in METRICS))
    if strange:
        top = sorted(strange.items(), key=lambda x: -x[1])[:12]
        print("   [CHÚ Ý] Các dòng có tên sale không khớp sale nào tháng này (sale cũ / viết khác tên?): " +
              ", ".join(f"{n} ({c} dòng)" for n, c in top))
        print("           Nếu là cùng 1 người thì khai báo trong SALE_ALIAS (vanhanh.py), ví dụ:  "
              f'"{top[0][0]}": "{sales[0]}",')
    os.makedirs(IMG_DIR, exist_ok=True)
    date_str = f"{run_day:%d/%m/%Y}"
    for s in sales:
        vals = res[norm(s)]
        print(f"\n=== {s} ===")
        build_table(s, vals, date_str).preview("Vận hành:")
        with open(os.path.join(IMG_DIR, f"{_safe(s)}.png"), "wb") as f:
            f.write(render_image(s, vals, date_str))
    print(f"\n   Đã lưu ảnh từng sale vào thư mục '{IMG_DIR}/'")
    print("\nẢnh trong tài liệu:")
    write_doc(sales, matcher, run)
    if not run:
        print("\nĐÂY LÀ CHẠY THỬ. Thêm --run để chèn ảnh vào tài liệu.")