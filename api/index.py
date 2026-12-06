"""오늘의 특가 - Vercel Python 서버리스 백엔드.

미니앱 백엔드(app.py)를 Vercel 서버리스 환경에 맞게 옮긴 버전입니다.
Vercel 함수의 파일시스템은 읽기 전용이므로 캐시 DB는 DATA_DIR(기본 /tmp)에 둡니다.
"""

from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import json
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET

from flask import Flask, jsonify, request
import requests

app = Flask(__name__)

KST = timezone(timedelta(hours=9))
CACHE_TTL_SEC = 300
# 두 피드 합쳐 전체 수집에 쓰는 시간 상한(서버리스 실행 시간 초과 방지)
FETCH_BUDGET_SEC = 7.0
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
        "Chrome/120.0.0.0 Mobile Safari/537.36"
    )
}
FEEDS = [
    ("domestic", "https://www.ppomppu.co.kr/rss.php?id=ppomppu"),
    ("overseas", "https://www.ppomppu.co.kr/rss.php?id=ppomppu4"),
]


def _data_dir():
    # Vercel에서는 프로젝트 디렉터리가 읽기 전용이므로 /tmp 를 기본값으로 쓴다.
    data_dir = os.environ.get("DATA_DIR") or "/tmp"
    try:
        os.makedirs(data_dir, exist_ok=True)
    except OSError:
        data_dir = "/tmp"
        os.makedirs(data_dir, exist_ok=True)
    return data_dir


def _db_path():
    return os.path.join(_data_dir(), "deals.db")


def _init_db(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS deal_cache (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            fetched_at REAL NOT NULL,
            payload TEXT NOT NULL
        )
        """
    )


def _normalize_store(raw_store):
    s = raw_store.strip()
    low = s.lower()
    mapping = {
        "g마켓": "G마켓",
        "지마켓": "G마켓",
        "gmarket": "G마켓",
        "옥션": "옥션",
        "11번가": "11번가",
        "쿠팡": "쿠팡",
        "네이버": "네이버",
        "카카오": "카카오",
        "카카오톡": "카카오",
        "톡딜": "카카오",
        "ssg": "SSG",
        "쓱": "SSG",
        "롯데온": "롯데온",
        "티몬": "티몬",
        "위메프": "위메프",
        "오늘의집": "오늘의집",
        "무신사": "무신사",
        "알리": "알리",
        "알리익스프레스": "알리",
        "아마존": "Amazon",
        "amazon": "Amazon",
        "amazon.com": "Amazon",
        "amazon.jp": "Amazon JP",
        "bestbuy.com": "BestBuy",
    }
    return mapping.get(low, s)


def _parse_title(raw_title):
    text = (raw_title or "").strip()
    store = "기타"
    m_store = re.match(r"^\s*\[([^\]]+)\]\s*(.+)$", text)
    if m_store:
        store = _normalize_store(m_store.group(1))
        text = m_store.group(2).strip()

    price = ""
    shipping = ""
    m_price = re.search(r"\(([^()]+)\)\s*$", text)
    if m_price:
        inner = m_price.group(1).strip()
        if any(
            k in inner
            for k in ("원", "$", "jpy", "엔", "유로", "무료", "무배", "배송", "직배", "할인", "0")
        ):
            text = text[: m_price.start()].strip()
            parts = [p.strip() for p in inner.split("/") if p.strip()]
            if parts:
                price = parts[0]
            if len(parts) > 1:
                shipping = " · ".join(parts[1:])

    return store, text, price, shipping


def _format_time_kst(pub_date_str):
    if not pub_date_str:
        return 0, ""
    try:
        dt = parsedate_to_datetime(pub_date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_kst = dt.astimezone(KST)
        return int(dt_kst.timestamp()), dt_kst.strftime("%m.%d %H:%M")
    except Exception:
        return 0, ""


def _fetch_live_deals():
    deals = []
    deadline = time.monotonic() + FETCH_BUDGET_SEC
    for kind, url in FEEDS:
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            break
        try:
            resp = requests.get(url, headers=HEADERS, timeout=min(4.0, remaining))
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item"):
                raw_title = item.findtext("title") or ""
                link = (item.findtext("link") or "").strip()
                if link.startswith("http://"):
                    link = "https://" + link[len("http://"):]
                pub_date = item.findtext("pubDate") or ""
                ts, time_label = _format_time_kst(pub_date)
                store, title, price, shipping = _parse_title(raw_title)

                m_id = re.search(r"no=(\d+)", link)
                deal_id = f"{kind}_{m_id.group(1)}" if m_id else f"{kind}_{abs(hash(link))}"

                deals.append(
                    {
                        "id": deal_id,
                        "kind": kind,
                        "store": store,
                        "title": title,
                        "price": price,
                        "shipping": shipping,
                        "link": link,
                        "ts": ts,
                        "time": time_label,
                    }
                )
        except Exception:
            continue

    deals.sort(key=lambda d: (d["ts"], d["id"]), reverse=True)
    return deals


def _get_deals(force_refresh=False):
    now = time.time()
    try:
        conn = sqlite3.connect(_db_path(), timeout=5)
    except sqlite3.Error:
        # 캐시 DB를 못 열어도 사이트는 살아 있게: 바로 수집해서 응답
        return _fetch_live_deals()

    try:
        _init_db(conn)
        if not force_refresh:
            row = conn.execute(
                "SELECT fetched_at, payload FROM deal_cache WHERE id = 1"
            ).fetchone()
            if row and (now - row[0]) < CACHE_TTL_SEC:
                return json.loads(row[1])

        deals = _fetch_live_deals()
        if deals:
            payload = json.dumps(deals, ensure_ascii=False)
            try:
                conn.execute(
                    """
                    INSERT INTO deal_cache (id, fetched_at, payload)
                    VALUES (1, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        fetched_at = excluded.fetched_at,
                        payload = excluded.payload
                    """,
                    (now, payload),
                )
                conn.commit()
            except sqlite3.Error:
                conn.rollback()
            return deals

        row = conn.execute(
            "SELECT payload FROM deal_cache WHERE id = 1"
        ).fetchone()
        return json.loads(row[0]) if row else []
    except sqlite3.Error:
        return _fetch_live_deals()
    finally:
        conn.close()


def _json_response(items, force_refresh=False):
    resp = jsonify(deals=items)
    if force_refresh:
        resp.headers["Cache-Control"] = "no-store"
    else:
        # 수집 주기(CACHE_TTL_SEC)에 맞춰 CDN 캐시를 짧게 둔다.
        resp.headers["Cache-Control"] = "public, max-age=0, s-maxage=60"
    return resp


@app.get("/api/load")
@app.get("/load")
def load():
    return _json_response(_get_deals(force_refresh=False))


@app.get("/api/deals")
@app.get("/deals")
def deals():
    force = request.args.get("refresh") == "1"
    return _json_response(_get_deals(force_refresh=force), force_refresh=force)


@app.get("/api")
@app.get("/api/index")
def index():
    # vercel.json 의 rewrite 가 /api/deals → /api/index?route=deals 로 넘긴다.
    # 원래 경로를 route 쿼리로 받아 해당 응답을 돌려준다.
    route = (request.args.get("route") or "").strip("/")
    if route in ("deals", "load", ""):
        force = request.args.get("refresh") == "1"
        return _json_response(_get_deals(force_refresh=force), force_refresh=force)
    return jsonify(
        name="오늘의 특가 API",
        endpoints={
            "GET /api/deals": "특가 목록 (캐시 5분)",
            "GET /api/deals?refresh=1": "특가 목록 강제 새로고침",
            "GET /api/load": "특가 목록 (초기 로드용)",
        },
    )
