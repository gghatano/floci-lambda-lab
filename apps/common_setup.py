"""サンプルアプリ共通のセットアップ補助（Floci向け、冪等）。"""
import io
import os
import zipfile

import boto3
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localhost:4566")
REGION = os.environ.get("AWS_DEFAULT_REGION", "ap-northeast-1")
ROLE = "arn:aws:iam::000000000000:role/dummy"


def client(name):
    return boto3.client(name, endpoint_url=ENDPOINT, region_name=REGION,
                        aws_access_key_id="test", aws_secret_access_key="test")


def resource(name):
    return boto3.resource(name, endpoint_url=ENDPOINT, region_name=REGION,
                          aws_access_key_id="test", aws_secret_access_key="test")


def ensure_table(table_name, key="pk"):
    ddb = client("dynamodb")
    try:
        ddb.describe_table(TableName=table_name)
    except ClientError:
        ddb.create_table(
            TableName=table_name,
            AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}],
            KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.get_waiter("table_exists").wait(TableName=table_name)
    print(f"table: {table_name}")


def ensure_bucket(bucket):
    s3 = client("s3")
    try:
        s3.head_bucket(Bucket=bucket)
    except ClientError:
        s3.create_bucket(
            Bucket=bucket,
            CreateBucketConfiguration={"LocationConstraint": REGION})
    print(f"bucket: {bucket}")


def deploy_lambda(name, source_path, handler, env=None, timeout=30, memory=None):
    lam = client("lambda")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(source_path, arcname=os.path.basename(source_path))
    code = buf.getvalue()
    config = {
        "Runtime": "python3.14",
        "Handler": handler,
        "Role": ROLE,
        "Timeout": timeout,
        "Environment": {"Variables": env or {}},
    }
    if memory:
        # 実AWSではメモリに比例してCPUも増える。計算系はここで速くできる
        config["MemorySize"] = memory
    try:
        lam.get_function(FunctionName=name)
        lam.update_function_code(FunctionName=name, ZipFile=code)
        try:
            lam.get_waiter("function_updated").wait(FunctionName=name)
        except Exception:
            pass
        lam.update_function_configuration(FunctionName=name, **config)
    except ClientError:
        lam.create_function(FunctionName=name, Code={"ZipFile": code}, **config)
    arn = lam.get_function(FunctionName=name)["Configuration"]["FunctionArn"]
    print(f"lambda: {name}")
    return arn


def ensure_function_url(name):
    lam = client("lambda")
    try:
        url = lam.get_function_url_config(FunctionName=name)["FunctionUrl"]
    except ClientError:
        url = lam.create_function_url_config(
            FunctionName=name, AuthType="NONE")["FunctionUrl"]
    try:
        lam.add_permission(
            FunctionName=name, StatementId="function-url-public",
            Action="lambda:InvokeFunctionUrl", Principal="*",
            FunctionUrlAuthType="NONE")
    except ClientError:
        pass
    print(f"function url: {url}")
    return url


def add_permission(name, statement_id, principal, source_arn=None):
    lam = client("lambda")
    kwargs = dict(FunctionName=name, StatementId=statement_id,
                  Action="lambda:InvokeFunction", Principal=principal)
    if source_arn:
        kwargs["SourceArn"] = source_arn
    try:
        lam.add_permission(**kwargs)
    except ClientError:
        pass
