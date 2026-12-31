"""parallel-montecarlo のセットアップ（再実行可能・冪等）。"""
import os

from common_setup import deploy_lambda, ensure_table

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = "lab-parallel-results"
FUNCTION = "parallel-worker"

ensure_table(TABLE)
# メモリ1024MB。実AWSではメモリに比例してCPUも増えるので、
# 計算系タスクはメモリ設定がそのまま速度に効く。
deploy_lambda(
    FUNCTION, os.path.join(HERE, "worker.py"), "worker.lambda_handler",
    env={"TABLE_NAME": TABLE}, timeout=60, memory=1024)
print("demo: python apps/parallel-montecarlo/demo.py")
