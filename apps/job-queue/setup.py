"""job-queue のセットアップ（再実行可能・冪等）。"""
import json
import os

from common_setup import client, deploy_lambda, ensure_table

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = "lab-job-results"
QUEUE = "lab-jobs"
DLQ = "lab-jobs-dlq"

ensure_table(TABLE)
sqs = client("sqs")
dlq_url = sqs.create_queue(QueueName=DLQ)["QueueUrl"]
dlq_arn = sqs.get_queue_attributes(
    QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
queue_url = sqs.create_queue(
    QueueName=QUEUE,
    Attributes={
        "VisibilityTimeout": "10",
        "RedrivePolicy": json.dumps(
            {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "2"}),
    })["QueueUrl"]
queue_arn = sqs.get_queue_attributes(
    QueueUrl=queue_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
print(f"queue: {queue_url}")
print(f"dlq: {dlq_url}")

func_arn = deploy_lambda("job-worker", os.path.join(HERE, "worker.py"),
                         "worker.lambda_handler", env={"TABLE_NAME": TABLE})

lam = client("lambda")
existing = lam.list_event_source_mappings(FunctionName="job-worker")[
    "EventSourceMappings"]
if not any(m["EventSourceArn"] == queue_arn for m in existing):
    lam.create_event_source_mapping(
        FunctionName="job-worker", EventSourceArn=queue_arn,
        BatchSize=1, Enabled=True)
    print("event source mapping: created")
else:
    print("event source mapping: exists")

with open(os.path.join(HERE, "queue-url.txt"), "w") as f:
    f.write(queue_url + "\n" + dlq_url + "\n")
print("demo: python apps/job-queue/demo.py")
