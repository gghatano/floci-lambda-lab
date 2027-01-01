# 家計CSVパイプライン（イベント駆動版）の Terraform 定義
#
#   S3 (lab-tf-uploads) --uploads/*.csv--> Lambda (lab-tf-process-upload)
#                                              |
#                                              v
#                                       DynamoDB (lab-tf-expenses)
#                                              ^
#   Function URL --> Lambda (lab-tf-dashboard) -+
#
# 接続の定義（S3イベント通知・Lambda権限・Function URL）が
# この1ファイルに集まるのがポイント。setup.sh 版（pipeline/）と
# 題材を揃え、リソース名だけ lab-tf-* にして衝突を避けている。
# Lambda のコードは pipeline/ のものをそのまま再利用する。

terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.0"
    }
  }
}

variable "floci_endpoint" {
  description = "Floci のエンドポイント。実AWSでは provider の endpoints ごと外す"
  type        = string
  default     = "http://localhost:4566"
}

provider "aws" {
  region                      = "ap-northeast-1"
  access_key                  = "test" # Floci 用のダミー。実AWSでは使わない
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true

  endpoints {
    s3       = var.floci_endpoint
    lambda   = var.floci_endpoint
    dynamodb = var.floci_endpoint
    iam      = var.floci_endpoint
    sts      = var.floci_endpoint
    sfn      = var.floci_endpoint
  }
}

# --- ストレージ -------------------------------------------------------

resource "aws_s3_bucket" "uploads" {
  bucket        = "lab-tf-uploads"
  force_destroy = true # 学習用。実AWSでは慎重に
}

resource "aws_dynamodb_table" "expenses" {
  name         = "lab-tf-expenses"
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

# --- IAM --------------------------------------------------------------

resource "aws_iam_role" "lambda" {
  name = "lab-tf-lambda-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "lambda" {
  name = "lab-tf-lambda-policy"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/*"
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:PutItem",
          "dynamodb:BatchWriteItem",
          "dynamodb:Query",
        ]
        Resource = aws_dynamodb_table.expenses.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:*:*:*"
      },
    ]
  })
}

# --- Lambda -----------------------------------------------------------

data "archive_file" "process_upload" {
  type        = "zip"
  source_file = "${path.module}/../pipeline/process_upload.py"
  output_path = "${path.module}/build/process-upload.zip"
}

data "archive_file" "dashboard" {
  type        = "zip"
  source_file = "${path.module}/../pipeline/dashboard.py"
  output_path = "${path.module}/build/dashboard.zip"
}

resource "aws_lambda_function" "process_upload" {
  function_name    = "lab-tf-process-upload"
  runtime          = "python3.14"
  handler          = "process_upload.lambda_handler"
  role             = aws_iam_role.lambda.arn
  filename         = data.archive_file.process_upload.output_path
  source_code_hash = data.archive_file.process_upload.output_base64sha256
  timeout          = 30

  environment {
    variables = {
      TABLE_NAME = aws_dynamodb_table.expenses.name
    }
  }
}

resource "aws_lambda_function" "dashboard" {
  function_name    = "lab-tf-dashboard"
  runtime          = "python3.14"
  handler          = "dashboard.lambda_handler"
  role             = aws_iam_role.lambda.arn
  filename         = data.archive_file.dashboard.output_path
  source_code_hash = data.archive_file.dashboard.output_base64sha256
  timeout          = 30

  environment {
    variables = {
      TABLE_NAME = aws_dynamodb_table.expenses.name
    }
  }
}

# --- 接続の定義（ここがイベント駆動の要） ------------------------------

# S3 が Lambda を呼んでよい、という権限
resource "aws_lambda_permission" "s3_invoke" {
  statement_id  = "s3-invoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.process_upload.function_name
  principal     = "s3.amazonaws.com"
  source_arn    = aws_s3_bucket.uploads.arn
}

# uploads/*.csv が置かれたら process-upload を起動する、という通知設定
resource "aws_s3_bucket_notification" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.process_upload.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "uploads/"
    filter_suffix       = ".csv"
  }

  # 権限が先に無いと通知設定が弾かれる。この depends_on も
  # graph の辺として現れる
  depends_on = [aws_lambda_permission.s3_invoke]
}

# ダッシュボードの公開入口
resource "aws_lambda_function_url" "dashboard" {
  function_name      = aws_lambda_function.dashboard.function_name
  authorization_type = "NONE"
}

resource "aws_lambda_permission" "function_url_public" {
  statement_id           = "function-url-public"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.dashboard.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

# --- 出力 -------------------------------------------------------------

output "bucket_name" {
  value = aws_s3_bucket.uploads.bucket
}

output "table_name" {
  value = aws_dynamodb_table.expenses.name
}

output "dashboard_url" {
  value = aws_lambda_function_url.dashboard.function_url
}
