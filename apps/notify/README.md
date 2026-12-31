# notify — 通知・連携（pub/sub）

SNSトピックへpublishし、購読したLambdaが受けてDynamoDBへログを蓄積する典型パターン。
題材は漫画新刊通知。

```
publish（新刊情報JSON）
  → SNS: lab-notifications
  → Lambda: notify-logger（購読）
  → DynamoDB: lab-notification-log（pk=MessageId）
```

## 動かし方

```bash
./apps/notify/setup.sh
python apps/notify/demo.py   # 2件publishしてログ蓄積を確認
```

## 学びどころ

- 発行側は購読側を知らない。購読者を増やしても発行側は無変更（疎結合）
- 同じトピックにメール・SQS・Lambda等を並行購読できる（ファンアウト）
- `MessageId` を主キーにすると、再配信されても上書きで冪等

## 実AWSでの注意

- SNS→Lambdaはat-least-once。再配信前提で冪等に書く
- 失敗時の再試行ポリシーと、購読側のDLQ（SQS）を設定しないと通知が消える
- メッセージサイズ上限（256KB）と、フィルタポリシーでの振り分けを検討する
- Lambdaの実行ロールは対象テーブルへの書き込みだけに絞る
