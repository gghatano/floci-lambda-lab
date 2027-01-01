#!/usr/bin/env python3
"""terraform graph の DOT を読みやすく整形して SVG/PNG にする。

使い方:
    python3 make_graph.py            # graph.dot / graph.svg / graph.png を生成
    DOT=/path/to/dot python3 make_graph.py

terraform graph の辺は「依存する側 -> 依存される側」。
ここでは矢印の向きはそのままに、リソース種別で色分けし、
日本語の役割ラベルを添える。推移的に冗長な辺は terraform 側で
既に落とされている（例: 通知 -> バケット の辺は権限経由に集約）。
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# リソースアドレス -> (役割ラベル, 塗り色)
LABELS = {
    "aws_s3_bucket.uploads": ("S3\\nlab-tf-uploads\\nCSV置き場", "#fde68a"),
    "aws_s3_bucket_notification.uploads": ("S3イベント通知\\nuploads/*.csv", "#fcd34d"),
    "aws_lambda_function.process_upload": ("Lambda\\nlab-tf-process-upload\\nCSV処理", "#bfdbfe"),
    "aws_lambda_function.dashboard": ("Lambda\\nlab-tf-dashboard\\n集計表示", "#bfdbfe"),
    "aws_lambda_permission.s3_invoke": ("権限\\nS3→Lambda呼出可", "#e0e7ff"),
    "aws_lambda_permission.function_url_public": ("権限\\nFunction URL公開", "#e0e7ff"),
    "aws_lambda_function_url.dashboard": ("Function URL\\n公開入口", "#bbf7d0"),
    "aws_dynamodb_table.expenses": ("DynamoDB\\nlab-tf-expenses", "#fecaca"),
    "aws_iam_role.lambda": ("IAMロール", "#e5e7eb"),
    "aws_iam_role_policy.lambda": ("IAMポリシー\\nS3読取/DDB書込・参照", "#e5e7eb"),
    "data.archive_file.process_upload": ("zip化\\nprocess_upload.py", "#f3f4f6"),
    "data.archive_file.dashboard": ("zip化\\ndashboard.py", "#f3f4f6"),
}


def main() -> int:
    terraform = shutil.which("terraform") or str(Path.home() / ".local/bin/terraform")
    dot = os.environ.get("DOT") or shutil.which("dot") or str(
        Path.home() / ".local/share/mamba/envs/graphviz/bin/dot"
    )
    raw = subprocess.run(
        [terraform, "graph"], cwd=HERE, capture_output=True, text=True, check=True
    ).stdout
    (HERE / "graph-raw.dot").write_text(raw)

    edges = re.findall(r'"([^"]+)"\s*->\s*"([^"]+)"', raw)
    nodes = sorted({n for e in edges for n in e} | set(LABELS))

    lines = [
        "digraph G {",
        '  rankdir = "LR";',
        '  graph [fontname="sans-serif", label="Terraform 依存関係図（矢印: 依存する側 → 依存される側）", labelloc="t", fontsize=14];',
        '  node [shape=box, style="rounded,filled", fontname="sans-serif", fontsize=11];',
        '  edge [color="#6b7280", arrowsize=0.8];',
    ]
    for n in nodes:
        label, color = LABELS.get(n, (n, "#ffffff"))
        lines.append(f'  "{n}" [label="{label}\\n{n}", fillcolor="{color}"];')
    for a, b in edges:
        lines.append(f'  "{a}" -> "{b}";')
    lines.append("}")
    styled = "\n".join(lines) + "\n"
    (HERE / "graph.dot").write_text(styled)

    for fmt in ("svg", "png"):
        out = HERE / f"graph.{fmt}"
        subprocess.run([dot, f"-T{fmt}", "-o", str(out)], input=styled,
                       text=True, check=True)
        print(f"{out} ({out.stat().st_size} bytes)")
    print(f"nodes={len(nodes)} edges={len(edges)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
