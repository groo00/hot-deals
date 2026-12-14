"""매거진 글 데이터 로더.

글은 `content/posts/<slug>.json` 한 파일에 한 편씩 저장합니다.
자동 발행은 이 폴더에 JSON 을 하나 더 쓰고 git push 하면 끝입니다(빌드 시 함수 번들에 포함됨).

글 JSON 형식
{
  "slug": "2026-12-14-kurly-holiday-grocery",   # URL: /blog/<slug>
  "title": "…",                                  # <h1> 겸 <title>
  "description": "…",                            # meta description / 목록 요약(120~160자 권장)
  "category": "식품·장보기",                       # 식품·장보기 | 생활·가전 | PC·IT
  "date": "2026-12-14",                          # 발행일
  "updated": "2026-12-14T23:50:00+09:00",        # 선택
  "keywords": ["컬리 특가", "…"],                  # 선택. <meta name="keywords">
  "intro": ["문단", "문단"],                       # 본문 도입
  "items": [
    {
      "name": "상품명", "mall": "컬리", "price": 19900, "listPrice": 34900,
      "discount": 42, "image": "https://…", "link": "https://…",
      "note": "한 줄 설명(선택)"
    }
  ],
  "tips": [{"heading": "…", "body": "…"}],         # 실용 팁
  "outro": "맺음말(선택)"
}
"""

import glob
import json
import os
import re
from datetime import date as _date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

ALL_CATEGORY = "전체"
CATEGORIES = [ALL_CATEGORY, "식품·장보기", "생활·가전", "PC·IT"]

# URL 에는 짧은 키를 쓴다(/blog?cat=pc). 검색엔진·공유 링크가 깔끔해진다.
CATEGORY_KEYS = {"식품·장보기": "food", "생활·가전": "life", "PC·IT": "pc"}
KEY_CATEGORIES = {v: k for k, v in CATEGORY_KEYS.items()}

BASE_URL = "https://hot-deals-ten.vercel.app"

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)


def content_dir():
    """글 폴더. Vercel 에서는 cwd 가 프로젝트 루트, 로컬 테스트도 같은 구조."""
    for cand in (
        os.path.join(os.getcwd(), "content", "posts"),
        os.path.join(_ROOT, "content", "posts"),
    ):
        if os.path.isdir(cand):
            return cand
    return os.path.join(_ROOT, "content", "posts")


def _text(value, default=""):
    return (str(value).strip() if value is not None else default)


def _int(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else None


def _iso_date(value):
    text = _text(value)
    if not text:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    return m.group(0) if m else ""


def _slugsafe(value):
    """한글 제목도 살리되 URL 에 안전한 형태로(영숫자·한글·하이픈만)."""
    text = re.sub(r"[^\w가-힣-]+", "-", _text(value).lower())
    return re.sub(r"-{2,}", "-", text).strip("-")


def _normalize_item(raw):
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("name") or raw.get("title"))
    link = _text(raw.get("link"))
    if not name or not link:
        return None
    price = _int(raw.get("price"))
    list_price = _int(raw.get("listPrice") or raw.get("list_price"))
    discount = _int(raw.get("discount"))
    if discount is None and price and list_price and list_price > price:
        discount = round((1 - price / list_price) * 100)
    return {
        "name": name,
        "mall": _text(raw.get("mall")),
        "price": price,
        "listPrice": list_price if (list_price and price and list_price > price) else None,
        "discount": discount,
        "image": _text(raw.get("image")),
        "link": link,
        "note": _text(raw.get("note")),
    }


def _normalize(raw, path):
    slug = _text(raw.get("slug")) or _slugsafe(os.path.basename(path).rsplit(".", 1)[0])
    title = _text(raw.get("title")) or slug
    category = _text(raw.get("category"))
    if category not in CATEGORIES[1:]:
        category = CATEGORIES[1]
    published = _iso_date(raw.get("date")) or datetime.now(KST).strftime("%Y-%m-%d")
    items = [it for it in (_normalize_item(i) for i in raw.get("items") or []) if it]
    intro = [_text(p) for p in (raw.get("intro") or []) if _text(p)]
    tips = []
    for tip in raw.get("tips") or []:
        if isinstance(tip, dict) and _text(tip.get("heading")) and _text(tip.get("body")):
            tips.append({"heading": _text(tip["heading"]), "body": _text(tip["body"])})
        elif _text(tip):
            tips.append({"heading": "", "body": _text(tip)})
    return {
        "slug": slug,
        "title": title,
        "description": _text(raw.get("description")),
        "category": category,
        "date": published,
        "updated": _text(raw.get("updated")),
        "keywords": [_text(k) for k in (raw.get("keywords") or []) if _text(k)],
        "intro": intro,
        "items": items,
        "tips": tips,
        "outro": _text(raw.get("outro")),
        "url": f"{BASE_URL}/blog/{slug}",
        "image": next((i["image"] for i in items if i["image"]), ""),
        "malls": sorted({i["mall"] for i in items if i["mall"]}),
    }


def load_posts():
    """모든 글을 최신순으로 읽습니다. 글이 없으면 빈 목록."""
    posts = []
    for path in sorted(glob.glob(os.path.join(content_dir(), "*.json"))):
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        posts.append(_normalize(raw, path))
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    return posts


def find_post(slug, posts=None):
    slugs = {p["slug"]: p for p in (posts if posts is not None else load_posts())}
    return slugs.get(slug)


def filter_posts(posts, category):
    if not category or category == ALL_CATEGORY:
        return list(posts)
    return [p for p in posts if p["category"] == category]


def resolve_category(value):
    """'pc' / 'PC·IT' → 'PC·IT', 모르는 값이면 '전체'."""
    text = _text(value)
    if not text:
        return ALL_CATEGORY
    if text in CATEGORIES:
        return text
    return KEY_CATEGORIES.get(text.lower(), ALL_CATEGORY)


def category_key(category):
    return CATEGORY_KEYS.get(category, "")


def categories_in_use(posts):
    used = {p["category"] for p in posts}
    return [c for c in CATEGORIES if c == ALL_CATEGORY or c in used]


def format_date(value):
    """'2026-12-14' → '2026년 12월 14일 (월)'"""
    try:
        d = _date.fromisoformat(value)
    except (TypeError, ValueError):
        return _text(value)
    weekday = "월화수목금토일"[d.weekday()]
    return f"{d.year}년 {d.month}월 {d.day}일 ({weekday})"


def today_str():
    return datetime.now(KST).strftime("%Y-%m-%d")
