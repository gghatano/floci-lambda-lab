"""job-queue の動作確認: 正常ジョブ2件 + 不正ジョブ1件（DLQ行き）。"""
import json
import os
import time
import uuid

import boto3

ENDPOINT = "http://localhost:4566"
KW = dict(endpoint_url=ENDPOINT, region_name="ap-northeast-1",
          aws_access_key_id="test", aws_secret_access_key="test")
sqs = boto3.client("sqs", **KW)
table = boto3.resource("dynamodb", **KW).Table("lab-job-results")
HERE = os.path.dirname(os.path.abspath(__file__))
queue_url, dlq_url = open(os.path.join(HERE, "queue-url.txt")).read().split()

run = uuid.uuid4().hex[:6]
jobs = [
    {"job_id": f"job-{run}-1",
     "text": "プライバシー 保護 データ 活用 プライバシー 匿名化 合成データ"},
    {"job_id": f"job-{run}-2",
     "text": "golf golf score 110 golf course forest park"},
    {"job_id": f"job-{run}-bad"},  # textなし -> DLQ
]
for job in jobs:
    sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps(job))
    print("sent:", job["job_id"])

for _ in range(30):
    time.sleep(2)
    results = [table.get_item(Key={"pk": j["job_id"]}).get("Item")
               for j in jobs[:2]]
    dlq_count = int(sqs.get_queue_attributes(
        QueueUrl=dlq_url,
        AttributeNames=["ApproximateNumberOfMessages"]
    )["Attributes"]["ApproximateNumberOfMessages"])
    if all(results) and dlq_count >= 1:
        break

for item in results:
    print("result:", json.dumps(item, ensure_ascii=False, default=str))
print("dlq messages:", dlq_count)
