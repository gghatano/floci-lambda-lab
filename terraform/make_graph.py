#!/usr/bin/env python3
"""terraform graph の DOT を読みやすく整形して SVG/PNG にする。

使い方:
    python3 make_graph.py            # 下記3種を生成
    DOT=/path/to/dot python3 make_graph.py

生成物:
    graph.*        全体（イベント駆動版 + Step Functions版、クラスタで区別）
    graph-event.*  イベント駆動版（main.tf）だけを抽出
    graph-sfn.*    Step Functions版（step-functions.tf）だけを抽出

terraform graph の辺は「依存する側 -> 依存される側」。
ここでは矢印の向きはそのままに、リソース種別で色分けし、
日本語の役割ラベルを添える。推移的に冗長な辺は terraform 側で
既に落とされている（例: 通知 -> バケット の辺は権限経由に集約）。
for_each のリソースはインスタンスごとではなく1ノードに集約される
（aws_lambda_function.sfn_worker は Lambda 5関数分）。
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
    # イベント駆動版（main.tf）
    "aws_s3_bucket.uploads": ("S3\\nlab-tf-uploads\\nCSV置き場", "#fde68a"),
    "aws_s3_bucket_notification.uploads": ("S3イベント通知\\nuploads/*.csv", "#fcd34d"),
    "aws_lambda_function.process_upload": ("Lambda\\nlab-tf-process-upload\\nCSV処理", "#bfdbfe"),
    "aws_lambda_function.dashboard": ("Lambda\\nlab-tf-dashboard\\n集計表示", "#bfdbfe"),
    "aws_lambda_permission.s3_invoke": ("権限\\nS3→Lambda呼出可", "#e0e7ff"),
    "aws_lambda_permission.function_url_public": ("権限\\nFunction URL公開", "#e0e7ff"),
    "aws_lambda_function_url.dashboard": ("Function URL\\n公開入口", "#bbf7d0"),
    "aws_dynamodb_table.expenses": ("DynamoDB\\nlab-tf-expenses", "#fecaca"),
    "aws_iam_role.lambda": ("IAMロール\\nLambda用", "#e5e7eb"),
    "aws_iam_role_policy.lambda": ("IAMポリシー\\nS3読取/DDB書込・参照", "#e5e7eb"),
    "data.archive_file.process_upload": ("zip化\\nprocess_upload.py", "#f3f4f6"),
    "data.archive_file.dashboard": ("zip化\\ndashboard.py", "#f3f4f6"),
    # Step Functions版（step-functions.tf）
    "aws_sfn_state_machine.expense_pipeline": (
        "状態機械\\nlab-tf-sfn-expense-pipeline\\n遷移の定義（ASL）", "#ddd6fe"),
    "aws_lambda_function.sfn_worker": (
        "Lambda 5関数（for_each）\\nlab-tf-sfn-*\\nvalidate/import/aggregate\\nnotify/record-failure", "#bfdbfe"),
    "aws_s3_bucket.sfn_uploads": ("S3\\nlab-tf-sfn-uploads\\nCSV置き場", "#fde68a"),
    "aws_dynamodb_table.sfn_expenses": ("DynamoDB\\nlab-tf-sfn-expenses", "#fecaca"),
    "aws_iam_role.sfn_lambda": ("IAMロール\\nLambda用", "#e5e7eb"),
    "aws_iam_role_policy.sfn_lambda": ("IAMポリシー\\nS3読取/DDB読書", "#e5e7eb"),
    "aws_iam_role.sfn": ("IAMロール\\nStep Functions用", "#e5e7eb"),
    "aws_iam_role_policy.sfn": ("IAMポリシー\\nLambda呼出可（5関数）", "#e5e7eb"),
    "data.archive_file.sfn_workers": ("zip化\\nworkers.py", "#f3f4f6"),
}

EVENT_NODES = {
    n for n in LABELS
    if "sfn" not in n and "expense_pipeline" not in n
}
SFN_NODES = set(LABELS) - EVENT_NODES


def render(name, title, nodes, edges, dot, clusters=None):
    """nodes/edges から整形済み DOT を作り、dot/svg/png を書き出す。"""
    lines = [
        "digraph G {",
        '  rankdir = "LR";',
        f'  graph [fontname="sans-serif", label="{title}", labelloc="t", fontsize=14];',
        '  node [shape=box, style="rounded,filled", fontname="sans-serif", fontsize=11];',
        '  edge [color="#6b7280", arrowsize=0.8];',
    ]
    if clusters:
        for i, (cluster_label, members) in enumerate(clusters):
            lines.append(f"  subgraph cluster_{i} {{")
            lines.append(f'    label="{cluster_label}"; style="rounded,dashed";'
                         ' color="#9ca3af"; fontname="sans-serif"; fontsize=12;')
            for n in sorted(members & nodes):
                lines.append(f'    "{n}";')
            lines.append("  }")
    for n in sorted(nodes):
        label, color = LABELS.get(n, (n, "#ffffff"))
        # 状態機械は主役なので枠を太くする
        extra = ', penwidth=2.5, color="#7c3aed"' if n.startswith("aws_sfn_") else ""
        lines.append(f'  "{n}" [label="{label}\\n{n}", fillcolor="{color}"{extra}];')
    for a, b in edges:
        if a in nodes and b in nodes:
            lines.append(f'  "{a}" -> "{b}";')
    lines.append("}")
    styled = "\n".join(lines) + "\n"
    (HERE / f"{name}.dot").write_text(styled)
    for fmt in ("svg", "png"):
        out = HERE / f"{name}.{fmt}"
        subprocess.run([dot, f"-T{fmt}", "-o", str(out)], input=styled,
                       text=True, check=True)
        print(f"{out} ({out.stat().st_size} bytes)")
    kept = [(a, b) for a, b in edges if a in nodes and b in nodes]
    print(f"{name}: nodes={len(nodes)} edges={len(kept)}")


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
    nodes = {n for e in edges for n in e} | set(LABELS)
    unknown = nodes - set(LABELS)
    if unknown:
        print(f"警告: ラベル未定義のノード {sorted(unknown)}", file=sys.stderr)

    arrow = "矢印: 依存する側 → 依存される側"
    render("graph", f"Terraform 依存関係図・全体（{arrow}）",
           nodes, edges, dot,
           clusters=[("イベント駆動版（main.tf）", EVENT_NODES),
                     ("Step Functions版（step-functions.tf）", SFN_NODES)])
    render("graph-event", f"Terraform 依存関係図・イベント駆動版（{arrow}）",
           nodes & EVENT_NODES, edges, dot)
    render("graph-sfn", f"Terraform 依存関係図・Step Functions版（{arrow}）",
           nodes & SFN_NODES, edges, dot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
