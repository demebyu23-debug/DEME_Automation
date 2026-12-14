# -*- coding: utf-8 -*-
"""main.py - chạy báo cáo hằng ngày.

  python main.py                     # chạy thử cả POS + Ecom (chỉ in, không sửa tài liệu)
  python main.py --run               # ghi thật cả hai phần
  python main.py --phan pos --run    # chỉ Team POS
  python main.py --phan ecom --run   # chỉ Team Ecom
  python main.py --phan vanhanh --run  # chỉ báo cáo vận hành từng sale (bảng + ảnh, mục "C. Vận hành")
  python main.py --date 2026-12-09   # coi như chạy vào ngày này (báo cáo đến hôm trước)

Biến môi trường: LARK_APP_ID, LARK_APP_SECRET, LARK_BASE_APP_TOKEN (bắt buộc), LARK_DOC_ID (tùy chọn).
"""
import argparse
import datetime as dt
import sys
import traceback

import core
import ecom
import pos
import vanhanh


def main():
    ap = argparse.ArgumentParser(description="Báo cáo hằng ngày lead sale")
    ap.add_argument("--run", action="store_true", help="ghi thật (mặc định chỉ chạy thử)")
    ap.add_argument("--date", help="YYYY-MM-DD, mặc định hôm nay")
    ap.add_argument("--phan", choices=["all", "pos", "ecom", "vanhanh"], default="all", help="chạy phần nào")
    ap.add_argument("--rebuild", action="store_true",
                    help="dựng lại cấu trúc mọi bảng đã có (gộp ô, độ rộng, style) - chỉ cần khi đổi layout bảng")
    ap.add_argument("--workers", type=int, default=3, help="số luồng ghi bảng từng sale (1 = tuần tự)")
    args = ap.parse_args()
    core.REBUILD = args.rebuild
    core.WORKERS = max(1, args.workers)

    run_day = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    core.set_token()

    steps = []
    if args.phan in ("all", "pos"):
        steps.append(("TEAM POS", pos.main_pos))
    if args.phan in ("all", "ecom"):
        steps.append(("TEAM ECOM", ecom.main_ecom))
    if args.phan in ("all", "vanhanh"):
        steps.append(("VẬN HÀNH", vanhanh.main_vanhanh))

    failed = []
    for name, fn in steps:
        print("\n" + "#" * 60 + f"\n# {name}\n" + "#" * 60, flush=True)
        try:
            fn(args.run, run_day)
        except SystemExit as e:                      # lỗi chủ động (thiếu dữ liệu, thiếu mục...)
            if e.code not in (None, 0):
                print(f"[DỪNG {name}] {e.code}")
                failed.append(name)
        except Exception:                            # lỗi bất ngờ: in ra, vẫn chạy phần còn lại
            traceback.print_exc()
            print(f"[LỖI {name}] xem chi tiết phía trên")
            failed.append(name)
        if name == "TEAM POS" and args.run:
            core.cache_clear("doc")                  # POS có thể đã chèn mục mới -> Ecom đọc lại tài liệu

    if failed:
        print(f"\nCó phần bị lỗi: {', '.join(failed)}")
        sys.exit(1)                                  # để GitHub Actions báo đỏ
    print("\nXong.")


if __name__ == "__main__":
    main()