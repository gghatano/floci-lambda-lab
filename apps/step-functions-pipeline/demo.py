"""step-functions-pipeline の動作確認: 正常系・分岐・Retry・Catch・Fail。

使い方:
  python apps/step-functions-pipeline/demo.py            # 全シナリオ
  python apps/step-functions-pipeline/demo.py --scenario normal

各シナリオで実行履歴（GetExecutionHistory）から状態遷移を取り出して表示する。
イベント駆動版では「今どこまで進んだか」を各サービスのログから寄せ集めるしかないが、
Step Functions では実行履歴がそのまま答えになる、という対比を見るための出力。
"""
import argparse
import json
import os
import time
import uuid

import boto3

ENDPOINT = "http://localhost:4566"
KW = dict(endpoint_url=ENDPOINT, region_name="ap-northeast-1",
          aws_access_key_id="test", aws_secret_access_key="test")
HERE = os.path.dirname(os.path.abspath(__file__))
BUCKET = "lab-sfn-uploads"


def upload_samples(s3):
    for name in os.listdir(os.path.join(HERE, "samples")):
        s3.upload_file(os.path.join(HERE, "samples", name), BUCKET,
                       f"uploads/{name}")


def state_transitions(sfn, execution_arn):
    """実行履歴から「入った状態」の列を取り出す。"""
    names = []
    token = None
    while True:
        kwargs = {"executionArn": execution_arn, "maxResults": 100}
        if token:
            kwargs["nextToken"] = token
        resp = sfn.get_execution_history(**kwargs)
        for ev in resp["events"]:
            details = ev.get("stateEnteredEventDetails") or {}
            if details.get("name"):
                names.append(details["name"])
        token = resp.get("nextToken")
        if not token:
            return names


def run_scenario(sfn, arn, label, files, threshold):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    payload = {
        "run_id": run_id,
        "threshold": threshold,
        "files": [{"bucket": BUCKET, "key": f"uploads/{f['name']}",
                   **{k: v for k, v in f.items() if k != "name"}}
                  for f in files],
    }
    print(f"\n== {label} (run_id={run_id}, threshold={threshold}) ==")
    started = sfn.start_execution(
        stateMachineArn=arn, name=run_id,
        input=json.dumps(payload, ensure_ascii=False))
    execution_arn = started["executionArn"]

    deadline = time.time() + 180
    while True:
        desc = sfn.describe_execution(executionArn=execution_arn)
        if desc["status"] != "RUNNING":
            break
        if time.time() > deadline:
            raise TimeoutError(f"実行が終わりません: {execution_arn}")
        time.sleep(1)

    print(f"status: {desc['status']}")
    print("遷移: " + " → ".join(state_transitions(sfn, execution_arn)))
    output = json.loads(desc["output"]) if desc.get("output") else None
    if output:
        print("output: " + json.dumps(output, ensure_ascii=False))
    if desc.get("error"):
        print(f"error: {desc['error']} / {desc.get('cause', '')}")
    return desc, output


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="all",
                    choices=["all", "normal", "small", "retry-catch", "all-fail"])
    args = ap.parse_args()

    with open(os.path.join(HERE, "state-machine-arn.txt")) as fh:
        arn = fh.read().strip()

    s3 = boto3.client("s3", **KW)
    sfn = boto3.client("stepfunctions", **KW)
    upload_samples(s3)

    if args.scenario in ("all", "normal"):
        desc, out = run_scenario(
            sfn, arn, "正常系: 2ファイル並列取り込み → 閾値超えで通知",
            [{"name": "expenses-a.csv"}, {"name": "expenses-b.csv"}],
            threshold=30000)
        assert desc["status"] == "SUCCEEDED", desc
        assert out["total"] == 40600 and out["notified"] is True, out
        print("PASS: 合計40600円、Notifyへ遷移")

    if args.scenario in ("all", "small"):
        desc, out = run_scenario(
            sfn, arn, "分岐: 合計が閾値以下 → 通知スキップ",
            [{"name": "expenses-small.csv"}], threshold=30000)
        assert desc["status"] == "SUCCEEDED", desc
        assert out["total"] == 1300, out
        assert out["notification"] == {"notified": False, "reason": "閾値以下"}, out
        print("PASS: 合計1300円、SkipNotifyへ遷移")

    if args.scenario in ("all", "retry-catch"):
        desc, out = run_scenario(
            sfn, arn, "Retry + Catch: 一時失敗は再試行、壊れたCSVは記録して継続",
            [{"name": "expenses-a.csv", "simulate_transient_failure": True},
             {"name": "expenses-broken.csv"}],
            threshold=10000)
        assert desc["status"] == "SUCCEEDED", desc
        assert out["success_count"] == 1 and out["failure_count"] == 1, out
        assert out["total"] == 18400 and out["notified"] is True, out
        print("PASS: ImportCsvがRetryで成功、壊れたCSVはCatch→RecordFileFailure")

    if args.scenario in ("all", "all-fail"):
        desc, out = run_scenario(
            sfn, arn, "全滅: 成功0件 → 記録してFail",
            [{"name": "expenses-broken.csv"}], threshold=30000)
        assert desc["status"] == "FAILED", desc
        assert desc.get("error") == "AllFilesFailed", desc
        print("PASS: RecordRunFailure → PipelineFailed で FAILED")

    print("\n全シナリオ完了")


if __name__ == "__main__":
    main()
