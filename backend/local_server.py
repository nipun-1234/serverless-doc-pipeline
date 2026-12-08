"""Local development server emulating API Gateway + S3 + Lambda + DynamoDB.

Run without AWS credentials to test the full React UI -> upload -> process -> list flow:
    python backend/local_server.py
"""
import importlib.util
import io
import json
import os
import sys
import threading
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
os.environ.setdefault("UPLOAD_BUCKET", "local-uploads")
os.environ.setdefault("PROCESSED_BUCKET", "local-processed")
os.environ.setdefault("TABLE_NAME", "local-files")

try:
    import boto3  # noqa: F401
except ModuleNotFoundError:
    _stub = types.ModuleType("boto3")
    _stub.client = lambda *_a, **_kw: None
    _stub.resource = lambda *_a, **_kw: None
    sys.modules["boto3"] = _stub

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(BACKEND_DIR)
DATA_DIR = os.path.join(REPO_ROOT, ".local_data")
HOST = os.environ.get("LOCAL_HOST", "127.0.0.1")
PORT = int(os.environ.get("LOCAL_PORT", "8000"))


def _load_handler(name, folder):
    path = os.path.join(BACKEND_DIR, folder, "handler.py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


api_mod = _load_handler("local_api_handler", "api")
processor_mod = _load_handler("local_processor_handler", "processor")


class _LocalStorage:
    def __init__(self, base_dir: str, base_url: str):
        self.base_dir = base_dir
        self.base_url = base_url
        self._lock = threading.Lock()
        os.makedirs(self._bucket_dir("local-uploads"), exist_ok=True)
        os.makedirs(self._bucket_dir("local-processed"), exist_ok=True)

    def _bucket_dir(self, bucket: str) -> str:
        return os.path.join(self.base_dir, bucket)

    def _object_path(self, bucket: str, key: str) -> str:
        safe_parts = [p for p in key.split("/") if p not in ("", ".", "..")]
        target = os.path.abspath(os.path.join(self._bucket_dir(bucket), *safe_parts))
        bucket_root = os.path.abspath(self._bucket_dir(bucket))
        if not target.startswith(bucket_root + os.sep):
            raise ValueError(f"Invalid key: {key}")
        return target

    def save(self, bucket: str, key: str, body: bytes, content_type: str):
        path = self._object_path(bucket, key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with self._lock:
            with open(path, "wb") as f:
                f.write(body)
            with open(path + ".meta.json", "w", encoding="utf-8") as f:
                json.dump({"ContentType": content_type, "ContentLength": len(body)}, f)

    def read(self, bucket: str, key: str) -> tuple[bytes, dict]:
        path = self._object_path(bucket, key)
        with self._lock:
            with open(path, "rb") as f:
                data = f.read()
            meta_path = path + ".meta.json"
            if os.path.exists(meta_path):
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
            else:
                meta = {"ContentType": "application/octet-stream", "ContentLength": len(data)}
        return data, meta

    def generate_presigned_url(self, operation: str, Params: dict, ExpiresIn: int = 300) -> str:
        bucket = Params["Bucket"]
        key = urllib.parse.quote(Params["Key"], safe="/")
        prefix = "uploads" if bucket == os.environ["UPLOAD_BUCKET"] else "processed"
        return f"{self.base_url}/s3/{prefix}/{key}"

    def head_object(self, Bucket: str, Key: str) -> dict:
        _, meta = self.read(Bucket, Key)
        return meta

    def get_object(self, Bucket: str, Key: str) -> dict:
        data, _ = self.read(Bucket, Key)
        return {"Body": io.BytesIO(data)}

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str = "application/octet-stream"):
        self.save(Bucket, Key, Body, ContentType)


class _LocalTable:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def _load(self) -> dict:
        if not os.path.exists(self.path):
            return {}
        with open(self.path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, records: dict):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2)

    def put_item(self, Item: dict):
        with self._lock:
            records = self._load()
            records[Item["id"]] = Item
            self._save(records)

    def scan(self, **_kwargs) -> dict:
        with self._lock:
            return {"Items": list(self._load().values())}


class _LocalDynamoDB:
    def __init__(self, table: _LocalTable):
        self._table = table

    def Table(self, _name: str) -> _LocalTable:
        return self._table


def configure_local_runtime(base_url: str):
    storage = _LocalStorage(DATA_DIR, base_url)
    table = _LocalTable(os.path.join(DATA_DIR, "files.json"))
    ddb = _LocalDynamoDB(table)

    api_mod.s3 = storage
    api_mod.dynamodb = ddb
    processor_mod.s3 = storage
    processor_mod.dynamodb = ddb

    orig_make_thumb = processor_mod.make_thumbnail
    orig_extract_pdf = processor_mod.extract_pdf_text

    def safe_thumb(data: bytes) -> bytes:
        try:
            return orig_make_thumb(data)
        except ModuleNotFoundError:
            return data

    def safe_pdf(data: bytes) -> str:
        try:
            return orig_extract_pdf(data)
        except ModuleNotFoundError:
            return "[Install pypdf in this Python environment to extract PDF text locally]"

    processor_mod.make_thumbnail = safe_thumb
    processor_mod.extract_pdf_text = safe_pdf
    return storage


def make_handler(storage: _LocalStorage):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, content_type: str = "application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self._send(204, b"")

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/files":
                params = dict(urllib.parse.parse_qsl(parsed.query))
                res = api_mod.lambda_handler(
                    {"routeKey": "GET /files", "queryStringParameters": params}, None
                )
                self._send(res["statusCode"], res["body"].encode("utf-8"))
                return

            if parsed.path.startswith("/s3/processed/"):
                key = urllib.parse.unquote(parsed.path[len("/s3/processed/"):])
                try:
                    data, meta = storage.read(os.environ["PROCESSED_BUCKET"], key)
                except FileNotFoundError:
                    self._send(404, b'{"error":"Not found"}')
                    return
                self._send(200, data, meta.get("ContentType", "application/octet-stream"))
                return

            self._send(404, b'{"error":"Not found"}')

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/upload-url":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                res = api_mod.lambda_handler({"routeKey": "POST /upload-url", "body": raw}, None)
                self._send(res["statusCode"], res["body"].encode("utf-8"))
                return
            self._send(404, b'{"error":"Not found"}')

        def do_PUT(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path.startswith("/s3/uploads/"):
                key = urllib.parse.unquote(parsed.path[len("/s3/uploads/"):])
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length)
                ctype = self.headers.get("Content-Type", "application/octet-stream")
                storage.save(os.environ["UPLOAD_BUCKET"], key, data, ctype)

                event = {
                    "Records": [
                        {
                            "s3": {
                                "bucket": {"name": os.environ["UPLOAD_BUCKET"]},
                                "object": {"key": urllib.parse.quote_plus(key)},
                            }
                        }
                    ]
                }
                threading.Thread(
                    target=processor_mod.lambda_handler, args=(event, None), daemon=True
                ).start()
                self._send(200, b"")
                return
            self._send(404, b'{"error":"Not found"}')

        def log_message(self, fmt, *args):
            print(f"[local-api] {self.address_string()} - {fmt % args}")

    return Handler


def main():
    base_url = f"http://{HOST}:{PORT}"
    storage = configure_local_runtime(base_url)
    server = ThreadingHTTPServer((HOST, PORT), make_handler(storage))
    print(f"Local mock backend listening on {base_url}")
    print(f"Data directory: {DATA_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down local mock backend.")
        server.server_close()


if __name__ == "__main__":
    main()
