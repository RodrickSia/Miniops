"""S3 access (MinIO locally): run source bundles, build contexts and the DVC-compatible dataset store."""

from functools import lru_cache
from typing import BinaryIO

import boto3
from botocore.config import Config

from app.config import get_settings


def _client(endpoint_url: str | None):
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=s.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path" if endpoint_url else "auto"}),
    )


class Storage:
    def __init__(self) -> None:
        s = get_settings()
        self.settings = s
        self.client = _client(s.s3_endpoint_url)
        # Presigning is local computation, so this client never has to reach its endpoint.
        self.public_client = _client(s.s3_public_endpoint_url) if s.s3_public_endpoint_url else self.client

    # keys ------------------------------------------------------------------------------------
    def project_folder(self, slug: str) -> str:
        """A project's top-level folder in the data bucket."""
        s = self.settings
        return f"{s.namespace_prefix}{slug}" if s.s3_namespace_folders else slug

    def dvc_key(self, slug: str, md5: str) -> str:
        """DVC 3 remote layout: <remote>/files/md5/<first 2 chars>/<rest>."""
        return f"{self.project_folder(slug)}/dvc/files/md5/{md5[:2]}/{md5[2:]}"

    def dvc_remote(self, slug: str) -> str:
        return f"s3://{self.settings.s3_data_bucket}/{self.project_folder(slug)}/dvc"

    # operations ------------------------------------------------------------------------------
    def upload_fileobj(
        self, bucket: str, key: str, fileobj: BinaryIO, content_type: str | None = None
    ) -> None:
        extra = {"ContentType": content_type} if content_type else None
        self.client.upload_fileobj(fileobj, bucket, key, ExtraArgs=extra)

    def put_bytes(self, bucket: str, key: str, data: bytes, content_type: str | None = None) -> None:
        extra = {"ContentType": content_type} if content_type else {}
        self.client.put_object(Bucket=bucket, Key=key, Body=data, **extra)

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

    def presign_get(
        self,
        bucket: str,
        key: str,
        expires: int = 86_400,
        filename: str | None = None,
        public: bool = False,
        content_type: str | None = None,
    ) -> str:
        """A time-limited download URL. public=True for URLs opened by browsers rather than runs."""
        params = {"Bucket": bucket, "Key": key}
        if content_type:
            params["ResponseContentType"] = content_type
        if filename:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        client = self.public_client if public else self.client
        return client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires)


_override: Storage | None = None


@lru_cache
def _default() -> Storage:
    return Storage()


def get_storage() -> Storage:
    return _override or _default()


def set_storage(storage: Storage | None) -> None:
    global _override
    _override = storage
