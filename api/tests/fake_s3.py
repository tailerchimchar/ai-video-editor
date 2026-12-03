# ruff: noqa: N803 - the fakes mirror boto3 keyword names
"""An in-memory S3 for the stage and asset sync tests: keeps the bytes and
the metadata, so a push followed by a pull is a real round trip."""

from __future__ import annotations

import datetime
import io
import json
from pathlib import Path


def _missing(op: str):
    from botocore.exceptions import ClientError

    return ClientError({"Error": {"Code": "404"}}, op)


class MemS3:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], bytes] = {}
        self.meta: dict[tuple[str, str], dict] = {}
        self.buckets: set[str] = set()
        self.uploads: list[tuple[str, str]] = []
        self.deletes: list[tuple[str, str]] = []
        self.downloads: list[tuple[str, str]] = []

    def head_bucket(self, Bucket):
        if Bucket not in self.buckets:
            raise _missing("HeadBucket")
        return {}

    def create_bucket(self, Bucket):
        self.buckets.add(Bucket)

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.data:
            raise _missing("HeadObject")
        return {
            "ContentLength": len(self.data[(Bucket, Key)]),
            "Metadata": self.meta[(Bucket, Key)],
        }

    def get_paginator(self, name):
        data = self.data

        class P:
            def paginate(self, Bucket):
                yield {
                    "Contents": [
                        {"Key": k, "Size": len(v), "LastModified": datetime.datetime.now()}
                        for (b, k), v in data.items()
                        if b == Bucket
                    ]
                }

        return P()

    def upload_file(self, path, bucket, key, ExtraArgs=None, Config=None):
        if bucket not in self.buckets:
            raise _missing("PutObject")
        self.data[(bucket, key)] = Path(path).read_bytes()
        self.meta[(bucket, key)] = dict((ExtraArgs or {}).get("Metadata") or {})
        self.uploads.append((bucket, key))

    def download_file(self, bucket, key, dest, Config=None):
        if (bucket, key) not in self.data:
            raise _missing("GetObject")
        Path(dest).write_bytes(self.data[(bucket, key)])
        self.downloads.append((bucket, key))

    def put_object(self, Bucket, Key, Body, ContentType):
        if Bucket not in self.buckets:
            raise _missing("PutObject")
        self.data[(Bucket, Key)] = Body
        self.meta[(Bucket, Key)] = {}

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.data:
            from botocore.exceptions import ClientError

            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.data[(Bucket, Key)])}

    def delete_object(self, Bucket, Key):
        self.data.pop((Bucket, Key), None)
        self.meta.pop((Bucket, Key), None)
        self.deletes.append((Bucket, Key))

    def keys(self, bucket: str) -> list[str]:
        return sorted(k for b, k in self.data if b == bucket)

    def json(self, bucket: str, key: str) -> dict:
        return json.loads(self.data[(bucket, key)])


class MemRepo:
    """A data repo checkout stand-in: records commits, never runs git."""

    def __init__(self, root=None, **kw) -> None:
        self.calls: list = []
        self.paths: list[Path] = []

    def ensure_clean(self):
        self.calls.append("clean")

    def pull_ff(self):
        self.calls.append("pull")

    def fetch(self):
        self.calls.append("fetch")

    def behind(self):
        return 0

    def commit_push(self, paths, message):
        self.calls.append(("commit", message))
        self.paths = list(paths)
        return "abc1234"
