"""로컬 라우팅 테스트: Vercel rewrite 이후 경로가 deals 배열을 돌려주는지,
그리고 매거진(블로그)·사이트맵·robots 경로가 서버사이드 HTML 로 나오는지 확인.
"""

import os
import sys
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="hotdeals-test-")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from api.index import app  # noqa: E402
from magazine import posts as magazine_posts  # noqa: E402


def check(path):
    with app.test_client() as c:
        r = c.get(path)
        data = r.get_json()
        ok = (
            r.status_code == 200
            and isinstance(data, dict)
            and isinstance(data.get("deals"), list)
        )
        print(f"{path:45s} -> {r.status_code} keys={list(data)[:4]} n_deals={len(data.get('deals', []))} {'OK' if ok else 'FAIL'}")
        return ok


def check_html(path, expect=(), forbid=(), status=200, html=True):
    with app.test_client() as c:
        r = c.get(path)
        body = r.get_data(as_text=True)
    missing = [t for t in expect if t not in body]
    leaked = [t for t in forbid if t in body]
    ok = r.status_code == status and not missing and not leaked and (not html or "<html" in body)
    print(
        f"{path:45s} -> {r.status_code} len={len(body):6d} "
        f"{'OK' if ok else 'FAIL'}{' missing=' + str(missing) if missing else ''}"
        f"{' leaked=' + str(leaked) if leaked else ''}"
    )
    return ok


def test_magazine():
    posts = magazine_posts.load_posts()
    print(f"posts loaded: {len(posts)}")
    results = [bool(posts)]

    # 목록 페이지: 카테고리 칩, 모든 글 링크, 공정위 문구
    results.append(
        check_html(
            "/blog",
            expect=["<h1>", "특가 가이드", "식품·장보기", "생활·가전", "PC·IT", "/blog/" + posts[0]["slug"],
                    "쿠팡 파트너스", 'name="description"', 'rel="canonical"', "/sitemap.xml"],
        )
    )
    # 카테고리 필터
    pc_posts = [p for p in posts if p["category"] == "PC·IT"]
    food_posts = [p for p in posts if p["category"] == "식품·장보기"]
    if pc_posts and food_posts:
        results.append(
            check_html("/blog?cat=pc", expect=[pc_posts[0]["slug"]], forbid=[food_posts[0]["slug"]])
        )
    results.append(check_html("/blog?cat=nope", expect=["<h1>"]))  # 모르는 값 → 전체

    # 개별 글: 제목·요약·OG·구조화 데이터·상품 링크
    for post in posts:
        expect = [
            f"<h1>{post['title']}</h1>",
            'property="og:title"',
            'property="og:description"',
            'property="og:image"',
            'type="application/ld+json"',
            '"@type":"Article"',
            'rel="nofollow sponsored noopener noreferrer"',
            post["items"][0]["link"],
            post["items"][0]["name"],
            'href="/"',
        ]
        if post["items"][0]["price"]:
            expect.append(f"{post['items'][0]['price']:,}원")
        results.append(check_html("/blog/" + post["slug"], expect=expect))

    # 없는 글은 404
    results.append(check_html("/blog/does-not-exist", expect=["글을 찾을 수 없습니다"], status=404))

    # rewrite 경로(/api/index?route=...)도 같은 HTML 을 준다
    results.append(check_html("/api/index?route=blog", expect=["특가 가이드"]))
    results.append(check_html("/api/index?route=blog/" + posts[0]["slug"], expect=[posts[0]["slug"]]))

    # sitemap / robots
    with app.test_client() as c:
        sm = c.get("/sitemap.xml")
        sm_body = sm.get_data(as_text=True)
        rb = c.get("/robots.txt")
        rb_body = rb.get_data(as_text=True)
    sm_ok = (
        sm.status_code == 200
        and "xml" in (sm.headers.get("Content-Type") or "")
        and all(p["url"] in sm_body for p in posts)
        and f"{magazine_posts.BASE_URL}/blog<" in sm_body
        and f"{magazine_posts.BASE_URL}/<" in sm_body
    )
    rb_ok = (
        rb.status_code == 200
        and "Sitemap: " + magazine_posts.BASE_URL + "/sitemap.xml" in rb_body
        and "Disallow: /api/" in rb_body
    )
    print(f"{'/sitemap.xml':45s} -> {sm.status_code} urls={sm_body.count('<loc>')} {'OK' if sm_ok else 'FAIL'}")
    print(f"{'/robots.txt':45s} -> {rb.status_code} {'OK' if rb_ok else 'FAIL'}")
    results += [sm_ok, rb_ok]

    # rewrite 경유 sitemap/robots
    results.append(check_html("/api/index?route=sitemap.xml", expect=["<urlset"], html=False))
    results.append(check_html("/api/index?route=robots.txt", expect=["User-agent: *"], html=False))
    return results


if __name__ == "__main__":
    paths = [
        "/api/index?route=deals",
        "/api/index?route=deals&refresh=1",
        "/api/index?route=load",
        "/api/deals",
        "/api/load",
        "/deals",
        "/load",
        "/api/index",
    ]
    results = [check(p) for p in paths]

    # 알 수 없는 route → 안내 JSON("endpoints" 목록)
    with app.test_client() as c:
        r = c.get("/api/index?route=help")
        info = r.get_json() or {}
    info_ok = r.status_code == 200 and "endpoints" in info and "GET /blog" in info["endpoints"]
    print(f"{'/api/index?route=help':45s} -> {r.status_code} endpoints={list(info.get('endpoints', {}))} {'OK' if info_ok else 'FAIL'}")
    results.append(info_ok)

    print("\n--- 매거진(블로그) ---")
    results += test_magazine()

    print("\nALL OK" if all(results) else "\nSOME FAILED")
    sys.exit(0 if all(results) else 1)
