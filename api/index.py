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
- 선택 수집기인 11번가·G마켓·옥션은 해외/클라우드 IP 를 차단합니다.
  KR_PROXY_URL(한국 리전 프록시)이 설정될 때만 수집·응답 대상에 넣고,
  미설정이면 목록과 몰 상태에서 아예 빠집니다.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json
import os
import random
import re
import sqlite3
import time
import urllib.parse

from bs4 import BeautifulSoup
from flask import Flask, jsonify, request
import requests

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
        payload = json.loads(resp.content.decode("euc-kr", "replace"))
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
    """옥션 올킬 (한국 IP 필요)."""
    deals = []
    resp = _get("https://www.auction.co.kr/n/allkill", mobile=True, use_proxy=True)
    soup = _soup(resp)

    seen = set()
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        mid = re.search(r"[?&](?:itemno|ItemNo|vno)=(\d+)", href)
        if not mid:
            mid = re.search(r"item\.auction\.co\.kr/Item\?[^#]*?(\d{8,})", href)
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
        dc_m = re.search(r"할인률\s*(\d+)\s*%", text)

        title = ""
        for sel in ("p.name", ".name", ".text__item-title", "strong"):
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
# 고정 목록으로 노출한다. 아래 상품명·가격·이미지·단축 링크는 2026-12-09 06:55(KST)
# 파트너스 골드박스·상품검색 화면에서 확인한 값이며, 가격은 쿠팡에서 바뀔 수 있다.
# 갱신 절차는 README 의 "쿠팡 특가 카드 갱신" 절차를 따른다.
COUPANG_CURATED_TS = _iso_to_ts("2026-12-09T06:55:00+09:00")
COUPANG_CURATED = [
    {
        "id": "9658071234",
        "title": "삼성전자 m.2 NVMe SSD 990, MZ-V9V1T0BW, 1TB",
        "price": 309000,
        "list_price": 439000,
        "discount": 29,
        "link": "https://link.coupang.com/a/jkgbckKXF6",
        "image": "https://t5a.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/1f65/3e022664f27b1a58cd3981663dcc0268b0c76b92a45ac3a2151a98f5a866.jpg",
        "category": "PC·IT",
    },
    {
        "id": "9689356406",
        "title": "삼성전자 가성비 컴퓨터 모니터 FHD 업무용 사무용 PC 컴퓨터 모니터, 24인치 IPS 모니터, 60.4cm",
        "price": 145000,
        "list_price": 300000,
        "discount": 51,
        "link": "https://link.coupang.com/a/jkgrzmlDem",
        "image": "https://t3c.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/08d7/1c326d30f4f6c69db330f6564d3a9cc987d943f1f31e6c54895571a4b3b4.jpg",
        "category": "PC·IT",
    },
    {
        "id": "9734954980",
        "title": "큐빅스 이트로이 IPS 24인치 FHD 모니터 100Hz LED 내장스피커 PC 컴퓨터모니터, VCX24F100(일반), 60.44cm",
        "price": 79000,
        "list_price": 195000,
        "discount": 59,
        "link": "https://link.coupang.com/a/jkgtcGigSa",
        "image": "https://thumbnail5.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/1764/c62d5ffbe822c0dc9592a0d6855a5fb3165550feeb2693510a1805225abb.jpg",
        "category": "PC·IT",
    },
    {
        "id": "6671243928",
        "title": "가그린 제로 구강청결제, 1.2L, 2개",
        "price": 8990,
        "list_price": 23800,
        "discount": 62,
        "link": "https://link.coupang.com/a/jkf5KmdFxk",
        "image": "https://t4a.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/99578859568325-e11ac827-3f41-4db5-9832-c243d5549187.png",
        "category": "생활·가전",
    },
    {
        "id": "9814701667",
        "title": "리큐 진한겔 꿉꿉한 냄새 원인물질 싹 일반드럼겸용 프레쉬 런드리향 액상세제 리필, 2.1L, 6개",
        "price": 19360,
        "list_price": 76800,
        "discount": 74,
        "link": "https://link.coupang.com/a/jkgeLyQH1w",
        "image": "https://t5c.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/36624579664596-bad199ba-5649-4101-8717-67cf86ac03d7.jpg",
        "category": "생활·가전",
    },
    {
        "id": "8900270459",
        "title": "해피콜 클래식 다이아몬드 냄비 세트 5개, 혼합색상, 냄비 5종, 1세트",
        "price": 129900,
        "list_price": 589000,
        "discount": 77,
        "link": "https://link.coupang.com/a/jkggSVq9cG",
        "image": "https://thumbnail2.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/108251029031382-5ff56195-b5da-4d9e-abd4-bf324547b070.jpg",
        "category": "생활·가전",
    },
    {
        "id": "9670640433",
        "title": "키루에 투명창 서랍 다용도 펜트리 수납 정리함 리빙박스, 투명, 1개",
        "price": 9400,
        "list_price": 30000,
        "discount": 68,
        "link": "https://link.coupang.com/a/jkgh2S2dGK",
        "image": "https://t3c.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/4f1e/9342f5e7b3047b0f24e2ca4e3c9ffb3b0c846c307055ca3edd09b908e04e.jpg",
        "category": "생활·가전",
    },
    {
        "id": "7594832230",
        "title": "싱크대 배수구 탈수 거름망 + 스텐 싱크 커버 STS304, 1개",
        "price": 14430,
        "list_price": 35000,
        "discount": 58,
        "link": "https://link.coupang.com/a/jkgi554oHA",
        "image": "https://t2c.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/9d24/f2db1bd5d51ca6ab486f94dc67a9a63942190ab975cd4a563fc5a4e3a4d5.jpg",
        "category": "생활·가전",
    },
    {
        "id": "9738627426",
        "title": "아로마티카 로즈마리 루트 인핸서 두피 에센스, 100ml, 1개",
        "price": 9860,
        "list_price": 20000,
        "discount": 50,
        "link": "https://link.coupang.com/a/jkgj7dnXxc",
        "image": "https://thumbnail8.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/127110971276284-fe920b33-1940-4653-a36f-21d6d134dc63.jpg",
        "category": "생활·가전",
    },
    {
        "id": "9016490184",
        "title": "기꼬만 진한 다시 혼쯔유, 3개, 500ml",
        "price": 8910,
        "list_price": 14790,
        "discount": 39,
        "link": "https://link.coupang.com/a/jkglxJg2Im",
        "image": "https://t4a.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/6d57/daa696f48cb7533878198b53d33dead83c7b40af361ebc5ad4a298ddd369.jpg",
        "badges": ["쿠팡글로벌"],
        "category": "식품·생필품",
    },
    {
        "id": "7991699241",
        "title": "곰곰 오븐구이 닭다리살 (냉동), 300g, 1개",
        "price": 6790,
        "list_price": 9900,
        "discount": 31,
        "link": "https://link.coupang.com/a/jkgm3hVvoW",
        "image": "https://t5c.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/750163714370760-f14fbfe0-bbcb-4e97-8bde-29683d90ed5c.jpg",
        "badges": ["로켓프레시"],
        "category": "식품·생필품",
    },
    {
        "id": "7928220906",
        "title": "차돌양지 샤브샤브 (냉동), 700g, 1개",
        "price": 13600,
        "list_price": 19780,
        "discount": 31,
        "link": "https://link.coupang.com/a/jkgnCSb1Oe",
        "image": "https://thumbnail1.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/253059159295663-92ab1bcf-3ef1-4f2c-87e3-c2abb6cdf514.jpg",
        "badges": ["로켓프레시"],
        "category": "식품·생필품",
    },
    {
        "id": "1082876317",
        "title": "한울 촉촉 고구마 스틱, 20g, 20개",
        "price": 19800,
        "list_price": 30000,
        "discount": 34,
        "link": "https://link.coupang.com/a/jkgoc4Ms2u",
        "image": "https://t5a.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/180458637308376-25aff1af-03a4-45b4-9afc-22cac28e1865.jpg",
        "category": "식품·생필품",
    },
    {
        "id": "7871935374",
        "title": "크린랩 플러스 크린장갑, 500개입, 1개",
        "price": 12460,
        "list_price": 18170,
        "discount": 31,
        "link": "https://link.coupang.com/a/jkgo7vn0zA",
        "image": "https://t1c.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/333615474237868-22912ecf-ab5c-4915-b5ac-021104b1b07b.png",
        "category": "식품·생필품",
    },
    {
        "id": "2494588",
        "title": "닥터스베스트 비타민 D3 5000 IU 소프트젤, 360정, 4개",
        "price": 52680,
        "list_price": 69520,
        "discount": 24,
        "link": "https://link.coupang.com/a/jkgp8uKNLo",
        "image": "https://thumbnail10.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/5396/34996cd8aa3d521edbbf070d4b578f0a93a13cf6782b0b873d0fa76ecc73.png",
        "badges": ["쿠팡글로벌"],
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
        "needs_kr": True,
        "home": "https://www.gmarket.co.kr/n/superdeal",
    },
    {
        "id": "auction",
        "name": "옥션",
        "collector": collect_auction,
        "then": "올킬",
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
    """지금 수집할 몰. 한국 경유 서버가 없으면 KR 전용 몰은 응답에서 빼고 나머지만."""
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
        },
    )
