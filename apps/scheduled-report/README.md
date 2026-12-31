# scheduled-report — スケジュール実行

EventBridgeのスケジュールでLambdaを定期実行し、レポートをS3へ生成する典型パターン。
題材はゴルフスコア集計（サンプルデータ）。

```
EventBridge: lab-report-schedule（rate(1 minute)）
  → Lambda: scheduled-report
  → 入力 s3://lab-reports/input/scores.json を集計
  → 出力 s3://lab-reports/reports/latest.txt（+ タイムスタンプ付き）
```

## 動かし方

```bash
./apps/scheduled-report/setup.sh
python apps/scheduled-report/demo.py
# 発火を待ってレポートを表示し、確認後にルールを無効化する
```

学習用に `rate(1 minute)` にしてある。実運用では `rate(1 day)` や
`cron(0 0 * * ? *)` のような式にする。止める・再開する:

```bash
aws events disable-rule --name lab-report-schedule
aws events enable-rule --name lab-report-schedule
```

## 学びどころ

- サーバーを常駐させずに「定期バッチ」が書ける。cronの置き換え
- 入力・出力ともS3に置くと、実行履歴がオブジェクトとして残る
- `latest.txt`（固定キー）とタイムスタンプ付きの両方を書くと、参照と履歴を両立できる

## 実AWSでの注意

- EventBridgeスケジュールの最小間隔は1分。秒単位の定期実行はできない
- 実行時刻は厳密ではなく、数十秒ずれることがある。時刻依存の処理は冪等に
- 失敗時の再試行とDLQ（ターゲット側）を設定しないと、失敗が静かに消える
- Lambdaの実行ロールは対象バケットの読み書きだけに絞る
- 長時間バッチはLambdaの15分制限に当たる。その場合はStep FunctionsやECSを検討
