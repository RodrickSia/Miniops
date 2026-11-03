"""S3 access (MinIO locally): run source bundles, build contexts and the DVC-compatible dataset store."""

from functools import lru_cache
from typing import BinaryIO

import boto3
from botocore.config import Config

from app.config import get_settings


class Storage:
    def __init__(self) -> None:
        s = get_settings()
        self.settings = s
        self.client = boto3.client(
            "s3",
            endpoint_url=s.s3_endpoint_url,
            region_name=s.s3_region,
            config=Config(
                signature_version="s3v4", s3={"addressing_style": "path" if s.s3_endpoint_url else "auto"}
            ),
        )

    # keys ------------------------------------------------------------------------------------
    @staticmethod
    def dvc_key(slug: str, md5: str) -> str:
        """DVC 3 remote layout: <remote>/files/md5/<first 2 chars>/<rest>."""
        return f"{slug}/dvc/files/md5/{md5[:2]}/{md5[2:]}"

    def dvc_remote(self, slug: str) -> str:
        return f"s3://{self.settings.s3_data_bucket}/{slug}/dvc"

    # operations ------------------------------------------------------------------------------
    def upload_fileobj(
        self, bucket: str, key: str, fileobj: BinaryIO, content_type: str | None = None
    ) -> None:
        extra = {"ContentType": content_type} if content_type else None
        self.client.upload_fileobj(fileobj, bucket, key, ExtraArgs=extra)

    def put_bytes(self, bucket: str, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=bucket, Key=key, Body=data)

    def exists(self, bucket: str, key: str) -> bool:
        try:
            self.client.head_object(Bucket=bucket, Key=key)
            return True
        except self.client.exceptions.ClientError:
            return False

    def read_head(self, bucket: str, key: str, max_bytes: int = 1_048_576) -> bytes:
        obj = self.client.get_object(Bucket=bucket, Key=key, Range=f"bytes=0-{max_bytes - 1}")
        return obj["Body"].read()

    def read_all(self, bucket: str, key: str) -> bytes:
        return self.client.get_object(Bucket=bucket, Key=key)["Body"].read()

    def presign_get(self, bucket: str, key: str, expires: int = 86_400, filename: str | None = None) -> str:
        params = {"Bucket": bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires)


_override: Storage | None = None


@lru_cache
def _default() -> Storage:
    return Storage()


def get_storage() -> Storage:
    return _override or _default()


def set_storage(storage: Storage | None) -> None:
    global _override
    _override = storage
