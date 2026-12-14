#!/usr/bin/env python3
"""특가 매거진 글 자동 초안 생성기.

실시간 특가 목록(/api/deals)을 읽어 카테고리별 글 한 편을 `content/posts/` 에 쓰고,
메인 스토어(`public/index.html`)의 최신 글 목록 블록도 갱신합니다.

사용 예
  python scripts/make_post.py                          # 오늘 날짜, PC·IT 8개
  python scripts/make_post.py --category food --limit 10
  python scripts/make_post.py --date 2026-12-15 --category life --limit 8
  python scripts/make_post.py --dry-run                # 파일 쓰지 않고 결과만 출력
  python scripts/make_post.py --teaser-only            # 메인 페이지 최신 글 목록만 갱신
  python scripts/make_post.py --deals .tmp/deals.json  # 저장해 둔 응답으로 생성(오프라인)

발행 절차: 생성된 JSON 을 확인·다듬고 git commit → push 하면 Vercel 이 자동 배포합니다.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS_DIR = os.path.join(ROOT, "content", "posts")
INDEX_HTML = os.path.join(ROOT, "public", "index.html")
DEALS_API = "https://hot-deals-ten.vercel.app/api/deals"
BASE_URL = "https://hot-deals-ten.vercel.app"

sys.path.insert(0, ROOT)
from magazine import posts as P  # noqa: E402

CATEGORY_ARGS = {
    "food": "식품·장보기",
    "life": "생활·가전",
    "pc": "PC·IT",
}

PC_WORDS = (
    "SSD", "HDD", "모니터", "마우스", "키보드", "노트북", "프린터", "복합기", "허브", "케이블",
    "공유기", "이어폰", "헤드셋", "스피커", "USB", "충전", "거치대", "받침대", "본체", "데스크탑",
    "랜카드", "스캐너", "태블릿", "스마트폰", "케이스", "파워", "웹캠", "그래픽카드", "CPU", "메모리",
)
LIFE_WORDS = (
    "세제", "섬유유연제", "화장지", "휴지", "수납", "침대", "패드", "건전지", "크림", "로션",
    "샴푸", "바디워시", "칫솔", "청소", "행거", "매트", "커튼", "디퓨저", "방향제", "정리함",
    "수건", "주방", "세안", "폼클렌저", "치약", "비누", "건조대", "후라이팬", "텀블러",
)
FOOD_WORDS = (
    "딸기", "오리", "볶음밥", "라면", "두유", "연어", "감귤", "삼겹살", "아이스크림", "우유",
    "과일", "채소", "간식", "커피", "식빵", "피자", "찌개", "만두", "김치", "쌀", "고기",
    "햄", "치즈", "요거트", "샐러드", "과자", "음료", "생수",
)

TIPS = {
    "식품·장보기": [
        ("장바구니 금액보다 개당 가격", "묶음 상품은 총액이 낮아 보여도 개당으로 계산하면 다른 특가보다 비싼 경우가 있습니다. 개수로 나눠 비교해 보세요."),
        ("신선식품은 받는 날을 확인", "과일·정육·수산은 주문한 날 바로 오는지, 다음 날 오는지에 따라 냉장고 계획이 달라집니다. 배송 시점과 보관 온도를 함께 확인하세요."),
        ("특가는 종료 시각이 붙어 있습니다", "이벤트 특가는 정해진 시각에 끝나거나 수량이 차면 원래 가격으로 돌아갑니다. 결제 직전 금액을 한 번 더 확인하세요."),
    ],
    "생활·가전": [
        ("대용량은 보관 자리부터", "5L가 넘는 세제·유연제는 무겁고 자리를 많이 차지합니다. 세탁기 옆에 둘 공간이 있는지 먼저 확인하세요."),
        ("세탁기 종류 확인", "드럼용·일반용 표기가 다릅니다. 우리 집 세탁기 종류와 맞지 않으면 거품이 과하게 생길 수 있습니다."),
        ("롤·매수는 길이로 비교", "화장지나 키친타월은 개수보다 1롤 길이와 겹 수로 비교해야 실제 양이 보입니다."),
    ],
    "PC·IT": [
        ("호환 규격 먼저", "SSD·메모리·파워는 메인보드 규격과 세대가 맞아야 합니다. 상세 페이지의 규격 표를 먼저 확인하세요."),
        ("구성품과 정품 여부", "저가 주변기기는 구성품(케이블·동글)과 보증 기간이 제품마다 다릅니다."),
        ("판매처별 가격 비교", "PC 부품은 같은 모델도 판매처마다 가격 차가 큽니다. 배송비까지 더해 비교하세요."),
    ],
}


# --------------------------------------------------------------------------
def http_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "hot-deals-magazine/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def classify(deal):
    """딜 하나를 매거진 카테고리로 나눕니다."""
    title = deal.get("title") or ""
    mall = deal.get("mall") or ""
    if mall == "compuzone":
        return "PC·IT"
    if mall == "kurly":
        if any(w in title for w in LIFE_WORDS):
            return "생활·가전"
        return "식품·장보기"
    if any(w in title for w in PC_WORDS):
        return "PC·IT"
    if any(w in title for w in LIFE_WORDS):
        return "생활·가전"
    if any(w in title for w in FOOD_WORDS):
        return "식품·장보기"
    return "생활·가전"


def pick(deals, category, limit):
    pool = [d for d in deals if classify(d) == category and d.get("price") and not d.get("soldOut")]
    pool.sort(key=lambda d: (d.get("discount") or 0, -(d.get("price") or 0)), reverse=True)
    picked, seen_names = [], set()
    for deal in pool:
        key = re.sub(r"[^가-힣A-Za-z0-9]", "", deal.get("title") or "")[:18]
        if key in seen_names:
            continue
        seen_names.add(key)
        picked.append(deal)
        if len(picked) >= limit:
            break
    return picked


def short_name(title, limit=26):
    text = re.sub(r"^\[[^\]]{1,20}\]\s*", "", title or "")
    text = re.sub(r"[★☆]?과격특가[★☆]?\s*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,·-")


def build_post(deals, category, limit, day):
    items = pick(deals, category, limit)
    if not items:
        raise SystemExit(f"[{category}] 조건에 맞는 특가가 없습니다. 잠시 뒤 다시 시도하세요.")

    m, d = int(day[5:7]), int(day[8:10])
    first, second = items[0], items[1] if len(items) > 1 else items[0]
    malls = sorted({i["mallName"] for i in items})

    title = f"{m}월 {d}일 {category} 특가 {len(items)}선: {short_name(first['title'], 18)} {first['price']:,}원부터"
    if len(title) > 66:
        title = f"{m}월 {d}일 {category} 특가 {len(items)}선, {first['price']:,}원부터 {second['discount']}% 할인까지"

    description = (
        f"{m}월 {d}일 기준 {'·'.join(malls)}에서 눈에 띄는 {category} 특가 {len(items)}개를 골랐습니다. "
        f"{short_name(first['title'], 30)} {first['price']:,}원"
        f"({first['discount']}% 할인), {short_name(second['title'], 24)} {second['price']:,}원 등 "
        f"정상가와 특가를 나란히 비교했습니다."
    )
    if len(description) > 200:
        description = description[:197] + "…"

    cheapest = min(items, key=lambda i: i.get("price") or 10**9)
    biggest = max(items, key=lambda i: i.get("discount") or 0)
    intro = [
        f"{m}월 {d}일 {category} 특가 중 할인율이 높은 {len(items)}개를 골랐습니다. 가장 싼 상품은 "
        f"{short_name(cheapest['title'], 30)} {cheapest['price']:,}원이고, 할인율이 가장 큰 상품은 "
        f"{short_name(biggest['title'], 30)} {biggest['discount']}% 할인입니다.",
        f"가격은 {m}월 {d}일 기준이며 {', '.join(malls)}에서 확인한 값입니다. 특가는 수량이 차거나 종료 시각이 지나면 "
        f"목록에서 내려가니, 아래 스토어에서 지금도 살 수 있는지 확인하세요.",
    ]

    post_items = []
    for deal in items:
        post_items.append(
            {
                "name": deal["title"],
                "mall": deal["mallName"],
                "price": deal.get("price"),
                "listPrice": deal.get("listPrice"),
                "discount": deal.get("discount"),
                "image": deal.get("image") or "",
                "link": deal["link"],
                "note": "",
            }
        )

    return {
        "slug": f"{day}-{P.category_key(category)}-deals",
        "title": title,
        "description": description,
        "category": category,
        "date": day,
        "updated": datetime.now(KST).replace(microsecond=0).isoformat(),
        "keywords": [f"{category} 특가", f"{m}월 {d}일 특가", "특가 정리"] + malls,
        "intro": intro,
        "items": post_items,
        "tips": [{"heading": h, "body": b} for h, b in TIPS[category]],
        "outro": (
            f"{category} 특가는 하루에도 여러 번 바뀝니다. 아래 스토어에서 실시간 목록과 가격을 확인하고, "
            f"필요한 것만 골라 담으세요."
        ),
    }


def write_post(post):
    os.makedirs(POSTS_DIR, exist_ok=True)
    path = os.path.join(POSTS_DIR, post["slug"] + ".json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(post, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path


def refresh_teaser(count=3):
    """메인 스토어의 최신 글 목록(MAGAZINE:START ~ END)을 다시 씁니다."""
    if not os.path.exists(INDEX_HTML):
        return None
    with open(INDEX_HTML, encoding="utf-8") as fh:
        html_text = fh.read()
    if "<!-- MAGAZINE:START -->" not in html_text:
        return None

    latest = P.load_posts()[:count]
    rows = "\n".join(
        '        <li><a href="/blog/%s"><span class="mg-cat">%s</span>'
        '<span class="mg-title">%s</span></a></li>'
        % (p["slug"], p["category"], _esc(p["title"]))
        for p in latest
    ) or (
        '        <li><a href="/blog"><span class="mg-cat">매거진</span>'
        '<span class="mg-title">특가 가이드에서 정리한 글 보기</span></a></li>'
    )
    block = "<!-- MAGAZINE:START -->\n      <ul class=\"magazine-list\">\n%s\n      </ul>\n      <!-- MAGAZINE:END -->" % rows
    new_text = re.sub(
        r"<!-- MAGAZINE:START -->.*?<!-- MAGAZINE:END -->",
        lambda _m: block,
        html_text,
        flags=re.S,
    )
    if new_text != html_text:
        with open(INDEX_HTML, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        return INDEX_HTML
    return None


def _esc(text):
    return (
        str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def main():
    ap = argparse.ArgumentParser(description="특가 매거진 글 초안 생성")
    ap.add_argument("--category", default="pc", choices=sorted(CATEGORY_ARGS), help="food | life | pc")
    ap.add_argument("--limit", type=int, default=8, help="글에 담을 상품 수")
    ap.add_argument("--date", default=datetime.now(KST).strftime("%Y-%m-%d"), help="발행일 YYYY-MM-DD")
    ap.add_argument("--deals", help="저장된 /api/deals 응답 JSON 경로(없으면 실시간 호출)")
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 출력만")
    ap.add_argument("--teaser-only", action="store_true", help="메인 페이지 최신 글 목록만 갱신")
    args = ap.parse_args()

    if args.teaser_only:
        changed = refresh_teaser()
        print("teaser updated:", changed or "변경 없음")
        return

    if args.deals:
        with open(args.deals, encoding="utf-8") as fh:
            payload = json.load(fh)
    else:
        payload = http_json(DEALS_API)

    category = CATEGORY_ARGS[args.category]
    post = build_post(payload.get("deals") or [], category, args.limit, args.date)

    if args.dry_run:
        print(json.dumps(post, ensure_ascii=False, indent=2)[:3000])
        return

    path = write_post(post)
    print("wrote:", path)
    print("url:  ", f"{BASE_URL}/blog/{post['slug']}")
    print("title:", post["title"])
    changed = refresh_teaser()
    print("teaser updated:", changed or "변경 없음")
    print("\n다음: 내용을 확인·다듬고 git add -A / git commit / git push")


if __name__ == "__main__":
    main()
