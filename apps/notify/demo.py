"""notify の動作確認: 新刊通知風メッセージを2件publishしてログを読む。"""
import json
import os
import time

import boto3

KW = dict(endpoint_url="http://localhost:4566", region_name="ap-northeast-1",
          aws_access_key_id="test", aws_secret_access_key="test")
sns = boto3.client("sns", **KW)
table = boto3.resource("dynamodb", **KW).Table("lab-notification-log")
HERE = os.path.dirname(os.path.abspath(__file__))
topic_arn = open(os.path.join(HERE, "topic-arn.txt")).read().strip()

before = table.scan(Select="COUNT")["Count"]
messages = [
    {"title": "あかね噺 最新巻", "release_date": "2027-01-05", "note": "サンプル通知"},
    {"title": "波よ聞いてくれ 最新巻", "release_date": "2027-01-23", "note": "サンプル通知"},
]
for msg in messages:
    sns.publish(TopicArn=topic_arn, Message=json.dumps(msg, ensure_ascii=False),
                Subject="新刊通知")
    print("published:", msg["title"])

items = []
for _ in range(20):
    time.sleep(1)
    items = table.scan().get("Items", [])
    if len(items) >= before + len(messages):
        break
items.sort(key=lambda x: x.get("received_at", ""))
for item in items[-len(messages):]:
    print("logged:", json.dumps(item, ensure_ascii=False, default=str))
print("total log count:", len(items))
