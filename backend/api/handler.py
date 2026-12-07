"""HTTP API Lambda.

POST /upload-url  -> presigned S3 PUT url for the browser to upload directly
GET  /files       -> list processed files (with presigned thumbnail urls)
"""
import json
import os
import re
import uuid
from decimal import Decimal

import boto3

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")

ALLOWED_TYPES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "application/pdf", "text/plain", "text/markdown", "text/csv",
}
EXT_TO_TYPE = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "pdf": "application/pdf",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
}
MAX_FILENAME = 100
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_LIST_LIMIT = 50
URL_TTL = 300


def _json_default(o):
    if isinstance(o, Decimal):
        return int(o) if o % 1 == 0 else float(o)
    raise TypeError


def _response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=_json_default),
    }


def safe_filename(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name or "")[:MAX_FILENAME]
    return name.strip("._") or "file"


def resolve_content_type(filename: str, content_type: str) -> str:
    """Return normalized MIME type, falling back to extension when browsers omit it."""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype in ALLOWED_TYPES:
        return ctype
    if not ctype or ctype == "application/octet-stream":
        ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
        return EXT_TO_TYPE.get(ext, "")
    return ""


def create_upload_url(event):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return _response(400, {"error": "Invalid JSON"})

    filename = body.get("filename") or ""
    content_type = resolve_content_type(filename, body.get("contentType", ""))
    if content_type not in ALLOWED_TYPES:
        return _response(400, {"error": f"Unsupported type. Allowed: {sorted(ALLOWED_TYPES)}"})

    file_size = body.get("fileSize")
    if file_size is not None:
        if not isinstance(file_size, int) or isinstance(file_size, bool) or file_size <= 0 or file_size > MAX_UPLOAD_BYTES:
            return _response(400, {"error": f"File size must be between 1 byte and {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"})

    key = f"{uuid.uuid4().hex}/{safe_filename(filename)}"
    url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": os.environ["UPLOAD_BUCKET"],
            "Key": key,
            "ContentType": content_type,
        },
        ExpiresIn=URL_TTL,
    )
    return _response(200, {"uploadUrl": url, "key": key, "contentType": content_type})


def list_files(event):
    params = event.get("queryStringParameters") or {}
    try:
        limit = max(1, min(200, int(params.get("limit", DEFAULT_LIST_LIMIT))))
    except (TypeError, ValueError):
        limit = DEFAULT_LIST_LIMIT

    table = dynamodb.Table(os.environ["TABLE_NAME"])
    items, kwargs = [], {}
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    items.sort(key=lambda i: i.get("processed_at", 0), reverse=True)
    items = items[:limit]
    for item in items:
        if item.get("thumbnail_key"):
            item["thumbnail_url"] = s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": os.environ["PROCESSED_BUCKET"], "Key": item["thumbnail_key"]},
                ExpiresIn=URL_TTL,
            )
    return _response(200, {"files": items})


def lambda_handler(event, context):
    route = event.get("routeKey", "")
    if route == "POST /upload-url":
        return create_upload_url(event)
    if route == "GET /files":
        return list_files(event)
    return _response(404, {"error": "Not found"})


