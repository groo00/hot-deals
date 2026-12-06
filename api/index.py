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


def collect_kurly(deadline):
    """마켓컬리 - 특가/타임딜/마감세일 섹션. 한국 프록시 없이도 수집됩니다."""
    deals = []
    home = _get("https://www.kurly.com/main", mobile=False)
    soup = _soup(home)
    node = soup.find("script", id="__NEXT_DATA__")
    if not node:
        return deals
    data = json.loads(node.string or "{}")
    sections = (
        data.get("props", {}).get("pageProps", {}).get("panelSectionsData", {}).get("data", [])
    )
    wanted = {"special_deal", "md_special_price", "closing_sale"}
    urls = [
        "https://api.kurly.com" + sec["url"]
        for sec in sections
        if sec.get("design_type") in wanted and sec.get("url")
    ]

    nowts = _now()
    for api_url in urls:
        if time.monotonic() > deadline:
            break
        try:
            resp = _get(api_url, mobile=True, accept="application/json")
            if resp.status_code == 204 or not resp.content:
                continue
            if not resp.content.lstrip().startswith(b"{"):
                continue
            payload = _json_body(resp)
        except Exception:
            continue

        deals.extend(_parse_kurly_body(payload, nowts))
    return deals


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


def _parse_compuzone_items(payload, badge, nowts, limit=COMPUZONE_MAX_PER_CATEGORY):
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
    return deals[:limit]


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
        return _parse_compuzone_items(payload, badge, nowts)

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
# 고정 목록으로 노출한다. 아래 상품명·가격·이미지·단축 링크는 2026-12-07 01:47(KST)
# 파트너스 화면에서 확인한 값이며, 가격은 쿠팡에서 바뀔 수 있다.
COUPANG_CURATED_TS = _iso_to_ts("2026-12-07T01:47:00+09:00")
COUPANG_CURATED = [
    {
        "id": "9658071234",
        "title": "삼성전자 m.2 nvme ssd 990, MZ-V9V1T0BW, 1TB",
        "price": 309000,
        "list_price": 449000,
        "discount": 31,
        "link": "https://link.coupang.com/a/jgAYaZE5bE",
        "image": "https://thumbnail10.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/1f65/3e022664f27b1a58cd3981663dcc0268b0c76b92a45ac3a2151a98f5a866.jpg",
    },
    {
        "id": "7597238053",
        "title": "로지텍 페플 2 콤보 무선 키보드 + 마우스 세트, 화이트, 텐키리스",
        "price": 37020,
        "list_price": 64410,
        "discount": 42,
        "link": "https://link.coupang.com/a/jgA2Z6rvsy",
        "image": "https://thumbnail9.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/4105/6f0f0da91f4caa4ce726bec51f5dfa1794f97c11412635fdfabd47c71fa6.jpg",
        "badges": ["쿠팡글로벌"],
    },
    {
        "id": "5122557162",
        "title": "홈플래닛 8포트 USB3.0 유선랜 멀티허브 DEX미러링 HUB8C-Y, 스페이스 그레이, 1개",
        "price": 16990,
        "list_price": 24300,
        "discount": 30,
        "link": "https://link.coupang.com/a/jgA42wHi68",
        "image": "https://thumbnail9.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/182633060096248-0694d7ab-8c4e-4b98-8a12-2701da843e05.jpg",
    },
    {
        "id": "5387625549",
        "title": "스타벅스 네스프레소 하우스블렌드 커피, 5.2g, 10개입, 5개",
        "price": 32200,
        "list_price": 44950,
        "discount": 28,
        "link": "https://link.coupang.com/a/jgA8gzD1Ea",
        "image": "https://thumbnail4.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/1810084502166152-4432b5d9-5aae-4baf-b90d-ad72ae9507d0.jpg",
    },
    {
        "id": "9863777373",
        "title": "제주 삼다수 그린 무라벨 2000ml x 6개입 4박스 (총24개), 24개, 2L",
        "price": 33900,
        "list_price": None,
        "discount": None,
        "link": "https://link.coupang.com/a/jgA6PrPklg",
        "image": "https://t5c.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/image_audit/advertiser/1753321429463/b2241faf-009e-4a78-896f-93b3742fe1fc.jpg",
    },
    {
        "id": "5057538995",
        "title": "코디 화이트데코 25m 3겹 천연펄프 무형광, 30개입, 1개",
        "price": 10360,
        "list_price": 18520,
        "discount": 44,
        "link": "https://link.coupang.com/a/jgA9kjInjE",
        "image": "https://thumbnail9.coupangcdn.com/thumbnails/remote/492x492ex/image/vendor_inventory/4cc5/2ae627599c49dc1e69214f9f2e42e81380dacaccdbad6659de31a817cc9b.png",
    },
    {
        "id": "32087607",
        "title": "덴티본조르노 구취 치약, 100g, 6개",
        "price": 13850,
        "list_price": 24900,
        "discount": 44,
        "link": "https://link.coupang.com/a/jgA1lVx2Dk",
        "image": "https://t3a.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/415126869030880-b4240e83-75e2-4cdb-b3f4-8140032be6c4.jpg",
    },
    {
        "id": "8548508229",
        "title": "Bebeen 120 유아물티슈 캡형, 50g, 120매, 10개",
        "price": 9600,
        "list_price": 25900,
        "discount": 62,
        "link": "https://link.coupang.com/a/jgAZ3jCxiK",
        "image": "https://thumbnail3.coupangcdn.com/thumbnails/remote/492x492ex/image/retail/images/1423721803262108-18b9773d-b5e2-4ccc-b3c7-cb3ed11ad1af.jpg",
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
        "needs_kr": True,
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
