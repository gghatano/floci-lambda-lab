"""モンテカルロ試行を1タスク分実行して結果をDynamoDBへ書くLambda。

題材: 残り60試合を勝率58%で戦うチームが、35勝以上でCS進出できる確率。
1タスク = シーズン試行 inner 回分。タスクを大量に投げると Lambda が
並列に増えて捌き、結果は run_id#trial_id を主キーに蓄積される。

ジョブ形式（非同期invokeのペイロードそのもの）:
  {"run_id": "...", "trial_id": 0, "inner": 200000,
   "games": 60, "win_prob": 0.58, "threshold": 35, "seed": 12345}
SQS形式（Records）でも受けられるようにしてある。
"""
import json
import os
import random
import socket
import time
import uuid

import boto3

# 実行環境（コンテナ）ごとに1つ。モジュール初期化時に決まるので、
# 同じ環境が再利用されれば同じID、並列に増えた環境は別IDになる。
ENV_ID = f"{socket.gethostname()}-{uuid.uuid4().hex[:6]}"


def _endpoint_kwargs():
    endpoint = os.environ.get("AWS_ENDPOINT_URL") or os.environ.get("LOCALSTACK_HOSTNAME")
    if not endpoint:
        return {}
    if not endpoint.startswith("http"):
        endpoint = f"http://{endpoint}:4566"
    return {"endpoint_url": endpoint}


def simulate(inner, games, win_prob, threshold, seed):
    """シーズンを inner 回試行し、threshold 勝以上した回数を返す。"""
    rng = random.Random(seed)
    rnd = rng.random
    successes = 0
    for _ in range(inner):
        wins = 0
        for _ in range(games):
            if rnd() < win_prob:
                wins += 1
        if wins >= threshold:
            successes += 1
    return successes


def lambda_handler(event, context):
    table_name = os.environ.get("TABLE_NAME", "lab-parallel-results")
    table = boto3.resource("dynamodb", **_endpoint_kwargs()).Table(table_name)
    if event.get("Records"):
        jobs = [json.loads(r["body"]) for r in event["Records"]]
    else:
        jobs = [event]
    done = []
    for job in jobs:
        run_id = job["run_id"]
        trial_id = int(job["trial_id"])
        inner = int(job.get("inner", 200000))
        games = int(job.get("games", 60))
        win_prob = float(job.get("win_prob", 0.58))
        threshold = int(job.get("threshold", 35))
        seed = int(job.get("seed", trial_id))

        started_ms = int(time.time() * 1000)
        successes = simulate(inner, games, win_prob, threshold, seed)
        ended_ms = int(time.time() * 1000)

        item = {
            "pk": f"{run_id}#{trial_id:05d}",
            "run_id": run_id,
            "trial_id": trial_id,
            "inner": inner,
            "successes": successes,
            "estimate": f"{successes / inner:.6f}",
            "env_id": ENV_ID,
            "started_ms": started_ms,
            "ended_ms": ended_ms,
            "duration_ms": ended_ms - started_ms,
        }
        # 主キーが run_id#trial_id なので、再配信されても上書きで冪等
        table.put_item(Item=item)
        print(f"trial {trial_id}: estimate={item['estimate']} "
              f"duration_ms={item['duration_ms']} env={ENV_ID}")
        done.append(trial_id)
    return {"processed": done}
