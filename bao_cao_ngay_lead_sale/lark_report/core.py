# -*- coding: utf-8 -*-
"""core.py - cấu hình, gọi API Lark, đọc/ghi sheet, dựng bảng, tiện ích chung."""
import argparse
import calendar
import datetime as dt
import json
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import requests

def _load_env_file():
    """Nạp file .env: tìm từ thư mục chứa core.py rồi đi ngược lên các thư mục cha (tối đa 6 cấp).
    Biến đã có sẵn trong môi trường (vd. GitHub Secrets) được giữ nguyên, .env không ghi đè."""
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        path = os.path.join(here, ".env")
        if os.path.isfile(path):
            with open(path, encoding="utf-8-sig") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    if line.startswith("export "):
                        line = line[7:]
                    k, v = line.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                        v = v[1:-1]
                    elif " #" in v:
                        v = v.split(" #", 1)[0].rstrip()
                    os.environ.setdefault(k, v)
            return path
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return None


ENV_FILE = _load_env_file()

# ===== CẤU HÌNH (secret lấy từ biến môi trường / .env / GitHub Secrets) =====
APP_ID = os.environ.get("LARK_APP_ID", "")
APP_SECRET = os.environ.get("LARK_APP_SECRET", "")
BASE_APP_TOKEN = os.environ.get("LARK_BASE_APP_TOKEN", "")          # token Base sales
DOC_ID = os.environ.get("LARK_DOC_ID", "NgBId51qvosD9xxaTGSlZoDYgQb")  # tài liệu báo cáo (lấy từ link /docx/<DOC_ID>)
BASE = os.environ.get("LARK_API_BASE", "https://open.larksuite.com/open-apis")

BASE_TABLE_ID = "tblXxvrGMedbjYec"      # bảng Mục tiêu Sales (tích lũy tháng)
DAILY_TABLE_ID = "tblfFneLAotNSxmx"     # bảng Báo cáo ngày (POS)

SLEEP = 0.05                             # nghỉ giữa các lệnh (có retry riêng khi bị giới hạn tốc độ)
RATE_CODES = {99991400, 90217}           # mã lỗi "quá tốc độ" của Lark

# Màu
NAVY, BLUE, ORANGE, GREEN = "#1F3864", "#2E75B6", "#ED7D31", "#548235"
L_BLUE, L_LAV, L_ORANGE, L_GREEN = "#DDEBF7", "#D9E1F2", "#FCE4D6", "#E2EFDA"
TEAL, L_TEAL, E_YELLOW = "#1F7A7A", "#DCEFEF", "#FFF2CC"
WHITE, GREY, YELLOW = "#FFFFFF", "#808080", "#FFFF00"       # YELLOW = tô ô % đạt lệch >= 10%
PCT, NUM = "0.00%", "#,##0"
FMT_PCT, FMT_NUM = PCT, NUM

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

REBUILD = False                          # --rebuild: dựng lại cấu trúc (gộp ô, độ rộng, style) của mọi bảng đã có
WORKERS = 3                              # số luồng ghi các bảng riêng của từng sale (--workers)
TOKEN = None
SESSION = requests.Session()
_cache = {}


def cached(key, fn):
    """Chạy fn đúng 1 lần trong 1 phiên (POS và Ecom dùng chung)."""
    if key not in _cache:
        _cache[key] = fn()
    return _cache[key]


def cache_clear(key):
    _cache.pop(key, None)


# ---------------- API ----------------
def get_token():
    r = requests.post(BASE + "/auth/v3/tenant_access_token/internal",
                      json={"app_id": APP_ID, "app_secret": APP_SECRET}, timeout=30).json()
    if r.get("code") != 0:
        sys.exit(f"[LỖI] Lấy token: {r}")
    return r["tenant_access_token"]


def set_token():
    global TOKEN
    if TOKEN is None:
        miss = [n for n, v in (("LARK_APP_ID", APP_ID), ("LARK_APP_SECRET", APP_SECRET),
                               ("LARK_BASE_APP_TOKEN", BASE_APP_TOKEN)) if not v]
        if miss:
            sys.exit(f"[LỖI] Thiếu biến môi trường: {', '.join(miss)}")
        TOKEN = get_token()


def call(method, url, params=None, body=None):
    """Gọi API Lark, tự thử lại khi bị giới hạn tốc độ hoặc lỗi mạng tạm thời."""
    last = None
    for i in range(5):
        time.sleep(SLEEP)
        try:
            r = SESSION.request(method, BASE + url, params=params, json=body, timeout=60,
                                headers={"Authorization": f"Bearer {TOKEN}",
                                         "Content-Type": "application/json; charset=utf-8"})
        except requests.exceptions.RequestException as e:
            last = type(e).__name__
            time.sleep(2 ** i)
            continue
        try:
            d = r.json()
        except ValueError:
            if r.status_code in (429, 502, 503, 504):
                last = f"HTTP {r.status_code}"
                time.sleep(2 ** i)
                continue
            sys.exit(f"[LỖI] {method} {url} HTTP {r.status_code}: {r.text[:300]}")
        if r.status_code == 429 or d.get("code") in RATE_CODES:
            last = "giới hạn tốc độ"
            time.sleep(2 ** i)
            continue
        if d.get("code") != 0:
            raise RuntimeError(f"{method} {url} -> code={d.get('code')} msg={d.get('msg')}")
        return d.get("data", {})
    raise RuntimeError(f"{method} {url}: thử lại 5 lần vẫn lỗi ({last})")


def load_doc():
    """Đọc toàn bộ block của tài liệu (DOC_ID lấy thẳng từ link docx)."""
    blocks, pt = [], None
    while True:
        p = {"page_size": 500, "document_revision_id": -1}
        if pt:
            p["page_token"] = pt
        d = call("GET", f"/docx/v1/documents/{DOC_ID}/blocks", params=p)
        blocks += d.get("items", [])
        if not d.get("has_more"):
            break
        pt = d["page_token"]
    return DOC_ID, blocks


def ensure_size(ss, sid, rows, cols, cur=None):
    """Thêm dòng/cột cho đủ kích thước cần (cur = (số dòng, số cột) hiện có nếu đã biết)."""
    cur_r, cur_c = cur if cur else sheet_size(ss, sid)
    changed = False
    for dim, need in (("ROWS", rows - cur_r), ("COLUMNS", cols - cur_c)):
        if need > 0:
            call("POST", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
                 body={"dimension": {"sheetId": sid, "majorDimension": dim, "length": need}})
            changed = True
    if changed:
        time.sleep(1)


# ---------------- tiện ích ----------------
def norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).lower()
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.replace("đ", "d")).strip()


def col_letter(n):
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def cell_str(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in v)
    if isinstance(v, dict):
        return v.get("text", "")
    return str(v)


def to_number(s):
    s = cell_str(s).replace("₫", "").replace(",", "").strip()
    if not s:
        return None
    try:
        if s.endswith("%"):
            return float(s[:-1]) / 100
        return float(s)
    except ValueError:
        return None


def block_text(b):
    for v in b.values():
        if isinstance(v, dict) and "elements" in v:
            return "".join(e.get("text_run", {}).get("content", "") for e in v["elements"])
    return ""


def split_sheet_token(tok):
    ss, sid = tok.rsplit("_", 1)
    return ss, sid


_grids = {}


def peek(ss, sid, rng):
    """Đọc 1 vùng nhỏ (vd. A1:B2) bằng 1 lệnh - nhanh hơn read_grid khi chỉ cần nhận diện bảng."""
    return call("GET", f"/sheets/v2/spreadsheets/{ss}/values/{sid}!{rng}")["valueRange"].get("values") or []


def read_grid(ss, sid, render, use_cache=False):
    """use_cache=True: dùng lại kết quả đã đọc trong phiên (chỉ dùng khi chắc bảng chưa bị sửa)."""
    key = (ss, sid, render)
    if use_cache and key in _grids:
        return _grids[key]
    res = _read_grid(ss, sid, render)
    _grids[key] = res
    return res


def _read_grid(ss, sid, render):
    meta = call("GET", f"/sheets/v3/spreadsheets/{ss}/sheets/{sid}")["sheet"]
    g = meta.get("grid_properties", {})
    rows, cols = g.get("row_count", 1), g.get("column_count", 1)
    v = call("GET", f"/sheets/v2/spreadsheets/{ss}/values/{sid}!A1:{col_letter(cols)}{rows}",
             params={"valueRenderOption": render})
    vals = v["valueRange"].get("values", []) or []
    grid = [[(row[c] if c < len(row) else None) for c in range(cols)] for row in vals]
    while len(grid) < rows:
        grid.append([None] * cols)
    return grid, rows, cols


def sheet_size(ss, sid):
    g = call("GET", f"/sheets/v3/spreadsheets/{ss}/sheets/{sid}")["sheet"].get("grid_properties", {})
    return g.get("row_count", 0), g.get("column_count", 0)


def create_sheet_block(doc_id, parent_id, index, rows, cols):
    d = call("POST", f"/docx/v1/documents/{doc_id}/blocks/{parent_id}/children",
             params={"document_revision_id": -1},
             body={"index": index, "children": [{"block_type": 30,
                                                 "sheet": {"row_size": min(rows, 9), "column_size": min(cols, 9)}}]})
    nb = d["children"][0]
    tok = nb.get("sheet", {}).get("token")
    if not tok:
        nb = call("GET", f"/docx/v1/documents/{doc_id}/blocks/{nb['block_id']}")["block"]
        tok = nb["sheet"]["token"]
    ss, sid = split_sheet_token(tok)
    ensure_size(ss, sid, rows, cols)
    return nb["block_id"], ss, sid


DONE = "DAY(TODAY()-1)"                       # số ngày đã qua (tính đến hôm qua)
DAYS = "DAY(EOMONTH(TODAY()-1,0))"            # số ngày của tháng báo cáo


def F(expr):
    return {"type": "formula", "text": "=" + expr}


def fnum(x):
    x = float(x)
    return str(int(x)) if x.is_integer() else repr(round(x, 6))


def show(x):
    if isinstance(x, dict):
        return x.get("text", "")
    return str(x)


# ---------------- dựng bảng & ghi lên Lark ----------------
def S(back=WHITE, fore="#000000", bold=False, italic=False, h=1, fmt=None):
    return (back, fore, bold, italic, h, fmt)


def style_dict(t):
    back, fore, bold, italic, h, fmt = t
    st = {"font": {"bold": bold, "italic": italic, "fontSize": "10pt/1.5"}, "hAlign": h, "vAlign": 1,
          "foreColor": fore, "backColor": back, "borderType": "FULL_BORDER", "borderColor": "#BFBFBF"}
    if fmt:
        st["formatter"] = fmt
    return st


class Table:
    def __init__(self, rows, cols, label_w=120, w=80):
        self.rows, self.cols = rows, cols
        self.v = [["" for _ in range(cols)] for _ in range(rows)]
        self.s = [[S() for _ in range(cols)] for _ in range(rows)]
        self.merges = []
        self.dyn = set()                              # ô có style đổi theo số liệu (tô vàng % đạt): chạy thường chỉ ghi lại style các ô này
        self.widths = {1: label_w}
        self.w = w

    def put(self, r, c, val=None, st=None):          # r, c bắt đầu từ 1
        if val is not None:
            self.v[r - 1][c - 1] = val
        if st is not None:
            self.s[r - 1][c - 1] = st

    def merge(self, r1, c1, r2, c2):
        self.merges.append((r1, c1, r2, c2))

    def preview(self, title):
        print(f"   {title}")
        for row in self.v:
            print("      | " + " | ".join(show(x) if not isinstance(x, float) else f"{x:.4g}" for x in row))


def ref(c, r):
    return f"{col_letter(c)}{r}"


# Định dạng số Lark từ chối (code 90204) được học lúc chạy rồi thay bằng định dạng gần giống;
# mỗi định dạng chỉ cảnh báo 1 lần cho cả lần chạy.
_FMT_FALLBACK = {"#,##0.0": "#,##0.00", "0%": "0.00%"}
_BAD_FMT = set()


def _fmt_ok(f):
    while f in _BAD_FMT:
        f = _FMT_FALLBACK.get(f)
        if f is None:
            return None
    return f


def _style_data(groups):
    data = []
    for st, rs in groups.items():
        d = style_dict(st)
        if "formatter" in d:
            nf = _fmt_ok(d["formatter"])
            if nf:
                d["formatter"] = nf
            else:
                d.pop("formatter")
        data.append({"ranges": rs, "style": d})
    return data


def write_styles(ss, groups):
    """Ghi style cả bảng. Nếu Lark từ chối (90204), thử từng định dạng số riêng để biết cái nào sai."""
    url = f"/sheets/v2/spreadsheets/{ss}/styles_batch_update"
    for _ in range(4):
        data = _style_data(groups)
        try:
            call("PUT", url, body={"data": data})
            return
        except RuntimeError as e:
            if "90204" not in str(e):
                raise
        found = False
        for f in sorted({d["style"]["formatter"] for d in data if "formatter" in d["style"]}):
            probe = next(d for d in data if d["style"].get("formatter") == f)
            try:
                call("PUT", url, body={"data": [{"ranges": probe["ranges"][:1], "style": probe["style"]}]})
            except RuntimeError as pe:
                if "90204" not in str(pe):
                    raise
                _BAD_FMT.add(f)
                found = True
                print(f"      [CẢNH BÁO] Lark không nhận định dạng số '{f}', "
                      f"thay bằng '{_FMT_FALLBACK.get(f) or 'không định dạng'}'.")
        if not found:
            break
    for d in data:                                        # không phải do định dạng số -> bỏ hẳn định dạng số
        d["style"].pop("formatter", None)
    call("PUT", url, body={"data": data})
    print("      [CẢNH BÁO] Style bị Lark từ chối không rõ lý do, đã bỏ định dạng số.")


def write_table(ss, sid, t, first, remerge=False):
    """Chạy thường: chỉ ghi số liệu + tô màu ô % đạt (3 lệnh/bảng).
    Dựng đầy đủ (gộp ô, độ rộng, toàn bộ style) khi: bảng mới, --rebuild, hoặc số dòng/cột bảng trong tài liệu khác bảng mới."""
    cur_r, cur_c = sheet_size(ss, sid)
    rebuild = first or remerge or REBUILD or (cur_r, cur_c) != (t.rows, t.cols)
    ensure_size(ss, sid, t.rows, t.cols, cur=(cur_r, cur_c))
    if cur_r > t.rows:                                   # bớt dòng thừa (bảng mục tiêu từng sale)
        call("DELETE", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
             body={"dimension": {"sheetId": sid, "majorDimension": "ROWS",
                                 "startIndex": t.rows + 1, "endIndex": cur_r}})
    last = f"{col_letter(t.cols)}{t.rows}"
    if rebuild and not first:
        try:
            call("POST", f"/sheets/v2/spreadsheets/{ss}/unmerge_cells", body={"range": f"{sid}!A1:{last}"})
        except RuntimeError:
            pass
    call("PUT", f"/sheets/v2/spreadsheets/{ss}/values",
         body={"valueRange": {"range": f"{sid}!A1:{last}", "values": t.v}})
    if rebuild:
        for (r1, c1, r2, c2) in t.merges:
            try:
                call("POST", f"/sheets/v2/spreadsheets/{ss}/merge_cells",
                     body={"range": f"{sid}!{ref(c1, r1)}:{ref(c2, r2)}", "mergeType": "MERGE_ALL"})
            except RuntimeError as e:
                print(f"      [CẢNH BÁO] gộp ô {ref(c1, r1)}:{ref(c2, r2)}: {e}")
    only = None if rebuild else t.dyn                    # chạy thường: chỉ style các ô đổi theo số liệu
    groups = {}
    for r in range(t.rows):
        c = 0
        while c < t.cols:
            if only is not None and (r + 1, c + 1) not in only:
                c += 1
                continue
            st = t.s[r][c]
            c2 = c
            while c2 + 1 < t.cols and t.s[r][c2 + 1] == st and (only is None or (r + 1, c2 + 2) in only):
                c2 += 1
            groups.setdefault(st, []).append(f"{sid}!{ref(c + 1, r + 1)}:{ref(c2 + 1, r + 1)}")
            c = c2 + 1
    if groups:
        write_styles(ss, groups)
    if rebuild:
        call("PUT", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
             body={"dimension": {"sheetId": sid, "majorDimension": "COLUMNS", "startIndex": 1, "endIndex": t.cols},
                   "dimensionProperties": {"fixedSize": t.w}})
        for c, w in t.widths.items():
            call("PUT", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
                 body={"dimension": {"sheetId": sid, "majorDimension": "COLUMNS", "startIndex": c, "endIndex": c},
                       "dimensionProperties": {"fixedSize": w}})


def run_parallel(jobs, workers=None):
    """Chạy các việc độc lập (ghi bảng của từng sale) song song; workers<=1 thì chạy lần lượt."""
    workers = WORKERS if workers is None else workers
    if not jobs:
        return
    if workers <= 1 or len(jobs) == 1:
        for j in jobs:
            j()
        return
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(j) for j in jobs]:
            f.result()


# ---------------- tài liệu ----------------
def is_heading(b):
    return 3 <= b["block_type"] <= 11


def ecom_region(blocks):
    """(start, end) chỉ số block của mục B. Team Ecom; end = block mục kế tiếp (hoặc None)."""
    start = end = None
    for i, b in enumerate(blocks):
        t = norm(block_text(b))
        if start is None and re.match(r"^b[.\s]", t) and "ecom" in t:
            start = i
        elif start is not None and is_heading(b) and re.match(r"^[c-z][.\s]", t):
            end = i
            break
    return start, end


def strip_block(b, new_text):
    """Copy 1 block chữ/heading, thay nội dung."""
    out = {"block_type": b["block_type"]}
    for k, v in b.items():
        if isinstance(v, dict) and "elements" in v:
            style = (v["elements"][0].get("text_run", {}).get("text_element_style", {})
                     if v["elements"] else {})
            out[k] = {"elements": [{"text_run": {"content": new_text, "text_element_style": style}}],
                      "style": v.get("style", {})}
    return out


def text_block(tplb, content, fallback_type=2):
    if tplb:
        return strip_block(tplb, content)
    key = "text" if fallback_type == 2 else f"heading{fallback_type - 2}"
    return {"block_type": fallback_type,
            key: {"elements": [{"text_run": {"content": content, "text_element_style": {"bold": True}}}]}}


class Inserter:
    def __init__(self, doc_id, parent, idx, run):
        self.doc_id, self.parent, self.idx, self.run = doc_id, parent, idx, run

    def text(self, blk):
        if self.run:
            call("POST", f"/docx/v1/documents/{self.doc_id}/blocks/{self.parent}/children",
                 params={"document_revision_id": -1}, body={"index": self.idx, "children": [blk]})
        self.idx += 1

    def sheet(self, rows, cols):
        if not self.run:
            self.idx += 1
            return None, None
        _, ss, sid = create_sheet_block(self.doc_id, self.parent, self.idx, rows, cols)
        self.idx += 1
        return ss, sid


DATE_HEAD = re.compile(r"^ket qua\s+\d{1,2}/\d{1,2}(/\d{2,4})?$")


def update_date_headings(doc_id, blocks, report_day, run):
    """Đổi các dòng chữ 'Kết quả 07/12' thành đúng ngày báo cáo."""
    new_text = f"Kết quả {report_day:%d/%m}"
    n = 0
    for b in blocks:
        t = block_text(b).strip()
        if not DATE_HEAD.match(norm(t)) or t == new_text:
            continue
        n += 1
        print(f"   Tiêu đề '{t}' -> '{new_text}'" + ("" if run else "   (chạy thử)"))
        if not run:
            continue
        for k, v in b.items():
            if isinstance(v, dict) and "elements" in v:
                style = (v["elements"][0].get("text_run", {}).get("text_element_style", {})
                         if v["elements"] else {})
                call("PATCH", f"/docx/v1/documents/{doc_id}/blocks/{b['block_id']}",
                     params={"document_revision_id": -1},
                     body={"update_text_elements": {"elements": [
                         {"text_run": {"content": new_text, "text_element_style": style}}]}})
                break
    if not n:
        print(f"   Tiêu đề 'Kết quả dd/mm' đã đúng ({new_text}) hoặc không tìm thấy.")


# ---------------- đánh giá / tô màu ----------------
def lech10(p):
    """% đạt lệch mục tiêu từ 10% trở lên (>=110% hoặc <=90%)."""
    return isinstance(p, (int, float)) and (p >= 1.10 - 1e-9 or p <= 0.90 + 1e-9)


def paint_pct(ss, sid, cells):
    """cells: [(vùng A1, có_tô_vàng)] -> tô vàng ô lệch >=10%, ô còn lại về nền trắng."""
    ys = [f"{sid}!{r}" for r, f in cells if f]
    ws = [f"{sid}!{r}" for r, f in cells if not f]
    data = [{"ranges": rs, "style": {"backColor": col}} for rs, col in ((ys, YELLOW), (ws, WHITE)) if rs]
    if data:
        call("PUT", f"/sheets/v2/spreadsheets/{ss}/styles_batch_update", body={"data": data})


def set_format(ss, sid, items):
    """items: [(vùng A1 không kèm sheet, định dạng)] -> đặt formatter (làm tròn / hiển thị %)."""
    by = {}
    for rng, f in items:
        by.setdefault(f, []).append(f"{sid}!{rng}")
    if not by:
        return
    call("PUT", f"/sheets/v2/spreadsheets/{ss}/styles_batch_update",
         body={"data": [{"ranges": rs, "style": {"formatter": f}} for f, rs in by.items()]})


def spans(fmt_by_col):
    """{chỉ số cột (1-based): định dạng} -> [(cột đầu, cột cuối, định dạng)] gộp các cột liền nhau cùng định dạng."""
    out = []
    for c in sorted(fmt_by_col):
        f = fmt_by_col[c]
        if out and out[-1][1] == c - 1 and out[-1][2] == f:
            out[-1][1] = c
        else:
            out.append([c, c, f])
    return out


def row_format_items(row, fmt_by_col):
    return [(f"{col_letter(a)}{row}:{col_letter(b)}{row}", f) for a, b, f in spans(fmt_by_col)]


def danh_gia_month(kq, mt, cong_don, frac):
    """Tích lũy: so với tiến độ thời gian; chỉ số duy trì: so với mục tiêu."""
    if kq is None:
        return "", None
    if not mt:
        return "Chưa đặt mục tiêu", None
    pct = kq / mt
    if cong_don:
        t = pct / frac
        lab = "Vượt tiến độ" if t >= 1 else ("Sát tiến độ" if t >= 0.95 else "Chậm tiến độ")
        return f"{lab} - đạt {pct:.1%} mục tiêu / {frac:.1%} thời gian ({t:.0%} tiến độ)", pct
    lab = f"Tốt - Vượt {pct:.0%}" if pct >= 1 else (f"Hơi hụt, {pct:.0%}" if pct >= 0.9 else f"Kém, {pct:.0%}")
    return lab, pct