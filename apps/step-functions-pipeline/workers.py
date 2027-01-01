"""Step Functions から呼ばれる Lambda 群（1ファイルに複数ハンドラ）。

各ハンドラは自分の仕事だけを知っている。「次に何をするか」は
このコードには書かれていない。遷移は状態機械の定義（setup.py の ASL）が持つ。
それがイベント駆動版（pipeline/）との一番の違い。

CSV 形式は pipeline/ と同じ: date,category,amount,memo
"""
import csv
import io
import os
from datetime import datetime, timezone

import boto3


class CsvValidationError(Exception):
    """検証で落とすエラー。Retry しても直らないので Catch へ回す。"""


class TransientImportError(Exception):
    """一時的な失敗のふり。状態機械の Retry で再試行される。"""


def _endpoint_kwargs():
    endpoint = os.environ.get("AWS_ENDPOINT_URL") or os.environ.get("LOCALSTACK_HOSTNAME")
    if not endpoint:
        return {}
    if not endpoint.startswith("http"):
        endpoint = f"http://{endpoint}:4566"
    return {"endpoint_url": endpoint}


def _table():
    name = os.environ.get("TABLE_NAME", "lab-sfn-expenses")
    return boto3.resource("dynamodb", **_endpoint_kwargs()).Table(name)


def _read_rows(bucket, key):
    s3 = boto3.client("s3", **_endpoint_kwargs())
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    text = body.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    fields = reader.fieldnames or []
    missing = [c for c in ("date", "category", "amount") if c not in fields]
    if missing:
        raise CsvValidationError(f"{key}: 必須列がありません: {missing} (header={fields})")
    rows = []
    for i, row in enumerate(reader, start=1):
        try:
            date = (row.get("date") or "").strip()
            category = (row.get("category") or "").strip()
            amount = int((row.get("amount") or "").strip())
            if not date or not category:
                raise ValueError("date/category が空")
            datetime.strptime(date, "%Y-%m-%d")
        except (ValueError, AttributeError) as e:
            raise CsvValidationError(f"{key} line {i}: {row} ({e})") from e
        rows.append({
            "line": i, "date": date, "category": category,
            "amount": amount, "memo": (row.get("memo") or "").strip(),
        })
    if not rows:
        raise CsvValidationError(f"{key}: データ行がありません")
    return rows


def validate_handler(event, context):
    """CSVを検証するだけ。書き込みはしない。"""
    f = event["file"]
    rows = _read_rows(f["bucket"], f["key"])
    total = sum(r["amount"] for r in rows)
    print(f"validated {f['key']}: {len(rows)} rows, total {total}")
    return {
        "run_id": event["run_id"],
        "file": f,
        "status": "validated",
        "rows": len(rows),
        "total": total,
    }


def import_handler(event, context):
    """検証済みCSVを DynamoDB に取り込む。冪等な主キーで書く。"""
    f = event["file"]
    run_id = event["run_id"]
    table = _table()

    # Retry の実証用: フラグが立っていたら初回だけ一時エラーを投げる。
    # マーカーを書いてから失敗するので、再試行時は成功する。
    if f.get("simulate_transient_failure"):
        marker = {"pk": "RETRY", "sk": f"{run_id}#{f['key']}"}
        if "Item" not in table.get_item(Key=marker):
            table.put_item(Item={**marker, "failed_at":
                                 datetime.now(timezone.utc).isoformat()})
            raise TransientImportError(
                f"{f['key']}: 一時的な取り込み失敗（シミュレーション）")

    rows = _read_rows(f["bucket"], f["key"])
    now = datetime.now(timezone.utc).isoformat()
    with table.batch_writer() as batch:
        for r in rows:
            batch.put_item(Item={
                "pk": "EXPENSE",
                # pipeline/ と同じ冪等キー。再実行されても上書きで二重計上しない
                "sk": f"{r['date']}#{r['category']}#{f['key']}#{r['line']:04d}",
                "date": r["date"], "category": r["category"],
                "amount": r["amount"], "memo": r["memo"],
                "source_file": f["key"], "run_id": run_id,
                "imported_at": now,
            })
    total = sum(r["amount"] for r in rows)
    print(f"imported {f['key']}: {len(rows)} rows, total {total}")
    return {
        "run_id": run_id, "file": f, "status": "imported",
        "rows": len(rows), "total": total,
    }


def aggregate_handler(event, context):
    """Map の結果（ファイルごとの成否）を集計する。"""
    results = event.get("results", [])
    ok = [r for r in results if r.get("status") == "imported"]
    ng = [r for r in results if r.get("status") != "imported"]
    total = sum(int(r.get("total", 0)) for r in ok)
    print(f"aggregate run={event.get('run_id')}: ok={len(ok)} ng={len(ng)} total={total}")
    return {
        "run_id": event.get("run_id"),
        "threshold": event.get("threshold", 0),
        "total": total,
        "success_count": len(ok),
        "failure_count": len(ng),
        "imported_files": [r["file"]["key"] for r in ok],
        "failed_files": [r.get("file", {}).get("key", "?") for r in ng],
    }


def notify_handler(event, context):
    """閾値を超えたときの通知（ここでは DynamoDB に記録するだけ）。"""
    msg = (f"run {event['run_id']}: 合計 {event['total']}円 が"
           f"閾値 {event['threshold']}円 を超えました")
    _table().put_item(Item={
        "pk": "NOTIFICATION", "sk": event["run_id"],
        "message": msg, "total": event["total"],
        "notified_at": datetime.now(timezone.utc).isoformat(),
    })
    print(f"notified: {msg}")
    return {**event, "notified": True, "message": msg}


def record_failure_handler(event, context):
    """Catch で回ってきた失敗を記録する。ファイル単位でも実行全体でも使える。"""
    err = event.get("error") or {}
    f = event.get("file") or {}
    run_id = event.get("run_id", "?")
    key = f.get("key", "(run)")
    _table().put_item(Item={
        "pk": "FAILURE", "sk": f"{run_id}#{key}",
        "error": err.get("Error", "Unknown"),
        "cause": str(err.get("Cause", ""))[:500],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    })
    print(f"recorded failure run={run_id} file={key} error={err.get('Error')}")
    return {
        "run_id": run_id, "file": f, "status": "failed",
        "error": err.get("Error", "Unknown"),
    }
