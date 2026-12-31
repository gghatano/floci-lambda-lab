"""DynamoDB の家計データを集計してダッシュボードHTMLを返す Lambda。

Function URL / API Gateway (proxy) から呼ばれる想定。
?format=json で集計JSONも返せる。HTMLは自己完結（外部CDNなし、SVGグラフ）。
"""
import html
import json
import os
from collections import defaultdict
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key


def _endpoint_kwargs():
    endpoint = os.environ.get("AWS_ENDPOINT_URL") or os.environ.get("LOCALSTACK_HOSTNAME")
    if not endpoint:
        return {}
    if not endpoint.startswith("http"):
        endpoint = f"http://{endpoint}:4566"
    return {"endpoint_url": endpoint}


def _load_items():
    table_name = os.environ.get("TABLE_NAME", "lab-expenses")
    table = boto3.resource("dynamodb", **_endpoint_kwargs()).Table(table_name)
    items = []
    kwargs = {"KeyConditionExpression": Key("pk").eq("EXPENSE")}
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    for it in items:
        it["amount"] = int(it["amount"])
    items.sort(key=lambda x: (x["date"], x["sk"]))
    return items


def _aggregate(items):
    by_category = defaultdict(int)
    by_month = defaultdict(int)
    files = {}
    for it in items:
        by_category[it["category"]] += it["amount"]
        by_month[it["date"][:7]] += it["amount"]
        f = files.setdefault(it["source_file"], {"rows": 0, "total": 0, "uploaded_at": it.get("uploaded_at", "")})
        f["rows"] += 1
        f["total"] += it["amount"]
        f["uploaded_at"] = max(f["uploaded_at"], it.get("uploaded_at", ""))
    return {
        "total": sum(it["amount"] for it in items),
        "count": len(items),
        "by_category": dict(sorted(by_category.items(), key=lambda kv: -kv[1])),
        "by_month": dict(sorted(by_month.items())),
        "files": files,
    }


def _yen(n):
    return f"{n:,}円"


def _render_html(items, agg):
    max_cat = max(agg["by_category"].values(), default=1)
    bars = []
    for cat, val in agg["by_category"].items():
        w = max(2, round(val / max_cat * 100))
        bars.append(
            f'<div class="bar-row"><span class="bar-label">{html.escape(cat)}</span>'
            f'<span class="bar-track"><span class="bar" style="width:{w}%"></span></span>'
            f'<span class="bar-val">{_yen(val)}</span></div>'
        )
    month_rows = "".join(
        f"<tr><td>{html.escape(m)}</td><td class='num'>{_yen(v)}</td></tr>"
        for m, v in agg["by_month"].items()
    ) or "<tr><td colspan='2'>まだデータがありません</td></tr>"
    file_rows = "".join(
        f"<tr><td>{html.escape(k)}</td><td class='num'>{v['rows']}件</td>"
        f"<td class='num'>{_yen(v['total'])}</td><td>{html.escape(v['uploaded_at'][:19])}</td></tr>"
        for k, v in sorted(agg["files"].items())
    ) or "<tr><td colspan='4'>まだアップロードがありません</td></tr>"
    recent = items[-10:][::-1]
    recent_rows = "".join(
        f"<tr><td>{html.escape(it['date'])}</td><td>{html.escape(it['category'])}</td>"
        f"<td class='num'>{_yen(it['amount'])}</td><td>{html.escape(it.get('memo', ''))}</td></tr>"
        for it in recent
    ) or "<tr><td colspan='4'>まだデータがありません</td></tr>"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>家計ダッシュボード (Floci)</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1a1a1a}}
main{{max-width:820px;margin:0 auto;padding:24px 16px 48px}}
h1{{font-size:22px}} h2{{font-size:16px;margin-top:32px}}
.cards{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{background:#fff;border-radius:12px;padding:16px 20px;box-shadow:0 1px 3px rgba(0,0,0,.08);flex:1;min-width:160px}}
.card .label{{font-size:12px;color:#666}} .card .value{{font-size:26px;font-weight:700;margin-top:4px}}
table{{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
th,td{{text-align:left;padding:8px 12px;border-bottom:1px solid #eee;font-size:14px}}
th{{background:#fafafa;color:#555}} .num{{text-align:right;font-variant-numeric:tabular-nums}}
.bar-row{{display:flex;align-items:center;gap:10px;margin:6px 0;font-size:14px}}
.bar-label{{width:110px;text-align:right}} .bar-track{{flex:1;background:#e8ebef;border-radius:6px;height:18px}}
.bar{{display:block;height:100%;background:#3b82f6;border-radius:6px}} .bar-val{{width:110px;font-variant-numeric:tabular-nums}}
.note{{color:#666;font-size:13px}}
</style></head><body><main>
<h1>家計ダッシュボード</h1>
<p class="note">S3にCSVをアップロード → Lambda処理 → DynamoDB蓄積 → このページに反映。生成: {now}</p>
<div class="cards">
<div class="card"><div class="label">合計支出</div><div class="value" id="total">{_yen(agg['total'])}</div></div>
<div class="card"><div class="label">明細件数</div><div class="value" id="count">{agg['count']}件</div></div>
<div class="card"><div class="label">アップロード済みファイル</div><div class="value">{len(agg['files'])}個</div></div>
</div>
<h2>カテゴリ別</h2>
{''.join(bars) if bars else '<p class="note">まだデータがありません。CSVをアップロードしてみてください。</p>'}
<h2>月別</h2>
<table><tr><th>月</th><th class="num">合計</th></tr>{month_rows}</table>
<h2>アップロード履歴（ファイル別）</h2>
<table><tr><th>ファイル</th><th class="num">件数</th><th class="num">合計</th><th>処理時刻(UTC)</th></tr>{file_rows}</table>
<h2>直近の明細（最大10件）</h2>
<table><tr><th>日付</th><th>カテゴリ</th><th class="num">金額</th><th>メモ</th></tr>{recent_rows}</table>
</main></body></html>"""


def lambda_handler(event, context):
    items = _load_items()
    agg = _aggregate(items)
    params = (event or {}).get("queryStringParameters") or {}
    if params.get("format") == "json":
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json; charset=utf-8"},
            "body": json.dumps(agg, ensure_ascii=False),
        }
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": _render_html(items, agg),
    }
