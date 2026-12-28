# -*- coding: utf-8 -*-
"""pos.py - báo cáo Team POS (3 bảng chung team + 2 bảng riêng từng sale)."""
from core import *
from data import *
import time

# Định dạng hiển thị
PCT_KEYS = ("cr", "cr1", "cr2")          # các chỉ số hiển thị dạng %

# Tên trên tiêu đề mục trong tài liệu khác tên sale trong Base -> khai báo ở đây.
# Cả hai vế viết đã chuẩn hóa (không dấu, chữ thường); vế trái = phần trước dấu "->" của tiêu đề mục.
SECTION_ALIAS = {"nong thuy phuong": "phuong phuong"}   # "Nông Thúy Phương -> Gánh Team" = sale "Phương Phương"
# Mục trong tài liệu KHÔNG thuộc báo cáo tự động: bỏ qua hoàn toàn (cùng cách ghi tên như trên).
IGNORE_SECTIONS = set()

# Đánh giá: False = để trống dòng Đánh giá
DANH_GIA_ON = False


DANH_GIA = [(1.30, "Rất tốt", "#A9D08E"),
            (1.10, "Tốt", "#C6E0B4"),
            (0.85, "Đạt", "#FFE699"),
            (0.00, "Chưa đạt", "#F4B183")]

# Cột trong bảng -> tên trường trong Base; cộng dồn = tính theo tiến độ thời gian
COLS = {
    "lead":            ("Lead", "Lead", True, 1),
    "ql":              ("QL", "QL", True, 1),
    "don":             ("Đơn hàng", "Đơn hàng", True, 1),
    "dt":              ("Doanh thu", "Doanh thu", True, 1),
    "dt du kien":      ("Doanh thu", "Doanh thu (DK)", True, 1),   # MT dùng DT mục tiêu, KQ dùng DT dự kiến
    "cr":              ("CR", "CR", False, 1),
    "cr1":             ("CR1", "CR1", False, 1),
    "cr2":             ("CR2", "CR2", False, 1),
    "vps":             ("VPS", "VPS", False, 1),
    "vpl":             ("VPL", "VPL", False, 1),
}


def danh_gia(p):
    if not DANH_GIA_ON:
        return "", None
    if p is None:
        return "–", None
    for th, label, color in DANH_GIA:
        if p >= th:
            return label, color
    return DANH_GIA[-1][1], DANH_GIA[-1][2]


def compute(L, rec, frac):
    """Trả về dict {(row_label_key, col_index): value} và màu Đánh giá."""
    rows = {}
    for key in ("ket qua", "muc tieu", "tien do", "% dat", "danh gia"):
        for i, lab in enumerate(L["labels"]):
            if (key == "muc tieu" and lab.startswith("muc tieu")) or \
               (key == "tien do" and "tien do" in lab) or \
               (key == "% dat" and lab.startswith("%")) or \
               (key in ("ket qua", "danh gia") and lab.startswith(key)):
                rows[key] = i
    missing = {"ket qua", "muc tieu", "tien do", "% dat", "danh gia"} - rows.keys()
    if missing:
        sys.exit(f"[LỖI] Bảng mẫu thiếu dòng: {missing}. Nhãn hiện có: {L['labels']}")

    cells, colors = {}, {}
    groups = [("", L["du"], L["dby"] - 1), ("dby | ", L["dby"], L["dby_end"])]
    for prefix, c1, c2 in groups:
        for c in range(c1 - 1, c2):
            h = L["headers"][c]
            if h not in COLS:
                continue
            mt_name, tt_name, additive, scale = COLS[h]
            mt = num(rec.get(norm(f"{prefix}{mt_name} (MT)")))
            tt_key = norm(f"{prefix}{tt_name}" + ("" if tt_name.endswith(")") else " (TT)"))
            kq = num(rec.get(tt_key))
            nd = 4 if h.startswith("cr") else 0        # tỉ lệ: 4 số lẻ (hiện %); còn lại (kể cả DT/VPS/VPL) ghi số đồng đầy đủ
            sc = lambda v: None if v is None else (round(v, 4) if nd else round(v))
            kq_s, mt_s = sc(kq), sc(mt)
            td = None
            if mt_s is not None:
                td = round(mt_s * frac) if additive else mt_s
            pct = (kq_s / td) if (kq_s is not None and td) else None
            label, color = danh_gia(pct)
            for key, val in (("ket qua", kq_s), ("muc tieu", mt_s), ("tien do", td),
                             ("% dat", pct), ("danh gia", label)):
                cells[(rows[key], c)] = "" if val is None else val
            if color:
                colors[(rows["danh gia"], c)] = color
    return rows, cells, colors


# ---------------- bảng Kết quả ngày ----------------
# cột bảng ngày -> (trường kết quả trong Base ngày, trường MT trong Base mục tiêu, cộng dồn?)
NGAY_COLS = {
    "tong": {"doanh thu": ("Tổng Doanh thu", ["Doanh thu (MT)", "DBY | Doanh thu (MT)"], True)},
    "du": {
        "leads": ("DU | Lead", ["Lead (MT)"], True),
        "ql": ("DU | QL", ["QL (MT)"], True),
        "don": ("DU | Đơn hàng", ["Đơn hàng (MT)"], True),
        "doanh thu": ("DU | Doanh thu", ["Doanh thu (MT)"], True),
        "cr": ("DU | CR", ["CR (MT)"], False),
        "cr1": ("DU | CR 1", ["CR1 (MT)"], False),
        "cr2": ("DU | CR 2", ["CR2 (MT)"], False),
        "vps": ("DU | VPS", ["VPS (MT)"], False),
        "vpl": (("DU | Doanh thu", "DU | Lead"), ["VPL (MT)"], False),          # VPL = Doanh thu / Lead
    },
    "dby": {
        "leads": ("DBY | Lead", ["DBY | Lead (MT)"], True),
        "ql": ("DBY | QL", ["DBY | QL (MT)"], True),
        "don": ("DBY | Đơn hàng", ["DBY | Đơn hàng (MT)"], True),
        "doanh thu": ("DBY | Doanh thu", ["DBY | Doanh thu (MT)"], True),
        "cr": ("DBY | CR", ["DBY | CR (MT)"], False),
        "cr1": ("DBY | CR 1", ["DBY | CR1 (MT)"], False),
        "cr2": ("DBY | CR 2", ["DBY | CR2 (MT)"], False),
        "vps": ("DBY | VPS", ["DBY | VPS (MT)"], False),
        "vpl": (("DBY | Doanh thu", "DBY | Lead"), ["DBY | VPL (MT)"], False),
    },
    "dk": {"doanh thu du kien": ("Tổng Doanh thu dự kiến", ["Doanh thu (MT)", "DBY | Doanh thu (MT)"], True)},
}


def compute_ngay(L, rec_day, rec_mt, dim):
    rows = {"ket qua": 2}
    for i, lab in enumerate(L["labels"]):
        if lab.startswith("muc tieu"):
            rows["muc tieu"] = i
        elif lab.startswith("%"):
            rows["% dat"] = i
        elif lab.startswith("danh gia"):
            rows["danh gia"] = i
    missing = {"muc tieu", "% dat", "danh gia"} - rows.keys()
    if missing:
        sys.exit(f"[LỖI] Bảng Kết quả ngày mẫu thiếu dòng: {missing}. Nhãn: {L['labels']}")
    cells = {}
    for c in range(2, L["cols"]):
        if c == 2:
            grp = "tong"
        elif L["du"] - 1 <= c < L["dby"] - 1:
            grp = "du"
        elif L["dby"] - 1 <= c < L["dby_end"]:
            grp = "dby"
        else:
            grp = "dk"
        spec = NGAY_COLS[grp].get(L["headers"][c])
        if not spec:
            continue
        kq_field, mt_fields, additive = spec
        nd = 4 if L["headers"][c].startswith("cr") else 0
        if isinstance(kq_field, tuple):                   # chỉ số tính từ 2 trường: tử / mẫu
            a_ = num(rec_day.get(norm(kq_field[0]))) if rec_day else None
            b_ = num(rec_day.get(norm(kq_field[1]))) if rec_day else None
            kq = a_ / b_ if (a_ is not None and b_) else None
        else:
            kq = num(rec_day.get(norm(kq_field))) if rec_day else None
        mts = [num(rec_mt.get(norm(f))) for f in mt_fields] if rec_mt else []
        mts = [m for m in mts if m is not None]
        mt = sum(mts) if mts else None
        target = None
        if mt is not None:
            target = round(mt / dim) if additive else (round(mt, 4) if nd else round(mt))
        if kq is not None and not additive:
            kq = round(kq, 4) if nd else round(kq)
        pct = (kq / target) if (kq is not None and target) else None
        target_cell = target
        if mt is not None and additive:
            target_cell = F(f"ROUND({fnum(mt)}/{DAYS},0)")
        for key, val in (("ket qua", kq), ("muc tieu", target_cell), ("% dat", pct), ("danh gia", "")):
            cells[(rows[key], c)] = "" if val is None else val
    return rows, cells


# ---------------- 3 bảng chung team ----------------
MNAME = {"dt": "Doanh thu", "lead": "Lead", "ql": "QL", "donql": "Đơn QL", "don": "Đơn hàng",
         "cr": "CR", "cr1": "CR1", "cr2": "CR2", "vps": "VPS", "vpl": "VPL"}


COUNT_KEYS = ["lead", "ql", "donql", "don", "dt"]


HDR2KEY = {"doanh thu": "dt", "doanh thu (tr)": "dt", "lead": "lead", "ql": "ql", "don ql": "donql",
           "don hang": "don", "cr": "cr", "cr1": "cr1", "cr2": "cr2", "vps": "vps", "vpl": "vpl",
           "nhan su": "ns", "doanh thu / nhan su": "dtns", "lead / nhan su": "leadns",
           "doanh thu dby": "dby", "doanh thu tong": "tong", "luong": "luong", "thang": "thang"}


DEFAULT_FORMULA_MT = {"ql", "donql", "cr", "vps", "vpl"}


def metric(rec, key, kind, dby=False):
    """kind = MT/TT. Đơn QL (TT) không có trong Base -> tính QL x CR2."""
    if rec is None:
        return None
    pre = "DBY | " if dby else ""
    v = num(rec.get(norm(f"{pre}{MNAME[key]} ({kind})")))
    if v is None and key == "donql":
        ql, cr2 = metric(rec, "ql", kind, dby), metric(rec, "cr2", kind, dby)
        if ql is not None and cr2 is not None:
            v = round(ql * cr2)
    return v


def ql_chot_tt(rec, dby=False):
    """QL đã chốt (TT) trong Base."""
    if rec is None:
        return None
    pre = "DBY | " if dby else ""
    return num(rec.get(norm(f"{pre}QL đã chốt (TT)")))


def ratio_formula(key, C, r):
    """Công thức chỉ số tỉ lệ theo các cột trong cùng dòng r."""
    defs = {"cr1": ("ql", "lead"), "cr2": ("donql", "ql"), "cr": ("don", "lead"),
            "vps": ("dt", "don"), "vpl": ("dt", "lead"),
            "dtns": ("dt", "ns"), "leadns": ("lead", "ns")}
    a, b = defs[key]
    if a not in C or b not in C:
        return None
    nd = 4 if key in PCT_KEYS else 0          # tỉ lệ: 4 chữ số (hiện %), còn lại làm tròn số nguyên
    return F(f'IFERROR(ROUND({C[a]}{r}/{C[b]}{r},{nd}),"")')


def mt_cell(key, C, r, value, fkeys):
    """Ô mục tiêu: trường nhập ở Base -> giá trị; trường công thức ở Base -> công thức."""
    if key not in fkeys:
        return "" if value is None else value
    pairs = {"ql": ("cr1", "lead"), "donql": ("cr2", "ql"), "don": ("cr", "lead")}
    if key in pairs:                          # số lượng = số gốc x tỉ lệ (nếu tỉ lệ là số nhập)
        ratio, base_k = pairs[key]
        if ratio not in fkeys and ratio in C and base_k in C:
            return F(f'IFERROR(ROUND({C[base_k]}{r}*{C[ratio]}{r},0),"")')
        return "" if value is None else value
    f = ratio_formula(key, C, r) if key in ("cr1", "cr2", "cr", "vps", "vpl") else None
    return f if f else ("" if value is None else value)


def find_cols(g, header_rows):
    C = {}
    ncol = max(len(x) for x in g)
    for c in range(ncol):
        for hr in header_rows:
            h = norm(cell_str(g[hr][c])) if c < len(g[hr]) else ""
            if h in HDR2KEY and HDR2KEY[h] not in C:
                C[HDR2KEY[h]] = col_letter(c + 1)
                break
    return C


def ensure_donql_col(ss, sid, g, header_row, run):
    """Thêm cột Đơn QL bên trái cột Đơn hàng nếu chưa có. Trả về True nếu đã thêm."""
    hdr = [norm(cell_str(x)) for x in g[header_row]]
    if "don ql" in hdr or "don hang" not in hdr:
        return False
    i0 = hdr.index("don hang")
    print(f"   {'Thêm' if run else 'Sẽ thêm'} cột 'Đơn QL' trước cột {col_letter(i0 + 1)} (Đơn hàng)")
    if run:
        call("POST", f"/sheets/v2/spreadsheets/{ss}/insert_dimension_range",
             body={"dimension": {"sheetId": sid, "majorDimension": "COLUMNS",
                                 "startIndex": i0, "endIndex": i0 + 1}, "inheritStyle": "AFTER"})
        call("PUT", f"/sheets/v2/spreadsheets/{ss}/values",
             body={"valueRange": {"range": f"{sid}!{col_letter(i0 + 1)}{header_row + 1}:{col_letter(i0 + 1)}{header_row + 1}",
                                  "values": [["Đơn QL"]]}})
    return True


def print_rows(title, rows_out):
    print(f"   {title}")
    for row in rows_out:
        print("      | " + " | ".join(show(x) for x in row))


def tpl_col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def fill_team_table(blk, cur, prev, cur_key, prev_key, run):
    """Bảng 1: DU / DBY / Tổng x (MT tháng này, TT tháng trước, Thay đổi)."""
    ss, sid = split_sheet_token(blk["sheet"]["token"])
    g, _, ncol = read_grid(ss, sid, "FormattedValue")
    if ensure_donql_col(ss, sid, g, 0, run) and run:
        g, _, ncol = read_grid(ss, sid, "FormattedValue")
    C = find_cols(g, [0])
    if not run and "donql" not in C:                 # chạy thử: giả lập cột mới
        C = {k: col_letter(i + 1) for i, k in enumerate(
            ["luong", "thang", "dt", "lead", "cr", "ql", "cr1", "cr2", "donql", "don", "vps", "vpl", "ns", "dtns", "leadns"])}
        ncol += 1
    starts = {}
    for i, row in enumerate(g):
        lab = norm(cell_str(row[0])) if row else ""
        if lab in ("du", "dby", "tong"):
            starts[lab] = i
    if set(starts) != {"du", "dby", "tong"}:
        print(f"   [BỎ QUA] Bảng mục tiêu team: không thấy đủ dòng DU/DBY/Tổng ({list(starts)})")
        return

    def sums(recs, kind, dby):
        out = {}
        for k in COUNT_KEYS:
            vals = [metric(r, k, kind, dby) for r in recs]
            vals = [v for v in vals if v is not None]
            out[k] = round(sum(vals)) if vals else None        # số lượng làm tròn, không để số lẻ
        return out

    data, qlc = {}, {}
    for grp, dby in (("du", False), ("dby", True)):
        data[grp] = {"mt": sums(cur, "MT", dby), "tt": sums(prev, "TT", dby)}
        vals = [ql_chot_tt(r_, dby) for r_ in prev]
        vals = [v for v in vals if v is not None]
        qlc[grp] = sum(vals) if vals else None
    qlc["tong"] = (qlc["du"] or 0) + (qlc["dby"] or 0) or None
    ns = {"mt": len(cur), "tt": len(prev)}

    out = {}
    for grp in ("du", "dby", "tong"):
        r0 = starts[grp] + 1                      # số dòng trong sheet (1-based)
        for j, kind in enumerate(("mt", "tt")):
            r = r0 + j
            row = {"thang": cur_key if kind == "mt" else prev_key}
            for k in COUNT_KEYS:
                if grp == "tong":
                    a, b = starts["du"] + 1 + j, starts["dby"] + 1 + j
                    row[k] = F(f"N({C[k]}{a})+N({C[k]}{b})") if k in C else ""
                else:
                    v = data[grp][kind][k]
                    row[k] = "" if v is None else v
            for k in ("cr1", "cr2", "cr", "vps", "vpl"):
                row[k] = ratio_formula(k, C, r) or ""
            if kind == "tt" and qlc[grp] and "donql" in C and "cr2" in C:   # CR2 TT = Đơn QL / QL đã chốt
                row["cr2"] = F(f'IFERROR(ROUND({C["donql"]}{r}/{fnum(qlc[grp])},4),"")')
            if grp in ("du", "tong") and "ns" in C:
                row["ns"] = ns[kind] if grp == "du" else F(f"{C['ns']}{starts['du'] + 1 + j}")
                row["dtns"] = ratio_formula("dtns", C, r) or ""
                row["leadns"] = ratio_formula("leadns", C, r) or ""
            out[r] = row
        r = r0 + 2
        row = {"thang": "Thay đổi"}
        for k, colL in C.items():
            if k in ("luong", "thang"):
                continue
            row[k] = F(f'IFERROR(ROUND({colL}{r0}/{colL}{r0 + 1}-1,4),"")')
        out[r] = row

    # dựng các dòng từ cột B đến cột cuối
    last = max(ncol, max(tpl_col_index(x) for x in C.values()))
    rows_out, vr = [], []
    for r in sorted(out):
        line = [""] * (last - 1)
        for k, colL in C.items():
            if k == "luong":
                continue
            idx = tpl_col_index(colL) - 2
            if 0 <= idx < len(line) and k in out[r]:
                line[idx] = out[r][k]
        rows_out.append(line)
        vr.append({"range": f"{sid}!B{r}:{col_letter(last)}{r}", "values": [line]})
    if not run:
        print_rows("Bảng mục tiêu team (từ cột Tháng):", rows_out)
        return
    call("POST", f"/sheets/v2/spreadsheets/{ss}/values_batch_update", body={"valueRanges": vr})
    fm = []
    for grp in ("du", "dby", "tong"):
        r0 = starts[grp] + 1
        val = {tpl_col_index(colL): (FMT_PCT if k in PCT_KEYS else FMT_NUM)
               for k, colL in C.items() if k not in ("luong", "thang")}
        chg = {tpl_col_index(colL): FMT_PCT for k, colL in C.items() if k not in ("luong", "thang")}
        fm += row_format_items(r0, val) + row_format_items(r0 + 1, val) + row_format_items(r0 + 2, chg)
    set_format(ss, sid, fm)
    print("   Đã cập nhật bảng mục tiêu team (đã làm tròn, đổi % cho CR/CR1/CR2 và dòng Thay đổi).")


def fill_sale_table(blk, cur, prev_by_name, cur_m, prev_m, fkeys, run):
    """Bảng 2: mỗi sale 3 dòng: T{m} (MT), T{m-1} (TT), Thay đổi.
    Tự nhận sale theo TÊN: sale mới trong Base -> thêm nhóm dòng ở cuối bảng; sale không còn trong tháng -> xóa nhóm dòng."""
    ss, sid = split_sheet_token(blk["sheet"]["token"])
    g, nrow, ncol = read_grid(ss, sid, "FormattedValue", use_cache=True)
    if ensure_donql_col(ss, sid, g, 1, run) and run:
        g, nrow, ncol = read_grid(ss, sid, "FormattedValue")
    C = find_cols(g, [1, 0])
    if not run and "donql" not in C:
        keys = ["dt", "lead", "cr", "ql", "cr1", "cr2", "donql", "don", "vps", "vpl", "dby", "tong"]
        C = {k: col_letter(i + 3) for i, k in enumerate(keys)}
        ncol += 1
    last = max(ncol, max(tpl_col_index(x) for x in C.values()))

    # các sale đang có trong bảng (nhóm 3 dòng bắt đầu từ dòng 3, cột A = tên, cột B = "T.. (MT)")
    groups_now = 0
    while 2 + 3 * groups_now < len(g) and len(g[2 + 3 * groups_now]) > 1 and \
            norm(cell_str(g[2 + 3 * groups_now][1])).endswith("(mt)"):
        groups_now += 1
    existing = [cell_str(g[2 + 3 * k][0]).strip() if g[2 + 3 * k] else "" for k in range(groups_now)]
    cur_by = {norm(text(rec.get("sales"))): rec for rec in cur}
    exist_norm = [norm(x) for x in existing]

    gone = [k for k, n in enumerate(exist_norm) if n not in cur_by]                 # sale không còn trong tháng
    kept = [k for k, n in enumerate(exist_norm) if n in cur_by]
    new_recs = [rec for rec in cur if norm(text(rec.get("sales"))) not in exist_norm]  # sale mới
    order = [cur_by[exist_norm[k]] for k in kept] + new_recs                          # thứ tự cũ giữ nguyên, sale mới thêm cuối
    for k in gone:
        print(f"   {'Xóa' if run else 'Sẽ xóa'} nhóm dòng của '{existing[k]}' (không còn trong tháng)")
    for rec in new_recs:
        print(f"   {'THÊM' if run else 'Sẽ thêm'} nhóm dòng cho sale mới: {text(rec.get('sales'))}")

    if run:
        for k in sorted(gone, reverse=True):                       # xóa từ dưới lên để không lệch dòng
            call("DELETE", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
                 body={"dimension": {"sheetId": sid, "majorDimension": "ROWS",
                                     "startIndex": 3 + 3 * k, "endIndex": 5 + 3 * k}})
        left = groups_now - len(gone)
        if new_recs:
            start, them = 2 + 3 * left, 3 * len(new_recs)
            # Lark chỉ cho chèn khi endIndex <= số dòng của sheet -> thiếu dòng thì nối thêm ở cuối trước
            so_dong = call("GET", f"/sheets/v3/spreadsheets/{ss}/sheets/{sid}")["sheet"]["grid_properties"]["row_count"]
            if so_dong < start + them:
                call("POST", f"/sheets/v2/spreadsheets/{ss}/dimension_range",
                     body={"dimension": {"sheetId": sid, "majorDimension": "ROWS",
                                         "length": start + them - so_dong}})
            # chỉ chèn khi bên dưới còn nội dung (để không ghi đè); nếu trống thì ghi thẳng vào dòng trống
            if any(cell_str(x).strip() for row in g[2 + 3 * groups_now:] for x in row if x is not None):
                call("POST", f"/sheets/v2/spreadsheets/{ss}/insert_dimension_range",
                     body={"dimension": {"sheetId": sid, "majorDimension": "ROWS",
                                         "startIndex": start, "endIndex": start + them},
                           "inheritStyle": "BEFORE"})
            for k in range(left, left + len(new_recs)):
                r = 3 + 3 * k
                try:
                    call("POST", f"/sheets/v2/spreadsheets/{ss}/merge_cells",
                         body={"range": f"{sid}!A{r}:A{r + 2}", "mergeType": "MERGE_ALL"})
                except RuntimeError:
                    pass

    rows_out, fm = [], []
    for k, rec in enumerate(order):
        r_mt, r_tt, r_ch = 3 + 3 * k, 4 + 3 * k, 5 + 3 * k
        name = text(rec.get("sales"))
        prev = prev_by_name.get(norm(name))
        lines = {r: [""] * last for r in (r_mt, r_tt, r_ch)}

        def put(r, key, val):
            if key in C:
                lines[r][tpl_col_index(C[key]) - 1] = val

        lines[r_mt][0] = name
        lines[r_mt][1], lines[r_tt][1], lines[r_ch][1] = f"T{cur_m} (MT)", f"T{prev_m} (TT)", "Thay đổi"
        for key in ("dt", "lead", "ql", "donql", "don", "cr", "cr1", "cr2", "vps", "vpl"):
            put(r_mt, key, mt_cell(key, C, r_mt, metric(rec, key, "MT"), fkeys))
            if key in COUNT_KEYS:
                v = metric(prev, key, "TT")
                put(r_tt, key, "" if v is None else round(v))
            elif key == "cr2":                           # CR2 từng người: lấy CR2 (TT) trong Base
                v = metric(prev, "cr2", "TT")
                put(r_tt, key, "" if v is None else round(v, 4))
            else:
                put(r_tt, key, ratio_formula(key, C, r_tt) or "")
        put(r_mt, "dby", metric(rec, "dt", "MT", True) or "")
        put(r_tt, "dby", metric(prev, "dt", "TT", True) or "")
        if "tong" in C and "dt" in C:
            for r in (r_mt, r_tt):
                dbyc = f"N({C['dby']}{r})" if "dby" in C else "0"
                put(r, "tong", F(f'IF(AND(N({C["dt"]}{r})=0,{dbyc}=0),"",N({C["dt"]}{r})+{dbyc})'))
        for key, colL in C.items():
            put(r_ch, key, F(f'IFERROR(ROUND({colL}{r_mt}/{colL}{r_tt}-1,4),"")'))
        for r in (r_mt, r_tt, r_ch):
            rows_out.append(lines[r])
        val = {tpl_col_index(colL): (FMT_PCT if key in PCT_KEYS else FMT_NUM) for key, colL in C.items()}
        chg = {tpl_col_index(colL): FMT_PCT for colL in C.values()}
        fm += row_format_items(r_mt, val) + row_format_items(r_tt, val) + row_format_items(r_ch, chg)

    if not run:
        print_rows("Bảng mục tiêu từng sale:", rows_out)
        return
    end_row = 2 + len(rows_out)
    call("PUT", f"/sheets/v2/spreadsheets/{ss}/values",
         body={"valueRange": {"range": f"{sid}!A3:{col_letter(last)}{end_row}", "values": rows_out}})
    set_format(ss, sid, fm)
    print("   Đã cập nhật bảng mục tiêu từng sale.")


def find_target_tables(sheets_all, exclude=()):
    """t1..t3 như cũ; t4 = bảng 'Kết quả ngày' của cả team (bảng NGÀY đầu tiên không thuộc mục cá nhân)."""
    t1 = t2 = t3 = t4 = None
    for b in sheets_all:
        if b["block_id"] in exclude:
            continue
        ss, sid = split_sheet_token(b["sheet"]["token"])
        g = peek(ss, sid, "A1:AD1")                  # chỉ cần dòng 1 để nhận diện bảng
        r1 = [norm(cell_str(x)) for x in g[0]] if g else []
        if r1 and r1[0] == "luong" and not t1:
            t1 = b
        elif "du" in r1 and "doanh thu tong" in r1 and not t2:
            t2 = b
        elif r1 and r1[0] == "du an" and "chi so" in r1 and not t3:
            t3 = b                                    # bảng "Kết quả Team POS" (Dự án | Chỉ số | Kết quả | Mục tiêu | % Đạt | Đánh giá)
        elif r1 and r1[0] == "ngay" and not t4:
            t4 = b                                    # bảng "Kết quả ngày" của cả team
        if t1 and t2 and t3 and t4:
            break
    return t1, t2, t3, t4


def month_agg(recs):
    """Tổng của cả team: thực tế (TT) và mục tiêu (MT) cho DU / DBY."""
    out = {}
    for grp, dby in (("du", False), ("dby", True)):
        d = {}
        for kind in ("TT", "MT"):
            def sm(k):
                vals = [metric(r_, k, kind, dby) for r_ in recs]
                vals = [v for v in vals if v is not None]
                return sum(vals) if vals else None
            lead, ql, don, dt_ = sm("lead"), sm("ql"), sm("don"), sm("dt")
            w = [(metric(r_, "cr2", kind, dby), metric(r_, "ql", kind, dby)) for r_ in recs]
            w = [(c2, q) for c2, q in w if c2 is not None and q]
            cr2 = (sum(c2 * q for c2, q in w) / sum(q for _, q in w)) if w else None     # CR2 MT = Σ(CR2 x QL) / ΣQL
            if kind == "TT":                                   # CR2 thực tế = ΣĐơn QL / ΣQL đã chốt
                dq = [metric(r_, "donql", "TT", dby) for r_ in recs]
                qc = [ql_chot_tt(r_, dby) for r_ in recs]
                dq = [v for v in dq if v is not None]
                qc = [v for v in qc if v is not None]
                if dq and qc and sum(qc):
                    cr2 = sum(dq) / sum(qc)
            dv = (lambda a_, b_: a_ / b_ if (a_ is not None and b_) else None)
            d[kind] = {"leads": lead, "ql": ql, "don hang": don, "doanh thu": dt_,
                       "cr": dv(don, lead), "cr1": dv(ql, lead), "cr2": cr2, "vps": dv(dt_, don),
                       "vpl": dv(dt_, lead)}
        dk = [num(r_.get(norm(("DBY | " if dby else "") + "Doanh thu (DK)"))) for r_ in recs]
        dk = [v for v in dk if v is not None]
        d["DK"] = sum(dk) if dk else None
        out[grp] = d
    return out


# ---------------- bảng "Kết quả Team POS" (dựng cả bảng từ code, không phụ thuộc nhãn có sẵn) ----------------
M_ITEMS = [("Leads", "leads"), ("QL", "ql"), ("Đơn hàng", "don hang"), ("CR", "cr"), ("CR1", "cr1"),
           ("CR2", "cr2"), ("VPS", "vps"), ("VPL", "vpl"), ("Doanh thu", "doanh thu")]
M_CONG_DON = {"leads", "ql", "don hang", "doanh thu", "dk"}          # cộng dồn: so với tiến độ thời gian; còn lại: so với mục tiêu
M_HEAD, M_DU, M_DBY, M_TONG, M_INPUT = "#005F7F", "#C9DAF8", "#D9EAD3", "#FCE5CD", "#FFF27F"
M_RED = "#C00000"


def _month_row(t, r, label, kq, mt, key, frac, back):
    """1 dòng chỉ số: Chỉ số | Kết quả | Mục tiêu | % Đạt | Đánh giá."""
    cong_don = key in M_CONG_DON
    dg, pct = danh_gia_month(kq, mt, cong_don, frac)
    is_pct = key in PCT_KEYS
    rnd = lambda v: "" if v is None else (round(v, 4) if is_pct else round(v))
    f = FMT_PCT if is_pct else FMT_NUM
    t.put(r, 2, label, S(h=0))
    t.put(r, 3, rnd(kq), S(bold=True, h=2, fmt=f))
    t.put(r, 4, rnd(mt) if mt else "", S(h=2, fmt=f))
    if pct is None:
        t.put(r, 5, "", S(h=2, fmt=FMT_PCT))
    else:
        t.put(r, 5, round(pct, 4), S(YELLOW if lech10(pct) else WHITE, GREEN if pct >= 0.95 else M_RED,
                                      True, h=2, fmt=FMT_PCT))
        t.dyn.add((r, 5))
    t.put(r, 6, dg, S(h=2))


def build_month_table(agg, today, dim):
    frac = today.day / dim
    n = len(M_ITEMS)
    t = Table(2 + 2 * n + 2, 6, label_w=90)
    t.widths.update({2: 150, 3: 130, 4: 120, 5: 80, 6: 480})
    heads = ["Dự án", "Chỉ số", f"Kết quả (thực tế T{today.month})", f"Mục tiêu T{today.month}", "% Đạt",
             "Đánh giá (tích lũy: so với tiến độ thời gian; duy trì: so với mục tiêu)"]
    for j, h in enumerate(heads, 1):
        t.put(1, j, h, S(M_HEAD, WHITE, True))
    t.put(2, 1, "Thời gian", S(E_YELLOW, bold=True))
    t.put(2, 2, "Số ngày (nhập)", S(h=0))
    t.put(2, 3, today.day, S(M_INPUT, h=2, fmt=NUM))
    t.put(2, 4, dim, S(M_INPUT, h=2, fmt=NUM))
    t.put(2, 5, round(frac, 4), S(h=2, fmt=PCT))
    t.put(2, 6, f"Đã qua {frac:.1%} thời gian của tháng, còn {dim - today.day} ngày", S(h=2))
    r = 3
    for grp, name, back in (("du", "DU", M_DU), ("dby", "DBY", M_DBY)):
        for i, (label, key) in enumerate(M_ITEMS):
            t.put(r + i, 1, name if i == 0 else "", S(back, bold=True))
            _month_row(t, r + i, label, agg[grp]["TT"][key], agg[grp]["MT"][key], key, frac, back)
        t.merge(r, 1, r + n - 1, 1)
        r += n
    tot = lambda a, b: sum(v for v in (a, b) if v) or None
    tot_tt = tot(agg["du"]["TT"]["doanh thu"], agg["dby"]["TT"]["doanh thu"])
    tot_mt = tot(agg["du"]["MT"]["doanh thu"], agg["dby"]["MT"]["doanh thu"])
    tot_dk = tot(agg["du"]["DK"], agg["dby"]["DK"])
    t.put(r, 1, "Tổng", S(M_TONG, bold=True))
    t.put(r + 1, 1, "", S(M_TONG, bold=True))
    t.merge(r, 1, r + 1, 1)
    _month_row(t, r, "Doanh thu M", tot_tt, tot_mt, "doanh thu", frac, M_TONG)
    _month_row(t, r + 1, "Doanh thu dự kiến", tot_dk, tot_mt, "dk", frac, M_TONG)
    return t


def fill_month_table(blk, recs, today, dim, run):
    ss, sid = split_sheet_token(blk["sheet"]["token"])
    agg = month_agg(recs)
    # in chi tiết CR2 team để đối chiếu
    print("   Chi tiết CR2 team (DU) = Σ Đơn QL (TT) / Σ QL đã chốt (TT):")
    sdq = sqc = 0
    for r_ in recs:
        dq, qc = metric(r_, "donql", "TT"), ql_chot_tt(r_)
        print(f"      {text(r_.get('sales')):20} Đơn QL={dq}  QL đã chốt={qc}  CR2 (TT) Base={metric(r_, 'cr2', 'TT')}")
        sdq += dq or 0
        sqc += qc or 0
    print(f"      TỔNG: {sdq:g} / {sqc:g} = {sdq / sqc:.2%}" if sqc else "      TỔNG: thiếu QL đã chốt")
    t = build_month_table(agg, today, dim)
    if not run:
        t.preview("Bảng Kết quả Team POS:")
        return
    write_table(ss, sid, t, first=False)          # dựng cả bảng (nhãn, màu, số liệu) nên bảng bị xóa trống vẫn tự dựng lại
    print("   Đã cập nhật bảng Kết quả Team POS.")


def find_pos_sections(blocks):
    """Trả về (sheet mục tiêu, dict tên mục -> [sheet blocks]) trong phần A. Team POS."""
    start = end = None
    for i, b in enumerate(blocks):
        t = norm(block_text(b))
        if start is None and "team pos" in t and t.startswith("a"):
            start = i
        elif start is not None and re.match(r"^b[.\s]", t):
            end = i
            break
    if start is None:
        sys.exit("[LỖI] Không tìm thấy mục 'A. Team POS'")
    region = blocks[start:end]

    sheets_all = [b for b in region if b["block_type"] == 30]
    personal_started = False
    sections, current = {}, None
    for b in region:
        t = block_text(b).strip()
        if 3 <= b["block_type"] <= 11 and t:          # heading
            if "ca nhan pos" in norm(t):
                personal_started = True
                continue
            if personal_started and "->" in t:
                current = t
                sections[current] = []
        if b["block_type"] == 30 and personal_started and current:
            sections[current].append(b)
    return sheets_all, sections


# ---------------- 2 bảng riêng của từng sale (cấu trúc cố định trong code) ----------------
P_HEAD = ["Lead", "QL", "Đơn", "DT", "DT dự kiến", "CR", "CR1", "CR2", "VPS", "VPL"]


N_HEAD = ["Leads", "QL", "Đơn", "Doanh thu", "CR", "CR1", "CR2", "VPS", "VPL"]

# Bảng "Tích lũy tháng": 7 dòng x 21 cột (A + DU 10 cột + DBY 10 cột)
LAY_LUYKE = dict(kind="luyke", du=2, dby=12, dk=None, dby_end=21, rows=7, cols=21,
                 labels=["", "", "ket qua", "muc tieu", "mt theo tien do", "% dat", "danh gia"],
                 headers=[""] + [norm(h) for h in P_HEAD] * 2)
# Bảng "Kết quả ngày": 6 dòng x 22 cột (Ngày | Sale | Tổng | DU 9 cột | DBY 9 cột | Dự kiến)
LAY_NGAY = dict(kind="ngay", du=4, dby=13, dk=22, dby_end=21, rows=6, cols=22,
                labels=["", "", "", "muc tieu", "% dat", "danh gia"],
                headers=["ngay", "sale", "doanh thu"] + [norm(h) for h in N_HEAD] * 2 + ["doanh thu du kien"])


def _fmt_p(h):
    h = norm(h)
    return PCT if h.startswith("cr") else NUM


def build_pos_luyke(rec, rep, dim):
    """Bảng tích lũy tháng của 1 sale. Dùng lại compute() để lấy Kết quả / Mục tiêu từ Base."""
    L = LAY_LUYKE
    rows, cells, _ = compute(L, rec, rep.day / dim)
    t = Table(L["rows"], L["cols"], label_w=130, w=95)
    navy, orange = S(NAVY, WHITE, True), S(ORANGE, WHITE, True)
    t.put(1, 1, "", navy)
    for c in range(2, 12):
        t.put(1, c, "DU" if c == 2 else "", navy)
    for c in range(12, 22):
        t.put(1, c, "DBY" if c == 12 else "", orange)
    t.merge(1, 2, 1, 11)
    t.merge(1, 12, 1, 21)
    lab = S(L_LAV, bold=True, h=0)
    t.put(2, 1, f"T{rep.month} (đến {rep:%d/%m})", lab)
    for j, h in enumerate(P_HEAD * 2, 2):
        t.put(2, j, h, S(L_BLUE if j < 12 else L_ORANGE, bold=True))
    t.put(3, 1, "Kết quả", lab)
    t.put(4, 1, f"Mục tiêu T{rep.month}", lab)
    t.put(5, 1, F(f'"MT theo tiến độ ("&{DONE}&"/"&{DAYS}&")"'), lab)
    t.put(6, 1, "% đạt", lab)
    t.put(7, 1, "Đánh giá", lab)
    for c0 in range(1, L["cols"]):
        c, h = c0 + 1, L["headers"][c0]
        _, _, additive, scale = COLS[h]
        f = _fmt_p(h)
        m = ref(c, 4)
        if additive:
            tien_do = F(f'IF({m}="","",ROUND({m}*{DONE}/{DAYS},0))')
        else:
            tien_do = F(f'IF({m}="","",{m})')
        p = cells.get((rows["% dat"], c0))
        t.put(3, c, cells.get((rows["ket qua"], c0), ""), S(bold=True, fmt=f))
        t.put(4, c, cells.get((rows["muc tieu"], c0), ""), S(fmt=f))
        t.put(5, c, tien_do, S(fmt=f))
        t.put(6, c, F(f'IFERROR(ROUND({ref(c, 3)}/{ref(c, 5)},4),"")'),
              S(YELLOW if lech10(p) else WHITE, fmt="0%"))
        t.dyn.add((6, c))
        t.put(7, c, "", S())
    return t


def build_pos_ngay(rec, rec_day, date_str, sale, dim):
    """Bảng kết quả ngày của 1 sale (rec_day = dòng Báo cáo ngày, có thể None)."""
    L = LAY_NGAY
    rows, cells = compute_ngay(L, rec_day, rec, dim)
    t = Table(L["rows"], L["cols"], label_w=90, w=95)
    t.widths[2] = 90
    navy = S(NAVY, WHITE, True)
    t.put(1, 1, "NGÀY", navy)
    t.put(1, 2, "Sale", navy)
    t.put(1, 3, "TỔNG", navy)
    for c in range(4, 13):
        t.put(1, c, "DU" if c == 4 else "", S(BLUE, WHITE, True))
    for c in range(13, 22):
        t.put(1, c, "DBY" if c == 13 else "", S(ORANGE, WHITE, True))
    t.put(1, 22, "DỰ KIẾN", S(GREEN, WHITE, True))
    t.merge(1, 4, 1, 12)
    t.merge(1, 13, 1, 21)
    t.put(2, 1, "Ngày", S(L_BLUE, bold=True))
    t.put(2, 2, sale, S(L_LAV, bold=True))
    t.merge(2, 2, 6, 2)
    for r in range(3, 7):
        t.put(r, 2, "", S(L_LAV))
    heads = ["Doanh thu"] + N_HEAD * 2 + ["Doanh thu dự kiến"]
    for j, h in enumerate(heads, 3):
        back = L_BLUE if j < 13 else (L_ORANGE if j < 22 else L_GREEN)
        t.put(2, j, h, S(back, bold=True))
    t.put(3, 1, date_str, S(bold=True))
    t.put(4, 1, "Mục tiêu 1 ngày", S(L_BLUE, bold=True))
    t.put(5, 1, "% đạt MT", S(L_BLUE, bold=True))
    t.put(6, 1, "Đánh giá", S(L_BLUE, bold=True))
    for c0 in range(2, L["cols"]):
        c = c0 + 1
        f = PCT if L["headers"][c0].startswith("cr") else NUM
        p = cells.get((rows["% dat"], c0))
        t.put(3, c, cells.get((2, c0), ""), S(bold=True, fmt=f))
        t.put(4, c, cells.get((rows["muc tieu"], c0), ""), S(fore=GREY, italic=True, fmt=f))
        t.put(5, c, F(f'IFERROR(ROUND({ref(c, 3)}/{ref(c, 4)},4),"")'),
              S(YELLOW if lech10(p) else WHITE, fmt=PCT))
        t.dyn.add((5, c))
        t.put(6, c, "", S())
    return t


def map_doc_sales(sections, base_names):
    """{tên sale chuẩn hóa: (tiêu đề, [bảng tích lũy, bảng ngày])}. Chỉ khi tiêu đề không khớp
    tên trong Base mới đọc thêm ô B2 của bảng ngày (1 lệnh/mục)."""
    out = {}
    for t, sh in sections.items():
        raw = norm(t.split("->")[0])
        if len(sh) >= 2 and raw not in IGNORE_SECTIONS:
            out[SECTION_ALIAS.get(raw, raw)] = (t, sh)
    if any(k not in out for k in base_names):
        for k, (t, sh) in list(out.items()):
            if k in base_names:
                continue
            ss, sid = split_sheet_token(sh[1]["sheet"]["token"])
            v = call("GET", f"/sheets/v2/spreadsheets/{ss}/values/{sid}!B2:B2")["valueRange"].get("values") or [[None]]
            alt = norm(cell_str(v[0][0]))
            if alt in base_names and alt not in out:
                del out[k]                                   # mục này thuộc sale `alt`, không giữ thêm tên cũ
                out[alt] = (t, sh)
    return out


def pos_style_blocks(blocks, sections):
    """Lấy tiêu đề + 2 nhãn của 1 mục sale có sẵn làm kiểu chữ cho mục mới."""
    pos = {b["block_id"]: i for i, b in enumerate(blocks)}
    for title, sh in sections.items():
        if len(sh) >= 2 and norm(title.split("->")[0]) not in IGNORE_SECTIONS:
            h = next((b for b in blocks if is_heading(b) and block_text(b).strip() == title), None)
            return h, blocks[pos[sh[0]["block_id"]] - 1], blocks[pos[sh[1]["block_id"]] - 1]
    return None, None, None


# Bảng "Báo cáo team POS theo ngày" trên Base: mỗi dòng = 1 ngày của cả team (tên cột ở Base -> tên cột bảng ngày từng sale)
TEAM_DAILY_TABLE = "tblsXIlU85so164X"
TEAM_DAY_MAP = [("Doanh thu", "Tổng Doanh thu"), ("Doanh thu dự kiến", "Tổng Doanh thu dự kiến")] + [
    (f"{g} | {a}", f"{g} | {b}") for g in ("DU", "DBY")
    for a, b in (("LEADs", "Lead"), ("QL", "QL"), ("Đơn hàng", "Đơn hàng"), ("Doanh thu", "Doanh thu"),
                 ("CR", "CR"), ("CR1", "CR 1"), ("CR2", "CR 2"), ("VPS", "VPS"))]


def read_team_daily(month_keys):
    """{ngày: dòng} của bảng team theo ngày (chỉ các tháng cần)."""
    url = f"{BASE}/bitable/v1/apps/{BASE_APP_TOKEN}/tables/{TEAM_DAILY_TABLE}/records"
    conds = ",".join(f'CurrentValue.[Tháng]="{m}"' for m in sorted(month_keys))
    flt = f"OR({conds})" if len(month_keys) > 1 else conds
    fields = ["Ngày", "Tháng"] + [a for a, _ in TEAM_DAY_MAP]
    out = {}
    for r in lark_records(url, flt, fields, "bảng Báo cáo team POS theo ngày"):
        d = parse_date(r.get("ngay"))
        if d:
            out[d] = r
    return out


def team_row_rec(row):
    """Đổi dòng bảng team (tên cột ở Base) sang dòng có tên cột như bảng ngày từng sale, để dùng lại compute_ngay.
    Ô tỉ lệ trống ở Base (vd. ngày DBY không có lead) thì tự tính lại từ số lượng nếu đủ dữ liệu."""
    out = {}
    for src, dst in TEAM_DAY_MAP:
        v = num(row.get(norm(src)))
        if v is not None:
            out[norm(dst)] = v
    dv = lambda a_, b_: a_ / b_ if (a_ is not None and b_) else None
    for g in ("DU", "DBY"):
        f = lambda k: out.get(norm(f"{g} | {k}"))
        for k, v in (("CR", dv(f("Đơn hàng"), f("Lead"))), ("CR 1", dv(f("QL"), f("Lead"))),
                     ("VPS", dv(f("Doanh thu"), f("Đơn hàng")))):
            if f(k) is None and v is not None:
                out[norm(f"{g} | {k}")] = v
    return out


def team_mt_rec(recs):
    """Mục tiêu cả team (tháng) dưới dạng 1 dòng giả có đủ trường '... (MT)'."""
    agg, out = month_agg(recs), {}
    for grp, pre in (("du", ""), ("dby", "DBY | ")):
        m = agg[grp]["MT"]
        for name, key in (("Lead", "leads"), ("QL", "ql"), ("Đơn hàng", "don hang"), ("Doanh thu", "doanh thu"),
                          ("CR", "cr"), ("CR1", "cr1"), ("CR2", "cr2"), ("VPS", "vps"), ("VPL", "vpl")):
            if m.get(key) is not None:
                out[norm(f"{pre}{name} (MT)")] = m[key]
    return out


def fill_team_ngay(blk, team_recs, month_keys, today, dim, run):
    """Bảng 'Kết quả ngày' của cả team: lấy dòng của ngày báo cáo trong bảng team theo ngày trên Base."""
    try:
        by_day = read_team_daily(month_keys)
    except SystemExit:
        print("   [BỎ QUA] Không đọc được bảng team theo ngày.")
        return
    row = by_day.get(today)
    if row is None:
        print(f"   [CHÚ Ý] Bảng team theo ngày chưa có dòng ngày {today:%d/%m/%Y} -> bảng ngày team để trống.")
    rec_day = team_row_rec(row) if row is not None else None
    ds = f"{today.day}/{today.month}/{today.year}"
    t = build_pos_ngay(team_mt_rec(team_recs), rec_day, ds, "Team POS", dim)
    if not run:
        t.preview("Kết quả ngày team (cập nhật):")
        return
    ss, sid = split_sheet_token(blk["sheet"]["token"])
    write_table(ss, sid, t, first=False)
    print(f"   Đã cập nhật bảng Kết quả ngày team ({ds}).")


def _write_pair(blks, tabs, name):
    for blk, t in zip(blks, tabs):
        ss, sid = split_sheet_token(blk["sheet"]["token"])
        for lan in range(1, 6):
            try:
                write_table(ss, sid, t, first=False)
                break
            except RuntimeError as e:
                if "giới hạn tốc độ" not in str(e) or lan == 5:
                    raise
                print(f"   [CHỜ] Lark giới hạn tốc độ, thử lại {name} sau {15 * lan}s...")
                time.sleep(15 * lan)
        time.sleep(1)                                   # giãn nhịp giữa 2 bảng để không bị chặn
    print(f"   Đã cập nhật {name}.")


# Sale không có mục tiêu DBY: các số DU thực tế trong Base đang GỘP cả DBY -> trừ DBY ra khỏi DU.
# DBY thực tế giữ nguyên, nên Tổng = DU + DBY đúng bằng số trong Base (không cộng 2 lần, không mất DBY).
DBY_MT_FIELDS = ("DBY | Lead (MT)", "DBY | QL (MT)", "DBY | Đơn hàng (MT)", "DBY | Doanh thu (MT)")


def split_dby_from_du(rec):
    """Xét theo từng sale, từng tháng. Có mục tiêu DBY thì DU đã tách sẵn -> giữ nguyên."""
    if any(num(rec.get(norm(f))) for f in DBY_MT_FIELDS):
        return rec
    out = dict(rec)

    def tru(field, total, part):
        if total is None or part is None:
            return
        con_lai = total - part
        if con_lai < 0:
            print(f"[CHÚ Ý] {text(rec.get('sales'))} {text(rec.get('thang'))}: '{field}' DBY ({part:g}) lớn hơn DU ({total:g}), kiểm tra lại Base.")
        out[norm(field)] = con_lai

    for key in COUNT_KEYS:                                    # Lead, QL, Đơn QL, Đơn hàng, Doanh thu
        tru(f"{MNAME[key]} (TT)", metric(rec, key, "TT"), metric(rec, key, "TT", True))
    tru("QL đã chốt (TT)", ql_chot_tt(rec), ql_chot_tt(rec, True))
    tru("Doanh thu (DK)", num(rec.get(norm("Doanh thu (DK)"))), num(rec.get(norm("DBY | Doanh thu (DK)"))))

    # tính lại tỉ lệ DU theo số đã tách
    v = lambda f: num(out.get(norm(f)))
    qlc = "QL đã chốt (TT)" if v("QL đã chốt (TT)") is not None else "QL (TT)"
    for ten, tu, mau in (("CR", "Đơn hàng (TT)", "Lead (TT)"), ("CR1", "QL (TT)", "Lead (TT)"),
                         ("CR2", "Đơn QL (TT)", qlc), ("VPS", "Doanh thu (TT)", "Đơn hàng (TT)"),
                         ("VPL", "Doanh thu (TT)", "Lead (TT)")):
        a_, b_ = v(tu), v(mau)
        if a_ is not None and b_:
            out[norm(f"{ten} (TT)")] = a_ / b_
        else:
            out.pop(norm(f"{ten} (TT)"), None)
    return out


def main_pos(run, run_day):
    today = run_day - dt.timedelta(days=1)                       # ngày báo cáo = hôm qua
    pm = today.replace(day=1) - dt.timedelta(days=1)
    month_keys = {f"{today.month}{today.year}", f"{today.month:02d}{today.year}"}
    prev_keys = {f"{pm.month}{pm.year}", f"{pm.month:02d}{pm.year}"}
    dim = calendar.monthrange(today.year, today.month)[1]
    print(f"Ngày chạy: {run_day:%d/%m/%Y} | báo cáo đến: {today:%d/%m/%Y}")

    set_token()

    # ---- dữ liệu ----
    all_mt = [split_dby_from_du(r) for r in load_mt(month_keys | prev_keys)]
    is_pos = lambda r: text(r.get("pos/ecom")).upper() == "POS"
    recs = [r for r in all_mt if text(r.get("thang")) in month_keys and is_pos(r)]
    prev_recs = [r for r in all_mt if text(r.get("thang")) in prev_keys and is_pos(r)]
    if not recs:
        sys.exit("[LỖI] Base không có dòng POS nào cho tháng này.")
    base_by_name = {norm(text(r.get("sales"))): r for r in recs}
    print(f"Base: {len(recs)} sale POS: {', '.join(text(r.get('sales')) for r in recs)}")

    daily = {}                                                   # ngày gần nhất (<= hôm qua) của từng sale
    fields = ["Ngày", "Sale", "Tháng"] + sorted({f for g in NGAY_COLS.values() for s in g.values()
                                                 for f in (s[0] if isinstance(s[0], tuple) else (s[0],))})
    for r in read_base(DAILY_TABLE_ID, fields=fields, months=sorted(month_keys)):
        d = parse_date(r.get("ngay"))
        if text(r.get("thang")) not in month_keys or not d or d > today:
            continue
        k = norm(text(r.get("sale")))
        if k not in daily or d > daily[k][0]:
            daily[k] = (d, r)

    # ---- sale chỉ có trong Báo cáo ngày (chưa có mục tiêu tháng) -> vẫn tạo/cập nhật mục, thiếu thì để trống ----
    non_pos = {norm(text(r.get("sales"))) for r in all_mt
               if text(r.get("pos/ecom")).upper() not in ("", "POS")}      # loại sale Ecom
    for k, (_, r) in daily.items():
        if k and k not in base_by_name and k not in non_pos:
            name = text(r.get("sale"))
            base_by_name[k] = {"sales": name}
            print(f"[CHÚ Ý] {name}: có trong Báo cáo ngày nhưng chưa có mục tiêu -> phần thiếu để trống.")

    # ---- tài liệu (tải 1 lần, dùng chung với Ecom) ----
    doc_id, blocks = cached("doc", load_doc)
    sheets_all, sections = find_pos_sections(blocks)

    # ---- 3 bảng chung team ----
    # Danh sách team lấy theo Base: mọi sale có dòng POS trong tháng đều được cộng, kể cả chưa có mục tiêu.
    print("\n=== 3 bảng chung team ===")
    personal_ids = {b["block_id"] for sh in sections.values() for b in sh}
    t1, t2, t3, t4 = find_target_tables(sheets_all, personal_ids)
    cur_key, prev_key = f"{today.month}{today.year}", f"{pm.month}{pm.year}"
    team_recs, team_prev = recs, prev_recs
    print(f"   Tính vào team: {len(team_recs)} sale tháng này, {len(team_prev)} sale tháng trước.")
    if t1:
        fill_team_table(t1, team_recs, team_prev, cur_key, prev_key, run)
    if t2:
        raw = base_formula_fields(BASE_TABLE_ID)
        fkeys = DEFAULT_FORMULA_MT if raw is None else {k for k, n in MNAME.items() if norm(f"{n} (MT)") in raw}
        prev_by_name = {norm(text(r.get("sales"))): r for r in team_prev}
        fill_sale_table(t2, team_recs, prev_by_name, today.month, pm.month, fkeys, run)
    if t3:
        fill_month_table(t3, team_recs, today, dim, run)
    if t4:
        fill_team_ngay(t4, team_recs, month_keys, today, dim, run)
    else:
        print("   [CHÚ Ý] Không thấy bảng 'Kết quả ngày' của cả team (bảng NGÀY đầu tiên ngoài mục cá nhân).")
    update_date_headings(doc_id, blocks, today, run)

    # ---- từng sale: sale cũ ghi đè dữ liệu, sale mới tự tạo mục ----
    doc_sales = map_doc_sales(sections, set(base_by_name))
    ins = None
    h_blk, lab1, lab2 = pos_style_blocks(blocks, sections)
    jobs = []                                                    # các bảng sale cũ: ghi lần lượt, tránh bị Lark chặn
    for key, rec in base_by_name.items():
        name = text(rec.get("sales"))
        print(f"\n=== {name} ===")
        d, rec_day = daily.get(key, (None, None))
        if not d:
            print("   [CHÚ Ý] Chưa có Báo cáo ngày tháng này -> bảng ngày để trống.")
        ds = f"{d.day}/{d.month}/{d.year}" if d else f"{today.day}/{today.month}/{today.year}"
        t_l = build_pos_luyke(rec, today, dim)
        t_d = build_pos_ngay(rec, rec_day, ds, name, dim)

        if key in doc_sales:
            if run:
                jobs.append(lambda b=doc_sales[key][1][:2], tt=(t_l, t_d), n=name: _write_pair(b, tt, n))
            else:
                t_l.preview("Tích lũy tháng:")
                t_d.preview("Kết quả ngày:")
            continue

        print(f"   {'TẠO' if run else 'Sẽ tạo'} mục mới cho {name}")
        if not run:
            t_l.preview("Tích lũy tháng (mới):")
            t_d.preview("Kết quả ngày (mới):")
            continue
        if ins is None:                                          # chèn ngay trước mục "B. Team Ecom"
            st, _ = ecom_region(blocks)
            anchor = blocks[st] if st is not None else None
            parent = (anchor or blocks[-1])["parent_id"]
            kids = call("GET", f"/docx/v1/documents/{doc_id}/blocks/{parent}")["block"]["children"]
            ins = Inserter(doc_id, parent, kids.index(anchor["block_id"]) if anchor else len(kids), True)
        ins.text(text_block(h_blk, f"{name} -> ", 6))
        ins.text(text_block(lab1, "Tích lũy tháng"))               # chỉ 2 bảng cá nhân, KHÔNG tạo bảng team
        ss, sid = ins.sheet(t_l.rows, t_l.cols)
        write_table(ss, sid, t_l, first=True)
        ins.text(text_block(lab2, "Kết quả ngày"))
        ss, sid = ins.sheet(t_d.rows, t_d.cols)
        write_table(ss, sid, t_d, first=True)
        print("   Đã tạo mục mới.")

    for job in jobs:
        job()
    for k, (title, _) in doc_sales.items():
        if k not in base_by_name:
            print(f"\n[CHÚ Ý] '{title}' không có trong Base tháng này -> không cập nhật.")
    if not run:
        print("\nĐÂY LÀ CHẠY THỬ. Thêm --run để ghi thật.")