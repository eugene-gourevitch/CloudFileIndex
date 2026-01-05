"""iDrive integration service using S3-compatible API."""

from typing import Optional, Dict, Any, List, Tuple
import boto3
from botocore.config import Config

from ...core.config import get_settings

settings = get_settings()


class IDriveService:
    """Service for iDrive operations via S3-compatible API."""

    def __init__(
        self,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        endpoint: Optional[str] = None
    ):
        self.access_key = access_key or settings.idrive_access_key
        self.secret_key = secret_key or settings.idrive_secret_key
        self.endpoint = endpoint or settings.idrive_endpoint

        self._client = None

    @property
    def is_configured(self) -> bool:
        return bool(self.access_key and self.secret_key and self.endpoint)

    @property
    def client(self):
        """Get S3 client."""
        if self._client is None and self.is_configured:
            self._client = boto3.client(
                's3',
                endpoint_url=self.endpoint,
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                config=Config(signature_version='s3v4')
            )
        return self._client

    def list_buckets(self) -> List[Dict[str, Any]]:
        """List all buckets."""
        if not self.client:
            return []

        response = self.client.list_buckets()
        return [
            {
                "name": bucket["Name"],
                "created_at": bucket.get("CreationDate")
            }
            for bucket in response.get("Buckets", [])
        ]

    def list_files(
        self,
        bucket: str,
        prefix: str = "",
        continuation_token: Optional[str] = None,
        max_keys: int = 1000
    ) -> Tuple[List[Dict], Optional[str]]:
        """List files in a bucket."""
        if not self.client:
            return [], None

        params = {
            "Bucket": bucket,
            "MaxKeys": max_keys,
        }

        if prefix:
            params["Prefix"] = prefix

        if continuation_token:
            params["ContinuationToken"] = continuation_token

        response = self.client.list_objects_v2(**params)

        files = []
        for obj in response.get("Contents", []):
            files.append({
                "key": obj["Key"],
                "size": obj["Size"],
                "modified_at": obj.get("LastModified"),
                "etag": obj.get("ETag", "").strip('"'),
                "storage_class": obj.get("StorageClass"),
            })

        next_token = response.get("NextContinuationToken") if response.get("IsTruncated") else None

        return files, next_token

    def list_all_files(
        self,
        bucket: str,
        prefix: str = ""
    ) -> List[Dict]:
        """List all files in a bucket (handles pagination)."""
        files = []
        continuation_token = None

        while True:
            batch, continuation_token = self.list_files(
                bucket, prefix, continuation_token
            )
            files.extend(batch)

            if not continuation_token:
                break

        return files

    def get_file_content(
        self,
        bucket: str,
        key: str,
        max_size: int = 10 * 1024 * 1024
    ) -> Optional[bytes]:
        """Download file content."""
        if not self.client:
            return None

        try:
            # Get file metadata first
            response = self.client.head_object(Bucket=bucket, Key=key)
            size = response.get("ContentLength", 0)

            if size > max_size:
                return None

            # Download content
            response = self.client.get_object(Bucket=bucket, Key=key)
            return response["Body"].read()

        except Exception:
            return None

    def get_file_metadata(
        self,
        bucket: str,
        key: str
    ) -> Optional[Dict[str, Any]]:
        """Get file metadata."""
        if not self.client:
            return None

        try:
            response = self.client.head_object(Bucket=bucket, Key=key)
            return {
                "key": key,
                "size": response.get("ContentLength"),
                "content_type": response.get("ContentType"),
                "modified_at": response.get("LastModified"),
                "etag": response.get("ETag", "").strip('"'),
                "metadata": response.get("Metadata", {}),
            }
        except Exception:
            return None

    @staticmethod
    def from_credentials(credentials: Dict[str, Any]) -> "IDriveService":
        """Create service from stored credentials."""
        return IDriveService(
            access_key=credentials.get("access_key"),
            secret_key=credentials.get("secret_key"),
            endpoint=credentials.get("endpoint"),
        )
