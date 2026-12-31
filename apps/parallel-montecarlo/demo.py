"""parallel-montecarlo の動作確認: 大量タスク投入 → 並列実行 → 集約。

使い方:
  python apps/parallel-montecarlo/demo.py              # 60タスク
  python apps/parallel-montecarlo/demo.py --tasks 100  # 100タスク
  python apps/parallel-montecarlo/demo.py --tasks 20 --inner 20000
"""
import argparse
import json
import math
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import boto3
from boto3.dynamodb.conditions import Attr

ENDPOINT = "http://localhost:4566"
KW = dict(endpoint_url=ENDPOINT, region_name="ap-northeast-1",
          aws_access_key_id="test", aws_secret_access_key="test")
HERE = os.path.dirname(os.path.abspath(__file__))


def exact_probability(games, win_prob, threshold):
    """二項分布の厳密値 P(X >= threshold)。モンテカルロ結果の答え合わせ用。"""
    return sum(
        math.comb(games, k) * win_prob ** k * (1 - win_prob) ** (games - k)
        for k in range(threshold, games + 1))


def max_concurrency(items):
    """開始・終了時刻の区間重なりから最大同時実行数を求める。"""
    events = []
    for it in items:
        events.append((int(it["started_ms"]), 1))
        events.append((int(it["ended_ms"]), -1))
    # 同時刻では終了を先に数える（過大評価しない）
    events.sort(key=lambda e: (e[0], e[1]))
    cur = peak = 0
    for _, delta in events:
        cur += delta
        peak = max(peak, cur)
    return peak


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", type=int, default=60)
    ap.add_argument("--inner", type=int, default=200000,
                    help="1タスクあたりのシーズン試行回数")
    ap.add_argument("--games", type=int, default=60)
    ap.add_argument("--win-prob", type=float, default=0.58)
    ap.add_argument("--threshold", type=int, default=35)
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    lam = boto3.client("lambda", **KW)
    table = boto3.resource("dynamodb", **KW).Table("lab-parallel-results")

    run_id = uuid.uuid4().hex[:8]
    print(f"run_id: {run_id}")
    print(f"題材: 残り{args.games}試合・勝率{args.win_prob:.0%}のチームが"
          f"{args.threshold}勝以上でCS進出する確率")
    print(f"投入: {args.tasks}タスク × {args.inner:,}試行"
          f" = 合計{args.tasks * args.inner:,}シーズン")

    send_started = time.time()

    def invoke(trial_id):
        job = {
            "run_id": run_id,
            "trial_id": trial_id,
            "inner": args.inner,
            "games": args.games,
            "win_prob": args.win_prob,
            "threshold": args.threshold,
            # runごとに変え、タスク間では重ならないシード
            "seed": int(run_id, 16) * 100000 + trial_id,
        }
        # InvocationType="Event" は非同期invoke。応答を待たずに次を投げると、
        # Lambda側が実行環境を並列に増やして捌く（ファンアウト）。
        resp = lam.invoke(FunctionName="parallel-worker",
                          InvocationType="Event",
                          Payload=json.dumps(job))
        assert resp["StatusCode"] == 202, resp

    with ThreadPoolExecutor(max_workers=min(args.tasks, 60)) as ex:
        list(ex.map(invoke, range(args.tasks)))
    print(f"投入完了: {time.time() - send_started:.1f}秒"
          f"（非同期invoke {args.tasks}件）")

    items = []
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        items = []
        scan_kwargs = {"FilterExpression": Attr("run_id").eq(run_id)}
        while True:
            resp = table.scan(**scan_kwargs)
            items.extend(resp.get("Items", []))
            if "LastEvaluatedKey" not in resp:
                break
            scan_kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        print(f"\r完了: {len(items)}/{args.tasks}タスク", end="", flush=True)
        if len(items) >= args.tasks:
            break
        time.sleep(2)
    print()
    if len(items) < args.tasks:
        raise SystemExit(
            f"timeout: {len(items)}/{args.tasks}タスクしか完了しなかった")

    total_inner = sum(int(it["inner"]) for it in items)
    total_success = sum(int(it["successes"]) for it in items)
    estimate = total_success / total_inner
    exact = exact_probability(args.games, args.win_prob, args.threshold)
    stderr = math.sqrt(estimate * (1 - estimate) / total_inner)

    durations = [int(it["duration_ms"]) for it in items]
    serial_ms = sum(durations)
    window_ms = (max(int(it["ended_ms"]) for it in items)
                 - min(int(it["started_ms"]) for it in items))
    wall_s = time.time() - send_started
    envs = {it["env_id"] for it in items}

    print("\n== 集約結果 ==")
    print(f"CS進出確率（モンテカルロ）: {estimate:.4f} "
          f"± {1.96 * stderr:.4f}（95%区間, {total_inner:,}試行）")
    print(f"CS進出確率（厳密値・二項分布）: {exact:.4f}")
    print(f"差: {estimate - exact:+.4f}（標準誤差 {stderr:.4f}）")
    print("\n== 並列度の観測 ==")
    print(f"タスク数: {len(items)}")
    print(f"実行環境（コンテナ）数: {len(envs)}")
    print(f"最大同時実行数: {max_concurrency(items)}")
    print(f"1タスク平均処理時間: {serial_ms / len(items):.0f}ms")
    print(f"直列換算（処理時間の合計）: {serial_ms / 1000:.1f}秒")
    print(f"処理ウィンドウ（最初の開始〜最後の終了）: {window_ms / 1000:.1f}秒")
    print(f"投入〜集約完了の実測: {wall_s:.1f}秒")
    if window_ms > 0:
        print(f"並列化の効果（直列換算 ÷ 処理ウィンドウ）: "
              f"{serial_ms / window_ms:.1f}倍")


if __name__ == "__main__":
    main()
