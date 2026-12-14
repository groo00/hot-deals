"""수집기 파서 단위 테스트.

각 몰의 실제 페이지에서 확인한 마크업 구조를 그대로 축약해 픽스처로 넣었습니다.
(2026-12-06, 한국 IP 브라우저에서 실제 DOM 확인)
"""

import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "api"))

from bs4 import BeautifulSoup  # noqa: E402
import index  # noqa: E402


def parse_gmarket(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for li in soup.find_all("li"):
        a = li.select_one("a[data-montelena-goodscode]")
        if a is None:
            continue
        title_el = li.select_one(".text__itemcard-title")
        if title_el is None:
            continue
        price_el = li.select_one(".text__price")
        pct_el = li.select_one(".text__price--percent")
        img_el = li.select_one(".box__image img")
        out.append(
            {
                "code": a.get("data-montelena-goodscode"),
                "title": title_el.get_text(" ", strip=True),
                "price": index._won(price_el.get_text()) if price_el else None,
                "discount": int(pct_el.get_text().strip("%")) if pct_el else None,
                "tags": [t.get_text(" ", strip=True) for t in li.select(".box__delivery-info .text__tag")],
                "image": (img_el.get("src") or "") if img_el else "",
            }
        )
    return out


GMARKET_FIXTURE = """
<ul>
  <li data-index="0">
    <div class="inner">
      <div class="box__superdeal-label box__livedeal">20시-21시</div>
      <a href="https://item.gmarket.co.kr/Item?goodscode=1369809437"
         data-montelena-goodscode="1369809437">
        <div class="box__image"><img src="//image.gmarket.co.kr/hanbando/202612/beee4390.jpg" class="thumb"></div>
        <div class="info">
          <div class="box__information">
            <div class="box__price box__price--coupon">
              <span class="for-a11y">할인율</span>
              <span class="text__price--percent">35%</span>
              <strong class="text__price">26,830<span class="text__unit">원</span></strong>
            </div>
            <p class="text__itemcard-title">(주말특가23%+13%할인) 테리파머 호텔수건 고중량 200g 10장 수건세트</p>
            <div class="box__delivery-info">
              <div class="box__item--group">
                <div class="box__item"><span class="text__tag">무료배송</span></div>
                <div class="box__item"><span class="text__tag">구매 10만+</span></div>
              </div>
            </div>
          </div>
        </div>
      </a>
    </div>
  </li>
</ul>
"""

ELEVENST_FIXTURE = """
<ul>
  <li>
    <a href="https://www.11st.co.kr/products/7102628999?trTypeCd=34">
      <div class="info_flag"><em>무료배송</em></div>
      <div class="prd_img"><img src="https://cdn.011st.com/11dims/thumb.jpg"></div>
      <div class="prd_info">
        <div class="deal">
          <em class="tag"><span class="tit"><span class="sp_shockingdeal txt_timedeal">쇼킹 타임딜</span></span>
            <span class="time" data-timedealendtime="1796565599000">02:34:05</span></em>
          <span class="num"><span class="skip">현재 남은상품</span><em>11,155개</em> 남음</span>
        </div>
        <p class="name">한샘 도노 내추럴 세라믹 와이드4인 식탁+컴피의자4개</p>
        <div class="price_info">
          <span class="sale"><span class="skip">할인</span>15<span>%</span></span>
          <span class="price">정상가 <del>1,195,000원</del></span>
          <strong>1,015,750</strong><span>원</span>
        </div>
      </div>
    </a>
  </li>
  <li>
    <a href="https://www.11st.co.kr/products/2222222222?trTypeCd=34">
      <div class="prd_info">
        <div class="deal"><em class="tag"><span class="tit">판매예정</span></em></div>
        <p class="name">아직 열리지 않은 타임딜</p>
        <em>타임딜 특가는 오픈시 공개됩니다.</em>
      </div>
    </a>
  </li>
</ul>
"""

AUCTION_REAL_FIXTURE = """
<ul>
  <li>
    <a href="http://itempage3.auction.co.kr/DetailView.aspx?itemno=F697747839" class="link__item" target="_blank"
       data-montelena-itemno="F697747839" data-montelena-acode="100000324" data-montelena-asn="1">
      <p class="text__title">레노버 샤오신 패드 Pro 13 8+128GB TB376FC AI 태블릿 PC 스냅드래곤8S Gen4 중국내수버전 관부가세포함</p>
      <p class="text__origin"><span class="text__price-origin"><span class="for-a11y">기존가</span><span class="text__num">356,900</span>원</span></p>
      <p class="text__price"><span class="text__discount-rate">3<span>%</span></span><span class="text__sales"><span class="for-a11y">판매가</span>346,190<span class="text__unit">원</span></span></p>
      <span class="tags"><span class="tag">무료배송</span><span class="tag"><span>구매 24</span></span></span>
    </a>
  </li>
</ul>
"""


class _Resp:
    """collect_* 에 넘길 최소 응답 객체(enough for _soup)."""

    def __init__(self, html, status=200):
        self.content = html.encode("utf-8")
        self.status_code = status


AUCTION_FIXTURE = """
<ul>
  <li>
    <a href="https://item.auction.co.kr/Item?itemno=1234567890&amp;ver=4">
      <span class="thumb"></span>
      <p class="name">오뚜기 옛날참기름(캔) 450ML 3개</p>
      <p><span>기존가</span> <del>29,900원</del></p>
      <p><span>할인률</span> <em>45%</em> <span>판매가</span> <strong>16,440원</strong></p>
      <span>무료배송</span>
    </a>
  </li>
</ul>
"""


class GmarketParserTest(unittest.TestCase):
    def test_extracts_price_title_discount(self):
        items = parse_gmarket(GMARKET_FIXTURE)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["code"], "1369809437")
        self.assertEqual(it["price"], 26830)
        self.assertEqual(it["discount"], 35)
        self.assertIn("테리파머", it["title"])
        self.assertIn("무료배송", it["tags"])
        self.assertTrue(it["image"].startswith("//image.gmarket.co.kr"))


class ElevenStParserTest(unittest.TestCase):
    def test_extracts_and_skips_unopened(self):
        soup = BeautifulSoup(ELEVENST_FIXTURE, "html.parser")
        found = []
        for a in soup.select('a[href*="/products/"]'):
            name_el = a.select_one("p.name")
            if not name_el:
                continue
            price_info = a.select_one(".price_info")
            price = None
            if price_info is not None and price_info.find("strong") is not None:
                price = index._won(price_info.find("strong").get_text())
            if not price:
                continue
            found.append((a["href"], name_el.get_text(strip=True), price))
        self.assertEqual(len(found), 1)               # 판매예정 상품은 제외
        href, title, price = found[0]
        self.assertIn("7102628999", href)
        self.assertEqual(price, 1015750)
        self.assertIn("한샘", title)


class GmarketCollectorTest(unittest.TestCase):
    def test_collects_superdeal_markup(self):
        with mock.patch.object(index, "_get", return_value=_Resp(GMARKET_FIXTURE)):
            deals = index.collect_gmarket(deadline=0)
        self.assertEqual([d["id"] for d in deals], ["gmarket_1369809437"])
        deal = deals[0]
        self.assertEqual(deal["price"], 26830)
        self.assertEqual(deal["discount"], 35)
        self.assertEqual(deal["link"], "https://item.gmarket.co.kr/Item?goodscode=1369809437")
        self.assertEqual(deal["image"], "https://image.gmarket.co.kr/hanbando/202612/beee4390.jpg")
        self.assertIn("무료배송", deal["badges"])
        self.assertIn("테리파머", deal["title"])


class AuctionParserTest(unittest.TestCase):
    def test_extracts_from_text_markers(self):
        soup = BeautifulSoup(AUCTION_FIXTURE, "html.parser")
        rows = []
        for a in soup.select("a[href]"):
            text = a.get_text(" ", strip=True)
            if "판매가" not in text:
                continue
            import re

            m = re.search(r"판매가\s*([\d,]+)\s*원", text)
            base = re.search(r"기존가\s*([\d,]+)\s*원", text)
            rate = re.search(r"할인률\s*(\d+)\s*%", text)
            rows.append(
                (
                    index._won(m.group(1)) if m else None,
                    index._won(base.group(1)) if base else None,
                    int(rate.group(1)) if rate else None,
                )
            )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], (16440, 29900, 45))

    def test_collects_current_allkill_markup(self):
        # 2026-12-10 실제 옥션 올킬 DOM: itemno 가 영문+숫자(F697747839), 제목은 p.text__title
        with mock.patch.object(index, "_get", return_value=_Resp(AUCTION_REAL_FIXTURE)):
            deals = index.collect_auction(deadline=0)
        self.assertEqual([d["id"] for d in deals], ["auction_F697747839"])
        deal = deals[0]
        self.assertEqual(deal["price"], 346190)
        self.assertEqual(deal["listPrice"], 356900)
        self.assertEqual(deal["discount"], 3)
        self.assertEqual(deal["link"], "https://itempage3.auction.co.kr/DetailView.aspx?itemno=F697747839")
        self.assertIn("레노버", deal["title"])
        self.assertIn("무료배송", deal["badges"])


class MallRegistryTest(unittest.TestCase):
    def test_no_community_feed_is_registered(self):
        ids = [m["id"] for m in index.MALLS]
        self.assertNotIn("ppomppu", ids)                 # 뽐뿌 피드 제거
        self.assertIn("kurly", ids)
        self.assertFalse(hasattr(index, "collect_ppomppu"))

    def test_kr_gated_malls_stay_out_without_proxy(self):
        # 11번가는 서울 리전(icn1)에서 프록시 없이 수집되지만, G마켓·옥션은 2026-12-10
        # icn1 에서도 Cloudflare 봇 확인(403 challenge)으로 막혀 KR_PROXY_URL 이 있어야만 켜진다.
        with mock.patch.object(index, "KR_PROXY_URL", ""):
            self.assertEqual(
                [m["id"] for m in index._active_malls()], ["11st", "kurly", "coupang", "compuzone"]
            )
        with mock.patch.object(index, "KR_PROXY_URL", "https://proxy.example/fetch"):
            self.assertEqual(
                [m["id"] for m in index._active_malls()],
                ["11st", "gmarket", "auction", "kurly", "coupang", "compuzone"],
            )

    def test_gmarket_and_auction_stay_kr_gated(self):
        for mall_id in ("gmarket", "auction"):
            self.assertTrue(index.MALL_BY_ID[mall_id]["needs_kr"])

    def test_coupang_curated_list_is_free_and_linked(self):
        mall = index.MALL_BY_ID["coupang"]
        self.assertFalse(mall["needs_kr"])        # 네트워크 수집 없음
        self.assertTrue(mall["curated"])          # 고정 큐레이션 목록
        self.assertNotEqual(mall.get("group"), "pc")

        items = index.collect_coupang(deadline=0)
        self.assertGreaterEqual(len(items), 12)
        self.assertLessEqual(len(items), 15)
        for deal in items:
            self.assertEqual(deal["mall"], "coupang")
            self.assertTrue(deal["link"].startswith("https://link.coupang.com/a/"))
            self.assertTrue(deal["title"])
            self.assertIsInstance(deal["price"], int)
            self.assertTrue(deal["image"].startswith("https://"))

    def test_pc_it_mall_is_free_and_grouped(self):
        mall = index.MALL_BY_ID["compuzone"]
        self.assertFalse(mall["needs_kr"])          # 해외 IP에서도 수집
        self.assertEqual(mall["group"], "pc")      # 화면의 PC·IT 탭
        self.assertNotIn("quasarzone", [m["id"] for m in index.MALLS])   # 차단되어 넣지 않음


KURLY_SECTION = {
    "data": {
        "data": [
            {
                "deal_type": "time_deal",
                "promotion_start_time": "2026-12-06T00:00:00+09:00",
                "promotion_end_time": "2026-12-07T00:00:00+09:00",
                "product": {
                    "no": 5061259,
                    "name": "고랭지 햇사과 1.3kg (4~6입)",
                    "discounted_price": 9900,
                    "sales_price": 14900,
                    "discount_rate": 33,
                    "list_image_url": "https://product-image.kurly.com/x.jpg",
                    "delivery_type_names": ["샛별배송"],
                    "product_view_status": "BUY_POSSIBLE",
                },
            },
            {   # 끝난 딜
                "promotion_end_time": "2026-12-01T00:00:00+09:00",
                "product": {"no": 111, "name": "끝난 상품", "discounted_price": 100},
            },
            {   # 품절
                "product": {
                    "no": 222,
                    "name": "품절 상품",
                    "discounted_price": 100,
                    "product_view_status": "SOLD_OUT",
                },
            },
        ]
    }
}


class KurlyParserTest(unittest.TestCase):
    def test_direct_product_link_and_discount(self):
        nowts = index._iso_to_ts("2026-12-06T21:00:00+09:00")
        deals = index._parse_kurly_body(KURLY_SECTION, nowts)
        ids = [d["id"] for d in deals]
        self.assertEqual(ids, ["kurly_5061259", "kurly_222"])   # 끝난 딜은 빠짐
        deal = deals[0]
        self.assertEqual(deal["link"], "https://www.kurly.com/goods/5061259")
        self.assertEqual(deal["mallName"], "컬리")
        self.assertEqual(deal["price"], 9900)
        self.assertEqual(deal["listPrice"], 14900)
        self.assertEqual(deal["discount"], 33)
        self.assertIn("타임딜", deal["badges"])
        self.assertFalse(deal["soldOut"])
        self.assertTrue(deals[1]["soldOut"])                    # 품절은 표시만, 목록 점검은 _apply_snapshot
        with mock.patch.object(index, "_now", return_value=nowts):
            kept = index._apply_snapshot({}, deals)
        self.assertEqual([d["id"] for d in kept], ["kurly_5061259"])

    def test_closing_sale_products_shape(self):
        payload = {
            "data": {
                "data": {
                    "end_datetime": "2026-12-08T00:00:00+09:00",
                    "products": [{"no": 777, "name": "마감세일 상품", "discounted_price": 5000}],
                }
            }
        }
        nowts = index._iso_to_ts("2026-12-06T21:00:00+09:00")
        deals = index._parse_kurly_body(payload, nowts)
        self.assertEqual([d["id"] for d in deals], ["kurly_777"])
        self.assertEqual(deals[0]["endsAt"], index._iso_to_ts("2026-12-08T00:00:00+09:00"))


COMPUZONE_PAYLOAD = {
    "Result": "Success",
    "Data": [
        {
            "EventSalePrice": "169,000",
            "CardPrice": "218,000",
            "EventSalePer": 22,
            "ProductName": "로지텍G PRO X SUPERLIGHT 2",
            "ProductNo": "111",
            "ImgSrc": "https://image3.compuzone.co.kr/img/product_img/2023/0922/107/107_350.jpg",
            "ExpireTime": "361일 22시간",
            "StoreEa": "1,500",
            "BuyState": "N",
        },
        {
            "EventSalePrice": "6,600",
            "CardPrice": "6,600",      # 정상가 없음 → list_price 표시 안 함
            "EventSalePer": 0,         # 할인율 없음, 정상가도 없음 → None
            "ProductName": "[7nc]NCH-701 USB3.0 허브 4포트 (USB허브/4포트)",
            "ProductNo": "222",
            "ImgSrc": "//image3.compuzone.co.kr/x.jpg",
            "ExpireTime": "16일 22시간",
            "StoreEa": "0",            # 품절
        },
        {
            "EventSalePrice": "0",     # 가격 없는 상품
            "CardPrice": "10,000",
            "ProductName": "가격 미정",
            "ProductNo": "333",
            "ExpireTime": "3일 1시간",
        },
        {
            "EventSalePrice": "9,900",
            "CardPrice": "10,000",
            "ProductName": "끝난 상품",
            "ProductNo": "444",
            "ExpireTime": "",          # 남은 시간 없음 → 남기고 스냅샷이 판단
            "StoreEa": "10",
        },
    ],
}


class CompuzoneParserTest(unittest.TestCase):
    def test_expire_text_to_timestamp(self):
        now = 1796570000
        self.assertEqual(index._compuzone_expire_at("10일 22시간", now), now + 10 * 86400 + 22 * 3600)
        self.assertEqual(index._compuzone_expire_at("4시간", now), now + 4 * 3600)
        self.assertIsNone(index._compuzone_expire_at("", now))
        self.assertIsNone(index._compuzone_expire_at(None, now))

    def test_items_have_price_discount_and_direct_link(self):
        now = index._now()
        deals = index._parse_compuzone_items(COMPUZONE_PAYLOAD, "키보드/저장", now)
        ids = [d["id"] for d in deals]
        self.assertEqual(ids, ["compuzone_111", "compuzone_444", "compuzone_222"])  # 가격 없는 상품 제외, 할인율 순

        best = deals[0]
        self.assertEqual(best["mall"], "compuzone")
        self.assertEqual(best["mallName"], "컴퓨존")
        self.assertEqual(best["price"], 169000)
        self.assertEqual(best["listPrice"], 218000)
        self.assertEqual(best["discount"], 22)
        self.assertEqual(best["badges"], ["키보드/저장"])
        self.assertEqual(best["link"], "https://www.compuzone.co.kr/product/product_detail.htm?ProductNo=111")
        self.assertTrue(best["image"].startswith("https://image3.compuzone.co.kr"))
        self.assertGreater(best["endsAt"], now)

        hub = deals[2]
        self.assertTrue(hub["soldOut"])                       # StoreEa 0
        self.assertTrue(hub["image"].startswith("https://"))  # // 스킴 보정
        self.assertIsNone(hub["listPrice"])                   # 카드가 == 판매가

    def test_category_cap_keeps_biggest_discounts(self):
        kinds = ["모니터", "키보드", "마우스", "SSD", "허브"]
        payload = {
            "Data": [
                {
                    "EventSalePrice": str(10000 + i),
                    "CardPrice": "20000",
                    "EventSalePer": 20 - i,
                    "ProductName": f"상품 {i} {kinds[i % len(kinds)]}",
                    "ProductNo": str(900 + i),
                    "StoreEa": "5",
                }
                for i in range(20)
            ]
        }
        deals = index._parse_compuzone_items(payload, "모니터", index._now())
        self.assertEqual(len(deals), 20)                        # 풀은 전체를 돌려준다
        picked = index._pick_compuzone(deals, "모니터", limit=5)
        self.assertEqual(len(picked), 5)
        self.assertEqual([d["discount"] for d in picked[:3]], [20, 19, 18])   # 상위 3개는 고정

    def test_family_cap_keeps_same_kind_to_two(self):
        deals = [
            {"id": str(i), "title": f"[7nc]싱글형 모니터받침대 {i}", "discount": 50 - i, "price": 1000, "badges": []}
            for i in range(6)
        ] + [
            {"id": f"k{i}", "title": f"키보드 {i}", "discount": 10 - i, "price": 1000, "badges": []}
            for i in range(3)
        ]
        picked = index._pick_compuzone(deals, "모니터", limit=8)
        bases = [d for d in picked if "모니터받침대" in d["title"]]
        self.assertLessEqual(len(bases), index.COMPUZONE_MAX_PER_FAMILY)


class SnapshotTest(unittest.TestCase):
    def test_price_up_is_dropped_and_new_is_marked(self):
        prev = {"m_1": {"price": 10000}, "m_2": {"price": 5000}}
        deals = [
            {"id": "m_1", "price": 12000, "badges": []},   # 가격 인상 → 제외
            {"id": "m_2", "price": 4000, "badges": []},    # 가격 인하 → 유지 + 배지
            {"id": "m_3", "price": 3000, "badges": []},    # 신규 → NEW
        ]
        kept = index._apply_snapshot(prev, deals)
        ids = [d["id"] for d in kept]
        self.assertEqual(ids, ["m_2", "m_3"])
        self.assertIn("가격 내림", kept[0]["badges"])
        self.assertIn("NEW", kept[1]["badges"])

    def test_sold_out_and_ended_are_removed(self):
        deals = [
            {"id": "a", "price": 100, "soldOut": True, "badges": []},
            {"id": "b", "price": 100, "endsAt": 1, "badges": []},
            {"id": "c", "price": 100, "badges": []},
        ]
        kept = index._apply_snapshot({}, deals)
        self.assertEqual([d["id"] for d in kept], ["c"])


class MagazinePostDataTest(unittest.TestCase):
    """매거진 글 데이터 점검: 자동 생성된 글이 들어와도 깨진 링크·가격이 없게."""

    @classmethod
    def setUpClass(cls):
        from magazine import posts as magazine_posts

        cls.P = magazine_posts
        cls.posts = magazine_posts.load_posts()

    def test_posts_exist(self):
        self.assertGreaterEqual(len(self.posts), 1)

    def test_slug_is_unique_and_url_safe(self):
        import re

        slugs = [p["slug"] for p in self.posts]
        self.assertEqual(len(slugs), len(set(slugs)))
        for slug in slugs:
            self.assertRegex(slug, r"^[a-z0-9가-힣-]+$")
            self.assertTrue(slug.startswith("20"), slug)   # 날짜로 시작

    def test_category_is_supported(self):
        for post in self.posts:
            self.assertIn(post["category"], self.P.CATEGORIES[1:], post["slug"])
            self.assertTrue(post["category"].strip(), post["slug"])

    def test_title_and_description_length(self):
        for post in self.posts:
            self.assertTrue(10 <= len(post["title"]) <= 110, (post["slug"], len(post["title"])))
            self.assertTrue(30 <= len(post["description"]) <= 220, (post["slug"], len(post["description"])))

    def test_items_have_price_image_and_link(self):
        for post in self.posts:
            self.assertGreaterEqual(len(post["items"]), 3, post["slug"])
            for item in post["items"]:
                self.assertTrue(item["name"], post["slug"])
                self.assertTrue(item["link"].startswith("http"), (post["slug"], item["link"]))
                self.assertIsInstance(item["price"], int)
                self.assertGreater(item["price"], 0)
                if item["listPrice"]:
                    self.assertGreater(item["listPrice"], item["price"], (post["slug"], item["name"]))
                if item["discount"]:
                    self.assertTrue(0 < item["discount"] <= 99, (post["slug"], item["name"]))

    def test_intro_and_tips_present(self):
        for post in self.posts:
            self.assertGreaterEqual(len(post["intro"]), 1, post["slug"])
            self.assertGreaterEqual(len(post["tips"]), 1, post["slug"])

    def test_category_filter_and_lookup(self):
        first = self.posts[0]
        self.assertIsNotNone(self.P.find_post(first["slug"], self.posts))
        self.assertIsNone(self.P.find_post("no-such-post", self.posts))
        filtered = self.P.filter_posts(self.posts, first["category"])
        self.assertTrue(all(p["category"] == first["category"] for p in filtered))
        self.assertEqual(self.P.resolve_category("pc"), "PC·IT")
        self.assertEqual(self.P.resolve_category("PC·IT"), "PC·IT")
        self.assertEqual(self.P.resolve_category("???"), self.P.ALL_CATEGORY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
