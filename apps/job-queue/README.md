# job-queue — キュー非同期処理

SQSにジョブを投入し、Lambdaが非同期に処理して結果をDynamoDBへ書く典型パターン。
題材はテキスト集計ジョブ（文字数・行数・頻出語）。

```
ジョブ投入（send_message）
  → SQS: lab-jobs ──失敗を繰り返す──→ DLQ: lab-jobs-dlq
  → Lambda: job-worker（イベントソースマッピング、BatchSize=1）
  → DynamoDB: lab-job-results（pk=job_id）
```

## 動かし方

```bash
./apps/job-queue/setup.sh
python apps/job-queue/demo.py   # 正常2件 + 不正1件（DLQ行き）を確認
```

## 学びどころ

- 投入側は結果を待たない。処理が遅くても投入側は詰まらない（負荷の平準化）
- LambdaはSQSをポーリングして起動する。失敗すると可視性タイムアウト後に再配信される
- `maxReceiveCount` 回失敗したメッセージはDLQへ退避され、後から調査・再投入できる
- 結果は `job_id` を主キーに書くので、再処理されても上書きで冪等

## 実AWSでの注意

- 可視性タイムアウトはLambdaのタイムアウトより長く取る（目安は6倍以上）
- バッチ処理では部分失敗（`ReportBatchItemFailures`）を使わないと、1件の失敗で
  バッチ全体が再処理される
- DLQの滞留をアラームで検知する。放置すると失敗ジョブが埋もれる
- 順序保証が要るならFIFOキュー。標準キューは順序も重複も保証しない
- Lambdaの実行ロールにはSQS受信・削除とDynamoDB書き込みの権限が要る
