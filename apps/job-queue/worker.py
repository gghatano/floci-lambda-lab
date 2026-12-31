"""SQSジョブを処理して結果をDynamoDBへ書くLambda。

ジョブ形式: {"job_id": "...", "text": "..."}
textが無いジョブは例外を投げ、再試行の末にDLQへ送られる。
"""
import json
import os
import re
from collections import Counter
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
    table_name = os.environ.get("TABLE_NAME", "lab-job-results")
    table = boto3.resource("dynamodb", **_endpoint_kwargs()).Table(table_name)
    done = []
    for record in event.get("Records", []):
        job = json.loads(record["body"])
        job_id = job.get("job_id", record["messageId"])
        text = job.get("text")
        if not text:
            raise ValueError(f"job {job_id}: text is required")
        words = re.findall(r"[A-Za-z0-9]+|[ぁ-んァ-ヶー一-龠]+", text)
        top = Counter(words).most_common(5)
        item = {
            "pk": job_id,
            "chars": len(text),
            "lines": text.count("\n") + 1,
            "words": len(words),
            "top_words": ", ".join(f"{w}:{c}" for w, c in top),
            "processed_at": datetime.now(timezone.utc).isoformat(),
        }
        table.put_item(Item=item)
        print(f"processed {job_id}: {item}")
        done.append(job_id)
    return {"processed": done}
