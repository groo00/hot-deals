"""매거진 HTML 렌더러.

검색엔진이 제목·요약·본문·상품 링크를 그대로 읽도록 서버에서 완성된 HTML 을 만들어 보냅니다.
(Jinja 템플릿 파일 대신 파이썬 문자열로 만듭니다 — 서버리스 번들에 템플릿 경로 문제가 없습니다.)
"""

import html
import json

from . import posts as P


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def won(value):
    if not value:
        return ""
    return f"{int(value):,}원"


def _ld(obj):
    """JSON-LD. 본문에 </script> 가 들어가도 깨지지 않게 이스케이프."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


STYLE = """
*,*::before,*::after{box-sizing:border-box}
:root{
  --bg:#FFFFFF;--surface:#FFFFFF;--surface-2:#F4F4F5;
  --ink:#16161A;--ink-2:#67676E;--ink-3:#9D9DA4;--line:#EBEBEE;
  --accent:#E63E21;--accent-soft:#FDEDEA;--accent-ink:#C42D12;
  --good:#1D7A3E;--good-soft:#EAF6EE;
  --shadow:0 1px 2px rgba(22,22,26,.05);--shadow-lg:0 8px 24px rgba(22,22,26,.08);
}
@media (prefers-color-scheme:dark){
  :root{--bg:#101012;--surface:#1A1A1D;--surface-2:#26262A;--ink:#F4F4F6;--ink-2:#A8A8B0;
    --ink-3:#74747C;--line:#2A2A2F;--accent:#FF5A3C;--accent-soft:rgba(255,90,60,.16);
    --accent-ink:#FF8068;--good:#64D98A;--good-soft:rgba(46,184,92,.16);
    --shadow:0 1px 3px rgba(0,0,0,.35);--shadow-lg:0 8px 24px rgba(0,0,0,.45)}
}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);
  font-family:'Pretendard',-apple-system,BlinkMacSystemFont,'Malgun Gothic','Apple SD Gothic Neo',sans-serif;
  line-height:1.62;word-break:keep-all;overflow-x:hidden}
a{color:inherit;text-decoration:none}
img{max-width:100%;display:block}
.top-notice{background:var(--surface-2);color:var(--ink-2);font-size:11.5px;line-height:1.5;
  text-align:center;padding:9px 16px;border-bottom:1px solid var(--line)}
.top-notice b{color:var(--ink)}
.wrap{max-width:920px;margin:0 auto;padding:0 18px 64px}
.site-head{display:flex;align-items:center;justify-content:space-between;gap:12px;
  padding:18px 0 14px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:19px;letter-spacing:-.02em}
.brand .mark{width:26px;height:26px;border-radius:8px;background:var(--accent);color:#fff;
  display:grid;place-items:center;font-size:13px;font-weight:900}
.brand small{font-size:12px;font-weight:800;color:var(--ink-3);letter-spacing:.02em}
.head-nav{display:flex;gap:6px;font-size:13px;font-weight:700}
.head-nav a{padding:7px 12px;border-radius:999px;border:1px solid var(--line);color:var(--ink-2)}
.head-nav a.on{background:var(--ink);border-color:var(--ink);color:var(--bg)}
.hero{padding:20px 0 8px}
.eyebrow{margin:0 0 8px;font-size:12px;font-weight:800;color:var(--accent-ink);letter-spacing:.02em}
h1{margin:0 0 12px;font-size:clamp(24px,4.4vw,34px);line-height:1.3;letter-spacing:-.03em;font-weight:900}
.lede{margin:0 0 16px;color:var(--ink-2);font-size:15.5px}
.hero-actions{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 4px}
.btn{display:inline-flex;align-items:center;gap:6px;height:42px;padding:0 18px;border-radius:999px;
  font-size:13.5px;font-weight:800;border:1px solid var(--line);background:var(--surface);color:var(--ink)}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.btn.ghost{color:var(--ink-2)}
.chips{display:flex;gap:7px;overflow-x:auto;padding:14px 0 4px;margin:0 0 6px;scrollbar-width:none}
.chips::-webkit-scrollbar{display:none}
.chip{flex:0 0 auto;padding:8px 14px;border-radius:999px;border:1px solid var(--line);
  background:var(--surface);color:var(--ink-2);font-size:13px;font-weight:700;white-space:nowrap}
.chip.on{background:var(--ink);border-color:var(--ink);color:var(--bg)}
.card-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px;margin:18px 0 0}
.card{border:1px solid var(--line);border-radius:16px;overflow:hidden;background:var(--surface);
  box-shadow:var(--shadow);display:flex;flex-direction:column}
.card .thumb{aspect-ratio:16/10;background:var(--surface-2);overflow:hidden}
.card .thumb img{width:100%;height:100%;object-fit:cover}
.card .body{padding:14px 15px 16px;display:flex;flex-direction:column;gap:7px;flex:1}
.card .kicker{display:flex;align-items:center;gap:8px;font-size:11.5px;font-weight:800;
  color:var(--ink-3);letter-spacing:-.01em}
.card .kicker .cat{background:var(--accent-soft);color:var(--accent-ink);padding:2px 8px;border-radius:999px}
.card h2{margin:0;font-size:16.5px;line-height:1.4;letter-spacing:-.02em;font-weight:800}
.card p{margin:0;font-size:13px;color:var(--ink-2);display:-webkit-box;-webkit-line-clamp:3;
  -webkit-box-orient:vertical;overflow:hidden}
.card .more{margin-top:auto;font-size:12.5px;font-weight:800;color:var(--accent-ink)}
.crumbs{display:flex;gap:6px;flex-wrap:wrap;font-size:12px;color:var(--ink-3);
  padding:16px 0 6px;font-weight:700}
.crumbs a{color:var(--ink-2)}
.meta{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:0 0 20px;
  font-size:12.5px;color:var(--ink-3);font-weight:700}
.meta .cat{background:var(--accent-soft);color:var(--accent-ink);padding:2px 9px;border-radius:999px}
article h2{font-size:20px;line-height:1.4;letter-spacing:-.02em;margin:34px 0 12px}
article p{margin:0 0 14px;font-size:15.5px}
.outro{border-left:3px solid var(--accent);padding:2px 0 2px 14px;color:var(--ink-2);margin:26px 0 8px}
.cta-row{display:flex;flex-wrap:wrap;gap:8px;margin:22px 0 6px;padding:16px;border-radius:14px;
  background:var(--surface-2);align-items:center;justify-content:space-between}
.cta-row span{font-size:13px;font-weight:700;color:var(--ink-2)}
.item-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(255px,1fr));gap:14px;margin:6px 0 0}
.item{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:14px;overflow:hidden;
  background:var(--surface);box-shadow:var(--shadow);height:100%}
.item .thumb{aspect-ratio:1/1;background:var(--surface-2);display:grid;place-items:center;overflow:hidden}
.item .thumb img{width:100%;height:100%;object-fit:contain;padding:8px}
.item .thumb.empty{color:var(--ink-3);font-size:12px;font-weight:700}
.item .body{padding:12px 13px 14px;display:flex;flex-direction:column;gap:6px;flex:1}
.item .mall{display:flex;align-items:center;gap:6px;margin:0;font-size:11.5px;font-weight:800;color:var(--ink-2)}
.item .mall .pct{background:var(--accent);color:#fff;padding:1px 7px;border-radius:6px;font-size:11px}
.item h3{margin:0;font-size:14px;line-height:1.42;font-weight:800;letter-spacing:-.02em;
  display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.item .price{margin:0;display:flex;align-items:baseline;gap:6px;flex-wrap:wrap}
.item .price b{font-size:16.5px;font-weight:900;letter-spacing:-.03em}
.item .price s{font-size:12px;color:var(--ink-3);font-weight:700}
.item .note{margin:0;font-size:12px;color:var(--ink-2);line-height:1.5}
.item .go{margin-top:auto;padding-top:6px;font-size:12px;font-weight:800;color:var(--accent-ink)}
.tips{display:flex;flex-direction:column;gap:10px;margin:6px 0 0;padding:0;list-style:none}
.tips li{border:1px solid var(--line);border-radius:12px;padding:13px 15px;background:var(--surface)}
.tips strong{display:block;font-size:13.5px;margin-bottom:3px}
.tips span{font-size:13.5px;color:var(--ink-2)}
.related{margin:38px 0 0;border-top:1px solid var(--line);padding-top:20px}
.related h2{font-size:16px;margin:0 0 12px}
.related ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}
.related a{display:flex;gap:10px;align-items:center;font-size:14px;font-weight:700}
.related .r-cat{font-size:11px;font-weight:800;color:var(--accent-ink);background:var(--accent-soft);
  padding:2px 8px;border-radius:999px;flex:0 0 auto}
footer{margin-top:44px;border-top:1px solid var(--line);padding-top:20px;color:var(--ink-2);font-size:12px}
footer .fnav{display:flex;gap:12px;flex-wrap:wrap;font-weight:800;margin-bottom:10px;color:var(--ink)}
footer .note{margin:0;font-size:11.5px;line-height:1.6}
.empty-state{border:1px dashed var(--line);border-radius:14px;padding:26px;text-align:center;
  color:var(--ink-2);font-size:14px;margin:24px 0}
@media (max-width:560px){
  .card-grid{grid-template-columns:1fr}
  .item-grid{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
  .item .thumb{padding:0}
  article p{font-size:15px}
  .cta-row{flex-direction:column;align-items:flex-start}
}
"""

TOP_NOTICE = (
    '이 페이지는 <b>쿠팡 파트너스 활동</b>의 일환으로 일정액의 수수료를 제공받습니다. '
    "상품 정보·가격은 각 판매처에서 확인하세요."
)

FOOTER_NOTE = (
    "특가 가격·재고·배송 조건은 판매처 사정으로 수시로 바뀝니다. 본문에 적힌 가격은 글을 쓴 시점 기준이며, "
    "결제 전 상품 페이지에서 최종 금액과 옵션을 확인하세요. 이 사이트는 쿠팡 파트너스 활동의 일환으로 "
    "일정액의 수수료를 제공받습니다."
)

FAVICON = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E"
    "%3Crect width='24' height='24' rx='6' fill='%23E63E21'/%3E%3Cpath d='M18.6 11.9l-6.7 6.7a1.6 1.6 0 0 1"
    "-2.3 0L4 13V4h9l5.6 5.6a1.6 1.6 0 0 1 0 2.3z' fill='none' stroke='%23fff' stroke-width='2' "
    "stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E"
)


def _head(title, description, canonical, *, og_type="website", image="", keywords=(), ld=None):
    meta = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
        f"<title>{esc(title)}</title>",
        f'<meta name="description" content="{esc(description)}">',
        f'<link rel="canonical" href="{esc(canonical)}">',
        '<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">',
        '<meta name="theme-color" content="#FFFFFF">',
    ]
    if keywords:
        meta.append(f'<meta name="keywords" content="{esc(", ".join(keywords))}">')
    meta += [
        f'<meta property="og:type" content="{esc(og_type)}">',
        f'<meta property="og:site_name" content="오늘의 특가">',
        f'<meta property="og:title" content="{esc(title)}">',
        f'<meta property="og:description" content="{esc(description)}">',
        f'<meta property="og:url" content="{esc(canonical)}">',
        '<meta property="og:locale" content="ko_KR">',
        f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">',
        f'<meta name="twitter:title" content="{esc(title)}">',
        f'<meta name="twitter:description" content="{esc(description)}">',
    ]
    if image:
        meta.append(f'<meta property="og:image" content="{esc(image)}">')
        meta.append(f'<meta name="twitter:image" content="{esc(image)}">')
    meta.append(f'<link rel="icon" href="{FAVICON}">')
    meta.append(f"<style>{STYLE}</style>")
    if ld:
        meta.append(f'<script type="application/ld+json">{_ld(ld)}</script>')
    return "\n  ".join(meta)


def _shell(head, body):
    return (
        "<!doctype html>\n<html lang=\"ko\">\n<head>\n  " + head + "\n</head>\n<body>\n"
        f'  <div class="top-notice">{TOP_NOTICE}</div>\n  <div class="wrap">\n' + body + "\n  </div>\n</body>\n</html>\n"
    )


def _header(active):
    def cls(name):
        return " class=\"on\"" if name == active else ""

    return (
        '    <header class="site-head">\n'
        '      <a class="brand" href="/"><span class="mark">%</span>오늘의 특가 <small>매거진</small></a>\n'
        '      <nav class="head-nav">\n'
        f'        <a href="/"{cls("store")}>특가 스토어</a>\n'
        f'        <a href="/blog"{cls("blog")}>특가 가이드</a>\n'
        "      </nav>\n"
        "    </header>"
    )


def _footer():
    return (
        "    <footer>\n"
        '      <nav class="fnav">\n'
        '        <a href="/">특가 스토어</a>\n'
        '        <a href="/blog">특가 가이드 전체</a>\n'
        '        <a href="/sitemap.xml">사이트맵</a>\n'
        "      </nav>\n"
        f'      <p class="note">{esc(FOOTER_NOTE)}</p>\n'
        "    </footer>"
    )


def _query(category):
    key = P.category_key(category)
    return f"?cat={key}" if key else ""


# --------------------------------------------------------------------------
# 목록 /blog
# --------------------------------------------------------------------------
def render_index(all_posts, category=P.ALL_CATEGORY):
    listed = P.filter_posts(all_posts, category)
    cats = P.categories_in_use(all_posts) if all_posts else P.CATEGORIES
    title = "오늘의 특가 가이드 | 매일 정리하는 쇼핑 특가 매거진"
    if category and category != P.ALL_CATEGORY:
        title = f"{category} 특가 정리 | 오늘의 특가 가이드"
    description = (
        f"{listed[0]['description'][:120]} " if listed and listed[0]["description"] else
        "쿠팡·컬리·11번가·컴퓨존 특가를 매일 골라 정리한 쇼핑 가이드. 정상가와 특가를 비교하고, 살 때 확인할 점을 함께 적었습니다."
    )
    if category and category != P.ALL_CATEGORY:
        description = f"{category} 카테고리 특가를 매일 골라 정리했습니다. " + description

    chips = []
    for name in cats:
        cls = "chip on" if name == category else "chip"
        chips.append(f'<a class="{cls}" href="/blog{_query(name)}">{esc(name)}</a>')

    cards = []
    for post in listed:
        thumb = (
            f'<img src="{esc(post["image"])}" alt="{esc(post["title"])}" loading="lazy" '
            'decoding="async" width="640" height="400">'
            if post["image"]
            else f'<div class="thumb" style="display:grid;place-items:center;color:var(--ink-3);font-size:12px">사진 없음</div>'
        )
        cards.append(
            '        <a class="card" href="/blog/%s">\n'
            '          <div class="thumb">%s</div>\n'
            '          <div class="body">\n'
            '            <p class="kicker"><span class="cat">%s</span>%s</p>\n'
            "            <h2>%s</h2>\n"
            "            <p>%s</p>\n"
            '            <span class="more">글 읽기 →</span>\n'
            "          </div>\n"
            "        </a>"
            % (
                esc(post["slug"]),
                thumb,
                esc(post["category"]),
                esc(P.format_date(post["date"])),
                esc(post["title"]),
                esc(post["description"]),
            )
        )
    if not cards:
        cards.append('        <p class="empty-state">아직 이 카테고리에 올린 글이 없습니다. 곧 채웁니다.</p>')

    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "오늘의 특가 가이드",
        "description": description,
        "url": f"{P.BASE_URL}/blog" + _query(category),
        "inLanguage": "ko-KR",
        "isPartOf": {"@type": "WebSite", "name": "오늘의 특가", "url": P.BASE_URL + "/"},
        "mainEntity": {
            "@type": "ItemList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i + 1,
                    "url": post["url"],
                    "name": post["title"],
                }
                for i, post in enumerate(listed)
            ],
        },
    }

    head = _head(
        title,
        description,
        f"{P.BASE_URL}/blog" + _query(category),
        image=listed[0]["image"] if listed else "",
        ld=ld,
    )
    body = "\n".join(
        [
            _header("blog"),
            '    <section class="hero">',
            '      <p class="eyebrow">매일 업데이트 · 특가 정리</p>',
            "      <h1>오늘의 특가 가이드</h1>",
            '      <p class="lede">쿠팡·컬리·11번가·컴퓨존에서 오늘 눈에 띄는 특가만 골라, '
            "정상가와 비교하고 살 때 확인할 점까지 함께 정리했습니다. 실시간 목록은 스토어에서 바로 볼 수 있습니다.</p>",
            '      <div class="hero-actions">',
            '        <a class="btn primary" href="/">스토어에서 실시간 특가 보기 →</a>',
            '        <a class="btn ghost" href="/blog">전체 글 보기</a>',
            "      </div>",
            "    </section>",
            '    <nav class="chips" aria-label="카테고리">',
            "      " + "".join(chips),
            "    </nav>",
            '    <div class="card-grid">',
            "\n".join(cards),
            "    </div>",
            _footer(),
        ]
    )
    return _shell(head, body)


# --------------------------------------------------------------------------
# 개별 글 /blog/<slug>
# --------------------------------------------------------------------------
def _item_card(item):
    thumb = (
        f'<div class="thumb"><img src="{esc(item["image"])}" alt="{esc(item["name"])}" loading="lazy" '
        'decoding="async" width="400" height="400"></div>'
        if item["image"]
        else '<div class="thumb empty">이미지 없음</div>'
    )
    pct = f'<span class="pct">-{item["discount"]}%</span>' if item["discount"] else ""
    price_bits = []
    if item["price"]:
        price_bits.append(f'<b>{won(item["price"])}</b>')
    if item["listPrice"]:
        price_bits.append(f"<s>{won(item['listPrice'])}</s>")
    note = f'<p class="note">{esc(item["note"])}</p>' if item["note"] else ""
    return (
        '        <a class="item" href="%s" target="_blank" rel="nofollow sponsored noopener noreferrer">\n'
        "          %s\n"
        '          <div class="body">\n'
        '            <p class="mall">%s%s</p>\n'
        "            <h3>%s</h3>\n"
        '            <p class="price">%s</p>\n'
        "            %s\n"
        '            <span class="go">%s에서 보기 →</span>\n'
        "          </div>\n"
        "        </a>"
        % (
            esc(item["link"]),
            thumb,
            esc(item["mall"] or "판매처"),
            pct,
            esc(item["name"]),
            " ".join(price_bits),
            note,
            esc(item["mall"] or "상품"),
        )
    )


def render_post(post, all_posts):
    intro = "\n".join(f"      <p>{esc(p)}</p>" for p in post["intro"])
    items = "\n".join(_item_card(i) for i in post["items"])
    tips = "\n".join(
        "        <li>%s<span>%s</span></li>"
        % (f"<strong>{esc(t['heading'])}</strong>" if t["heading"] else "", esc(t["body"]))
        for t in post["tips"]
    )
    outro = f'      <p class="outro">{esc(post["outro"])}</p>' if post["outro"] else ""

    related = [p for p in all_posts if p["slug"] != post["slug"] and p["category"] == post["category"]][:3]
    if len(related) < 3:
        related += [p for p in all_posts if p["slug"] != post["slug"] and p not in related][: 3 - len(related)]
    related_html = ""
    if related:
        related_html = (
            '    <section class="related">\n'
            "      <h2>이어서 볼 글</h2>\n"
            "      <ul>\n"
            + "\n".join(
                '        <li><a href="/blog/%s"><span class="r-cat">%s</span>%s</a></li>'
                % (esc(p["slug"]), esc(p["category"]), esc(p["title"]))
                for p in related
            )
            + "\n      </ul>\n    </section>"
        )

    published = post["date"]
    modified = (post["updated"] or published)[:10]
    images = [i["image"] for i in post["items"] if i["image"]][:4]

    ld_article = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": post["title"][:110],
        "description": post["description"],
        "datePublished": published,
        "dateModified": modified,
        "inLanguage": "ko-KR",
        "articleSection": post["category"],
        "keywords": ", ".join(post["keywords"]) if post["keywords"] else None,
        "author": {"@type": "Organization", "name": "오늘의 특가 편집팀", "url": P.BASE_URL + "/"},
        "publisher": {"@type": "Organization", "name": "오늘의 특가", "url": P.BASE_URL + "/"},
        "mainEntityOfPage": {"@type": "WebPage", "@id": post["url"]},
        "isPartOf": {"@type": "WebSite", "name": "오늘의 특가", "url": P.BASE_URL + "/"},
    }
    if images:
        ld_article["image"] = images
    ld_article = {k: v for k, v in ld_article.items() if v is not None}

    ld_list = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": post["title"],
        "numberOfItems": len(post["items"]),
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": idx + 1,
                "item": {
                    "@type": "Product",
                    "name": item["name"],
                    **({"image": item["image"]} if item["image"] else {}),
                    **({"brand": {"@type": "Brand", "name": item["mall"]}} if item["mall"] else {}),
                    **(
                        {
                            "offers": {
                                "@type": "Offer",
                                "price": item["price"],
                                "priceCurrency": "KRW",
                                "url": item["link"],
                                "availability": "https://schema.org/InStock",
                            }
                        }
                        if item["price"]
                        else {}
                    ),
                },
            }
            for idx, item in enumerate(post["items"])
        ],
    }
    ld_crumb = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "오늘의 특가", "item": P.BASE_URL + "/"},
            {"@type": "ListItem", "position": 2, "name": "특가 가이드", "item": P.BASE_URL + "/blog"},
            {"@type": "ListItem", "position": 3, "name": post["title"], "item": post["url"]},
        ],
    }

    head = _head(
        post["title"],
        post["description"],
        post["url"],
        og_type="article",
        image=post["image"],
        keywords=post["keywords"],
        ld=ld_article,
    )
    # Article 외 구조화 데이터 2개를 head 끝에 붙인다.
    head += (
        f'\n  <script type="application/ld+json">{_ld(ld_list)}</script>'
        f'\n  <script type="application/ld+json">{_ld(ld_crumb)}</script>'
    )

    body = "\n".join(
        [
            _header("blog"),
            '    <article>',
            '      <nav class="crumbs" aria-label="위치">',
            '        <a href="/">스토어</a> <span>›</span> <a href="/blog">특가 가이드</a> '
            f'<span>›</span> <span>{esc(post["category"])}</span>',
            "      </nav>",
            '      <p class="eyebrow">%s</p>' % esc(P.format_date(post["date"])),
            "      <h1>%s</h1>" % esc(post["title"]),
            '      <p class="lede">%s</p>' % esc(post["description"]),
            '      <div class="meta"><span class="cat">%s</span><span>오늘의 특가 편집팀</span>'
            '<span>·</span><span>%s 기준 가격</span></div>'
            % (esc(post["category"]), esc(P.format_date(modified))),
            '      <div class="intro">',
            intro,
            "      </div>",
            '      <div class="cta-row"><span>가격은 실시간으로 바뀝니다. 지금 목록에서 확인하세요.</span>'
            '<a class="btn primary" href="/">실시간 특가 스토어 →</a></div>',
            "      <h2>이번 편에서 고른 특가 %d개</h2>" % len(post["items"]),
            '      <div class="item-grid">',
            items,
            "      </div>",
            "      <h2>살 때 확인할 점</h2>",
            '      <ul class="tips">',
            tips,
            "      </ul>",
            outro,
            '      <div class="cta-row"><span>다른 카테고리 특가도 매일 정리합니다.</span>'
            '<a class="btn primary" href="/">전체 특가 보기 →</a></div>',
            related_html,
            "    </article>",
            _footer(),
        ]
    )
    return _shell(head, body)


# --------------------------------------------------------------------------
# sitemap.xml / robots.txt / 404
# --------------------------------------------------------------------------
def render_sitemap(all_posts):
    latest = all_posts[0]["date"] if all_posts else P.today_str()
    urls = [
        (f"{P.BASE_URL}/", latest, "daily", "1.0"),
        (f"{P.BASE_URL}/blog", latest, "daily", "0.9"),
    ]
    for post in all_posts:
        urls.append((post["url"], (post["updated"] or post["date"])[:10], "weekly", "0.8"))
    rows = "\n".join(
        "  <url>\n    <loc>%s</loc>\n    <lastmod>%s</lastmod>\n"
        "    <changefreq>%s</changefreq>\n    <priority>%s</priority>\n  </url>"
        % (esc(loc), esc(mod), freq, prio)
        for loc, mod, freq, prio in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{rows}\n</urlset>\n"
    )


def render_robots():
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "\n"
        f"Sitemap: {P.BASE_URL}/sitemap.xml\n"
    )


def render_not_found():
    head = _head(
        "글을 찾을 수 없습니다 | 오늘의 특가 가이드",
        "요청한 글 주소가 없거나 주소가 바뀌었습니다. 특가 가이드 목록에서 다시 찾아보세요.",
        f"{P.BASE_URL}/blog",
    )
    body = "\n".join(
        [
            _header("blog"),
            '    <section class="hero">',
            '      <p class="eyebrow">404</p>',
            "      <h1>글을 찾을 수 없습니다</h1>",
            '      <p class="lede">주소가 바뀌었거나 지운 글입니다. 특가 가이드 목록에서 다시 골라 보세요.</p>',
            '      <div class="hero-actions"><a class="btn primary" href="/blog">특가 가이드 목록 →</a>'
            '<a class="btn ghost" href="/">스토어</a></div>',
            "    </section>",
            _footer(),
        ]
    )
    return _shell(head, body)
