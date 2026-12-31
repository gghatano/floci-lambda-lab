"""notify のセットアップ（再実行可能・冪等）。"""
import os

from common_setup import add_permission, client, deploy_lambda, ensure_table

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = "lab-notification-log"
TOPIC = "lab-notifications"

ensure_table(TABLE)
sns = client("sns")
topic_arn = sns.create_topic(Name=TOPIC)["TopicArn"]
print(f"topic: {topic_arn}")

func_arn = deploy_lambda("notify-logger", os.path.join(HERE, "logger.py"),
                         "logger.lambda_handler", env={"TABLE_NAME": TABLE})
add_permission("notify-logger", "sns-invoke", "sns.amazonaws.com",
               source_arn=topic_arn)

subs = sns.list_subscriptions_by_topic(TopicArn=topic_arn)["Subscriptions"]
if not any(s["Endpoint"] == func_arn for s in subs):
    sns.subscribe(TopicArn=topic_arn, Protocol="lambda", Endpoint=func_arn)
    print("subscription: created")
else:
    print("subscription: exists")

with open(os.path.join(HERE, "topic-arn.txt"), "w") as f:
    f.write(topic_arn + "\n")
print("demo: python apps/notify/demo.py")
