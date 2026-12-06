"""로컬 라우팅 테스트: Vercel rewrite 이후 경로가 deals 배열을 돌려주는지 확인."""

import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="hotdeals-test-")

from api.index import app  # noqa: E402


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
    print("ALL OK" if all(results) else "SOME FAILED")
