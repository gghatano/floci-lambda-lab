"""bookmark-api のセットアップ（再実行可能・冪等）。"""
import os

from common_setup import deploy_lambda, ensure_function_url, ensure_table

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = "lab-bookmarks"

ensure_table(TABLE)
deploy_lambda("bookmark-api", os.path.join(HERE, "app.py"), "app.lambda_handler",
              env={"TABLE_NAME": TABLE})
url = ensure_function_url("bookmark-api")
with open(os.path.join(HERE, "api-url.txt"), "w") as f:
    f.write(url + "\n")
print("demo: python apps/bookmark-api/demo.py")
