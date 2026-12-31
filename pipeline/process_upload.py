"""S3 アップロードをトリガーに家計CSVを処理して DynamoDB に蓄積する Lambda。

CSV 形式: date,category,amount,memo
  例: 2026-12-01,食費,3200,スーパー

冪等性: 主キーの sk に「日付#カテゴリ#ファイルキー#行番号」を使うので、
同じファイルを再アップロードしても上書きになり、二重計上しない。
"""
import csv
import io
import json
import os
import urllib.parse
from datetime import datetime, timezone

import boto3


def _endpoint_kwargs():
    endpoint = os.environ.get("AWS_ENDPOINT_URL") or os.environ.get("LOCALSTACK_HOSTNAME")
    if not endpoint:
        return {}
    if not endpoint.startswith("http"):
        endpoint = f"http://{endpoint}:4566"
    return {"endpoint_url": endpoint}


def lambda_handler(event, context):
    table_name = os.environ.get("TABLE_NAME", "lab-expenses")
    s3 = boto3.client("s3", **_endpoint_kwargs())
    table = boto3.resource("dynamodb", **_endpoint_kwargs()).Table(table_name)

    results = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        print(f"processing s3://{bucket}/{key}")

        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        text = body.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))

        count = 0
        total = 0
        skipped = 0
        now = datetime.now(timezone.utc).isoformat()
        with table.batch_writer() as batch:
            for i, row in enumerate(reader, start=1):
                try:
                    date = (row.get("date") or "").strip()
                    category = (row.get("category") or "").strip()
                    amount = int((row.get("amount") or "").strip())
                    if not date or not category:
                        raise ValueError("date/category が空")
                    datetime.strptime(date, "%Y-%m-%d")  # 形式チェック
                except (ValueError, AttributeError) as e:
                    print(f"skip line {i}: {row} ({e})")
                    skipped += 1
                    continue
                batch.put_item(Item={
                    "pk": "EXPENSE",
                    "sk": f"{date}#{category}#{key}#{i:04d}",
                    "date": date,
                    "category": category,
                    "amount": amount,
                    "memo": (row.get("memo") or "").strip(),
                    "source_file": key,
                    "uploaded_at": now,
                })
                count += 1
                total += amount

        print(f"done {key}: {count} rows, total {total} yen, skipped {skipped}")
        results.append({"file": key, "rows": count, "total": total, "skipped": skipped})

    return {"statusCode": 200, "body": json.dumps({"processed": results}, ensure_ascii=False)}
