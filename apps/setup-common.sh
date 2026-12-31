# 各アプリの setup.sh から source される共通処理。
# 前提: カレントがリポジトリルート、APP_DIR にアプリのディレクトリ名が入っている。
set -euo pipefail

echo "== Floci 起動 =="
docker compose up -d
for i in $(seq 1 30); do
  if curl -s -m 2 http://localhost:4566/_localstack/health >/dev/null 2>&1; then break; fi
  sleep 1
done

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
export PYTHONPATH="$PWD/apps${PYTHONPATH:+:$PYTHONPATH}"

python "apps/$APP_DIR/setup.py"
