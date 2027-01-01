"""step-functions-pipeline のセットアップ（再実行可能・冪等）。

状態機械の定義（ASL）がこのサンプルの主役。「次に何をするか」は
Lambda のコードではなく、ここに書かれた遷移が決める。

  ProcessFiles (Map: ファイルごとに並列)
    └ ValidateCsv ──CsvValidationError──┐
      ImportCsv ──Retry(TransientImportError)──┐
                        └─Catch(States.ALL)─→ RecordFileFailure
  Aggregate
  CheckAnySuccess (Choice: 成功0件 → RecordRunFailure → PipelineFailed)
  CheckThreshold (Choice: 合計 > 閾値 → Notify / それ以外 → SkipNotify)
"""
import json
import os

from botocore.exceptions import ClientError
from common_setup import ROLE, client, deploy_lambda, ensure_bucket

HERE = os.path.dirname(os.path.abspath(__file__))
BUCKET = "lab-sfn-uploads"
TABLE = "lab-sfn-expenses"
STATE_MACHINE = "lab-expense-pipeline"

ensure_bucket(BUCKET)

ddb = client("dynamodb")
try:
    ddb.describe_table(TableName=TABLE)
except ClientError:
    ddb.create_table(
        TableName=TABLE,
        AttributeDefinitions=[
            {"AttributeName": "pk", "AttributeType": "S"},
            {"AttributeName": "sk", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    ddb.get_waiter("table_exists").wait(TableName=TABLE)
print(f"table: {TABLE}")

env = {"TABLE_NAME": TABLE}
arns = {}
for name, handler in [
    ("sfn-validate-csv", "workers.validate_handler"),
    ("sfn-import-csv", "workers.import_handler"),
    ("sfn-aggregate", "workers.aggregate_handler"),
    ("sfn-notify", "workers.notify_handler"),
    ("sfn-record-failure", "workers.record_failure_handler"),
]:
    arns[name] = deploy_lambda(
        name, os.path.join(HERE, "workers.py"), handler, env=env, timeout=30)


def lambda_task(function_name, next_state=None, end=False, **extra):
    """Lambda最適化統合のTask状態。Payloadだけを取り出して次へ渡す。"""
    state = {
        "Type": "Task",
        "Resource": "arn:aws:states:::lambda:invoke",
        "Parameters": {
            "FunctionName": arns[function_name],
            "Payload.$": "$",
        },
        "OutputPath": "$.Payload",
    }
    state.update(extra)
    if end:
        state["End"] = True
    else:
        state["Next"] = next_state
    return state


definition = {
    "Comment": "家計CSVパイプラインのStep Functions版（イベント駆動版 pipeline/ との対比）",
    "StartAt": "ProcessFiles",
    "States": {
        # Map: files 配列の要素ごとに ItemProcessor を並列実行する。
        # 結果は元の入力に $.results として差し込まれる（ResultPath）。
        "ProcessFiles": {
            "Type": "Map",
            "ItemsPath": "$.files",
            "ItemSelector": {
                "run_id.$": "$.run_id",
                "file.$": "$$.Map.Item.Value",
            },
            "ItemProcessor": {
                "StartAt": "ValidateCsv",
                "States": {
                    "ValidateCsv": lambda_task(
                        "sfn-validate-csv", "ImportCsv",
                        Catch=[{
                            # 検証エラーは再試行しても直らない。記録して次へ
                            "ErrorEquals": ["CsvValidationError"],
                            "ResultPath": "$.error",
                            "Next": "RecordFileFailure",
                        }]),
                    "ImportCsv": lambda_task(
                        "sfn-import-csv", end=True,
                        Retry=[{
                            # 一時エラーだけ指数バックオフで再試行する
                            "ErrorEquals": ["TransientImportError"],
                            "IntervalSeconds": 1,
                            "MaxAttempts": 3,
                            "BackoffRate": 2.0,
                        }],
                        Catch=[{
                            "ErrorEquals": ["States.ALL"],
                            "ResultPath": "$.error",
                            "Next": "RecordFileFailure",
                        }]),
                    "RecordFileFailure": lambda_task(
                        "sfn-record-failure", end=True),
                },
            },
            "ResultPath": "$.results",
            "Next": "Aggregate",
        },
        "Aggregate": lambda_task("sfn-aggregate", "CheckAnySuccess"),
        "CheckAnySuccess": {
            "Type": "Choice",
            "Choices": [{
                "Variable": "$.success_count",
                "NumericEquals": 0,
                "Next": "RecordRunFailure",
            }],
            "Default": "CheckThreshold",
        },
        "RecordRunFailure": lambda_task(
            "sfn-record-failure", "PipelineFailed",
            ResultPath="$.failure_record"),
        "PipelineFailed": {
            "Type": "Fail",
            "Error": "AllFilesFailed",
            "Cause": "取り込めたファイルが1件もありませんでした",
        },
        "CheckThreshold": {
            "Type": "Choice",
            "Choices": [{
                "Variable": "$.total",
                "NumericGreaterThanPath": "$.threshold",
                "Next": "Notify",
            }],
            "Default": "SkipNotify",
        },
        "Notify": lambda_task("sfn-notify", end=True),
        "SkipNotify": {
            "Type": "Pass",
            "Result": {"notified": False, "reason": "閾値以下"},
            "ResultPath": "$.notification",
            "End": True,
        },
    },
}

# 定義はファイルにも残す（流れを読む教材として。生成物なのでgitignore対象）
with open(os.path.join(HERE, "state-machine.json"), "w", encoding="utf-8") as fh:
    json.dump(definition, fh, ensure_ascii=False, indent=2)

sfn = client("stepfunctions")
existing = None
for sm in sfn.list_state_machines(maxResults=100)["stateMachines"]:
    if sm["name"] == STATE_MACHINE:
        existing = sm["stateMachineArn"]
        break

if existing:
    sfn.update_state_machine(
        stateMachineArn=existing,
        definition=json.dumps(definition, ensure_ascii=False),
        roleArn=ROLE,
    )
    arn = existing
    print(f"state machine updated: {STATE_MACHINE}")
else:
    arn = sfn.create_state_machine(
        name=STATE_MACHINE,
        definition=json.dumps(definition, ensure_ascii=False),
        roleArn=ROLE,
        type="STANDARD",
    )["stateMachineArn"]
    print(f"state machine created: {STATE_MACHINE}")

with open(os.path.join(HERE, "state-machine-arn.txt"), "w") as fh:
    fh.write(arn + "\n")
print(f"state machine arn: {arn}")
print("demo: python apps/step-functions-pipeline/demo.py")
