"""Private Cloudflare R2 (S3-compatible) client with presigned URL support."""

from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from backend.app.core.config import get_settings
from backend.app.core.exceptions import ServiceUnavailableError


@dataclass(frozen=True)
class StoredObjectInfo:
    """Metadata returned by HEAD checks against private object storage."""

    key: str
    size_bytes: int
    content_type: str | None = None
    etag: str | None = None


class ObjectStorageClient(Protocol):
    """Abstract private object storage interface (real R2 or fake test double)."""

    def generate_upload_url(
        self,
        object_key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> str: ...

    def generate_download_url(
        self,
        object_key: str,
        *,
        filename: str | None = None,
        expires_in: int,
    ) -> str: ...

    def head_object(self, object_key: str) -> StoredObjectInfo | None: ...

    def delete_object(self, object_key: str) -> None: ...

    def get_object_bytes(self, object_key: str) -> bytes: ...

    def put_object_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectInfo: ...


class R2Client:
    """Boto3 client configured for private Cloudflare R2 buckets."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
    ) -> None:
        import boto3
        from botocore.config import Config

        if not all((endpoint_url, bucket, access_key_id, secret_access_key)):
            raise ServiceUnavailableError(
                "Cloudflare R2 credentials are not configured.",
                error_code="storage_not_configured",
            )
        self.bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region,
            config=Config(signature_version="s3v4"),
        )

    def generate_upload_url(
        self,
        object_key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> str:
        return self._client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self.bucket,
                "Key": object_key,
                "ContentType": content_type,
            },
            ExpiresIn=expires_in,
        )

    def generate_download_url(
        self,
        object_key: str,
        *,
        filename: str | None = None,
        expires_in: int,
    ) -> str:
        params: dict[str, str] = {"Bucket": self.bucket, "Key": object_key}
        if filename:
            safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
            params["ResponseContentDisposition"] = f'inline; filename="{safe_name}"'
        return self._client.generate_presigned_url(
            ClientMethod="get_object",
            Params=params,
            ExpiresIn=expires_in,
        )

    def head_object(self, object_key: str) -> StoredObjectInfo | None:
        from botocore.exceptions import ClientError

        try:
            meta = self._client.head_object(Bucket=self.bucket, Key=object_key)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        etag = str(meta.get("ETag", "")).strip('"') or None
        return StoredObjectInfo(
            key=object_key,
            size_bytes=int(meta.get("ContentLength", 0)),
            content_type=meta.get("ContentType"),
            etag=etag,
        )

    def delete_object(self, object_key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=object_key)

    def get_object_bytes(self, object_key: str) -> bytes:
        resp = self._client.get_object(Bucket=self.bucket, Key=object_key)
        return resp["Body"].read()

    def put_object_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectInfo:
        resp = self._client.put_object(
            Bucket=self.bucket,
            Key=object_key,
            Body=data,
            ContentType=content_type,
        )
        etag = str(resp.get("ETag", "")).strip('"') or None
        return StoredObjectInfo(
            key=object_key,
            size_bytes=len(data),
            content_type=content_type,
            etag=etag,
        )

    def list_objects_prefix(self, prefix: str = "", *, max_keys: int = 10) -> list[str]:
        resp = self._client.list_objects_v2(
            Bucket=self.bucket,
            Prefix=prefix,
            MaxKeys=max_keys,
        )
        return [item["Key"] for item in resp.get("Contents", [])]


@lru_cache(maxsize=1)
def get_r2_client() -> ObjectStorageClient:
    """FastAPI dependency returning the configured singleton R2Client."""
    settings = get_settings()
    return R2Client(
        endpoint_url=settings.r2_endpoint,
        bucket=settings.r2_bucket,
        access_key_id=settings.r2_access_key_id,
        secret_access_key=settings.r2_secret_access_key,
        region=settings.r2_region,
    )
