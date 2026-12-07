import importlib.util
import io
import json
import os
from decimal import Decimal

import pytest

ROOT = os.path.dirname(os.path.dirname(__file__))


def load(name, folder):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, folder, "handler.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


processor = load("processor_handler", "processor")
api = load("api_handler", "api")


@pytest.mark.parametrize(
    "key,ctype,expected",
    [
        ("abc/photo.JPG", "", "image"),
        ("abc/x", "image/png", "image"),
        ("abc/doc.pdf", "application/pdf", "pdf"),
        ("abc/notes.txt", "text/plain", "text"),
        ("abc/archive.zip", "application/zip", "unsupported"),
    ],
)
def test_classify(key, ctype, expected):
    assert processor.classify(key, ctype) == expected


def test_safe_filename():
    assert api.safe_filename("../../etc/pass wd.png") == "etc_pass_wd.png"
    assert api.safe_filename("") == "file"


def test_upload_url_rejects_bad_type():
    event = {"routeKey": "POST /upload-url", "body": json.dumps({"filename": "a.exe", "contentType": "application/x-msdownload"})}
    assert api.lambda_handler(event, None)["statusCode"] == 400


def test_upload_url_invalid_json():
    res = api.lambda_handler({"routeKey": "POST /upload-url", "body": "{bad"}, None)
    assert res["statusCode"] == 400


@pytest.mark.parametrize(
    "filename,ctype,expected_ctype",
    [
        ("README.md", "", "text/markdown"),
        ("data.csv", "application/octet-stream", "text/csv"),
        ("note.txt", "text/plain; charset=utf-8", "text/plain"),
    ],
)
def test_upload_url_infers_type_from_extension(monkeypatch, filename, ctype, expected_ctype):
    monkeypatch.setenv("UPLOAD_BUCKET", "test-bucket")
    event = {"routeKey": "POST /upload-url", "body": json.dumps({"filename": filename, "contentType": ctype})}
    res = api.lambda_handler(event, None)
    assert res["statusCode"] == 200
    body = json.loads(res["body"])
    assert body["contentType"] == expected_ctype
    assert "uploadUrl" in body


def test_upload_url_validates_file_size(monkeypatch):
    monkeypatch.setenv("UPLOAD_BUCKET", "test-bucket")
    for bad_size in (0, -5, True, api.MAX_UPLOAD_BYTES + 1):
        event = {
            "routeKey": "POST /upload-url",
            "body": json.dumps({"filename": "a.png", "contentType": "image/png", "fileSize": bad_size}),
        }
        assert api.lambda_handler(event, None)["statusCode"] == 400

    ok_event = {
        "routeKey": "POST /upload-url",
        "body": json.dumps({"filename": "a.png", "contentType": "image/png", "fileSize": 1024}),
    }
    assert api.lambda_handler(ok_event, None)["statusCode"] == 200


def test_upload_url_ok(monkeypatch):
    monkeypatch.setenv("UPLOAD_BUCKET", "test-bucket")
    event = {"routeKey": "POST /upload-url", "body": json.dumps({"filename": "a.png", "contentType": "image/png"})}
    res = api.lambda_handler(event, None)
    assert res["statusCode"] == 200
    assert "uploadUrl" in json.loads(res["body"])


def test_unknown_route():
    assert api.lambda_handler({"routeKey": "GET /nope"}, None)["statusCode"] == 404


def test_list_files_paginates_sorts_and_limits(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "files-table")
    monkeypatch.setenv("PROCESSED_BUCKET", "processed-bucket")

    pages = [
        {
            "Items": [{"id": "1/old.txt", "filename": "old.txt", "size": Decimal("12"), "processed_at": Decimal("100")}],
            "LastEvaluatedKey": {"id": "1/old.txt"},
        },
        {
            "Items": [
                {
                    "id": "2/new.png",
                    "filename": "new.png",
                    "size": Decimal("42"),
                    "processed_at": Decimal("200"),
                    "thumbnail_key": "thumbnails/2/new.png.jpg",
                }
            ],
        },
    ]

    class FakeTable:
        def scan(self, **kwargs):
            return pages[1] if "ExclusiveStartKey" in kwargs else pages[0]

    class FakeDDB:
        def Table(self, _name):
            return FakeTable()

    class FakeS3:
        def generate_presigned_url(self, op, Params, ExpiresIn):
            return f"https://example.com/{op}/{Params['Bucket']}/{Params['Key']}?ttl={ExpiresIn}"

    monkeypatch.setattr(api, "dynamodb", FakeDDB())
    monkeypatch.setattr(api, "s3", FakeS3())

    res = api.lambda_handler({"routeKey": "GET /files"}, None)
    assert res["statusCode"] == 200
    files = json.loads(res["body"])["files"]
    assert [f["id"] for f in files] == ["2/new.png", "1/old.txt"]
    assert files[0]["size"] == 42
    assert "thumbnails/2/new.png.jpg" in files[0]["thumbnail_url"]

    limited = api.lambda_handler({"routeKey": "GET /files", "queryStringParameters": {"limit": "1"}}, None)
    assert len(json.loads(limited["body"])["files"]) == 1


class _FakeS3:
    def __init__(self, objects=None, fail_get=False):
        self.objects = objects or {}
        self.put_calls = []
        self.fail_get = fail_get
        self.get_called = False

    def head_object(self, Bucket, Key):
        obj = self.objects[(Bucket, Key)]
        return {"ContentType": obj["content_type"], "ContentLength": obj["length"]}

    def get_object(self, Bucket, Key):
        self.get_called = True
        if self.fail_get:
            raise RuntimeError("boom")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)]["body"])}

    def put_object(self, **kwargs):
        self.put_calls.append(kwargs)


class _FakeTable:
    def __init__(self):
        self.items = []

    def put_item(self, Item):
        self.items.append(Item)


class _FakeDDB:
    def __init__(self, table):
        self.table = table

    def Table(self, _name):
        return self.table


def test_process_object_text(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "t")
    monkeypatch.setenv("PROCESSED_BUCKET", "proc")
    fake_s3 = _FakeS3({("up", "id1/hello.txt"): {"content_type": "text/plain", "length": 11, "body": b"hello world"}})
    table = _FakeTable()
    monkeypatch.setattr(processor, "s3", fake_s3)
    monkeypatch.setattr(processor, "dynamodb", _FakeDDB(table))

    item = processor.process_object("up", "id1/hello.txt")
    assert item["status"] == "processed"
    assert item["kind"] == "text"
    assert item["text_preview"] == "hello world"
    assert table.items == [item]


def test_process_object_image_and_pdf(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "t")
    monkeypatch.setenv("PROCESSED_BUCKET", "proc")
    fake_s3 = _FakeS3(
        {
            ("up", "id1/pic.png"): {"content_type": "image/png", "length": 4, "body": b"PNG!"},
            ("up", "id2/doc.pdf"): {"content_type": "application/pdf", "length": 4, "body": b"%PDF"},
        }
    )
    table = _FakeTable()
    monkeypatch.setattr(processor, "s3", fake_s3)
    monkeypatch.setattr(processor, "dynamodb", _FakeDDB(table))
    monkeypatch.setattr(processor, "make_thumbnail", lambda _data: b"THUMB")
    monkeypatch.setattr(processor, "extract_pdf_text", lambda _data: "extracted pdf")

    img_item = processor.process_object("up", "id1/pic.png")
    assert img_item["status"] == "processed"
    assert img_item["thumbnail_key"] == "thumbnails/id1/pic.png.jpg"
    assert fake_s3.put_calls[0]["Body"] == b"THUMB"

    pdf_item = processor.process_object("up", "id2/doc.pdf")
    assert pdf_item["status"] == "processed"
    assert pdf_item["text_preview"] == "extracted pdf"


def test_process_object_unsupported_oversized_and_error(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "t")
    monkeypatch.setenv("PROCESSED_BUCKET", "proc")
    table = _FakeTable()
    monkeypatch.setattr(processor, "dynamodb", _FakeDDB(table))

    s3_unsup = _FakeS3({("up", "id1/a.zip"): {"content_type": "application/zip", "length": 10, "body": b"x"}})
    monkeypatch.setattr(processor, "s3", s3_unsup)
    assert processor.process_object("up", "id1/a.zip")["status"] == "unsupported"
    assert not s3_unsup.get_called

    s3_big = _FakeS3(
        {("up", "id2/big.txt"): {"content_type": "text/plain", "length": processor.MAX_FILE_BYTES + 1, "body": b""}}
    )
    monkeypatch.setattr(processor, "s3", s3_big)
    big_item = processor.process_object("up", "id2/big.txt")
    assert big_item["status"] == "failed"
    assert not s3_big.get_called

    s3_err = _FakeS3({("up", "id3/err.txt"): {"content_type": "text/plain", "length": 5, "body": b"abcde"}}, fail_get=True)
    monkeypatch.setattr(processor, "s3", s3_err)
    err_item = processor.process_object("up", "id3/err.txt")
    assert err_item["status"] == "failed"
    assert "boom" in err_item["error"]


def test_processor_lambda_handler_decodes_s3_key(monkeypatch):
    seen = []
    monkeypatch.setattr(processor, "process_object", lambda b, k: seen.append((b, k)) or {"id": k})
    event = {"Records": [{"s3": {"bucket": {"name": "up"}, "object": {"key": "abc%2Fmy+notes.txt"}}}]}
    res = processor.lambda_handler(event, None)
    assert seen == [("up", "abc/my notes.txt")]
    assert res == {"processed": ["abc/my notes.txt"]}
