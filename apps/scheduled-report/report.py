"""定期実行でゴルフスコア集計レポートをS3へ生成するLambda。

入力: s3://lab-reports/input/scores.json  [{"date": "...", "course": "...", "score": 110}, ...]
出力: s3://lab-reports/reports/latest.txt と reports/report-<timestamp>.txt
"""
import json
import os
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
    bucket = os.environ.get("BUCKET_NAME", "lab-reports")
    s3 = boto3.client("s3", **_endpoint_kwargs())
    try:
        body = s3.get_object(Bucket=bucket, Key="input/scores.json")["Body"].read()
        scores = json.loads(body)
    except Exception:
        scores = []
    now = datetime.now(timezone.utc)
    if scores:
        values = [int(s["score"]) for s in scores]
        best = min(scores, key=lambda s: int(s["score"]))
        lines = [
            f"ゴルフスコア集計レポート（{now.isoformat()} 生成）",
            f"ラウンド数: {len(values)}",
            f"平均スコア: {sum(values) / len(values):.1f}",
            f"ベスト: {best['score']}（{best.get('date', '')} {best.get('course', '')}）",
            f"直近: {scores[-1]['score']}（{scores[-1].get('date', '')} "
            f"{scores[-1].get('course', '')}）",
        ]
    else:
        lines = [f"ゴルフスコア集計レポート（{now.isoformat()} 生成）", "データなし"]
    text = "\n".join(lines) + "\n"
    stamp = now.strftime("%Y%m%d-%H%M%S")
    s3.put_object(Bucket=bucket, Key=f"reports/report-{stamp}.txt",
                  Body=text.encode(), ContentType="text/plain; charset=utf-8")
    s3.put_object(Bucket=bucket, Key="reports/latest.txt",
                  Body=text.encode(), ContentType="text/plain; charset=utf-8")
    print(text)
    return {"bucket": bucket, "key": "reports/latest.txt", "rounds": len(scores)}
