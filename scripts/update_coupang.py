#!/usr/bin/env python3
"""쿠팡 파트너스 수동 카드(COUPANG_CURATED)를 JSON 한 장으로 갈아 끼우는 스크립트.

매일 갱신 절차 (자세한 내용은 README 의 "쿠팡 특가 카드 갱신 절차"):

 1. partners.coupang.com 에서 오늘 특가 12~15건을 고르고 각 상품의 "링크 생성" 페이지를 연다.
 2. 주소창의 linkgeneration URL 에서 productId·itemId·image·title·discountRate·
    originPrice·salesPrice 를, 화면의 "단축 URL" 에서 link.coupang.com/a/... 를 복사해
    아래 형식의 JSON 배열로 저장한다.

    [
      {"pid": "9658071234",
       "title": "삼성전자 m.2 NVMe SSD 990, MZ-V9V1T0BW, 1TB",
       "price": 309000, "list_price": 439000, "discount": 29,
       "link": "https://link.coupang.com/a/jkgbckKXF6",
       "image": "https://t5a.coupangcdn.com/thumbnails/remote/492x492ex/image/...jpg",
       "badges": ["로켓프레시"], "category": "PC·IT"}
    ]

 3. python3 scripts/update_coupang.py items.json  (확인 시각은 --ts 로 지정, 기본은 지금)
 4. python3 test_parsers.py && git commit -am "..." && git push origin main

이 스크립트는 api/index.py 의 COUPANG_CURATED 목록과 COUPANG_CURATED_TS 만 고친다.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = os.path.join(ROOT, "api", "index.py")
KST = timezone(timedelta(hours=9))


def render_block(items):
    lines = ["COUPANG_CURATED = ["]
    for it in items:
        lines.append("    {")
        lines.append(f'        "id": "{it["pid"]}",')
        lines.append(f'        "title": {json.dumps(it["title"], ensure_ascii=False)},')
        lines.append(f'        "price": {int(it["price"])},')
        list_price = it.get("list_price")
        lines.append(f'        "list_price": {int(list_price) if list_price else "None"},')
        discount = it.get("discount")
        lines.append(f'        "discount": {int(discount) if discount else "None"},')
        lines.append(f'        "link": "{it["link"]}",')
        lines.append(f'        "image": "{it["image"]}",')
        if it.get("badges"):
            lines.append(f'        "badges": {json.dumps(it["badges"], ensure_ascii=False)},')
        category = it.get("category") or it.get("cat")
        if category:
            lines.append(f'        "category": "{category}",')
        lines.append("    },")
    lines.append("]")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("items", help="상품 JSON 배열 파일")
    ap.add_argument("--ts", help="확인 시각 (ISO8601, 기본: 지금 KST)")
    args = ap.parse_args()

    items = json.load(open(args.items, encoding="utf-8"))
    if not isinstance(items, list) or not items:
        sys.exit("상품 JSON 은 비어 있지 않은 배열이어야 합니다.")
    for i, it in enumerate(items, 1):
        for key in ("pid", "title", "price", "link", "image"):
            if not it.get(key):
                sys.exit(f"{i}번째 상품에 '{key}' 가 없습니다.")
        if not str(it["link"]).startswith("https://link.coupang.com/a/"):
            sys.exit(f"{i}번째 상품 링크가 파트너스 단축 링크가 아닙니다: {it['link']}")

    ts = args.ts or datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    src = open(API, encoding="utf-8").read()

    start = src.index("COUPANG_CURATED = [")
    end = src.index("\n\n\ndef collect_coupang", start)
    src = src[:start] + render_block(items) + src[end:]
    src = re.sub(
        r'COUPANG_CURATED_TS = _iso_to_ts\("[^"]*"\)',
        f'COUPANG_CURATED_TS = _iso_to_ts("{ts}")',
        src,
    )
    open(API, "w", encoding="utf-8").write(src)
    print(f"{len(items)}건 반영, 확인 시각 {ts}")
    print("다음: python3 test_parsers.py && git commit -am '...' && git push origin main")


if __name__ == "__main__":
    main()
