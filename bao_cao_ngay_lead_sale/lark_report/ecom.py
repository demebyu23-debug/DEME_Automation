# -*- coding: utf-8 -*-
"""ecom.py - báo cáo Team Ecom (bảng chung + từng sale; sale mới tự tạo mục)."""
from core import *
from data import *
import time

# ===== CẤU HÌNH =====
ECOM_TABLE_ID = "tbldX6Q43K3SB32D"        # bảng Báo cáo Uniform - Ecom


MONTH_FIELD = "CĐT"                        # cột tháng trong bảng Ecom (vd 122026)
TEMPLATE_OWNER = "phương"          # chữ có trong tiêu đề mục POS mẫu, chỉ dùng để lấy kiểu chữ tiêu đề

# Cột trong bảng Báo cáo Ecom -> chỉ số
REP_FIELDS = {"lead": "Lead tiếp nhận", "lzcd": "Lead zalo chuyển đổi", "lz": "Lead zalo tiếp nhận",
              "ql": "QL", "qlchot": "QL WIN + FAIL", "donql": "QL WIN", "don": "ĐH POS", "dt": "DT POS"}


E_COUNT_KEYS = list(REP_FIELDS)
# Công thức tỉ lệ (tử, mẫu). Thực tế: CR2 = Đơn QL / QL chốt. Mục tiêu: CR2 = Đơn QL / QL
RDEF_TT = {"cr": ("don", "lead"), "cr1": ("ql", "lz"), "cr2": ("donql", "qlchot"), "cr3": ("lzcd", "lead"),
           "cr4": ("don", "lz"), "vps": ("dt", "don"), "vpl": ("dt", "lead"), "vplz": ("dt", "lz")}
MONEY_RATIOS = ("vps", "vpl", "vplz")      # chỉ số tiền / đơn vị: ghi số đồng đầy đủ (không làm tròn k/tr)


RDEF_MT = dict(RDEF_TT, cr2=("donql", "ql"))
CUM = {"lead", "lzcd", "lz", "ql", "qlchot", "donql", "don", "dt", "dk"}       # chỉ số cộng dồn

HEAD = {"dt": "Doanh thu", "lead": "Lead", "lzcd": "Lead Zalo CĐ", "lz": "Lead Zalo TN", "ql": "QL",
        "qlchot": "QL chốt", "donql": "Đơn QL", "don": "Đơn hàng", "cr": "CR", "cr1": "CR1", "cr2": "CR2",
        "cr3": "CR3", "cr4": "CR4", "vps": "VPS",
        "vpl": "VPL Ecom", "vplz": "VPL Zalo"}


# ======================= ĐỌC DỮ LIỆU =======================
def read_ecom(months):
    url = f"{BASE}/bitable/v1/apps/{BASE_APP_TOKEN}/tables/{ECOM_TABLE_ID}/records"
    conds = ",".join(f'CurrentValue.[{MONTH_FIELD}]="{m}"' for m in months)
    flt = f"OR({conds})" if len(months) > 1 else conds
    fields = ["Ngày", "Sale", MONTH_FIELD] + list(REP_FIELDS.values())
    return lark_records(url, flt, fields, "bảng Báo cáo Ecom")


def counts_of(rows):
    out = {k: 0.0 for k in E_COUNT_KEYS}
    for r in rows:
        for k, f in REP_FIELDS.items():
            v = num(r.get(norm(f)))
            if v is not None:
                out[k] += v
    return {k: round(v) for k, v in out.items()}


def mt_of(rec):
    """Mục tiêu 1 sale từ bảng Mục tiêu Sales."""
    g = lambda f: num(rec.get(norm(f))) if rec else None
    d = {"lead": g("Lead (MT)"), "lz": g("Ecom Lead Zalo (MT)"), "ql": g("QL (MT)"), "donql": g("Đơn QL (MT)"),
         "don": g("Đơn hàng (MT)"), "dt": g("Doanh thu (MT)"), "cr1": g("CR1 (MT)"), "cr2": g("CR2 (MT)"),
         "cr3": g("CR3 (MT)"), "cr4": g("CR4 (MT)"), "dk": g("Doanh thu (DK)")}
    d["lzcd"] = round(d["lead"] * d["cr3"]) if d["lead"] is not None and d["cr3"] is not None else None
    return d


def sum_mt(mts, k):
    v = [m[k] for m in mts if m.get(k) is not None]
    return sum(v) if v else None


def div(a, b):
    return a / b if (a is not None and b) else None


def ratios(d, mt=False):
    defs = RDEF_MT if mt else RDEF_TT
    return {k: div(d.get(a), d.get(b)) for k, (a, b) in defs.items()}


# ======================= DỰNG BẢNG =======================
def rf(key, C, r, defs, const_den=None):
    """Công thức tỉ lệ trong cùng dòng r. const_den: mẫu số là số cố định (khi bảng không có cột đó)."""
    a, b = defs[key]
    nd = 0 if key in MONEY_RATIOS else 4
    if a not in C:
        return ""
    if b in C:
        return F(f'IFERROR(ROUND({ref(C[a], r)}/{ref(C[b], r)},{nd}),"")')
    if const_den:
        return F(f'IFERROR(ROUND({ref(C[a], r)}/{fnum(const_den)},{nd}),"")')
    return ""


def fmt_k(k):
    return PCT if k.startswith("cr") else NUM


def change_row(t, C, r, r_new, r_old, skip=()):
    for k, c in C.items():
        if k in skip:
            continue
        t.put(r, c, F(f'IFERROR(ROUND({ref(c, r_new)}/{ref(c, r_old)}-1,4),"")'), S(fmt=PCT, h=2))


# ---------- Bảng 1: Mục tiêu team ----------
T1_KEYS = ["thang", "dt", "lead", "lzcd", "lz", "ql", "donql", "don", "cr", "cr1", "cr2", "cr3", "cr4",
           "vps", "vpl", "vplz", "ns", "dtns", "leadns"]


T1_HEAD = dict(HEAD, thang="Tháng", ns="Nhân sự", dtns="Doanh thu / nhân sự", leadns="Lead / nhân sự")


def build_t1(cur_key, prev_key, mt_team, tt_prev, n_cur, n_prev):
    t = Table(4, 1 + len(T1_KEYS), label_w=80, w=95)
    t.put(1, 1, "Luồng", S(NAVY, WHITE, True))
    C = {}
    for j, k in enumerate(T1_KEYS, 2):
        t.put(1, j, T1_HEAD[k], S(NAVY, WHITE, True))
        C[k] = j
    t.merge(2, 1, 4, 1)
    for r in (2, 3, 4):
        t.put(r, 1, "ECOM" if r == 2 else "", S(L_TEAL, bold=True))
    for r, lab, data, n, defs in ((2, cur_key, mt_team, n_cur, RDEF_MT), (3, prev_key, tt_prev, n_prev, RDEF_TT)):
        t.put(r, C["thang"], lab, S())
        for k in ("dt", "lead", "lzcd", "lz", "ql", "donql", "don"):
            v = data.get(k)
            t.put(r, C[k], "" if v is None else round(v), S(fmt=NUM, h=2))
        for k in ("cr", "cr1", "cr2", "cr3", "cr4", "vps", "vpl", "vplz"):
            t.put(r, C[k], rf(k, C, r, defs, const_den=data.get("qlchot")), S(fmt=fmt_k(k), h=2))
        t.put(r, C["ns"], n, S(fmt=NUM, h=2))
        t.put(r, C["dtns"], F(f'IFERROR(ROUND({ref(C["dt"], r)}/{ref(C["ns"], r)},0),"")'), S(fmt=NUM, h=2))
        t.put(r, C["leadns"], F(f'IFERROR(ROUND({ref(C["lead"], r)}/{ref(C["ns"], r)},0),"")'), S(fmt=NUM, h=2))
    t.put(4, C["thang"], "Thay đổi", S(bold=True))
    change_row(t, C, 4, 2, 3, skip=("thang",))
    return t


# ---------- Bảng 2: Mục tiêu từng sale ----------
T2_KEYS = ["dt", "lead", "lzcd", "lz", "ql", "donql", "don", "cr", "cr1", "cr2", "cr3", "cr4", "vps", "vpl", "vplz"]


def build_t2(sales, mts, tts, cur_m, prev_m):
    t = Table(2 + 3 * len(sales), 2 + len(T2_KEYS), label_w=130, w=95)
    t.widths[2] = 80
    t.put(1, 1, "Sale", S(TEAL, WHITE, True))
    t.put(1, 2, "Tháng", S(TEAL, WHITE, True))
    t.put(2, 1, "", S(TEAL, WHITE, True))
    t.put(2, 2, "", S(TEAL, WHITE, True))
    t.merge(1, 1, 2, 1)
    t.merge(1, 2, 2, 2)
    C = {}
    for j, k in enumerate(T2_KEYS, 3):
        t.put(1, j, "ECOM" if j == 3 else "", S(TEAL, WHITE, True))
        t.put(2, j, HEAD[k], S(TEAL, WHITE, True))
        C[k] = j
    t.merge(1, 3, 1, 2 + len(T2_KEYS))
    for n, s in enumerate(sales):
        r1, r2, r3 = 3 + 3 * n, 4 + 3 * n, 5 + 3 * n
        t.merge(r1, 1, r3, 1)
        t.put(r1, 1, s, S(bold=True))
        t.put(r2, 1, "", S())
        t.put(r3, 1, "", S())
        t.put(r1, 2, f"T{cur_m} (MT)", S(L_LAV, h=0))
        t.put(r2, 2, f"T{prev_m} (TT)", S(h=0))
        t.put(r3, 2, "Thay đổi", S(h=0))
        mt, tt = mts[s], tts.get(s) or {}
        for k, c in C.items():
            # dòng mục tiêu: ô nhập ở Base -> số; ô công thức ở Base -> công thức
            if k in ("dt", "lead", "lz", "don", "cr1", "cr2", "cr3", "cr4"):
                v = mt.get(k)
                v = "" if v is None else (round(v, 4) if k.startswith("cr") else round(v))
            elif k == "lzcd":
                v = F(f'IFERROR(ROUND({ref(C["lead"], r1)}*{ref(C["cr3"], r1)},0),"")')
            elif k == "ql":
                v = F(f'IFERROR(ROUND({ref(C["lz"], r1)}*{ref(C["cr1"], r1)},0),"")')
            elif k == "donql":
                v = F(f'IFERROR(ROUND({ref(C["ql"], r1)}*{ref(C["cr2"], r1)},0),"")')
            else:
                v = rf(k, C, r1, RDEF_MT)
            t.put(r1, c, v, S(L_LAV, fmt=fmt_k(k), h=2))
            # dòng thực tế tháng trước
            if k in ("dt", "lead", "lzcd", "lz", "ql", "donql", "don"):
                v = tt.get(k)
                v = "" if v is None else round(v)
            else:
                v = rf(k, C, r2, RDEF_TT, const_den=tt.get("qlchot"))
            t.put(r2, c, v, S(fmt=fmt_k(k), h=2))
        change_row(t, C, r3, r1, r2)
    return t


# ---------- Bảng 3: Kết quả Team Ecom (tích lũy tháng) ----------
T3_ITEMS = [("Leads", "lead"), ("Lead Zalo CĐ", "lzcd"), ("Lead Zalo TN", "lz"), ("QL", "ql"), ("QL chốt", "qlchot"),
            ("Đơn QL", "donql"), ("Đơn hàng", "don"), ("CR", "cr"), ("CR1", "cr1"), ("CR2", "cr2"), ("CR3", "cr3"),
            ("CR4", "cr4"), ("VPS", "vps"), ("VPL Ecom", "vpl"), ("VPL Zalo", "vplz"), ("Doanh thu", "dt"), ("Doanh thu dự kiến", "dk")]


def build_t3(rep, dim, kq, mt):
    t = Table(2 + len(T3_ITEMS), 6, label_w=90)
    t.widths.update({2: 150, 3: 130, 4: 120, 5: 80, 6: 480})
    heads = ["Dự án", "Chỉ số", f"Kết quả (thực tế T{rep.month})", f"Mục tiêu T{rep.month}", "% Đạt",
             "Đánh giá (tích lũy: so với tiến độ thời gian; duy trì: so với mục tiêu)"]
    for j, h in enumerate(heads, 1):
        t.put(1, j, h, S(NAVY, WHITE, True))
    frac = rep.day / dim
    t.put(2, 1, "Thời gian", S(E_YELLOW, bold=True))
    t.put(2, 2, "Số ngày (nhập)", S(h=0))
    t.put(2, 3, rep.day, S(E_YELLOW, h=2, fmt=NUM))
    t.put(2, 4, dim, S(E_YELLOW, h=2, fmt=NUM))
    t.put(2, 5, F('IFERROR(ROUND(C2/D2,4),"")'), S(fmt=PCT, h=2))
    t.put(2, 6, f"Đã qua {frac:.1%} thời gian của tháng, còn {dim - rep.day} ngày", S(h=2))
    row = {k: 3 + i for i, (_, k) in enumerate(T3_ITEMS)}
    t.merge(3, 1, 2 + len(T3_ITEMS), 1)
    kq_r, mt_r = ratios(kq), ratios(mt, mt=True)
    for lab, k in T3_ITEMS:
        r = row[k]
        t.put(r, 1, "ECOM" if r == 3 else "", S(L_TEAL, bold=True))
        t.put(r, 2, lab, S(h=0))
        pct_fmt = PCT if k.startswith("cr") else NUM
        # Kết quả
        if k in RDEF_TT:
            a, b = RDEF_TT[k]
            nd = 0 if k in MONEY_RATIOS else 4
            v = F(f'IFERROR(ROUND(C{row[a]}/C{row[b]},{nd}),"")')
            kv = kq_r[k]
        else:
            kv = kq.get(k)
            v = "" if kv is None else round(kv)
        t.put(r, 3, v, S(bold=True, h=2, fmt=pct_fmt))
        # Mục tiêu
        mv = None
        if k in RDEF_MT:
            a, b = RDEF_MT[k]
            nd = 0 if k in MONEY_RATIOS else 4
            v = F(f'IFERROR(ROUND(D{row[a]}/D{row[b]},{nd}),"")')
            mv = mt_r[k]
        elif k == "dk":
            mv = mt.get("dt")
            v = "" if mv is None else round(mv)
        elif k in ("lead", "lzcd", "lz", "ql", "donql", "don", "dt"):
            mv = mt.get(k)
            v = "" if mv is None else round(mv)
        else:
            v = ""
        t.put(r, 4, v, S(h=2, fmt=pct_fmt))
        dg, p_ = danh_gia_month(kv, mv, k in CUM, frac) if kv is not None else ("", None)
        t.put(r, 5, F(f'IFERROR(ROUND(C{r}/D{r},4),"")') if mv else "",
              S(YELLOW if lech10(p_) else WHITE, bold=True, h=2, fmt=PCT))
        t.dyn.add((r, 5))
        t.put(r, 6, dg, S(h=2))
    return t


# ---------- Bảng 4: Kết quả ngày team / Kết quả ngày từng sale ----------
D_KEYS = ["dt", "lead", "lzcd", "lz", "ql", "qlchot", "donql", "don", "cr", "cr1", "cr2", "cr3", "cr4", "vps", "vpl", "vplz"]


def daily_target(k, mt):
    """Ô Mục tiêu 1 ngày: số cộng dồn = MT tháng / số ngày (công thức); tỉ lệ = MT tháng."""
    if k in ("lead", "lzcd", "lz", "ql", "donql", "don", "dt"):
        v = mt.get(k)
        return F(f"ROUND({fnum(v)}/{DAYS},0)") if v is not None else ""
    if k in ("cr1", "cr2", "cr3", "cr4"):
        v = mt.get(k)
        return "" if v is None else round(v, 4)
    if k == "cr":
        v = div(mt.get("don"), mt.get("lead"))
        return "" if v is None else round(v, 4)
    if k in MONEY_RATIOS:
        v = div(mt.get("dt"), mt.get({"vps": "don", "vpl": "lead", "vplz": "lz"}[k]))
        return "" if v is None else round(v)
    return ""


def _num(x):
    return x if isinstance(x, (int, float)) else None


def build_daily(day_counts, date_str, mt, sale=None, dim=30):
    off = 1 if sale else 0                       # bảng từng sale có thêm cột Sale
    t = Table(6, 1 + off + len(D_KEYS), label_w=110, w=95)
    t.put(1, 1, "NGÀY", S(NAVY, WHITE, True))
    if sale:
        t.put(1, 2, "Sale", S(NAVY, WHITE, True))
        t.widths[2] = 110
    c0 = 2 + off
    C = {}
    for j, k in enumerate(D_KEYS, c0):
        t.put(1, j, "ECOM" if j == c0 else "", S(TEAL, WHITE, True))
        t.put(2, j, "Leads" if k == "lead" else ("Đơn" if k == "don" else HEAD[k]), S(L_TEAL, bold=True))
        C[k] = j
    t.merge(1, c0, 1, c0 + len(D_KEYS) - 1)
    t.put(2, 1, "Ngày", S(L_BLUE, bold=True))
    if sale:
        t.merge(2, 2, 6, 2)
        t.put(2, 2, sale, S(L_LAV, bold=True))
        for r in range(3, 7):
            t.put(r, 2, "", S(L_LAV))
    t.put(3, 1, date_str, S(bold=True))
    t.put(4, 1, "Mục tiêu 1 ngày", S(L_BLUE, bold=True))
    t.put(5, 1, "% đạt MT", S(L_BLUE, bold=True))
    t.put(6, 1, "Đánh giá", S(L_BLUE, bold=True))
    for k, c in C.items():
        if k in RDEF_TT:
            t.put(3, c, rf(k, C, 3, RDEF_TT), S(bold=True, h=2, fmt=fmt_k(k)))
        else:
            v = day_counts.get(k) if day_counts else None
            t.put(3, c, "" if v is None else v, S(bold=True, h=2, fmt=NUM))
        t.put(4, c, daily_target(k, mt), S(fore=GREY, italic=True, h=2, fmt=fmt_k(k)))
        if day_counts:
            a_ = div(day_counts.get(RDEF_TT[k][0]), day_counts.get(RDEF_TT[k][1])) if k in RDEF_TT else day_counts.get(k)
        else:
            a_ = None
        dt_ = daily_target(k, mt)
        if isinstance(dt_, dict):
            v_ = mt.get(k)
            b_ = round(v_ / dim) if v_ else None
        else:
            b_ = _num(dt_)
        p_ = (a_ / b_) if (_num(a_) is not None and b_) else None
        t.put(5, c, F(f'IFERROR(ROUND({ref(c, 3)}/{ref(c, 4)},4),"")'),
              S(YELLOW if lech10(p_) else WHITE, h=2, fmt=PCT))
        t.dyn.add((5, c))
        t.put(6, c, "", S())
    return t


# ---------- Bảng 5: Tích lũy tháng từng sale ----------
L_KEYS = ["lead", "lzcd", "lz", "ql", "qlchot", "donql", "don", "dt", "dk", "cr", "cr1", "cr2", "cr3", "cr4", "vps", "vpl", "vplz"]


L_HEAD = dict(HEAD, don="Đơn", dt="DT", dk="DT dự kiến")


def build_luyke(rep, kq, dk, mt, dim=30):
    t = Table(7, 1 + len(L_KEYS), label_w=150, w=95)
    t.put(1, 1, "", S(NAVY))
    C = {}
    for j, k in enumerate(L_KEYS, 2):
        t.put(1, j, "ECOM" if j == 2 else "", S(TEAL, WHITE, True))
        t.put(2, j, L_HEAD[k], S(L_TEAL, bold=True))
        C[k] = j
    t.merge(1, 2, 1, 1 + len(L_KEYS))
    t.put(2, 1, f"T{rep.month} (đến {rep:%d/%m})", S(L_LAV, bold=True, h=0))
    t.put(3, 1, "Kết quả", S(L_LAV, bold=True, h=0))
    t.put(4, 1, f"Mục tiêu T{rep.month}", S(L_LAV, bold=True, h=0))
    t.put(5, 1, F(f'"MT theo tiến độ ("&{DONE}&"/"&{DAYS}&")"'), S(L_LAV, bold=True, h=0))
    t.put(6, 1, "% đạt", S(L_LAV, bold=True, h=0))
    t.put(7, 1, "Đánh giá", S(L_LAV, bold=True, h=0))
    full = lambda v: None if v is None else round(v)          # DT ghi số đồng đầy đủ (không đổi sang triệu)
    for k, c in C.items():
        f_ = fmt_k(k)
        # Kết quả
        if k in RDEF_TT:
            v = rf(k, C, 3, RDEF_TT)
        elif k == "dt":
            v = full(kq.get("dt"))
        elif k == "dk":
            v = full(dk)
        else:
            v = kq.get(k)
        t.put(3, c, "" if v is None else v, S(bold=True, h=2, fmt=f_))
        # Mục tiêu
        if k == "cr" or k in MONEY_RATIOS:
            v = rf(k, C, 4, RDEF_MT)
        elif k == "lzcd":
            v = None if mt.get("lzcd") is None else F(f'IFERROR(ROUND({ref(C["lead"], 4)}*{ref(C["cr3"], 4)},0),"")')
        elif k in ("dt", "dk"):
            v = full(mt.get("dt"))
        elif k == "qlchot":
            v = None
        elif k.startswith("cr"):
            v = None if mt.get(k) is None else round(mt[k], 4)
        else:
            v = None if mt.get(k) is None else round(mt[k])
        t.put(4, c, "" if v is None else v, S(h=2, fmt=f_))
        # MT theo tiến độ
        m = ref(c, 4)
        if k in CUM:
            v = F(f'IF({m}="","",ROUND({m}*{DONE}/{DAYS},0))')
        else:
            v = F(f'IF({m}="","",{m})')
        t.put(5, c, v, S(h=2, fmt=f_))
        if k in ("dt", "dk"):
            a_ = dk if k == "dk" else kq.get("dt")
        elif k in RDEF_TT:
            a_ = div(kq.get(RDEF_TT[k][0]), kq.get(RDEF_TT[k][1]))
        else:
            a_ = kq.get(k)
        m_ = mt.get("dt") if k in ("dt", "dk") and mt.get("dt") else (
            div(mt.get(RDEF_MT[k][0]), mt.get(RDEF_MT[k][1])) if k in RDEF_MT else mt.get(k))
        if m_ and k in CUM:
            m_ = m_ * rep.day / dim
        p_ = (a_ / m_) if (isinstance(a_, (int, float)) and m_) else None
        t.put(6, c, F(f'IFERROR(ROUND({ref(c, 3)}/{ref(c, 5)},4),"")'),
              S(YELLOW if lech10(p_) else WHITE, h=2, fmt=PCT))
        t.dyn.add((6, c))
        t.put(7, c, "", S())
    return t


# ======================= TÀI LIỆU =======================
def classify(sheet_blocks):
    """Nhận diện các bảng đã có trong mục B qua ô đầu bảng."""
    found, pending = {}, None
    sales = {}
    for b in sheet_blocks:
        ss, sid = split_sheet_token(b["sheet"]["token"])
        g = peek(ss, sid, "A1:B2")                       # chỉ cần 4 ô đầu để nhận diện bảng
        a1 = norm(cell_str(g[0][0])) if g and g[0] else ""
        b1 = norm(cell_str(g[0][1])) if g and len(g[0]) > 1 else ""
        a2 = norm(cell_str(g[1][0])) if len(g) > 1 and g[1] else ""
        if a1 == "luong":
            found["t1"] = b
        elif a1 == "sale" and b1 == "thang":
            found["t2"] = b
        elif a1 == "du an":
            found["t3"] = b
        elif a1 == "ngay" and b1 == "ecom":
            found["t4"] = b
        elif a1 == "" and b1 == "ecom" and a2.startswith("t"):
            pending = b                                     # bảng tích lũy của 1 sale
        elif a1 == "ngay" and b1 == "sale":
            name = cell_str(g[1][1]).strip() if len(g) > 1 and len(g[1]) > 1 else ""
            sales[norm(name)] = (pending, b)
            pending = None
    return found, sales


def find_pos_template_blocks(blocks):
    """Lấy kiểu chữ/tiêu đề bên Team POS để mục Ecom trông giống hệt."""
    want = {}
    for b in blocks:
        t = norm(block_text(b).strip())
        if t == "muc tieu:" and "muctieu" not in want:
            want["muctieu"] = b
        elif t == "ket qua team pos" and "ketqua" not in want:
            want["ketqua"] = b
        elif DATE_HEAD.match(t) and "ngay" not in want:
            want["ngay"] = b
        elif t == "ket qua ca nhan pos" and "canhan" not in want:
            want["canhan"] = b
        elif "->" in t and norm(TEMPLATE_OWNER) in t and is_heading(b) and "sale" not in want:
            want["sale"] = b
        elif t == "tich luy thang" and "luyke" not in want:
            want["luyke"] = b
        elif t.startswith("ket qua ngay") and "kqngay" not in want:
            want["kqngay"] = b
    return want


def write_safe(ss, sid, t, first, name):
    """write_table + chờ rồi thử lại khi bị Lark giới hạn tốc độ."""
    for lan in range(1, 6):
        try:
            write_table(ss, sid, t, first=first)
            break
        except RuntimeError as e:
            if "giới hạn tốc độ" not in str(e) or lan == 5:
                raise
            print(f"   [CHỜ] Lark giới hạn tốc độ, thử lại {name} sau {15 * lan}s...")
            time.sleep(15 * lan)
    time.sleep(1)                                        # giãn nhịp giữa 2 bảng


def ensure_rows(ss, sid, need):
    """Bảng có sẵn thiếu dòng (thêm sale mới) -> nối thêm ở cuối trước khi ghi."""
    have = call("GET", f"/sheets/v3/spreadsheets/{ss}/sheets/{sid}")["sheet"]["grid_properties"]["row_count"]
    if have < need:
        call("POST", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
             body={"dimension": {"sheetId": sid, "majorDimension": "ROWS", "length": need - have}})


def merge_sale_names(ss, sid, n_sales):
    """Gộp ô tên sale (cột A, 3 dòng/sale) ở bảng mục tiêu từng sale, cho cả các dòng mới thêm."""
    for n in range(n_sales):
        r = 3 + 3 * n
        try:
            call("POST", f"/sheets/v2/spreadsheets/{ss}/merge_cells",
                 body={"range": f"{sid}!A{r}:A{r + 2}", "mergeType": "MERGE_ALL"})
        except RuntimeError:
            pass                                         # đã gộp sẵn


def _write_pair(pair, tabs, name):
    for b, t in zip(pair, tabs):
        ss, sid = split_sheet_token(b["sheet"]["token"])
        write_safe(ss, sid, t, False, name)
    print(f"   Đã cập nhật {name}.")


# ======================= MAIN =======================
def main_ecom(run, run_day):
    rep = run_day - dt.timedelta(days=1)                         # ngày báo cáo = hôm qua
    pm = rep.replace(day=1) - dt.timedelta(days=1)
    cur_keys = {f"{rep.month}{rep.year}", f"{rep.month:02d}{rep.year}"}
    prev_keys = {f"{pm.month}{pm.year}", f"{pm.month:02d}{pm.year}"}
    dim = calendar.monthrange(rep.year, rep.month)[1]
    print(f"Ngày chạy: {run_day:%d/%m/%Y} | báo cáo đến: {rep:%d/%m/%Y}")

    set_token()

    # --- Mục tiêu Sales (ECOM) ---
    all_mt = load_mt(cur_keys | prev_keys)
    is_ecom = lambda r: text(r.get("pos/ecom")).upper() == "ECOM"
    cur_recs = [r for r in all_mt if text(r.get("thang")) in cur_keys and is_ecom(r)]
    if not cur_recs:
        sys.exit("[LỖI] Bảng Mục tiêu Sales không có dòng ECOM cho tháng này.")
    sales = [text(r.get("sales")) for r in cur_recs]
    mts = {text(r.get("sales")): mt_of(r) for r in cur_recs}
    print(f"Sale Ecom tháng {rep.month}: {', '.join(sales)}")

    # sale Ecom của tháng trước theo Base (gồm cả người đã nghỉ) để tổng tháng trước không bị hụt
    prev_sales = [text(r.get("sales")) for r in all_mt
                  if text(r.get("thang")) in prev_keys and is_ecom(r)] or sales

    # --- Báo cáo Ecom ---
    rows = read_ecom(sorted(cur_keys | prev_keys))
    by_sale_cur, by_sale_prev = {}, {}
    for r in rows:
        m = text(r.get(norm(MONTH_FIELD)))
        d = parse_date(r.get("ngay"))
        name = text(r.get("sale"))
        if not d or not name:
            continue
        if m in cur_keys and d <= rep:
            by_sale_cur.setdefault(name, []).append((d, r))
        elif m in prev_keys:
            by_sale_prev.setdefault(name, []).append((d, r))
    extra = set(by_sale_cur) - set(sales)
    if extra:
        print(f"[CHÚ Ý] Có trong bảng Ecom nhưng không có mục tiêu ECOM tháng này: {', '.join(sorted(extra))}")

    cum = {s: counts_of([r for _, r in by_sale_cur.get(s, [])]) for s in sales}            # tích lũy tháng
    prev = {s: counts_of([r for _, r in by_sale_prev.get(s, [])]) if by_sale_prev.get(s) else None for s in sales}
    day, day_date = {}, {}
    for s in sales:
        lst = by_sale_cur.get(s, [])
        if lst:
            dmax = max(d for d, _ in lst)
            day[s] = counts_of([r for d, r in lst if d == dmax])
            day_date[s] = dmax
    team_day_date = max(day_date.values()) if day_date else rep
    team_day = counts_of([r for s in sales for d, r in by_sale_cur.get(s, []) if d == team_day_date])

    keys_sum = ["lead", "lzcd", "lz", "ql", "donql", "don", "dt", "dk"]
    mt_team = {k: sum_mt(mts.values(), k) for k in keys_sum}
    for k in ("cr1", "cr2", "cr3", "cr4"):                 # tỉ lệ mục tiêu cả team tính từ tổng
        mt_team[k] = ratios(mt_team, mt=True)[k]
    kq_team = {k: sum(cum[s][k] for s in sales) for k in E_COUNT_KEYS}
    kq_team["dk"] = sum_mt(mts.values(), "dk")
    prev_all = [counts_of([r for _, r in by_sale_prev.get(s, [])]) for s in prev_sales]
    prev_team = {k: sum(c[k] for c in prev_all) for k in E_COUNT_KEYS}
    n_prev = len(prev_sales)

    # --- Tài liệu ---
    doc_id, blocks = cached("doc", load_doc)
    st, en = ecom_region(blocks)
    if st is None:
        sys.exit("[LỖI] Không tìm thấy mục 'B. Team Ecom' trong tài liệu.")
    region = blocks[st:en]
    found, doc_sales = classify([b for b in region if b["block_type"] == 30])
    tplb = find_pos_template_blocks(blocks)
    parent = blocks[st]["parent_id"]
    children = call("GET", f"/docx/v1/documents/{doc_id}/blocks/{parent}")["block"]["children"]
    if en is not None and blocks[en]["block_id"] in children:
        idx = children.index(blocks[en]["block_id"])
    else:
        idx = len(children)
    ins = Inserter(doc_id, parent, idx, run)
    act = "TẠO" if run else "Sẽ tạo"

    cur_key, prev_key = f"{rep.month}{rep.year}", f"{pm.month}{pm.year}"
    tables = [
        ("t1", "Mục tiêu team Ecom", build_t1(cur_key, prev_key, mt_team, prev_team, len(sales), n_prev),
         ("muctieu", "Mục tiêu:")),
        ("t2", "Mục tiêu từng sale Ecom", build_t2(sales, mts, prev, rep.month, pm.month), None),
        ("t3", "Kết quả Team Ecom", build_t3(rep, dim, kq_team, mt_team), ("ketqua", "Kết quả Team Ecom")),
        ("t4", f"Kết quả ngày team ({team_day_date:%d/%m})",
         build_daily(team_day, f"{team_day_date.day}/{team_day_date.month}/{team_day_date.year}", mt_team, dim=dim),
         ("ngay", f"Kết quả {rep:%d/%m}")),
    ]
    print("\n=== Bảng chung Team Ecom ===")
    for key, name, t, head in tables:
        if key in found:
            ss, sid = split_sheet_token(found[key]["sheet"]["token"])
            if run:
                ensure_rows(ss, sid, t.rows)
                write_safe(ss, sid, t, False, name)
                if key == "t2":
                    merge_sale_names(ss, sid, len(sales))
                print(f"   Đã cập nhật: {name}")
            else:
                t.preview(f"{name} (cập nhật):")
        else:
            print(f"   {act}: {name}")
            if head:
                ins.text(text_block(tplb.get(head[0]), head[1]))
            ss, sid = ins.sheet(t.rows, t.cols)
            if run:
                write_safe(ss, sid, t, True, name)
            else:
                t.preview(f"{name} (mới):")

    # tiêu đề "Kết quả cá nhân Ecom"
    if not any(norm(block_text(b)) == "ket qua ca nhan ecom" for b in region):
        print(f"   {act}: tiêu đề 'Kết quả cá nhân Ecom'")
        ins.text(text_block(tplb.get("canhan"), "Kết quả cá nhân Ecom", fallback_type=4))

    # --- sale chỉ có trong bảng Báo cáo Ecom (chưa có mục tiêu) -> chỉ tạo/cập nhật mục cá nhân ---
    for s in sorted(extra):
        if norm(s) in {norm(x) for x in sales}:            # chỉ khác hoa/thường, khoảng trắng... -> không tạo trùng
            print(f"[CHÚ Ý] Tên '{s}' trong bảng Ecom viết khác bảng Mục tiêu -> số liệu dòng này chưa được cộng.")
            continue
        lst = by_sale_cur[s]
        dmax = max(d for d, _ in lst)
        cum[s] = counts_of([r for _, r in lst])
        day[s] = counts_of([r for d, r in lst if d == dmax])
        day_date[s] = dmax
        mts[s] = mt_of(None)                               # mục tiêu để trống
        sales.append(s)

    # --- Từng sale ---
    jobs = []                                                    # các bảng sale cũ: ghi lần lượt, tránh bị Lark chặn
    for s in sales:
        print(f"\n=== {s} ===")
        dd = day_date.get(s)
        ds = f"{dd.day}/{dd.month}/{dd.year}" if dd else f"{rep.day}/{rep.month}/{rep.year}"
        t_l = build_luyke(rep, cum[s], mts[s].get("dk"), mts[s], dim)
        t_d = build_daily(day.get(s), ds, mts[s], sale=s, dim=dim)
        if not dd:
            print("   [CHÚ Ý] Chưa có dòng nào trong bảng Ecom tháng này -> bảng ngày để trống.")
        pair = doc_sales.get(norm(s))
        if pair and pair[0] and pair[1]:
            if run:
                jobs.append(lambda p=pair, tt=(t_l, t_d), n=s: _write_pair(p, tt, n))
            else:
                t_l.preview("Tích lũy tháng (cập nhật):")
                t_d.preview("Kết quả ngày (cập nhật):")
        else:
            print(f"   {act} mục mới cho {s}")
            ins.text(text_block(tplb.get("sale"), f"{s} -> ", fallback_type=6))
            ins.text(text_block(tplb.get("luyke"), "Tích lũy tháng"))
            ss, sid = ins.sheet(t_l.rows, t_l.cols)
            if run:
                write_safe(ss, sid, t_l, True, s)
            else:
                t_l.preview("Tích lũy tháng (mới):")
            ins.text(text_block(tplb.get("kqngay"), "Kết quả ngày"))
            ss, sid = ins.sheet(t_d.rows, t_d.cols)
            if run:
                write_safe(ss, sid, t_d, True, s)
            else:
                t_d.preview("Kết quả ngày (mới):")

    for job in jobs:
        job()
    for k in doc_sales:
        if k not in {norm(s) for s in sales}:
            print(f"\n[CHÚ Ý] Mục của sale '{k}' không có mục tiêu ECOM tháng này -> không cập nhật.")
    print("\n=== Tiêu đề ngày (mục B) ===")
    update_date_headings(doc_id, region, rep, run)
    if not run:
        print("\nĐÂY LÀ CHẠY THỬ. Thêm --run để ghi thật.")