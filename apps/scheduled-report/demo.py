"""scheduled-report の動作確認: スケジュール発火を待ってレポートを読む。

確認後はレポートが増え続けないようルールを無効化する。
再開は setup.sh 再実行、または aws events enable-rule。
"""
import time

import boto3
from botocore.exceptions import ClientError

KW = dict(endpoint_url="http://localhost:4566", region_name="ap-northeast-1",
          aws_access_key_id="test", aws_secret_access_key="test")
s3 = boto3.client("s3", **KW)
events = boto3.client("events", **KW)

before = None
try:
    before = s3.head_object(Bucket="lab-reports",
                            Key="reports/latest.txt")["LastModified"]
except ClientError:
    pass
print("waiting for schedule fire (rate 1 minute)...")
fired = False
for _ in range(45):
    time.sleep(2)
    try:
        modified = s3.head_object(Bucket="lab-reports",
                                  Key="reports/latest.txt")["LastModified"]
    except ClientError:
        continue
    if before is None or modified > before:
        fired = True
        break

if fired:
    text = s3.get_object(Bucket="lab-reports",
                         Key="reports/latest.txt")["Body"].read().decode()
    print("--- reports/latest.txt ---")
    print(text)
else:
    print("90秒待っても発火を確認できなかった（Flociの制約の可能性）")

events.disable_rule(Name="lab-report-schedule")
print("rule disabled: lab-report-schedule")
