# Terraform版パイプライン — 接続定義を1ファイルに集約する

第5節のイベント駆動パイプライン（`pipeline/setup.sh`）と同じ題材を、
Terraformで定義したもの。リソース名は `lab-tf-*` にして既存と衝突しない。
Lambdaのコードは `pipeline/` のものをそのまま再利用する。

```
S3 (lab-tf-uploads) --uploads/*.csv--> Lambda (lab-tf-process-upload)
                                           |
                                           v
                                    DynamoDB (lab-tf-expenses)
                                           ^
Function URL --> Lambda (lab-tf-dashboard) -+
```

## 使い方

前提: Flociが起動していること（リポジトリ直下で `docker compose up -d`）、
TerraformとGraphviz（`dot`）が入っていること。

```sh
cd terraform
terraform init
terraform plan    # 何が作られるか、差分を先に見る
terraform apply   # Floci (localhost:4566) に対して作成
terraform output  # bucket_name / table_name / dashboard_url

# 動作確認: CSVを置くと処理されてダッシュボードに反映される
aws --endpoint-url http://localhost:4566 s3 cp \
  ../pipeline/samples/expenses-2026-11.csv s3://lab-tf-uploads/uploads/
curl "$(terraform output -raw dashboard_url)?format=json"

terraform destroy # 後片付け（stateが残っていれば一括で消える）
```

AWS CLI側は `AWS_ACCESS_KEY_ID=test` / `AWS_SECRET_ACCESS_KEY=test` /
`AWS_DEFAULT_REGION=ap-northeast-1` を想定（Floci用のダミー）。

## 依存関係図（terraform graph）

```sh
python3 make_graph.py   # graph-raw.dot / graph.dot / graph.svg / graph.png
```

![Terraform依存関係図](graph.png)

`terraform graph` の辺は「依存する側 → 依存される側」。
データの流れの図ではなく、**作成順序と参照関係の図**である点に注意。
例えばS3バケットが右端に来るのは、通知・権限・ポリシーの全部から
参照される「土台」だからで、データの入口が右という意味ではない。

図から読み取れること:

- **接続の定義が部品として見える**: S3イベント通知
  （`aws_s3_bucket_notification`）と呼出権限
  （`aws_lambda_permission.s3_invoke`）が独立したノードになっていて、
  「通知 → 権限 → Lambda」という作成順序の鎖が読める。
  `depends_on` で明示した順序も辺として現れる。
- **推移的に冗長な辺は落とされている**: 通知はバケットとLambdaも
  参照しているが、権限経由で到達できるため辺は集約される。
  図は「最小の依存関係」であって、参照の全量ではない。
- **IAMが横断的に効いている**: ポリシーはバケット・テーブル・
  ロールの3つに依存し、Lambda2つはロールに依存する。
  権限まわりを変更すると影響範囲がここから見積もれる。
- **ダッシュボード側は入口が2部品**: Function URLと公開権限が
  別ノードで、「URLを作る」と「誰でも呼べるようにする」が
  別の操作だと分かる。

## setup.sh版との対比

| 観点 | setup.sh（CLI並べ） | Terraform |
|---|---|---|
| 書き方 | 手続き的（作る手順） | 宣言的（あるべき状態） |
| 再実行 | 冪等化を自分で書く（存在確認・分岐） | stateとの差分だけ適用 |
| 変更レビュー | スクリプトのdiff | `terraform plan` の差分（作る/変える/消す） |
| 接続定義の置き場所 | CLI呼び出しに分散 | `main.tf` 1ファイルに集約 |
| 後片付け | 個別に削除コマンド | `terraform destroy` |
| 可視化 | なし | `terraform graph` で依存関係図 |
| 弱み | 順序・失敗時の途中状態を自分で管理 | stateファイルの管理が要る。定義が文字列になる部分（Step FunctionsのASL等）は検証が弱い |

イベント定義が各マネージドサービスに散らばる問題は、IaCで
「定義の置き場所」を集約することで緩和される。ただし実行時の
流れ（今どこで止まっているか）はTerraformでは見えず、そこは
ログ・実行履歴（Step Functions版）の担当になる。

## 注意

- providerの `endpoints` とダミー認証情報はFloci用。実AWSでは外し、
  認証は通常の方法（プロファイル/IAMロール）を使う。
- `force_destroy = true` は学習用の後片付け優先。実AWSでは慎重に。
- AWS provider 5系は `python3.14` ランタイムを知らないため、
  providerは6系を指定している（実測: 5.100.0でplanが弾かれた）。
- stateファイル（`terraform.tfstate*`）と `.terraform/` は
  gitignore済み。共有するならリモートstate（S3+DynamoDBロック等）が定石。
