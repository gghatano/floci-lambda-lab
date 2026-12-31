#!/usr/bin/env bash
# 家計パイプラインのセットアップ（再実行可能・冪等）
#   S3(lab-uploads) -> Lambda(process-upload) -> DynamoDB(lab-expenses)
#   Lambda(dashboard) <- Function URL
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Floci 起動 =="
docker compose up -d
for i in $(seq 1 30); do
  if curl -s -m 2 http://localhost:4566/_localstack/health >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -s -m 5 http://localhost:4566/_localstack/health | head -c 120; echo

if [ ! -x .venv/bin/aws ]; then
  echo "== AWS CLI 用 venv 作成 =="
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv && uv pip install --python .venv/bin/python awscli boto3
  else
    python3 -m venv .venv && .venv/bin/pip install awscli boto3
  fi
fi
source .venv/bin/activate
export AWS_ENDPOINT_URL=http://localhost:4566
export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
export AWS_DEFAULT_REGION=ap-northeast-1

BUCKET=lab-uploads
TABLE=lab-expenses
ROLE=arn:aws:iam::000000000000:role/dummy

echo "== S3 バケット =="
aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null || aws s3 mb "s3://$BUCKET"

echo "== DynamoDB テーブル =="
if ! aws dynamodb describe-table --table-name "$TABLE" >/dev/null 2>&1; then
  aws dynamodb create-table --table-name "$TABLE" \
    --attribute-definitions AttributeName=pk,AttributeType=S AttributeName=sk,AttributeType=S \
    --key-schema AttributeName=pk,KeyType=HASH AttributeName=sk,KeyType=RANGE \
    --billing-mode PAY_PER_REQUEST >/dev/null
  aws dynamodb wait table-exists --table-name "$TABLE"
fi
echo "table: $TABLE"

deploy_lambda() {
  local name="$1" file="$2" handler="$3"
  (cd pipeline && zip -q -o "../${name}.zip" "$file")
  if aws lambda get-function --function-name "$name" >/dev/null 2>&1; then
    aws lambda update-function-code --function-name "$name" --zip-file "fileb://${name}.zip" >/dev/null
    aws lambda wait function-updated --function-name "$name" 2>/dev/null || sleep 2
    aws lambda update-function-configuration --function-name "$name" \
      --environment "Variables={TABLE_NAME=$TABLE}" --timeout 30 >/dev/null
  else
    aws lambda create-function --function-name "$name" \
      --runtime python3.14 --handler "$handler" --role "$ROLE" \
      --zip-file "fileb://${name}.zip" --timeout 30 \
      --environment "Variables={TABLE_NAME=$TABLE}" >/dev/null
  fi
  echo "lambda: $name"
}

echo "== Lambda デプロイ =="
deploy_lambda process-upload process_upload.py process_upload.lambda_handler
deploy_lambda dashboard dashboard.py dashboard.lambda_handler

echo "== S3 イベント通知 (uploads/*.csv -> process-upload) =="
FUNC_ARN=$(aws lambda get-function --function-name process-upload \
  --query 'Configuration.FunctionArn' --output text)
aws lambda add-permission --function-name process-upload \
  --statement-id s3-invoke --action lambda:InvokeFunction \
  --principal s3.amazonaws.com \
  --source-arn "arn:aws:s3:::$BUCKET" >/dev/null 2>&1 || true
cat > /tmp/notification.json <<EOF
{"LambdaFunctionConfigurations":[{
  "Id":"csv-upload",
  "LambdaFunctionArn":"$FUNC_ARN",
  "Events":["s3:ObjectCreated:*"],
  "Filter":{"Key":{"FilterRules":[
    {"Name":"prefix","Value":"uploads/"},
    {"Name":"suffix","Value":".csv"}
  ]}}
}]}
EOF
aws s3api put-bucket-notification-configuration --bucket "$BUCKET" \
  --notification-configuration file:///tmp/notification.json
echo "notification: s3://$BUCKET/uploads/*.csv -> process-upload"

echo "== ダッシュボード Function URL =="
if ! aws lambda get-function-url-config --function-name dashboard >/dev/null 2>&1; then
  aws lambda create-function-url-config --function-name dashboard --auth-type NONE >/dev/null || true
fi
aws lambda add-permission --function-name dashboard \
  --statement-id function-url-public --action lambda:InvokeFunctionUrl \
  --principal "*" --function-url-auth-type NONE >/dev/null 2>&1 || true
URL=$(aws lambda get-function-url-config --function-name dashboard \
  --query 'FunctionUrl' --output text 2>/dev/null || echo "(取得失敗)")
echo "Function URL: $URL"
echo "$URL" > pipeline/dashboard-url.txt

echo "== 完了 =="
echo "アップロード: aws s3 cp pipeline/samples/expenses-2026-11.csv s3://$BUCKET/uploads/"
echo "ダッシュボード: $URL"
