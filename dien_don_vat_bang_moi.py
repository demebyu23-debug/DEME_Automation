"""Điền đơn vào BẢNG MỚI: hàng hóa, đơn giá, số lượng, trạng thái lấy thẳng từ POS, không cần công thức.
Dùng chung code với dien_don_xuat_vat_tu_dong.py (2 file phải nằm cùng thư mục), không đụng tới bảng cũ.
  python dien_don_vat_bang_moi.py --kiem_tra   -> xem bảng mới còn phải sửa / thêm / xóa cột nào (không ghi gì)
  python dien_don_vat_bang_moi.py --thu        -> chạy thử, chỉ in log
  python dien_don_vat_bang_moi.py              -> ghi thật vào bảng mới
  python dien_don_vat_bang_moi.py --so_sanh    -> so với bảng cũ, ghi chỗ khác nhau vào cột "Khác bảng cũ" (thêm --thu để chỉ in)
  python dien_don_vat_bang_moi.py --tu 01/12/2026   -> chạy bù: thêm / sửa các đơn tạo từ ngày này, không xóa bảng (nên chạy --thu trước)"""
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
import dien_don_xuat_vat_tu_dong as D

CAN_BAN = "2026-12-29.2"
if getattr(D, "PHIEN_BAN", "") < CAN_BAN:
    raise SystemExit("STOP: file dien_don_xuat_vat_tu_dong.py trong thu muc nay la BAN CU. Chep de ban moi roi chay lai. Chua ghi gi.")

BANG_CU = (D.LARK_APP_TOKEN, D.LARK_TABLE_ID)
D.LARK_APP_TOKEN = os.getenv("LARK_BASE_APP_TOKEN_BANG_MOI", "").strip() or "KXMMbFBQRaTdZDsB3Y8lktQygqb"
D.LARK_TABLE_ID = os.getenv("LARK_TABLE_ID_BANG_MOI", "").strip() or "tblSe9dszDYJ3UUd"
D.DUNG_HANG_HOA = True
COT_KHAC = "Khác bảng cũ"           # cột Văn bản ở bảng mới, code tự ghi / tự xóa
D.COT_CODE_GHI = set(D.COT_CODE_GHI) | {COT_KHAC}   # không tính là dữ liệu nhập tay khi dọn dòng trùng

TU_MS = 0                           # --tu: chỉ tạo dòng cho đơn tạo từ giờ này (ms)
CO_WEBHOOK_MS = 1798131600000       # 25/12/2026 00:00 giờ VN: từ đây bảng Thông tin công ty mới ghi được giờ nhập MST

LOAI = {1: "Văn bản", 2: "Số", 3: "Chọn 1", 4: "Chọn nhiều", 5: "Ngày", 7: "Ô tích", 11: "Người", 13: "SĐT", 15: "Link", 17: "Tệp",
        18: "Liên kết 1 chiều", 19: "Tra cứu", 20: "Công thức", 21: "Liên kết 2 chiều", 1001: "Ngày tạo", 1002: "Ngày sửa",
        1003: "Người tạo", 1004: "Người sửa", 1005: "Số tự động"}
CAN = {**{c: (1,) for c in ("Hàng hóa", "Sản phẩm", "Trạng thái cũ", "Trạng thái mới", "Trạng thái", "Cần kiểm tra", "Mã khách")},
       **{c: (2,) for c in ("Đơn giá thực tế", "Số lượng thực tế", "Giảm giá")},
       **{c: (1, 13) for c in ("ID", "Tên người mua", "CCCD", "MST", "Tên đơn vị", "Địa chỉ", "SĐT", "Email nhận hóa đơn")},
       "Ngày điền xuất VAT": (1, 1001), "Các mục mẹ": (18, 21), "ID mới": (1, 20), "ID chốt": (1, 20), "STT": (1005,)}
XOA = ("Danh sách hàng hóa", "Danh sách sản phẩm", "Hàng hóa full", "Số hàng hóa")


def kiem_tra(chi_tiet):
    tk = D.get_lark_token()
    if not tk: raise SystemExit("🛑 Lấy Lark token thất bại")
    H = {"Authorization": f"Bearer {tk}"}
    url = f"https://open.larksuite.com/open-apis/bitable/v1/apps/{D.LARK_APP_TOKEN}/tables/{D.LARK_TABLE_ID}/fields"
    cot, pt = {}, ""
    while True:
        r = D.request_with_retry("GET", url, headers=H, params={"page_size": 100, **({"page_token": pt} if pt else {})})
        if r is None: raise SystemExit("🛑 Không đọc được bảng mới. Kiểm tra app Lark đã được thêm quyền vào Base của bảng mới chưa.")
        d = r.json().get("data") or {}
        cot.update({f["field_name"]: f for f in d.get("items") or []})
        if not d.get("has_more"): break
        pt = d["page_token"]
    ten = lambda t: LOAI.get(t, f"loại {t}")
    loi = []
    for c, dung in CAN.items():
        if c not in cot: loi.append(f"THÊM cột '{c}', loại {ten(dung[0])}")
        elif cot[c]["type"] not in dung: loi.append(f"ĐỔI cột '{c}' từ {ten(cot[c]['type'])} sang {ten(dung[0])}")
    dich = ((cot.get("Các mục mẹ") or {}).get("property") or {}).get("table_id")
    if dich and dich != D.LARK_TABLE_ID: loi.append("Cột 'Các mục mẹ' đang liên kết sang bảng khác, phải liên kết với chính bảng mới")
    if chi_tiet:
        print(f"Bảng mới có {len(cot)} cột.")
        for c in XOA:
            if c in cot: print(f"  XÓA ĐƯỢC cột '{c}' (sau khi đã đổi hết các cột bên dưới)")
        print("Các cột công thức / tra cứu còn lại:")
        for c, f in cot.items():
            if f["type"] in (19, 20) and c not in XOA and c not in [x for x in CAN if CAN[x] != (1, 20)]:
                print(f"  - {c}: {str((f.get('property') or {}).get('formula_expression') or '(tra cứu)')[:300]}")
    if loi:
        print("CÒN PHẢI SỬA:"); [print("  -", x) for x in loi]
    else: print("✅ Các cột đã đúng.")
    return not loi


def tien(v): return f"{v:,.0f}".replace(",", ".")


def tom_tat(dong_me, theo_rec):
    """Phần cần so của 1 đơn: hàng hóa (gộp theo tên + giá), MST, ID chốt, giảm giá."""
    ds = [theo_rec[c] for c in [dong_me["record_id"], *dong_me["child_records"]]]
    hang = {}
    for f in ds:
        ten, gia, sl = D.extract_text(f.get("Hàng hóa")), D.doc_so(f.get("Đơn giá thực tế")), D.doc_so(f.get("Số lượng thực tế"))
        if ten and sl: hang[(ten, gia)] = hang.get((ten, gia), 0) + sl
    return {"hang": hang, "mst": D.chuan_mst(D.extract_text(dong_me["fields"].get("MST"))), "chot": dong_me["main_id"],
            "giam": max(D.doc_so(f.get("Giảm giá")) for f in ds)}


def cho_khac(a, b):
    """a: bảng cũ, b: bảng mới. Trả về câu mô tả, khớp thì trả về chuỗi rỗng."""
    ra = []
    if a["mst"] != b["mst"]: ra.append(f"MST: cũ {a['mst'] or 'trống'}, mới {b['mst'] or 'trống'}")
    for k in sorted(a["hang"].keys() | b["hang"].keys()):
        x, y = a["hang"].get(k, 0), b["hang"].get(k, 0)
        if x != y: ra.append(f"{k[0]} giá {tien(k[1])}: SL cũ {x:g}, mới {y:g}")
    if a["giam"] != b["giam"]: ra.append(f"Giảm giá: cũ {tien(a['giam'])}, mới {tien(b['giam'])}")
    if a["chot"] != b["chot"]: ra.append(f"ID chốt: cũ {a['chot']}, mới {b['chot']}")
    return "⚠ " + "\n".join(ra) if ra else ""


def id_dang_bao(H, url_moi):
    """ID các dòng ở bảng mới đang có cảnh báo khác bảng cũ. Đơn lâu không cập nhật nằm ngoài lần quét, không xét lại thì cảnh báo nằm mãi."""
    ra, trang = set(), ""
    while True:
        resp = D.request_with_retry("POST", f"{url_moi}/search", headers=H, params={"page_size": 500, **({"page_token": trang} if trang else {})},
                                    json={"field_names": ["ID"], "filter": {"conjunction": "and", "conditions": [{"field_name": COT_KHAC, "operator": "isNotEmpty", "value": []}]}})
        if resp is None: return ra
        d = resp.json().get("data") or {}
        ra |= {D.extract_text((it.get("fields") or {}).get("ID")) for it in d.get("items") or []}
        if not d.get("has_more"): return ra - {""}
        trang = d.get("page_token")


def doc_hai_bang(xet_lai=False):
    """Đọc các đơn vừa quét ở cả 2 bảng, ghép dòng của cùng 1 đơn. xet_lai: thêm các đơn cũ đang có cảnh báo."""
    tk = D.get_lark_token()
    if not tk: raise SystemExit("🛑 Lấy Lark token thất bại")
    H = {"Authorization": f"Bearer {tk}", "Content-Type": "application/json"}
    url = lambda app, bang: f"https://open.larksuite.com/open-apis/bitable/v1/apps/{app}/tables/{bang}/records"
    url_cu, url_moi = url(*BANG_CU), url(D.LARK_APP_TOKEN, D.LARK_TABLE_ID)
    now = int(time.time())
    the = lambda o: {D.normalize_tag((t or {}).get("name")) for t in o.get("tags") or []}
    pos = {str(o.get("system_id")): o for o in D.tai_don_pancake(now - D.UPDATED_WITHIN_DAYS * 86400, now) if the(o) & D.VAT_TAGS}
    ids = list(pos)
    if not ids: raise SystemExit("🛑 Không tải được đơn nào từ Pancake, chưa so.")
    if xet_lai and D.lay_loai_cot(H, url_moi).get(COT_KHAC) == 1:
        them = id_dang_bao(H, url_moi) - set(ids)
        if them: print(f"-> Xét lại thêm {len(them)} đơn cũ đang có cảnh báo"); ids += sorted(them)
    moi, cu = D.search_lark_records_by_ids(H, url_moi, ids), D.search_lark_records_by_ids(H, url_cu, ids)
    if not moi or not cu: raise SystemExit("🛑 Không đọc được một trong hai bảng, chưa so.")
    me_moi, _ = D.build_records_map_from_items(moi)
    id_cua = lambda r: D.extract_text(r["fields"].get("ID"))

    def lap(items):
        me, _ = D.build_records_map_from_items(items)
        return me, {id_cua(r): r for r in me}, {r["main_id"]: r for r in me}
    me_cu, cu_id, cu_chot = lap(cu)
    # đơn làm lại: hai bảng có thể giữ dòng ở 2 ID khác nhau -> tìm thêm theo ID chốt
    thieu = {x for r in me_moi if id_cua(r) not in cu_id and r["main_id"] not in cu_chot for x in (id_cua(r), r["main_id"]) if x}
    if thieu:
        co = {it.get("record_id") for it in cu}
        cu = cu + [it for it in D.search_lark_records_by_ids(H, url_cu, sorted(thieu)) if it.get("record_id") not in co]
        me_cu, cu_id, cu_chot = lap(cu)

    f_moi, f_cu = ({it.get("record_id"): it.get("fields") or {} for it in ds} for ds in (moi, cu))
    cap = [(cu_id.get(id_cua(r)) or cu_chot.get(r["main_id"]), r) for r in me_moi]
    return H, url_moi, pos, the, id_cua, cap, me_moi, me_cu, f_moi, f_cu


def lay_mst_bang_cu():
    """Chạy bù: đơn tạo trước khi có webhook thì POS chỉ còn MST mới nhất của khách, còn bảng cũ ghi MST ngay lúc đó
    -> lấy thông tin công ty theo bảng cũ. Ô Cần kiểm tra đã gõ ok thì không đụng.
    MST đang có là do khách đưa sau khi đặt đơn (webhook ghi được giờ) thì cũng giữ, để cột "Khác bảng cũ" báo cho người xem."""
    H, url_moi, pos, _, id_cua, cap, _, _, f_moi, _ = doc_hai_bang()
    ho_so = (D.tai_ho_so_cong_ty(H) or {}) if D.LARK_TABLE_CONG_TY else {}
    ghi, don = [], []
    for a, r in cap:
        o = pos.get(r["main_id"]) or pos.get(id_cua(r)) or {}
        tao, f = D.doc_gio_pos(o.get("inserted_at")), r["fields"]
        if not a or not tao or tao >= CO_WEBHOOK_MS or str((pos.get(r["main_id"]) or {}).get("status")) in ("6", "7"): continue
        cb = D.extract_text(f.get(D.COL_KIEM_TRA))
        cu, nay = D.chuan_mst(D.extract_text(a["fields"].get("MST"))), D.chuan_mst(D.extract_text(f.get("MST")))
        if not cu or cu == nay or (cb and not cb.startswith(D.DAU)): continue
        kh = o.get("customer") or {}
        if any(D.trung_mst(h["mst"], nay) and h["tao"] >= tao for m in (kh.get("id"), kh.get("customer_id")) for h in ho_so.get(str(m), [])): continue
        ct = {c: cu if c == "MST" else D.extract_text(a["fields"].get(c)) for c in D.COMPANY_FIELDS}
        if cb: ct[D.COL_KIEM_TRA] = ""
        ghi += [{"record_id": x, "fields": dict(ct)} for x in [r["record_id"], *r["child_records"]]]
        don.append(id_cua(r))
    print(f"\n-> Lấy MST theo bảng cũ cho {len(don)} đơn tạo trước 25/12: {', '.join(don[:60])}{'...' if len(don) > 60 else ''}")
    if ghi: print(f"   đã sửa {D.batch_execute_lark(H, url_moi, ghi, action='update')}/{len(ghi)} dòng")


def so_sanh():
    print(f"\n--- SO BẢNG MỚI VỚI BẢNG CŨ (đơn cập nhật trong {D.UPDATED_WITHIN_DAYS} ngày qua) ---")
    H, url_moi, pos, the, id_cua, cap, me_moi, me_cu, f_moi, f_cu = doc_hai_bang(True)
    co_cot = D.lay_loai_cot(H, url_moi).get(COT_KHAC) == 1
    ghi, khac = [], []
    for a, r in cap:
        chu = cho_khac(tom_tat(a, f_cu), tom_tat(r, f_moi)) if a else "⚠ Bảng cũ không có đơn này"
        if str((pos.get(r["main_id"]) or {}).get("status")) in ("6", "7"): chu = ""      # đơn đã huỷ / xóa: không xuất hóa đơn, khỏi báo
        if chu: khac.append(f"   {id_cua(r)}: " + (f"xem cột '{COT_KHAC}'" if os.getenv("GITHUB_ACTIONS") else chu[2:].replace("\n", " | ")))
        if D.extract_text(r["fields"].get(COT_KHAC)) != chu: ghi.append({"record_id": r["record_id"], "fields": {COT_KHAC: chu}})
    print(f"-> So {len(me_moi)} đơn, {len(khac)} đơn khác bảng cũ")
    print("\n".join(khac))
    # đơn chỉ có ở bảng cũ thì bảng mới không có dòng để ghi -> báo trong log
    moi_id, moi_chot = {id_cua(r) for r in me_moi}, {r["main_id"] for r in me_moi}
    chi_cu = []
    for r in me_cu:
        o = pos.get(r["main_id"]) or pos.get(id_cua(r))
        if id_cua(r) in moi_id or r["main_id"] in moi_chot or not o: continue
        if str(o.get("status")) in ("6", "7") or D.TAG_KHAC_PHUC in the(o) or D.doc_so(o.get("total_price")) < D.DOANH_THU_TOI_THIEU: continue
        if (D.doc_gio_pos(o.get("inserted_at")) or 0) < TU_MS: continue
        chi_cu.append(id_cua(r))
    if chi_cu: print(f"!! {len(chi_cu)} đơn có ở bảng cũ mà bảng mới chưa có: {', '.join(sorted(chi_cu))}")
    if not co_cot: print(f"!! Bảng mới chưa có cột '{COT_KHAC}' loại Văn bản -> chỉ in log, chưa ghi."); return
    print(f"-> Ghi cột '{COT_KHAC}': {D.batch_execute_lark(H, url_moi, ghi, action='update') if ghi else 0}/{len(ghi)} dòng")


DON_POS = {}                        # {ID: đơn POS vừa tải}


def ghi_theo_id_bang_cu(headers, records_url, moi):
    """Chạy bù: đơn đã huỷ / hoàn rồi lên lại thì bảng cũ giữ dòng ở ID gốc, ID chốt là đơn mới.
    Bảng mới cũng ghi ở ID gốc đó (thông tin lấy của đơn mới) để ID và ID chốt giống hệt bảng cũ."""
    if not moi: return moi
    url_cu = f"https://open.larksuite.com/open-apis/bitable/v1/apps/{BANG_CU[0]}/tables/{BANG_CU[1]}/records"
    me_cu, _ = D.build_records_map_from_items(D.search_lark_records_by_ids(headers, url_cu, [m["fields"]["ID"] for m in moi]))
    goc = {}
    for x in me_cu:
        i = D.extract_text(x["fields"].get("ID"))
        if i and i != x["main_id"]: goc.setdefault(x["main_id"], i)
    can = {goc[m["fields"]["ID"]] for m in moi if m["fields"]["ID"] in goc}
    if not can: return moi
    co_roi = {D.extract_text((it.get("fields") or {}).get("ID")) for it in D.search_lark_records_by_ids(headers, records_url, sorted(can))}
    doi, ra = {}, []
    for m in moi:
        i = m["fields"]["ID"]
        if goc.get(i) and goc[i] not in co_roi: doi[i] = goc[i]
    for m in moi:
        i = m["fields"]["ID"]
        if i in doi: ra.append({"fields": {**m["fields"], "ID": doi[i]}})
        elif i not in doi.values(): ra.append(m)                   # đơn gốc đã được ghi chung với đơn mới ở trên
    if doi: print(f"   {len(doi)} đơn lên lại, ghi ở ID gốc như bảng cũ: " + ", ".join(f"{a} (ID chốt {b})" for b, a in list(doi.items())[:30]) + ("..." if len(doi) > 30 else ""))
    return ra


def loc_don_tao_moi():
    """Trước khi tạo dòng: bỏ đơn đã huỷ / xóa, và khi chạy bù thì bỏ đơn tạo trước ngày --tu.
    Đơn huỷ đã lên lại thành đơn khác: đơn mới tự có dòng của nó. Riêng khi đơn mới không tự có dòng
    (không gắn thẻ VAT, hoặc là đơn khắc phục) thì vẫn giữ dòng ở đơn cũ, không là mất đơn."""
    tai, bo, doc_lai, nho = D.tai_don_pancake, D.bo_don_da_co_dong, D.doc_don_len_lai, {}
    huy = lambda o: str(o.get("status")) in ("6", "7")

    def tai_1_lan(a, b):
        if "don" not in nho:
            nho["don"] = tai(a, b)
            DON_POS.update({str(o.get("system_id")): o for o in nho["don"]})
        return list(nho["don"])

    def doc_len_lai_1_lan(headers, records_url):
        if "ke" not in nho: nho["ke"] = doc_lai(headers, records_url)
        return nho["ke"]

    def tu_co_dong(i):
        o = DON_POS.get(i) or {}
        the = {D.normalize_tag((t or {}).get("name")) for t in o.get("tags") or []}
        return bool(o) and not huy(o) and bool(the & D.VAT_TAGS) and D.TAG_KHAC_PHUC not in the

    def loc(headers, records_url, moi, items):
        giu, cu, bo_huy = [], 0, 0
        for m in moi:
            i = m["fields"]["ID"]; o = DON_POS.get(i) or {}
            if TU_MS and (D.doc_gio_pos(o.get("inserted_at")) or TU_MS) < TU_MS: cu += 1; continue
            if huy(o):
                sau = D.cac_don_sau(doc_len_lai_1_lan(headers, records_url), i) - {i}
                if not sau or any(tu_co_dong(x) for x in sau): bo_huy += 1; continue
            giu.append(m)
        if cu: print(f"   Bỏ qua {cu} đơn tạo trước ngày chạy bù, không thêm vào bảng.")
        if bo_huy: print(f"   Bỏ qua {bo_huy} đơn đã huỷ, không thêm vào bảng.")
        giu = bo(headers, records_url, giu, items)
        return ghi_theo_id_bang_cu(headers, records_url, giu) if TU_MS else giu
    D.tai_don_pancake, D.bo_don_da_co_dong, D.doc_don_len_lai = tai_1_lan, loc, doc_len_lai_1_lan


def dat_ngay_chay_bu(s):
    """--tu dd/mm/yyyy: quét mọi đơn cập nhật từ ngày đó, nhưng chỉ tạo dòng cho đơn TẠO từ ngày đó."""
    global TU_MS
    try: d = datetime.strptime(s, "%d/%m/%Y").replace(tzinfo=timezone(timedelta(hours=7)))
    except ValueError: raise SystemExit(f"Ngày '{s}' chưa đúng, ghi dạng 01/12/2026")
    TU_MS, bay_gio = int(d.timestamp() * 1000), time.time()
    if TU_MS >= bay_gio * 1000: raise SystemExit("Ngày bắt đầu phải trước hôm nay.")
    D.UPDATED_WITHIN_DAYS = max(5, math.ceil((bay_gio - d.timestamp()) / 86400))


if __name__ == "__main__":
    if (D.LARK_APP_TOKEN, D.LARK_TABLE_ID) == BANG_CU: raise SystemExit("🛑 Đang trỏ vào bảng cũ, dừng lại.")
    loc_don_tao_moi()
    if "--tu" in sys.argv: dat_ngay_chay_bu((sys.argv[sys.argv.index("--tu") + 1:] or [""])[0])
    if "--kiem_tra" in sys.argv: kiem_tra(True)
    elif "--so_sanh" in sys.argv: so_sanh()
    elif kiem_tra(False):
        D.main()
        if TU_MS and not D.CHAY_THU:
            if D._loi_tai["pancake"]: raise SystemExit("!! Tải thiếu đơn từ Pancake, chạy lại lệnh này lần nữa.")
            lay_mst_bang_cu(); so_sanh()
    else: raise SystemExit("🛑 Bảng mới chưa sửa xong cột, chưa điền gì.")