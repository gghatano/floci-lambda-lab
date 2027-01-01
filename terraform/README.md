# Terraform版パイプライン — 接続定義を1ファイルに集約する

家計CSVパイプラインの2つの実装を、どちらもTerraformで定義したもの。

- **イベント駆動版**（`main.tf`）: 第5節のパイプライン（`pipeline/setup.sh`）と同じ題材。
  リソース名は `lab-tf-*`、Lambdaのコードは `pipeline/` のものを再利用。
- **Step Functions版**（`step-functions.tf` + `state-machine.json.tftpl`）:
  6.6節の状態機械版（`apps/step-functions-pipeline/setup.py`）と同じ題材。
  リソース名は `lab-tf-sfn-*`、Lambdaのコードは
  `apps/step-functions-pipeline/workers.py` を再利用。

どちらも既存の setup.sh / setup.py 版とは名前が衝突せず、並行して存在できる。

```
イベント駆動版:
S3 (lab-tf-uploads) --uploads/*.csv--> Lambda (lab-tf-process-upload)
                                           |
                                           v
                                    DynamoDB (lab-tf-expenses)
                                           ^
Function URL --> Lambda (lab-tf-dashboard) -+

Step Functions版:
StartExecution --> 状態機械 (lab-tf-sfn-expense-pipeline)
                     Map: ValidateCsv -> ImportCsv（失敗はCatch、Retryあり）
                     Aggregate -> Choice（成功0件->Fail / 閾値超え->Notify）
                     Lambda 5関数 (lab-tf-sfn-*) / S3 / DynamoDB
```

## 使い方

前提: Flociが起動していること（リポジトリ直下で `docker compose up -d`）、
TerraformとGraphviz（`dot`）が入っていること。

```sh
cd terraform
terraform init
terraform plan    # 何が作られるか、差分を先に見る
terraform apply   # Floci (localhost:4566) に対して作成（両パイプライン分）
terraform output  # bucket_name / table_name / dashboard_url /
                  # sfn_bucket_name / sfn_table_name / sfn_state_machine_arn

# イベント駆動版の動作確認: CSVを置くと処理されてダッシュボードに反映される
aws --endpoint-url http://localhost:4566 s3 cp \
  ../pipeline/samples/expenses-2026-11.csv s3://lab-tf-uploads/uploads/
curl "$(terraform output -raw dashboard_url)?format=json"

# Step Functions版の動作確認: 正常系・分岐・Retry/Catch・全滅Fail
python3 demo_sfn.py

terraform destroy # 後片付け（stateが残っていれば一括で消える）
```

AWS CLI側は `AWS_ACCESS_KEY_ID=test` / `AWS_SECRET_ACCESS_KEY=test` /
`AWS_DEFAULT_REGION=ap-northeast-1` を想定（Floci用のダミー）。
`demo_sfn.py` は状態機械ARNとバケット名を `terraform output` から取り、
サンプルCSVは `apps/step-functions-pipeline/samples/` のものを
`lab-tf-sfn-uploads` に置いて実行する（期待値は setup.py 版 demo と同じ:
正常系 合計40,600円で通知、閾値以下 1,300円でスキップ、
Retry+Catchで成功1件・失敗1件・合計18,400円、全滅で `AllFilesFailed`）。

## ASLを templatefile() で分ける理由

状態機械の定義（ASL）は `.tf` の中に文字列で埋め込まず、
`state-machine.json.tftpl` という別ファイルに置き、
`templatefile()` で Lambda の ARN を差し込んでいる。

```hcl
definition = templatefile("${path.module}/state-machine.json.tftpl", {
  validate_arn = aws_lambda_function.sfn_worker["validate"].arn
  # ...
})
```

- **ASLがJSONファイルとして独立する**: 遷移の全体を単体で読めるし、
  ASLだけの変更はJSONの差分としてレビューできる。setup.py 版が
  Pythonの辞書としてASLを組み立てていたのと対になる形。
- **ARNの参照が依存関係になる**: `templatefile()` の引数で渡した
  Lambda ARN は Terraform の参照として扱われるので、
  「状態機械 → Lambda」という辺が graph に現れ、作成順序も保証される。
  ARNを文字列で直書きすると、この依存はTerraformから見えなくなる。

ただし弱みもはっきりしている。**Terraformから見ると `definition` は
ただの文字列**で、ASLの中身は plan では検証されない。状態名の綴り、
遷移先（`Next`）の存在、JSONPath の正しさ、Lambda名の対応——
どれも間違っていても plan は通ってしまい、apply時
（AWS/Floci側のASL検証）か実行時に初めて分かる。
`terraform validate` が見るのは HCL の構文と参照の整合まで。
「定義を集約できる」ことと「定義の中身まで型検査される」ことは別、
というのがこの構成の学びどころ。

## 依存関係図（terraform graph）

```sh
python3 make_graph.py
# graph.*       全体（両パイプライン、クラスタで区別）
# graph-event.* イベント駆動版だけ / graph-sfn.* Step Functions版だけ
```

![Terraform依存関係図・イベント駆動版](graph-event.png)

![Terraform依存関係図・Step Functions版](graph-sfn.png)

`terraform graph` の辺は「依存する側 → 依存される側」。
データの流れの図ではなく、**作成順序と参照関係の図**である点に注意。
例えばS3バケットが右端に来るのは、通知・権限・ポリシーの全部から
参照される「土台」だからで、データの入口が右という意味ではない。

2つの図を並べると読み取れること:

- **左端（誰からも依存されない起点）が違う**: イベント駆動版は
  S3イベント通知・呼出権限・Function URLといった接続の部品が
  左端に複数並ぶ。Step Functions版は状態機械が左端の主役で、
  「遷移の定義を持つ部品が1つ」という構造がそのまま図に出る。
  状態機械は図の中心ではなく起点に来る——依存される側ではなく、
  LambdaとIAMロールに依存する側だから。
- **接続の定義が部品として見える（イベント駆動版）**: S3イベント通知
  （`aws_s3_bucket_notification`）と呼出権限
  （`aws_lambda_permission.s3_invoke`）が独立したノードになっていて、
  「通知 → 権限 → Lambda」という作成順序の鎖が読める。
  `depends_on` で明示した順序も辺として現れる。
- **権限の向きが逆（Step Functions版）**: イベント駆動版は
  「呼ばれる側」のLambdaに `aws_lambda_permission` を付けるのに対し、
  Step Functions版は「呼ぶ側」のロールに `lambda:InvokeFunction`
  ポリシーを付ける。図ではポリシー → Lambda 5関数の辺になる。
- **状態機械はポリシーに依存していない**: 状態機械の辺は
  Lambda（templatefile経由のARN参照）とIAMロールへの2本だけで、
  呼出ポリシーへの辺はない。つまり作成順序上、ポリシーが付く前に
  状態機械ができてもTerraformは気にしない（apply完了後に実行する分には
  問題ないが、順序を保証したいなら `depends_on` が要る、と図から分かる）。
- **for_eachは1ノードに集約される**: Lambda 5関数は
  `aws_lambda_function.sfn_worker` の1ノードとして描かれる。
  図はリソース定義の単位であって、実物の個数ではない。
- **推移的に冗長な辺は落とされている**: 通知はバケットとLambdaも
  参照しているが、権限経由で到達できるため辺は集約される。
  図は「最小の依存関係」であって、参照の全量ではない。
- **IAMが横断的に効いている**: ポリシーはバケット・テーブル・
  ロールに依存し、Lambdaはロールに依存する。
  権限まわりを変更すると影響範囲がここから見積もれる。

## setup.sh / setup.py 版との対比

| 観点 | setup.sh / setup.py（CLI・SDK並べ） | Terraform |
|---|---|---|
| 書き方 | 手続き的（作る手順） | 宣言的（あるべき状態） |
| 再実行 | 冪等化を自分で書く（存在確認・分岐） | stateとの差分だけ適用 |
| 変更レビュー | スクリプトのdiff | `terraform plan` の差分（作る/変える/消す） |
| 接続定義の置き場所 | CLI呼び出しに分散 | `.tf` に集約（ASLは templatefile で別ファイル） |
| 後片付け | 個別に削除コマンド | `terraform destroy` |
| 可視化 | なし | `terraform graph` で依存関係図 |
| 弱み | 順序・失敗時の途中状態を自分で管理 | stateファイルの管理が要る。定義が文字列になる部分（ASL等）は検証が弱い |

イベント定義が各マネージドサービスに散らばる問題は、IaCで
「定義の置き場所」を集約することで緩和される。ただし実行時の
流れ（今どこで止まっているか）はTerraformでは見えず、そこは
ログ・実行履歴（Step Functions版）の担当になる。

## 注意

- providerの `endpoints`（s3 / lambda / dynamodb / iam / sts / sfn）と
  ダミー認証情報はFloci用。実AWSでは外し、
  認証は通常の方法（プロファイル/IAMロール）を使う。
- `force_destroy = true` は学習用の後片付け優先。実AWSでは慎重に。
- AWS provider 5系は `python3.14` ランタイムを知らないため、
  providerは6系を指定している（実測: 5.100.0でplanが弾かれた）。
- stateファイル（`terraform.tfstate*`）と `.terraform/`、`tfplan`、
  `build/` は gitignore済み。共有するならリモートstate
  （S3+DynamoDBロック等）が定石。
