# 家計CSVパイプライン（Step Functions版）の Terraform 定義
#
#   StartExecution
#        |
#        v
#   状態機械 (lab-tf-sfn-expense-pipeline)
#     ProcessFiles (Map) -> ValidateCsv -> ImportCsv   (失敗は Catch)
#     Aggregate -> Choice (成功0件 -> Fail / 閾値超え -> Notify)
#        |  Lambda 5種 (workers.py の複数ハンドラを再利用)
#        v
#   S3 (lab-tf-sfn-uploads) / DynamoDB (lab-tf-sfn-expenses)
#
# イベント駆動版（main.tf）と同じ題材・同じ terraform/ 配下に置き、
# リソース名を lab-tf-sfn-* にして setup.sh 版（lab-sfn-*）とも
# イベント駆動版（lab-tf-*）とも衝突しないようにしている。
# Lambda のコードは apps/step-functions-pipeline/workers.py を再利用する。
#
# 状態機械の定義（ASL）は state-machine.json.tftpl に分け、
# templatefile() で Lambda の ARN を差し込む。ASL を .tf の中に
# 文字列として埋め込む書き方との違いは README / 解説 6.8 を参照。

locals {
  # workers.py のハンドラ一覧。キー -> Lambda 名の末尾とハンドラ名
  sfn_workers = {
    validate       = "validate_handler"
    import         = "import_handler"
    aggregate      = "aggregate_handler"
    notify         = "notify_handler"
    record_failure = "record_failure_handler"
  }
}

# --- ストレージ -------------------------------------------------------

resource "aws_s3_bucket" "sfn_uploads" {
  bucket        = "lab-tf-sfn-uploads"
  force_destroy = true # 学習用。実AWSでは慎重に
}

resource "aws_dynamodb_table" "sfn_expenses" {
  name         = "lab-tf-sfn-expenses"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"

  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
}

# --- IAM: Lambda 用 ----------------------------------------------------
# workers.py が実際に使う操作だけを許可する:
#   S3 GetObject（CSV読取）/ DynamoDB GetItem（Retryマーカー確認）・
#   PutItem・BatchWriteItem（取り込み・通知・失敗記録）/ ログ出力

resource "aws_iam_role" "sfn_lambda" {
  name = "lab-tf-sfn-lambda-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "sfn_lambda" {
  name = "lab-tf-sfn-lambda-policy"
  role = aws_iam_role.sfn_lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.sfn_uploads.arn}/*"
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:BatchWriteItem",
        ]
        Resource = aws_dynamodb_table.sfn_expenses.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:*:*:*"
      },
    ]
  })
}

# --- Lambda（workers.py を1つの zip にして5関数で共有） -----------------

data "archive_file" "sfn_workers" {
  type        = "zip"
  source_file = "${path.module}/../apps/step-functions-pipeline/workers.py"
  output_path = "${path.module}/build/sfn-workers.zip"
}

resource "aws_lambda_function" "sfn_worker" {
  for_each = local.sfn_workers

  function_name    = "lab-tf-sfn-${replace(each.key, "_", "-")}"
  runtime          = "python3.14"
  handler          = "workers.${each.value}"
  role             = aws_iam_role.sfn_lambda.arn
  filename         = data.archive_file.sfn_workers.output_path
  source_code_hash = data.archive_file.sfn_workers.output_base64sha256
  timeout          = 30

  environment {
    variables = {
      # workers.py が読むのは TABLE_NAME だけ（バケットは実行入力で渡る）
      TABLE_NAME = aws_dynamodb_table.sfn_expenses.name
    }
  }
}

# --- IAM: Step Functions 用 --------------------------------------------
# 状態機械が Lambda を呼ぶためのロール。イベント駆動版では
# aws_lambda_permission（呼ばれる側の許可）だったのに対し、こちらは
# 呼ぶ側（Step Functions）のロールに lambda:InvokeFunction を付ける。
# 対象を5関数の ARN に絞るので、このポリシーは Lambda 全体に依存する
# （graph では「ポリシー → Lambda 5種」の辺として現れる）。

resource "aws_iam_role" "sfn" {
  name = "lab-tf-sfn-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "states.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "sfn" {
  name = "lab-tf-sfn-policy"
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = [for f in aws_lambda_function.sfn_worker : f.arn]
    }]
  })
}

# --- 状態機械 -----------------------------------------------------------
# ASL 本体は state-machine.json.tftpl（setup.py 版と同じ遷移）。
# templatefile() の変数として Lambda ARN を渡すことで、
#   - ASL が JSON ファイルとして独立し、単体で読める・差分が見やすい
#   - ARN の参照が Terraform の依存関係として graph に現れる
# という2点が、.tf 内に文字列で埋め込む書き方との違い。
# ただし Terraform から見れば definition はただの文字列で、
# ASL の中身（状態名の綴り、遷移先の存在、JSONPath の正しさ）は
# plan では検証されない。間違いは apply 時（実AWS/Flociの検証）か
# 実行時に初めて分かる。

resource "aws_sfn_state_machine" "expense_pipeline" {
  name     = "lab-tf-sfn-expense-pipeline"
  role_arn = aws_iam_role.sfn.arn
  type     = "STANDARD"

  definition = templatefile("${path.module}/state-machine.json.tftpl", {
    validate_arn       = aws_lambda_function.sfn_worker["validate"].arn
    import_arn         = aws_lambda_function.sfn_worker["import"].arn
    aggregate_arn      = aws_lambda_function.sfn_worker["aggregate"].arn
    notify_arn         = aws_lambda_function.sfn_worker["notify"].arn
    record_failure_arn = aws_lambda_function.sfn_worker["record_failure"].arn
  })
}

# --- 出力 ---------------------------------------------------------------

output "sfn_bucket_name" {
  value = aws_s3_bucket.sfn_uploads.bucket
}

output "sfn_table_name" {
  value = aws_dynamodb_table.sfn_expenses.name
}

output "sfn_state_machine_arn" {
  value = aws_sfn_state_machine.expense_pipeline.arn
}

output "sfn_lambda_names" {
  value = { for k, f in aws_lambda_function.sfn_worker : k => f.function_name }
}
