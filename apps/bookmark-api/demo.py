"""bookmark-api の動作確認: 作成→一覧→取得→更新→削除→404。"""
import json
import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = open(os.path.join(HERE, "api-url.txt")).read().strip().rstrip("/")


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


status, created = call("POST", "/bookmarks",
                       {"title": "あかね噺", "episode": "第120話", "memo": "サンプル"})
print("POST /bookmarks ->", status, json.dumps(created, ensure_ascii=False))
bid = created["pk"]

status, listing = call("GET", "/bookmarks")
print("GET /bookmarks ->", status, "count:", listing["count"])

status, updated = call("PUT", f"/bookmarks/{bid}", {"episode": "第121話"})
print("PUT /bookmarks/{id} ->", status, updated["episode"])

status, _ = call("POST", "/bookmarks", {"episode": "タイトルなし"})
print("POST (titleなし) ->", status, "(400が正解)")

status, deleted = call("DELETE", f"/bookmarks/{bid}")
print("DELETE /bookmarks/{id} ->", status, deleted)

status, _ = call("GET", f"/bookmarks/{bid}")
print("GET 削除後 ->", status, "(404が正解)")
