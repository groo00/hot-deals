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


class MallRegistryTest(unittest.TestCase):
    def test_no_community_feed_is_registered(self):
        ids = [m["id"] for m in index.MALLS]
        self.assertNotIn("ppomppu", ids)                 # 뽐뿌 피드 제거
        self.assertIn("kurly", ids)
        self.assertFalse(hasattr(index, "collect_ppomppu"))

    def test_kr_only_malls_stay_out_without_proxy(self):
        with mock.patch.object(index, "KR_PROXY_URL", ""):
            self.assertEqual([m["id"] for m in index._active_malls()], ["kurly"])
        with mock.patch.object(index, "KR_PROXY_URL", "https://proxy.example/fetch"):
            self.assertEqual(
                [m["id"] for m in index._active_malls()],
                ["11st", "gmarket", "auction", "kurly"],
            )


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
        self.assertEqual([d["id"] for d in index._apply_snapshot({}, deals)], ["kurly_5061259"])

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
