"""오늘의 특가 - Vercel Python 서버리스 백엔드.

컬리 공식 특가(상품 직링크)와 컴퓨존 PC·IT 특가(파격할인)를 모아 보여 주고,
쿠팡 추천 딜은 프론트엔드의 파트너스 배너와 골드박스 버튼이 맡습니다.
커뮤니티 피드(뽐뿌)는 넣지 않습니다 - 카드가 몰이 아닌 원문 게시글로 새던 문제로 제거했습니다.

퀘이사존 핫딜(qb_saleinfo)은 Cloudflare 가 해외/클라우드 IP 를 보안 확인으로 막아
(Vercel 서버리스에서 403 challenge) 수집하지 않습니다. 한국 IP 브라우저에서는 정상 열립니다.

설계 요약
- 몰 레지스트리(MALLS)에 수집기만 추가하면 화면·필터·뱃지가 자동으로 따라옵니다.
- 캐시 TTL 은 3분(CACHE_TTL_SEC). 매 갱신마다 각 몰의 현재 목록을 새로 받고,
  직전 스냅샷과 비교해 아래 항목을 자동으로 내립니다.
    * 목록에서 사라진 상품(종료·품절·행사 종료)
    * 가격이 올라간 상품
    * 종료 시각이 지난 상품
- 11번가·G마켓·옥션은 해외/클라우드 IP 를 차단합니다. 서버리스 함수 리전을
  서울(vercel.json regions=["icn1"])로 고정한 뒤 11번가는 프록시 없이 복구되었지만,
  G마켓·옥션은 2026-12-10 icn1 에서도 Cloudflare 봇 확인(403 challenge)으로 막혔습니다.
  두 몰은 여전히 needs_kr=True 로 두어 KR_PROXY_URL 이 있을 때만 수집·노출합니다.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json
import os
import random
import re
import sqlite3
import sys
import time
import urllib.parse

from bs4 import BeautifulSoup
from flask import Flask, Response, jsonify, request
import requests

# Vercel 함수의 sys.path 가 api/ 만 가리켜도 매거진 패키지를 찾도록 프로젝트 루트를 넣는다.
_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from magazine import posts as magazine_posts  # noqa: E402
from magazine import render as magazine_render  # noqa: E402

app = Flask(__name__)

KST = timezone(timedelta(hours=9))
CACHE_TTL_SEC = 180          # 3분
FETCH_BUDGET_SEC = 22.0      # 전체 수집 시간 상한 (maxDuration 30초)
HTTP_TIMEOUT = 9.0

MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 13; SM-S918N) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

KR_PROXY_URL = (os.environ.get("KR_PROXY_URL") or "").strip()
KR_PROXY_TOKEN = (os.environ.get("KR_PROXY_TOKEN") or "").strip()

# 컴퓨존 파격할인(hotsale)에서 가져올 PC·IT 카테고리: (DivNo, 카드 배지, 카테고리 이름)
COMPUZONE_CATEGORIES = [
    ("1", "PC", "데스크탑·조립PC"),
    ("2", "노트북", "노트북·태블릿"),
    ("5", "모니터", "모니터·주변기기"),
    ("8", "키보드/저장", "키보드·마우스·저장장치"),
    ("11", "프린터", "프린터·전산소모품"),
    ("12", "네트워크", "네트워크·케이블·CCTV"),
    ("88", "모바일", "스마트폰·액세서리"),
]
COMPUZONE_MAX_PER_CATEGORY = 8   # 같은 계열 상품(모니터받침대 등)이 목록을 덮지 않게 상한
COMPUZONE_TOP_PINNED = 3         # 할인율 상위 3개는 매번 고정, 나머지는 풀에서 돌려 뽑는다
COMPUZONE_ROTATE_HOURS = 6       # 6시간마다 다른 조합으로 바뀐다(하루 4번)
COMPUZONE_MAX_PER_FAMILY = 2     # 같은 종류(모니터받침대·거치대 등)는 카테고리당 2개까지
COMPUZONE_FAMILY_WORDS = (
    "모니터받침대", "받침대", "거치대", "케이블", "허브", "프린터", "복합기",
    "스캐너", "공유기", "케이스", "파워", "키보드", "마우스", "헤드셋",
    "스피커", "웹캠", "SSD", "HDD", "USB", "노트북", "태블릿", "모니터",
    "데스크탑", "조립PC", "본체",
)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def _headers(mobile=True, accept=None):
    return {
        "User-Agent": MOBILE_UA if mobile else DESKTOP_UA,
        "Accept": accept or "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    }


def _via_proxy(url):
    """KR_PROXY_URL 규약: GET {KR_PROXY_URL}?url=<인코딩된 원본 URL> → 본문 그대로 응답."""
    sep = "&" if "?" in KR_PROXY_URL else "?"
    return f"{KR_PROXY_URL}{sep}url={urllib.parse.quote(url, safe='')}"


def _get(url, mobile=True, use_proxy=False, timeout=HTTP_TIMEOUT, accept=None, params=None, referer=None):
    target = _via_proxy(url) if (use_proxy and KR_PROXY_URL) else url
    headers = _headers(mobile, accept)
    if referer:
        headers["Referer"] = referer
        headers["X-Requested-With"] = "XMLHttpRequest"
    if use_proxy and KR_PROXY_TOKEN:
        headers["X-Proxy-Token"] = KR_PROXY_TOKEN
    resp = requests.get(target, headers=headers, params=params, timeout=timeout)
    resp.raise_for_status()
    return resp


def _json_body(resp):
    """인코딩 추측 없이 UTF-8 로 JSON 을 읽는다."""
    return json.loads(resp.content.decode("utf-8", "replace"))


def _soup(resp):
    return BeautifulSoup(resp.content, "html.parser")


def _won(value):
    """'26,830원' / '26,830' / 26830 → 26830"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else None


def _now():
    return int(time.time())


def _iso_to_ts(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return int(dt.timestamp())
    except Exception:
        return None


def _deal(mall_id, mall_name, native_id, title, price, link, **extra):
    return {
        "id": f"{mall_id}_{native_id}",
        "mall": mall_id,
        "source": "mall",
        "mallName": mall_name,
        "title": (title or "").strip(),
        "price": price,
        "listPrice": extra.get("list_price"),
        "discount": extra.get("discount"),
        "image": extra.get("image") or "",
        "link": link,
        "badges": extra.get("badges") or [],
        "endsAt": extra.get("ends_at"),
        "soldOut": bool(extra.get("sold_out")),
    }


KURLY_MAX_DEALS = 30            # 화면이 특가로만 가득 차지 않게 상한
KURLY_SECTION_LABELS = {
    "special_deal": "특가",
    "md_special_price": "MD특가",
    "closing_sale": "마감세일",
    "random_collection": "인기 특가",
    "random_collection_nocache": "인기 특가",
}


def _kurly_products(section):
    """섹션 dict → [(상품 dict, 종료시각 문자열)] 로 정규화합니다.

    특가 섹션은 data 가 래퍼 목록이고, 컬렉션 섹션은 data.data.products 목록입니다.
    """
    body = section.get("data")
    pairs = []
    if isinstance(body, list):
        for it in body:
            if isinstance(it, dict) and isinstance(it.get("product"), dict):
                pairs.append((it["product"], it.get("promotion_end_time")))
    elif isinstance(body, dict):
        for it in body.get("products") or []:
            if isinstance(it, dict):
                pairs.append((it, body.get("end_datetime")))
    return pairs


def collect_kurly(deadline):
    """마켓컬리 - 홈에 실려 오는 특가·컬렉션 섹션에서 상품 직링크를 뽑습니다.

    2026-12-09 확인: 특가 섹션 API(/main/v3/sites/market/sections/{id}/special-deal)가
    빈 응답(204)만 주어 0건이 되던 것을, 홈페이지 __NEXT_DATA__ 의 dehydratedState 에
    미리 실려 오는 섹션 데이터(MD특가·인기 컬렉션)를 읽는 방식으로 바꿨습니다.
    """
    deals = []
    seen = set()
    nowts = _now()

    home = _get("https://www.kurly.com/main", mobile=False)
    node = _soup(home).find("script", id="__NEXT_DATA__")
    if not node:
        return deals
    data = json.loads(node.string or "{}")
    page_props = data.get("props", {}).get("pageProps", {})

    queries = ((page_props.get("dehydratedState") or {}).get("queries") or [])
    for q in queries:
        if time.monotonic() > deadline:
            break
        key = q.get("queryKey") or []
        if len(key) < 3:
            continue
        template = str(key[2] or "")
        if template not in KURLY_SECTION_LABELS:
            continue
        section = ((q.get("state") or {}).get("data") or {}).get("data")
        if not isinstance(section, dict):
            continue
        label = KURLY_SECTION_LABELS[template]
        for prod, end_raw in _kurly_products(section):
            no = prod.get("no")
            if not no or no in seen:
                continue
            ends = _iso_to_ts(end_raw)
            if ends and ends < nowts:
                continue
            price = prod.get("discounted_price") or prod.get("sales_price")
            if not price:
                continue
            sold_out = bool(prod.get("is_sold_out")) or (
                prod.get("product_view_status") not in (None, "BUY_POSSIBLE")
            )
            badges = [label]
            for name in (prod.get("delivery_type_names") or [])[:1]:
                badges.append(name)
            seen.add(no)
            deals.append(
                _deal(
                    "kurly",
                    "컬리",
                    no,
                    prod.get("name"),
                    _won(price),
                    f"https://www.kurly.com/goods/{no}",
                    list_price=_won(prod.get("sales_price")),
                    discount=prod.get("discount_rate"),
                    image=prod.get("list_image_url"),
                    badges=badges,
                    ends_at=ends,
                    sold_out=sold_out,
                )
            )

    # 홈 응답 구조가 바뀌어 위에서 아무것도 못 건졌으면 예전 섹션 API 로 한 번 더 시도한다.
    if not deals:
        sections = (page_props.get("panelSectionsData") or {}).get("data") or []
        wanted = {"special_deal", "md_special_price", "closing_sale"}
        for sec in sections:
            if time.monotonic() > deadline:
                break
            if sec.get("design_type") not in wanted or not sec.get("url"):
                continue
            try:
                resp = _get("https://api.kurly.com" + sec["url"], mobile=True, accept="application/json")
                if resp.status_code == 204 or not resp.content.lstrip().startswith(b"{"):
                    continue
                deals.extend(_parse_kurly_body(_json_body(resp), nowts))
            except Exception:
                continue

    deals.sort(key=lambda d: (d.get("discount") or 0), reverse=True)
    return deals[:KURLY_MAX_DEALS]


def _parse_kurly_body(payload, nowts):
    """특가 섹션 JSON 한 건을 딜 목록으로 바꿉니다(상품 직링크)."""
    deals = []
    body = (payload.get("data") or {}).get("data")
    # (상품, 메타) 쌍으로 정규화: special_deal 은 래퍼 목록, closing_sale 은 products 목록
    pairs = []
    if isinstance(body, list):
        for it in body:
            if isinstance(it, dict) and isinstance(it.get("product"), dict):
                pairs.append((it["product"], it))
    elif isinstance(body, dict):
        for it in body.get("products") or []:
            if isinstance(it, dict):
                pairs.append((it, {"promotion_end_time": body.get("end_datetime")}))

    for prod, meta in pairs:
        no = prod.get("no")
        if not no:
            continue
        starts = _iso_to_ts(meta.get("promotion_start_time"))
        ends = _iso_to_ts(meta.get("promotion_end_time"))
        if starts and starts > nowts:
            continue                          # 아직 시작 안 한 딜
        if ends and ends < nowts:
            continue                          # 이미 끝난 딜
        price = prod.get("discounted_price") or prod.get("sales_price")
        if not price:
            continue
        sold_out = bool(meta.get("is_sold_out") or prod.get("is_sold_out")) or (
            prod.get("product_view_status") not in (None, "BUY_POSSIBLE")
        )
        badges = []
        if (meta.get("deal_type") or "") == "time_deal":
            badges.append("타임딜")
        for name in (prod.get("delivery_type_names") or [])[:1]:
            badges.append(name)
        deals.append(
            _deal(
                "kurly",
                "컬리",
                no,
                prod.get("name"),
                _won(price),
                f"https://www.kurly.com/goods/{no}",
                list_price=_won(prod.get("sales_price")),
                discount=prod.get("discount_rate"),
                image=prod.get("list_image_url") or meta.get("thumbnail_image_url"),
                badges=badges,
                ends_at=ends,
                sold_out=sold_out,
            )
        )
    return deals


def _compuzone_expire_at(text, nowts):
    """'10일 22시간' / '4시간' 같은 남은 시간 표기를 종료 시각으로 바꿉니다."""
    if not text:
        return None
    m = re.search(r"(\d+)\s*일\s*(\d+)\s*시간", str(text))
    if m:
        return nowts + int(m.group(1)) * 86400 + int(m.group(2)) * 3600
    m = re.search(r"(\d+)\s*시간", str(text))
    if m:
        return nowts + int(m.group(1)) * 3600
    return None


def _parse_compuzone_items(payload, badge, nowts):
    """파격할인 한 카테고리 JSON → 딜 목록(상품 직링크, 카드가=정상가)."""
    if not isinstance(payload, dict):   # 빈 카테고리는 JSON null을 돌려준다(AttributeError 방지)
        return []
    deals = []
    seen = set()
    for item in payload.get("Data") or []:
        if not isinstance(item, dict):
            continue
        no = str(item.get("ProductNo") or "").strip()
        title = (item.get("ProductName") or "").strip()
        price = _won(item.get("EventSalePrice"))
        if not no or not title or not price or no in seen:
            continue
        seen.add(no)

        ends = _compuzone_expire_at(item.get("ExpireTime"), nowts)
        if ends and ends < nowts:
            continue

        list_price = _won(item.get("CardPrice"))
        if list_price is not None and list_price <= price:
            list_price = None

        discount = _won(item.get("EventSalePer"))
        if not discount and list_price:
            discount = round((1 - price / list_price) * 100)

        stock = _won(item.get("StoreEa"))
        sold_out = stock == 0

        image = item.get("ImgSrc") or ""
        if image.startswith("//"):
            image = "https:" + image

        deals.append(
            _deal(
                "compuzone",
                "컴퓨존",
                no,
                title,
                price,
                f"https://www.compuzone.co.kr/product/product_detail.htm?ProductNo={no}",
                list_price=list_price,
                discount=discount,
                image=image,
                badges=[badge],
                ends_at=ends,
                sold_out=sold_out,
            )
        )

    deals.sort(key=lambda d: (d.get("discount") or 0), reverse=True)
    return deals


def _compuzone_family(title):
    """상품명에서 같은 계열을 묶을 키를 뽑니다(모니터받침대·거치대·케이블 …)."""
    text = title or ""
    for word in COMPUZONE_FAMILY_WORDS:
        if word in text:
            return word
    return (text.split() or [""])[0][:12]


def _pick_compuzone(deals, badge, limit=COMPUZONE_MAX_PER_CATEGORY):
    """카테고리 풀에서 상위 3개는 고정하고 나머지는 시간대별로 다르게 뽑습니다.

    전에는 매번 할인율 상위 8개만 나와 목록이 늘 같았습니다. 이제 6시간 단위로
    시드를 바꿔 전체 풀에서 골라, 같은 카테고리라도 볼 때마다 조합이 달라집니다.
    같은 계열 상품이 목록을 덮지 않게 종류별로는 2개까지만 남깁니다.
    """
    deals = sorted(deals, key=lambda d: (d.get("discount") or 0), reverse=True)

    capped = []
    per_family = {}
    for deal in deals:
        family = _compuzone_family(deal.get("title"))
        if per_family.get(family, 0) >= COMPUZONE_MAX_PER_FAMILY:
            continue
        per_family[family] = per_family.get(family, 0) + 1
        capped.append(deal)

    if len(capped) <= limit:
        return capped

    pinned = capped[:COMPUZONE_TOP_PINNED]
    rest = capped[COMPUZONE_TOP_PINNED:]
    slot = int(time.time() // (COMPUZONE_ROTATE_HOURS * 3600))
    rnd = random.Random(f"{slot}-{badge}")
    picked = pinned + rnd.sample(rest, min(limit - len(pinned), len(rest)))
    picked.sort(key=lambda d: (d.get("discount") or 0), reverse=True)
    return picked


def collect_compuzone(deadline):
    """컴퓨존 파격할인 - PC·IT 카테고리 특가. 해외 IP(Vercel)에서도 수집됩니다."""
    nowts = _now()
    url = "https://www.compuzone.co.kr/hotsale/hotsale_function.php"
    referer = "https://www.compuzone.co.kr/hotsale/hotsale.htm"

    def one(category):
        div_no, badge, _ = category
        params = {
            "actype": "getProductHotSaleInfo",
            "DivType": "Big",
            "DivNo": div_no,
            "OrderType": "1",
        }
        resp = _get(
            url,
            mobile=False,
            accept="application/json, text/javascript, */*; q=0.01",
            params=params,
            referer=referer,
        )
        body = resp.content.decode("euc-kr", "replace").strip()
        try:
            payload = json.loads(body) if body else None
        except ValueError:
            payload = None   # 점검 안내 HTML 등 JSON이 아니면 빈 카테고리로 처리
        pool = _parse_compuzone_items(payload, badge, nowts)
        return _pick_compuzone(pool, badge)

    deals = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for chunk in pool.map(one, COMPUZONE_CATEGORIES):
            deals.extend(chunk)
    return deals


def collect_11st(deadline):
    """11번가 쇼킹딜 (한국 IP 필요)."""
    deals = []
    url = "https://deal.11st.co.kr/browsing/DealAction.tmall?method=getShockingDealMain"
    resp = _get(url, mobile=False, use_proxy=True)
    soup = _soup(resp)
    nowts = _now()

    for a in soup.select('a[href*="/products/"]'):
        href = a.get("href") or ""
        m = re.search(r"/products/(\d+)", href)
        if not m:
            continue
        prd_no = m.group(1)
        name_el = a.select_one("p.name") or a.select_one(".name")
        if not name_el:
            continue
        title = name_el.get_text(" ", strip=True)
        if not title:
            continue
        title = re.sub(r"^긴급공수\s+", "", title)   # 몰 이벤트 문구 제거

        text = a.get_text(" ", strip=True)
        price_info = a.select_one(".price_info")
        price = None
        if price_info is not None:
            strong = price_info.find("strong")
            if strong is not None:
                price = _won(strong.get_text())
        if price is None:
            mt = re.search(r"판매가\s*([\d,]+)\s*원", text)
            price = _won(mt.group(1)) if mt else None
        if not price:
            continue                      # 판매예정(가격 미공개) 등은 제외

        discount = None
        sale_el = a.select_one(".price_info .sale")
        if sale_el is not None:
            md = re.search(r"(\d+)\s*%", sale_el.get_text(" ", strip=True))
            if md:
                discount = int(md.group(1))

        list_price = None
        mls = re.search(r"정상가\s*([\d,]+)\s*원", text)
        if mls:
            list_price = _won(mls.group(1))

        ends = None
        time_el = a.select_one("[data-timedealendtime]")
        if time_el is not None:
            raw = time_el.get("data-timedealendtime")
            if raw and raw.isdigit():
                ends = int(raw) // 1000
                if ends < nowts:
                    continue              # 종료된 타임딜

        badges = []
        flags = a.select(".info_flag em")
        for f in flags:
            lbl = f.get_text(" ", strip=True)
            if "배송" in lbl and len(lbl) <= 8:
                badges.append(lbl)
        tag = a.select_one(".deal .tit .sp_shockingdeal")
        if tag is not None and "타임딜" in tag.get_text():
            badges.insert(0, "타임딜")

        sold_out = "매진" in text or "품절" in text

        img_el = a.select_one(".prd_img img")
        image = ""
        if img_el is not None:
            src = img_el.get("src") or img_el.get("data-src") or ""
            image = src if src.startswith("http") else ("https:" + src if src.startswith("//") else "")
            if "resize/1484x740" in image:      # 배너 비율 → 카드용 정사각 썸네일
                image = image.replace("resize/1484x740", "resize/400x400")

        deals.append(
            _deal(
                "11st",
                "11번가",
                prd_no,
                title,
                price,
                f"https://www.11st.co.kr/products/{prd_no}",
                list_price=list_price,
                discount=discount,
                image=image,
                badges=badges,
                ends_at=ends,
                sold_out=sold_out,
            )
        )
    return deals


def collect_gmarket(deadline):
    """G마켓 슈퍼딜 (한국 IP 필요)."""
    deals = []
    resp = _get("https://www.gmarket.co.kr/n/superdeal", mobile=True, use_proxy=True)
    soup = _soup(resp)

    for li in soup.find_all("li"):
        a = li.select_one("a[data-montelena-goodscode]")
        if a is None:
            continue
        code = a.get("data-montelena-goodscode")
        title_el = li.select_one(".text__itemcard-title")
        if not code or title_el is None:
            continue
        title = title_el.get_text(" ", strip=True)
        price_el = li.select_one(".text__price")
        price = _won(price_el.get_text()) if price_el is not None else None
        if not price or not title:
            continue

        discount = None
        pct_el = li.select_one(".text__price--percent")
        if pct_el is not None:
            mp = re.search(r"(\d+)", pct_el.get_text())
            if mp:
                discount = int(mp.group(1))

        badges = []
        for tag in li.select(".box__delivery-info .text__tag"):
            lbl = tag.get_text(" ", strip=True)
            if lbl and not lbl.startswith("구매"):
                badges.append(lbl)
        slot_el = li.select_one(".box__superdeal-label")
        if slot_el is not None:
            slot = slot_el.get_text(" ", strip=True)
            if re.match(r"^\d{1,2}시", slot):
                badges.insert(0, slot)

        classes = " ".join(li.get("class") or [])
        sold_out = bool(re.search(r"sold|품절|매진", classes)) or "품절" in li.get_text(" ", strip=True)[:200]

        img_el = li.select_one(".box__image img")
        image = ""
        if img_el is not None:
            src = img_el.get("src") or img_el.get("data-src") or ""
            if src.startswith("//"):
                src = "https:" + src
            image = src

        deals.append(
            _deal(
                "gmarket",
                "G마켓",
                code,
                title,
                price,
                f"https://item.gmarket.co.kr/Item?goodscode={code}",
                discount=discount,
                image=image,
                badges=badges,
                sold_out=sold_out,
            )
        )
    return deals


def collect_auction(deadline):
    """옥션 올킬 (한국 IP 필요).

    2026-12-10 페이지 확인: 상품 링크가 `itempage3.auction.co.kr/DetailView.aspx?itemno=F697747839`
    처럼 숫자가 아닌 상품번호(영문+숫자)를 쓰고, 제목은 `p.text__title`, 할인율은
    `span.text__discount-rate`, 가격은 `text__price-origin`/`text__sales` 에 들어 있습니다.
    """
    deals = []
    resp = _get("https://www.auction.co.kr/n/allkill", mobile=True, use_proxy=True)
    soup = _soup(resp)

    seen = set()
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        mid = re.search(r"[?&](?:itemno|item_no|ItemNo|vno)=([A-Za-z0-9]{6,})", href)
        if not mid:
            continue
        native = mid.group(1)
        if native in seen:
            continue
        text = a.get_text(" ", strip=True)
        if "판매가" not in text or "원" not in text:
            continue
        seen.add(native)

        price_m = re.search(r"판매가\s*([\d,]+)\s*원", text)
        if not price_m:
            continue
        price = _won(price_m.group(1))
        list_m = re.search(r"기존가\s*([\d,]+)\s*원", text)
        dc_m = re.search(r"할인률\s*(\d+)\s*%", text) or re.search(r"(\d{1,3})\s*%\s*판매가", text)

        title = ""
        for sel in ("p.text__title", "p.name", ".name", ".text__item-title", "strong"):
            el = a.select_one(sel)
            if el is not None:
                cand = el.get_text(" ", strip=True)
                if cand and "원" not in cand:
                    title = cand
                    break
        if not title:
            head = text.split("기존가")[0]
            head = re.sub(r"^(무료배송|오늘출발|내일.*?도착보장)\s*", "", head).strip()
            title = head[:120]
        if not title:
            continue

        badges = []
        for kw in ("무료배송", "오늘출발", "도착보장"):
            if kw in text:
                badges.append(kw)

        link = href if href.startswith("http") else "https://www.auction.co.kr/" + href.lstrip("/")
        if link.startswith("http://"):
            link = "https://" + link[len("http://"):]

        deals.append(
            _deal(
                "auction",
                "옥션",
                native,
                title,
                price,
                link,
                list_price=_won(list_m.group(1)) if list_m else None,
                discount=int(dc_m.group(1)) if dc_m else None,
                badges=badges[:2],
                sold_out=("품절" in text or "매진" in text),
            )
        )
    return deals


# --------------------------------------------------------------------------
# 쿠팡 파트너스 수동 큐레이션
# --------------------------------------------------------------------------
# 쿠팡 Open API는 누적 판매 15만 원 달성 후 발급되므로, 그 전까지는
# partners.coupang.com의 상품 검색·골드박스에서 직접 고른 상품의 제휴 단축 링크를
# 고정 목록으로 노출한다. 아래 상품명·가격·이미지·단축 링크는 2026-12-10 07:20(KST)
# 파트너스 골드박스·상품검색 화면에서 확인한 값이며, 가격은 쿠팡에서 바뀔 수 있다.
# 갱신 절차는 README 의 "쿠팡 특가 카드 갱신" 절차를 따른다.
COUPANG_CURATED_TS = _iso_to_ts("2026-12-31T19:13:00+09:00")
COUPANG_CURATED = [
    {
        "id": "9658071234",
        "title": "삼성전자 m.2 NVMe SSD 990, MZ-V9V1T0BW, 1TB",
        "price": 309000,
        "list_price": 449000,
        "discount": 31,
        "link": "https://link.coupang.com/a/jk7sIyCrMO",
        "image": "https://thumbnail9.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/1f65/3e022664f27b1a58cd3981663dcc0268b0c76b92a45ac3a2151a98f5a866.jpg",
        "category": "PC·IT",
    },
    {
        "id": "7410323525",
        "title": "주연테크 FHD 100Hz 모니터, 68cm, V27FX(무결점)",
        "price": 120280,
        "list_price": 249000,
        "discount": 51,
        "link": "https://link.coupang.com/a/jtpUGQF7Rc",
        "image": "https://t2c.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/410719587371231-92c0af08-7a74-4fad-a0d7-85244b0aacdd.jpg",
        "category": "PC·IT",
    },
    {
        "id": "6787620240",
        "title": "로지텍 G304 LIGHTSPEED 게이밍 무선 마우스 M-R0071 + 피트 세트, 블랙(마우스)",
        "price": 38440,
        "list_price": 69000,
        "discount": 44,
        "link": "https://link.coupang.com/a/jk7yoXT10S",
        "image": "https://thumbnail12.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/847a/c43dfef80e2c17f00e2114d85b6e84fb704cd4b7b6b7c8061a90a3941ec4.jpg",
        "category": "PC·IT",
    },
    {
        "id": "6572373138",
        "title": "QCY 블루투스 이어폰 QCY-T13 APP 블랙 8시간",
        "price": 22090,
        "list_price": 80670,
        "discount": 72,
        "link": "https://link.coupang.com/a/jQEhjOMguG",
        "image": "https://t1c.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/410933596781929-ad0e72ef-b373-4c4d-ba20-ed57f12e5be5.jpg",
        "category": "PC·IT",
    },
    {
        "id": "8002210662",
        "title": "레드빈 더베러 핫스왑 기계식 키보드 A1 무선 텐키리스 저소음, 바나나푸딩, A1-82-YL-RED, 적축",
        "price": 31900,
        "list_price": 139000,
        "discount": 77,
        "link": "https://link.coupang.com/a/jOZUpZfXq0",
        "image": "https://thumbnail8.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/2024/04/02/10/2/55c187a2-5ac5-4f78-b125-d27b18d76527.jpg",
        "category": "PC·IT",
    },
    {
        "id": "9801706993",
        "title": "휴대용 이동식 네일 낮은 스툴 원형 쿠션 의자 가정용 거실 침실 미니 의자, 1개, 블랙",
        "price": 12210,
        "list_price": 39800,
        "discount": 69,
        "link": "https://link.coupang.com/a/jTYifK4E4y",
        "image": "https://thumbnail13.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/4537/a1175babea408c010884c8ec21c74260d10ad4569bc724e10c3bc517965f.png",
        "category": "생활·가전",
    },
    {
        "id": "9086255080",
        "title": "MANTU 사계절용 밀크 벨벳 극세사 담요",
        "price": 7990,
        "list_price": 23550,
        "discount": 66,
        "link": "https://link.coupang.com/a/jOabuceOFE",
        "image": "https://thumbnail7.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/d626/998ec93345cc0bcf1ef1c3d730b8984c249cb2c65b8d8411e4c70fe139c9.jpg",
        "category": "생활·가전",
    },
    {
        "id": "6148250241",
        "title": "스카치브라이트 삼중양면 스펀지 수세미 혼합팩, 8개입, 2개",
        "price": 9980,
        "list_price": 49500,
        "discount": 79,
        "link": "https://link.coupang.com/a/jVDwjIdX7k",
        "image": "https://thumbnail12.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/251354297130317-62115b5c-2ef0-4074-9673-ece13892b0c8.jpg",
        "category": "생활·가전",
    },
    {
        "id": "8255331367",
        "title": "코멧 아웃도어 휴대용 높이조절 캠핑스툴, 아몬드, 2개",
        "price": 11620,
        "list_price": 35800,
        "discount": 67,
        "link": "https://link.coupang.com/a/jOZXA0B8P6",
        "image": "https://thumbnail10.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/4bb693ab-f9aa-464a-964a-a3b4f07735c415029743367712488353.png",
        "category": "생활·가전",
    },
    {
        "id": "9716531366",
        "title": "온종일화롯불 화롯불 포켓형 핫팩 100g, 15개",
        "price": 5200,
        "list_price": 8900,
        "discount": 41,
        "link": "https://link.coupang.com/a/jVDvlEmmGW",
        "image": "https://thumbnail9.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/2026/09/01/14/2/248c5938-8fc8-4037-a297-0561cee29a5c.jpg",
        "category": "생활·가전",
    },
    {
        "id": "7961386819",
        "title": "토레타 제로 이온음료, 900ml, 12개",
        "price": 11600,
        "list_price": 18100,
        "discount": 35,
        "link": "https://link.coupang.com/a/jUOiJdM8bY",
        "image": "https://thumbnail4.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/253636244574475-0d946864-3bb6-47d9-b262-a293b2978990.jpg",
        "category": "식품·생필품",
    },
    {
        "id": "9888583961",
        "title": "[100박스한정] 초특가 최대16Brix 고당도 부사사과, 1박스, 5kg",
        "price": 10900,
        "list_price": 35800,
        "discount": 69,
        "link": "https://link.coupang.com/a/jVDxjpHX6O",
        "image": "https://thumbnail1.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/3de8/445d1625018b4816596ec6fdee3facdf9f54e14fa5249258d2bed8b21e6c.png",
        "category": "식품·생필품",
    },
    {
        "id": "9886772462",
        "title": "[선착순세일] 고당도 귤 제주 감귤, 1박스, 10kg 선착순핫딜! (구매1위 옵션)",
        "price": 12900,
        "list_price": 41300,
        "discount": 68,
        "link": "https://link.coupang.com/a/jVDyhv0Qy4",
        "image": "https://t3a.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/3570/131d8cefa631e424f32c24ffee67f494f6a2b0b8c97e90503bfb551d4a46.png",
        "category": "식품·생필품",
    },
    {
        "id": "9886028290",
        "title": "가격은 가볍게 귤은 한가득! 제주 감귤 초특가, 1박스, 초특가 귤 10kg",
        "price": 9800,
        "list_price": 30000,
        "discount": 67,
        "link": "https://link.coupang.com/a/jVDzfqlcHY",
        "image": "https://t5a.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/a3e0/2f56276dc3903a316e3fdf476dbff8ba33e0cb7bcf2db3b4d3b83cc5cc12.png",
        "category": "식품·생필품",
    },
    {
        "id": "9887892829",
        "title": "[제철특가] 제주 구좌 햇 흙당근 산지직송 주스용 가정용 당근 5kg, 1박스, 3kg(왕)",
        "price": 9800,
        "list_price": 29600,
        "discount": 66,
        "link": "https://link.coupang.com/a/jVDAa5lwsv",
        "image": "https://t1c.coupang.com/thumbnails/remote/492x492ex/image/vendor_inventory/14df/1720725f63b3d2514c95003c9354100831416e19bc380a69bf5798c3664c.png",
        "category": "식품·생필품",
    },
]


def collect_coupang(deadline):
    """쿠팡 파트너스에서 직접 만든 제휴 링크 고정 목록(네트워크 수집 없음)."""
    return [
        _deal(
            "coupang",
            "쿠팡",
            item["id"],
            item["title"],
            item["price"],
            item["link"],
            list_price=item.get("list_price"),
            discount=item.get("discount"),
            image=item.get("image"),
            badges=item.get("badges") or [],
        )
        for item in COUPANG_CURATED
    ]


MALLS = [
    {
        "id": "11st",
        "name": "11번가",
        "collector": collect_11st,
        "then": "쇼킹딜",
        "needs_kr": False,
        "home": "https://deal.11st.co.kr/",
    },
    {
        "id": "gmarket",
        "name": "G마켓",
        "collector": collect_gmarket,
        "then": "슈퍼딜",
        # 2026-12-10: icn1 리전에서도 Cloudflare 봇 확인(403 challenge) → KR 경유 필요
        "needs_kr": True,
        "home": "https://www.gmarket.co.kr/n/superdeal",
    },
    {
        "id": "auction",
        "name": "옥션",
        "collector": collect_auction,
        "then": "올킬",
        # 2026-12-10: icn1 리전에서도 Cloudflare 봇 확인(403 challenge) → KR 경유 필요
        "needs_kr": True,
        "home": "https://www.auction.co.kr/n/allkill",
    },
    {
        "id": "kurly",
        "name": "컬리",
        "collector": collect_kurly,
        "then": "특가·타임딜",
        "needs_kr": False,
        "home": "https://www.kurly.com/main",
    },
    {
        "id": "coupang",
        "name": "쿠팡",
        "collector": collect_coupang,
        "then": "추천 특가",
        "needs_kr": False,
        "home": "https://partners.coupang.com",
        "curated": True,
    },
    {
        "id": "compuzone",
        "name": "컴퓨존",
        "collector": collect_compuzone,
        "then": "PC·IT 특가",
        "needs_kr": False,
        "home": "https://www.compuzone.co.kr/hotsale/hotsale.htm",
        "group": "pc",
    },
]
MALL_BY_ID = {m["id"]: m for m in MALLS}


def _active_malls():
    """지금 수집할 몰. needs_kr 몰은 한국 경유 서버(KR_PROXY_URL)가 있을 때만 넣는다."""
    return [m for m in MALLS if not (m["needs_kr"] and not KR_PROXY_URL)]


# --------------------------------------------------------------------------
# 캐시 / 스냅샷
# --------------------------------------------------------------------------
def _data_dir():
    data_dir = os.environ.get("DATA_DIR") or "/tmp"
    try:
        os.makedirs(data_dir, exist_ok=True)
    except OSError:
        data_dir = "/tmp"
        os.makedirs(data_dir, exist_ok=True)
    return data_dir


def _db_path():
    return os.path.join(_data_dir(), "deals.db")


def _connect():
    conn = sqlite3.connect(_db_path(), timeout=5)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kv (
            k TEXT PRIMARY KEY,
            fetched_at REAL NOT NULL,
            payload TEXT NOT NULL
        )
        """
    )
    return conn


def _kv_get(conn, key):
    row = conn.execute("SELECT fetched_at, payload FROM kv WHERE k = ?", (key,)).fetchone()
    if not row:
        return None, None
    return row[0], json.loads(row[1])


def _kv_set(conn, key, payload):
    conn.execute(
        """
        INSERT INTO kv (k, fetched_at, payload) VALUES (?, ?, ?)
        ON CONFLICT(k) DO UPDATE SET fetched_at = excluded.fetched_at, payload = excluded.payload
        """,
        (key, time.time(), json.dumps(payload, ensure_ascii=False)),
    )
    conn.commit()


# --------------------------------------------------------------------------
# 수집 오케스트레이션
# --------------------------------------------------------------------------
def _collect_one(mall, deadline):
    started = time.time()
    try:
        items = mall["collector"](deadline)
        return {
            "id": mall["id"],
            "status": "ok" if items else "empty",
            "count": len(items),
            "checked_at": int(started),
            "elapsed_ms": int((time.time() - started) * 1000),
            "items": items,
        }
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else 0
        return {
            "id": mall["id"],
            "status": "blocked" if code in (403, 429, 451) else "error",
            "count": 0,
            "checked_at": int(started),
            "elapsed_ms": int((time.time() - started) * 1000),
            "message": f"HTTP {code}",
            "items": [],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "id": mall["id"],
            "status": "error",
            "count": 0,
            "checked_at": int(started),
            "elapsed_ms": int((time.time() - started) * 1000),
            "message": type(exc).__name__,
            "items": [],
        }


def _apply_snapshot(prev_map, deals):
    """직전 스냅샷과 비교해 가격 인상분을 내리고, 신규/인하 표시를 붙인다."""
    kept = []
    nowts = _now()
    for deal in deals:
        if deal.get("soldOut"):
            continue
        if deal.get("endsAt") and deal["endsAt"] < nowts:
            continue
        key = deal["id"]
        old = prev_map.get(key)
        is_num = isinstance(deal.get("price"), int) and isinstance((old or {}).get("price"), int)
        if old and is_num:
            if deal["price"] > old["price"]:
                # 특가가가 올라간 상품은 목록에서 내린다.
                continue
            if deal["price"] < old["price"]:
                deal["change"] = "down"
                deal.setdefault("badges", []).insert(0, "가격 내림")
        if not old:
            deal["change"] = "new" if prev_map else None
            if prev_map:
                deal.setdefault("badges", []).insert(0, "NEW")
        kept.append(deal)
    return kept


def _fetch_all():
    deadline = time.monotonic() + FETCH_BUDGET_SEC
    results = []
    tasks = _active_malls()

    if tasks:
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            for res in pool.map(lambda m: _collect_one(m, deadline), tasks):
                results.append(res)

    try:
        conn = _connect()
    except sqlite3.Error:
        conn = None

    deals = []
    mall_states = []
    prev_all = {}
    if conn is not None:
        try:
            _, prev_all = _kv_get(conn, "snapshot")
            prev_all = prev_all or {}
        except sqlite3.Error:
            prev_all = {}

    new_snapshot = {}
    for res in results:
        mall = MALL_BY_ID.get(res["id"], {})
        prev_map = prev_all.get(res["id"], {})
        if mall.get("curated"):
            # 고정 큐레이션 목록은 직전 스냅샷 비교(NEW·가격 내림)를 건너뛴다.
            kept = list(res.get("items") or [])
        else:
            kept = _apply_snapshot(prev_map, res.get("items") or [])
        kept.sort(key=lambda d: (d.get("discount") or 0), reverse=True)
        deals.extend(kept)
        new_snapshot[res["id"]] = {d["id"]: {"price": d.get("price")} for d in kept}
        mall_states.append(
            {
                "id": res["id"],
                "name": mall.get("name", res["id"]),
                "then": mall.get("then", ""),
                "home": mall.get("home", ""),
                "group": mall.get("group", ""),
                "status": res["status"],
                "count": len(kept),
                "rawCount": res.get("count", 0),
                "checkedAt": COUPANG_CURATED_TS if mall.get("curated") else res.get("checked_at"),
                "curated": bool(mall.get("curated")),
                "message": res.get("message"),
            }
        )

    deals.sort(key=lambda d: (d.get("discount") or 0), reverse=True)

    payload = {
        "deals": deals,
        "malls": mall_states,
        "updatedAt": _now(),
        "ttlSec": CACHE_TTL_SEC,
        "krProxy": bool(KR_PROXY_URL),
    }

    if conn is not None:
        try:
            _kv_set(conn, "snapshot", new_snapshot)
            if deals:
                _kv_set(conn, "cache", payload)
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    return payload


_MEM_CACHE = {"at": 0.0, "payload": None}


def _get_payload(force=False):
    now = time.time()
    if not force and _MEM_CACHE["payload"] and (now - _MEM_CACHE["at"]) < CACHE_TTL_SEC:
        return _MEM_CACHE["payload"]

    if not force:
        try:
            conn = _connect()
            try:
                fetched_at, cached = _kv_get(conn, "cache")
                if fetched_at and cached and (now - fetched_at) < CACHE_TTL_SEC:
                    _MEM_CACHE.update(at=fetched_at, payload=cached)
                    return cached
            finally:
                conn.close()
        except sqlite3.Error:
            pass

    payload = _fetch_all()
    _MEM_CACHE.update(at=time.time(), payload=payload)
    return payload


def _json_response(payload, force=False):
    resp = jsonify(payload)
    if force:
        resp.headers["Cache-Control"] = "no-store"
    else:
        resp.headers["Cache-Control"] = "public, max-age=0, s-maxage=60"
    return resp


# --------------------------------------------------------------------------
# 매거진(특가 가이드) — 서버사이드 HTML 렌더링
# --------------------------------------------------------------------------
# 검색엔진이 본문을 그대로 읽을 수 있게 목록·개별 글·사이트맵을 서버에서 완성된 HTML/XML 로 보낸다.
# 글은 content/posts/*.json 에 한 편씩 두고, 파일을 더한 뒤 push 하면 바로 배포된다.
MAGAZINE_ROUTES = ("blog", "sitemap.xml", "robots.txt")


def _is_magazine_route(route):
    return route in MAGAZINE_ROUTES or route.startswith("blog/")


def _magazine_view(route):
    """route: 'blog' | 'blog/<slug>' | 'sitemap.xml' | 'robots.txt'"""
    route = (route or "").strip("/")

    if route == "sitemap.xml":
        resp = Response(magazine_render.render_sitemap(magazine_posts.load_posts()), mimetype="application/xml")
        resp.headers["Cache-Control"] = "public, max-age=600, s-maxage=600"
        return resp
    if route == "robots.txt":
        resp = Response(magazine_render.render_robots(), mimetype="text/plain")
        resp.headers["Cache-Control"] = "public, max-age=3600, s-maxage=3600"
        return resp

    posts = magazine_posts.load_posts()
    if route in ("blog", ""):
        category = magazine_posts.resolve_category(request.args.get("cat"))
        resp = Response(magazine_render.render_index(posts, category), mimetype="text/html")
        resp.headers["Cache-Control"] = "public, max-age=0, s-maxage=120"
        return resp

    if route.startswith("blog/"):
        post = magazine_posts.find_post(route[len("blog/"):], posts)
        if post is None:
            resp = Response(magazine_render.render_not_found(), status=404, mimetype="text/html")
        else:
            resp = Response(magazine_render.render_post(post, posts), mimetype="text/html")
        resp.headers["Cache-Control"] = "public, max-age=0, s-maxage=120"
        return resp

    resp = Response(magazine_render.render_not_found(), status=404, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/blog")
def blog_index():
    return _magazine_view("blog")


@app.get("/blog/<path:slug>")
def blog_post(slug):
    return _magazine_view("blog/" + slug)


@app.get("/sitemap.xml")
def sitemap_xml():
    return _magazine_view("sitemap.xml")


@app.get("/robots.txt")
def robots_txt():
    return _magazine_view("robots.txt")


# --------------------------------------------------------------------------
# 라우트
# --------------------------------------------------------------------------
@app.get("/api/deals")
@app.get("/deals")
def deals():
    force = request.args.get("refresh") == "1"
    return _json_response(_get_payload(force=force), force=force)


@app.get("/api/load")
@app.get("/load")
def load():
    return _json_response(_get_payload(force=False))


@app.get("/api/malls")
@app.get("/malls")
def malls():
    payload = _get_payload(force=False)
    return jsonify(krProxy=payload["krProxy"], updatedAt=payload["updatedAt"], malls=payload["malls"])


@app.get("/api")
@app.get("/api/index")
def index():
    route = (request.args.get("route") or "").strip("/")
    if _is_magazine_route(route):
        return _magazine_view(route)
    if route in ("deals", "load", ""):
        force = request.args.get("refresh") == "1"
        return _json_response(_get_payload(force=force), force=force)
    if route == "malls":
        return malls()
    return jsonify(
        name="오늘의 특가 API",
        malls=[m["id"] for m in _active_malls()],
        endpoints={
            "GET /api/deals": "특가 목록 (3분 캐시)",
            "GET /api/deals?refresh=1": "강제 새로고침",
            "GET /api/malls": "몰별 수집 상태",
            "GET /blog": "특가 가이드(매거진) 목록",
            "GET /blog/<slug>": "특가 가이드 개별 글",
            "GET /sitemap.xml": "사이트맵",
            "GET /robots.txt": "로봇 규칙",
        },
    )

