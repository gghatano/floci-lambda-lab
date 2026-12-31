"""漫画ブックマーク管理API（Function URL + DynamoDB CRUD）。

  POST   /bookmarks        {title, episode, memo} -> 201
  GET    /bookmarks        一覧
  GET    /bookmarks/{id}   1件取得（なければ404）
  PUT    /bookmarks/{id}   {episode, memo} 更新
  DELETE /bookmarks/{id}   削除
"""
import json
import os
import uuid
from datetime import datetime, timezone

import boto3


def _endpoint_kwargs():
    endpoint = os.environ.get("AWS_ENDPOINT_URL") or os.environ.get("LOCALSTACK_HOSTNAME")
    if not endpoint:
        return {}
    if not endpoint.startswith("http"):
        endpoint = f"http://{endpoint}:4566"
    return {"endpoint_url": endpoint}


def _table():
    name = os.environ.get("TABLE_NAME", "lab-bookmarks")
    return boto3.resource("dynamodb", **_endpoint_kwargs()).Table(name)


def _response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def lambda_handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/").rstrip("/") or "/"
    parts = [p for p in path.split("/") if p]
    table = _table()

    if parts == ["bookmarks"] and method == "POST":
        try:
            data = json.loads(event.get("body") or "{}")
        except json.JSONDecodeError:
            return _response(400, {"error": "invalid JSON"})
        title = str(data.get("title", "")).strip()
        if not title:
            return _response(400, {"error": "title is required"})
        item = {
            "pk": uuid.uuid4().hex[:8],
            "title": title,
            "episode": str(data.get("episode", "")),
            "memo": str(data.get("memo", "")),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        table.put_item(Item=item)
        return _response(201, item)

    if parts == ["bookmarks"] and method == "GET":
        items = table.scan().get("Items", [])
        items.sort(key=lambda x: x.get("updated_at", ""))
        return _response(200, {"items": items, "count": len(items)})

    if len(parts) == 2 and parts[0] == "bookmarks":
        bookmark_id = parts[1]
        found = table.get_item(Key={"pk": bookmark_id}).get("Item")
        if not found:
            return _response(404, {"error": "not found", "id": bookmark_id})
        if method == "GET":
            return _response(200, found)
        if method == "PUT":
            try:
                data = json.loads(event.get("body") or "{}")
            except json.JSONDecodeError:
                return _response(400, {"error": "invalid JSON"})
            for field in ("episode", "memo", "title"):
                if field in data:
                    found[field] = str(data[field])
            found["updated_at"] = datetime.now(timezone.utc).isoformat()
            table.put_item(Item=found)
            return _response(200, found)
        if method == "DELETE":
            table.delete_item(Key={"pk": bookmark_id})
            return _response(200, {"deleted": bookmark_id})

    return _response(404, {"error": "no such route", "method": method, "path": path})
