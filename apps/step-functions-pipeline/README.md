# step-functions-pipeline — ワークフロー制御（Step Functions）

家計CSVパイプライン（`pipeline/`）の Step Functions 版。題材は同じ
「CSV検証 → 取り込み → 集計 → 通知」だが、**各プロセスの完了と次プロセスの
起動を誰が制御するか**が違う。

- イベント駆動版（`pipeline/`）: S3イベントが Lambda を起こし、Lambda が
  DynamoDB に書く。次に何が起きるかはイベント設定と各コードに分散している
- Step Functions 版（これ）: 状態機械の定義（ASL）が遷移の全体を持つ。
  Lambda は自分の仕事だけを知っていて、「次」は知らない

```
StartExecution（入力: run_id, threshold, files[]）
  → ProcessFiles（Map: ファイルごとに並列）
      ├ ValidateCsv ──CsvValidationError──┐
      └ ImportCsv ──Retry(TransientImportError, 指数バックオフ)
                  └─Catch(States.ALL)─────→ RecordFileFailure
  → Aggregate（成否と合計を集計）
  → CheckAnySuccess（Choice: 成功0件 → RecordRunFailure → PipelineFailed(Fail)）
  → CheckThreshold（Choice: 合計 > 閾値 → Notify / それ以外 → SkipNotify(Pass)）
```

## 動かし方

```bash
./apps/step-functions-pipeline/setup.sh
python apps/step-functions-pipeline/demo.py            # 全シナリオ
python apps/step-functions-pipeline/demo.py --scenario normal
```

demo は4シナリオを実行し、実行履歴（`GetExecutionHistory`）から
状態遷移を取り出して表示する。

| シナリオ | 入力 | 遷移の要点 | 結果 |
|---|---|---|---|
| normal | CSV 2ファイル、閾値30000 | Map並列 → Notify | SUCCEEDED、合計40600円、通知あり |
| small | 小さいCSV、閾値30000 | Choiceで SkipNotify | SUCCEEDED、合計1300円、通知なし |
| retry-catch | 一時失敗フラグ付き + 壊れたCSV | ImportCsvがRetryで成功、検証失敗はCatch→記録して継続 | SUCCEEDED、成功1・失敗1 |
| all-fail | 壊れたCSVのみ | 成功0件 → RecordRunFailure → Fail | FAILED（`AllFilesFailed`） |

サンプルCSVは `samples/` の架空データ。壊れたCSV（金額列なし）も含む。

## 状態機械の読みどころ（setup.py の ASL）

- **Map**: `ItemsPath: $.files` で配列の要素ごとに `ItemProcessor` を並列実行。
  `ItemSelector` で `run_id` を各イテレーションに配り、結果は
  `ResultPath: $.results` で元の入力に差し込まれる
- **Task（Lambda最適化統合）**: `Resource: arn:aws:states:::lambda:invoke`、
  `Payload.$: $` で状態入力をそのまま渡し、`OutputPath: $.Payload` で
  Lambdaの戻り値だけを次の状態入力にする
- **Retry**: エラー名で選別する。一時エラー（`TransientImportError`）だけ
  指数バックオフで最大3回。検証エラーは再試行しても直らないので Retry に入れない
- **Catch**: `ResultPath: $.error` でエラー情報を元の入力に差し込んで
  記録用Lambdaへ。1ファイルの失敗で全体を落とさず、集計で数える
- **Choice**: `NumericGreaterThanPath` で「合計 > 閾値」のように
  入力同士を比較できる。成功0件の判定も Choice
- **Pass / Fail**: 通知スキップは Pass で結果を差し込むだけ。
  全滅は Fail で実行自体を FAILED にする（監視・アラームの対象になる）

Lambda は `workers.py` 1ファイルに5ハンドラ
（validate / import / aggregate / notify / record_failure）。
取り込みの冪等キーはイベント駆動版と同じ
「日付#カテゴリ#ファイルキー#行番号」で、Retry や再実行で二重計上しない。

## イベント駆動版との対比

| 観点 | イベント駆動（pipeline/） | Step Functions（これ） |
|---|---|---|
| 流れはどこに書かれているか | S3イベント設定 + 各Lambdaのコードに分散。全体像は寄せ集めないと見えない | 状態機械の定義（ASL）1か所。図としても読める |
| 完了と次起動の制御 | イベント通知が次を起こす。誰も全体を待っていない | 状態機械が各Taskの完了を待って次へ遷移する |
| 失敗・再試行 | Lambda/SQSの再試行設定が部品ごとに散る。最終失敗はDLQ等で拾う | Retry/Catchを遷移として明示。エラー名で「再試行する失敗」と「記録して進む失敗」を分けられる |
| 可視性 | 「今どこまで進んだか」は各サービスのログを寄せ集める | 実行履歴がそのまま答え。どの状態で何が起きたか一元的に残る |
| 結合の強さ | 疎結合。購読者を増やしても発行側は無変更 | 状態機械が全ステップを知っている分、結合は強い。ステップ追加は定義の変更 |
| 向く用途 | 単発の反応、ファンアウト、部品の独立進化 | 順序・分岐・並列・失敗処理を含む業務フロー、長時間処理、人手承認待ち |

どちらが上という話ではなく、**流れに名前と責任者を持たせたいかどうか**の選択。
「CSVが置かれたら集計に反映」で十分ならイベント駆動が軽い。
「検証して、失敗したら記録して、全部失敗したらアラーム、閾値を超えたら通知」
まで含めて1つの業務として扱いたいなら、状態機械に寄せる価値がある。

## Flociでの制約

- Step Functions は Floci でそのまま動いた（ASL実行、Map、Choice、
  Retry、Catch、Fail、実行履歴まで代替実装なし。2027-01-01実測）
- **Wait状態の待ち時間は最大30秒に切り詰められる**（Flociの仕様。
  実AWSでは指定通りに眠る）。長い待機を含むフローはローカルで
  時間感覚が再現されない
- Retry は状態の再入場ではなく Task の再スケジュールとして履歴に残る
  （`TaskStateEntered` は1回、`TaskScheduled`/`TaskFailed` が試行ごとに増える）

## 実AWSでの注意

- 状態遷移ごとに課金される（Standardワークフロー）。細かすぎるステップ分割は
  コストとレイテンシに効く。短時間・高頻度なら Express ワークフローも検討
- 実行ロールには、呼び出すLambda・書き込むテーブルへの権限を明示する。
  FlociではIAM評価が緩いので、ローカルで通っても実AWSで権限エラーは起きる
- 入力・出力のペイロード上限は256KB。大きなデータはS3に置いてキーだけ渡す
  （このサンプルもCSV本体ではなく bucket/key を渡している）
- Map の同時実行数は `MaxConcurrency` で切れる。大量ファイルでは
  分散マップ（Distributed Map）が定石で、進捗管理と失敗アイテムの
  再実行をマネージドに任せられる
- 実行履歴は90日で消える。監査に要るなら CloudWatch Logs への
  ログ出力や EventBridge 経由の記録を別途用意する
- 人手承認待ちは `.waitForTaskToken` で表現できる（承認用Lambdaや
  メールリンクから `SendTaskSuccess` を呼ぶ形）
