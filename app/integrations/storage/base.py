"""StorageProvider abstraction with safe LocalStorage and S3-compatible adapter."""

from abc import ABC, abstractmethod
from pathlib import Path

from app.security.crypto import safe_join_path


class StorageProvider(ABC):
    @abstractmethod
    async def put_object(self, key: str, data: bytes, content_type: str) -> str: ...

    @abstractmethod
    async def get_object(self, key: str) -> bytes: ...

    @abstractmethod
    async def delete_object(self, key: str) -> None: ...

    @abstractmethod
    async def generate_signed_url(self, key: str, expires_seconds: int = 900) -> str | None: ...


class LocalStorageProvider(StorageProvider):
    def __init__(self, base_path: str) -> None:
        self.base_dir = Path(base_path)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    async def put_object(self, key: str, data: bytes, content_type: str) -> str:
        target = safe_join_path(self.base_dir, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    async def get_object(self, key: str) -> bytes:
        target = safe_join_path(self.base_dir, key)
        return target.read_bytes()

    async def delete_object(self, key: str) -> None:
        target = safe_join_path(self.base_dir, key)
        if target.exists():
            target.unlink()

    async def generate_signed_url(self, key: str, expires_seconds: int = 900) -> str | None:
        return None  # Local files are served through authenticated API endpoint.


class S3StorageProvider(StorageProvider):
    def __init__(
        self,
        bucket: str,
        region: str = "us-east-1",
        endpoint_url: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
    ) -> None:
        import boto3

        self.bucket = bucket
        self._client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key_id or None,
            aws_secret_access_key=secret_access_key or None,
        )

    async def put_object(self, key: str, data: bytes, content_type: str) -> str:
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        return key

    async def get_object(self, key: str) -> bytes:
        resp = self._client.get_object(Bucket=self.bucket, Key=key)
        return bytes(resp["Body"].read())

    async def delete_object(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)

    async def generate_signed_url(self, key: str, expires_seconds: int = 900) -> str | None:
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires_seconds,
            )
        )
