# floci-lambda-lab — Flociで学ぶAWS Lambda

ローカルAWSエミュレータ [Floci](https://floci.io/) で、課金なし・AWSアカウントなしで
Lambda / S3 / DynamoDB を触る学習環境。

📖 **解説サイト**: https://gghatano.github.io/floci-lambda-lab/
（Lambdaとは、Flociとは、環境構築、パイプライン解説、段階別ハンズオン Level 1〜5、つまずきポイント）

## 何ができるか

1. **hello関数** — 最初のLambda。invokeして挨拶を返し、S3への書き込みも確認できる
2. **家計パイプライン** — CSVをS3にアップロードすると自動で処理・蓄積・集計され、
   ダッシュボード（Function URL）に反映される
3. **サンプルアプリ集** — 典型パターン8種（下表）。各アプリにsetup/demo/README付き

```
CSVアップロード
  → S3: lab-uploads（uploads/*.csv のイベント通知）
  → Lambda: process-upload（CSVパース・検証、不正行はスキップ）
  → DynamoDB: lab-expenses（冪等な主キーで蓄積）
  → Lambda: dashboard（集計して自己完結HTMLを返す）
  → ブラウザ（Function URL）
```


## サンプルアプリ一覧

| アプリ | パターン | 題材 | 解説 |
|---|---|---|---|
| [hello](hello/) | 関数単体 | 挨拶 + S3書き込み | [第4節](https://gghatano.github.io/floci-lambda-lab/#hello) |
| [pipeline](pipeline/) | イベント駆動 + DB + ダッシュボード | 家計CSV集計 | [第5節](https://gghatano.github.io/floci-lambda-lab/#pipeline) |
| [apps/bookmark-api](apps/bookmark-api/) | API + DB CRUD | 漫画ブックマーク管理 | [6.1](https://gghatano.github.io/floci-lambda-lab/#app-bookmark) |
| [apps/job-queue](apps/job-queue/) | キュー非同期処理（SQS + DLQ） | テキスト集計ジョブ | [6.2](https://gghatano.github.io/floci-lambda-lab/#app-queue) |
| [apps/scheduled-report](apps/scheduled-report/) | スケジュール実行（EventBridge） | ゴルフスコア集計 | [6.3](https://gghatano.github.io/floci-lambda-lab/#app-scheduled) |
| [apps/notify](apps/notify/) | 通知・連携 pub/sub（SNS） | 漫画新刊通知 | [6.4](https://gghatano.github.io/floci-lambda-lab/#app-notify) |
| [apps/parallel-montecarlo](apps/parallel-montecarlo/) | 大量タスク並列処理（非同期invoke） | モンテカルロ試行の並列化 | [6.5](https://gghatano.github.io/floci-lambda-lab/#app-parallel) |
| [apps/step-functions-pipeline](apps/step-functions-pipeline/) | ワークフロー制御（Step Functions） | 家計CSVパイプラインの状態機械版 | [6.6](https://gghatano.github.io/floci-lambda-lab/#app-step-functions) |
| [terraform/](terraform/) | IaCで接続定義を集約（Terraform） | 家計CSVパイプラインのTerraform版 + graph依存関係図 | [6.7](https://gghatano.github.io/floci-lambda-lab/#app-terraform) |
| [terraform/step-functions.tf](terraform/step-functions.tf) | 状態機械もIaCで定義（Terraform + Step Functions） | 家計CSVパイプラインの状態機械版をTerraform化 + graph対比 | [6.8](https://gghatano.github.io/floci-lambda-lab/#app-terraform-sfn) |

各アプリは `./apps/<name>/setup.sh` でセットアップし、`python apps/<name>/demo.py` で動作確認できる。

## 前提

- Docker（Lambda実行にDockerソケットが必要）
- Python 3 + AWS CLI（venvに入れる。`uv` があれば簡単）
- `zip` コマンド

## 使い方

```bash
git clone https://github.com/gghatano/floci-lambda-lab.git
cd floci-lambda-lab

# AWS CLI用venv
uv venv .venv && uv pip install --python .venv/bin/python awscli boto3
# uvがない場合: python3 -m venv .venv && .venv/bin/pip install awscli boto3

# パイプライン一式をセットアップ（Floci起動〜リソース作成。再実行可・冪等）
./pipeline/setup.sh

source .venv/bin/activate
export AWS_ENDPOINT_URL=http://localhost:4566
export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
export AWS_DEFAULT_REGION=ap-northeast-1

# CSVアップロード（これだけで処理・蓄積・反映まで走る）
aws s3 cp pipeline/samples/expenses-2026-11.csv s3://lab-uploads/uploads/
aws s3 cp pipeline/samples/expenses-2026-12.csv s3://lab-uploads/uploads/

# ダッシュボード確認
curl "$(cat pipeline/dashboard-url.txt)?format=json"
# ブラウザでは pipeline/dashboard-url.txt のURLを開く
```

hello関数だけ試す場合は [解説サイトの第4節](https://gghatano.github.io/floci-lambda-lab/#hello) を参照。

停止は `docker compose down`。データは `./data` に残り、次回 `./pipeline/setup.sh` で再開できる。

## 構成

| パス | 内容 |
|---|---|
| `docker-compose.yml` | Floci（`floci/floci:latest`、port 4566、Docker socket、データ永続化） |
| `hello/hello.py` | サンプルLambda（挨拶 + S3書き込み） |
| `pipeline/setup.sh` | セットアップ（冪等） |
| `pipeline/process_upload.py` | 処理Lambda（CSV→DynamoDB） |
| `pipeline/dashboard.py` | ダッシュボードLambda（集計HTML / JSON） |
| `pipeline/samples/` | サンプルCSV 3個（架空の家計データ） |
| `apps/` | サンプルアプリ6種 + 共通セットアップ補助 |
| `docs/` | GitHub Pages用解説サイト |

## 動作確認記録（2026-12-31）

- 空の状態: 合計0円・0件
- `expenses-2026-11.csv` アップロード → 合計28,280円・10件
- `expenses-2026-12.csv` アップロード → 合計69,580円・20件
- 同じ11月分を再アップロード → 合計69,580円のまま（二重計上なし。主キーに
  ファイルキーと行番号を含む冪等設計）
- hello関数のinvoke・S3書き込み、再起動後のデータ保持も確認済み

## 注意

- 認証情報はダミー（test/test）。実AWSのキーをここに置かない。実AWSには一切接続しない。
- IAM権限評価は簡略化されている。ローカルで通っても実AWSで権限エラーは起きる。
- コールドスタートの感触・同時実行制限・クォータは再現されない。
  Flociは「APIの形と連携の流れを学ぶ」用途向け。
- pip版AWS CLI v1 + Flociでは invoke の payload はファイル渡し
  （`--payload fileb://payload.json`）が確実。
- Lambdaコンテナ内からFlociへの接続は、Flociが注入する環境変数
  （`AWS_ENDPOINT_URL` 等）を見てエンドポイントを決める実装になっている。
- サンプルCSVは架空のデータ。実データを置かないこと（ダッシュボードは認証なし）。

## サンプルアプリ動作確認記録（2026-12-31）

- bookmark-api: POST 201 → GET 200 → PUT 200 → titleなし400 → DELETE 200 → GET 404
- job-queue: 正常ジョブ2件を処理して結果をDynamoDBへ、不正ジョブ1件はDLQへ退避
- scheduled-report: `rate(1 minute)` で実際に発火し、レポート生成（4ラウンド、平均113.8、ベスト110）。確認後にルール無効化
- notify: 2件publishして通知ログ2件をDynamoDBへ蓄積
- parallel-montecarlo: 60タスク×20万試行（計1200万シーズン）を非同期invokeで
  ファンアウトし、実行環境24・最大同時実行24、直列換算69.6秒→処理ウィンドウ4.4秒
  （約15.9倍）。推定値0.5342は厳密値0.5340と一致。なおSQS経由ではFlociの
  ポーラーが直列処理したため、並列化は非同期invokeで実装
- step-functions-pipeline（2027-01-01）: Map並列取り込み→集計→Choice分岐
- terraform（2027-01-01）: Flociへapply（10リソース）→CSVアップロード→DynamoDB 10件・合計28,280円をダッシュボードJSONで確認。terraform graphをGraphvizで図化（12ノード・14辺）
- terraform + Step Functions（2027-01-01）: 状態機械版もTerraform化（12リソース追加、ASLはtemplatefileで分離）→正常系40,600円で通知・Retry/Catch・全滅Failを確認、再plan差分ゼロ。graphは全体21ノード＋イベント駆動版／Step Functions版の抽出図で対比
  （閾値超えで通知／以下でスキップ）、一時失敗のRetry、壊れたCSVのCatch→記録、
  成功0件でFail、の4シナリオを確認。Wait状態はFlociで最大30秒に切り詰められる
