"""scheduled-report のセットアップ（再実行可能・冪等）。"""
import os

from common_setup import add_permission, client, deploy_lambda, ensure_bucket

HERE = os.path.dirname(os.path.abspath(__file__))
BUCKET = "lab-reports"
RULE = "lab-report-schedule"

ensure_bucket(BUCKET)
s3 = client("s3")
with open(os.path.join(HERE, "samples", "scores.json"), "rb") as f:
    s3.put_object(Bucket=BUCKET, Key="input/scores.json", Body=f.read())
print("input: s3://lab-reports/input/scores.json")

func_arn = deploy_lambda("scheduled-report", os.path.join(HERE, "report.py"),
                         "report.lambda_handler", env={"BUCKET_NAME": BUCKET})

events = client("events")
rule_arn = events.put_rule(
    Name=RULE, ScheduleExpression="rate(1 minute)", State="ENABLED",
    Description="Floci学習用: 1分ごとにレポート生成")["RuleArn"]
events.put_targets(Rule=RULE, Targets=[{"Id": "report-lambda", "Arn": func_arn}])
add_permission("scheduled-report", "eventbridge-invoke",
               "events.amazonaws.com", source_arn=rule_arn)
print(f"rule: {RULE} rate(1 minute) ENABLED")
print("demo: python apps/scheduled-report/demo.py")
print("止める: aws events disable-rule --name lab-report-schedule")
