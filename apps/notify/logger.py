"""SNS通知を受けてDynamoDBへログを蓄積するLambda。

メッセージ形式: {"title": "...", "release_date": "...", "note": "..."}
（漫画新刊通知風。JSONでないメッセージもそのまま記録する）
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
    table_name = os.environ.get("TABLE_NAME", "lab-notification-log")
    table = boto3.resource("dynamodb", **_endpoint_kwargs()).Table(table_name)
    saved = []
    for record in event.get("Records", []):
        sns = record.get("Sns", {})
        raw = sns.get("Message", "")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {"title": raw}
        item = {
            "pk": sns.get("MessageId", datetime.now(timezone.utc).isoformat()),
            "title": str(data.get("title", "")),
            "release_date": str(data.get("release_date", "")),
            "note": str(data.get("note", "")),
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
        table.put_item(Item=item)
        print(f"logged: {item}")
        saved.append(item["pk"])
    return {"saved": saved}
