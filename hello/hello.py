import json
import os


def lambda_handler(event, context):
    name = event.get("name", "world") if isinstance(event, dict) else "world"
    result = {"message": f"hello, {name}"}

    # S3連携の入口確認: eventにbucketがあれば、そこへ結果を書く
    bucket = event.get("bucket") if isinstance(event, dict) else None
    if bucket:
        import boto3

        endpoint = os.environ.get("AWS_ENDPOINT_URL") or os.environ.get("LOCALSTACK_HOSTNAME")
        kwargs = {}
        if endpoint:
            if not endpoint.startswith("http"):
                endpoint = f"http://{endpoint}:4566"
            kwargs["endpoint_url"] = endpoint
        s3 = boto3.client("s3", **kwargs)
        key = event.get("key", "hello-result.json")
        s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(result).encode())
        result["s3"] = f"s3://{bucket}/{key}"

    return result
