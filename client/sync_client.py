"""File sync client for uploading file metadata to the cloud."""

import os
import platform
import socket
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional
import httpx

from .config import ClientConfig
from .content_extractor import ContentExtractor


class SyncClient:
    """Client for syncing local files to CloudFileIndex server."""

    def __init__(self, config: ClientConfig):
        self.config = config
        self.extractor = ContentExtractor()
        self._client = None

    @property
    def client(self) -> httpx.Client:
        """Get HTTP client."""
        if self._client is None:
            self._client = httpx.Client(
                base_url=self.config.server_url,
                headers={"X-API-Key": self.config.api_key},
                timeout=30.0
            )
        return self._client

    def register_device(self, user_token: str) -> bool:
        """Register this device with the server."""
        try:
            response = httpx.post(
                f"{self.config.server_url}/api/v1/auth/device",
                headers={"Authorization": f"Bearer {user_token}"},
                json={
                    "name": self.config.device_name or socket.gethostname(),
                    "hostname": socket.gethostname(),
                    "platform": platform.system().lower(),
                }
            )

            if response.status_code == 200:
                data = response.json()
                self.config.device_id = data["id"]
                self.config.api_key = data["api_key"]
                self.config.device_name = data["name"]
                self.config.save()
                return True

            return False

        except Exception as e:
            print(f"Failed to register device: {e}")
            return False

    def create_source(self, name: str, root_path: str) -> Optional[str]:
        """Create a storage source for a local folder."""
        try:
            response = self.client.post(
                "/api/v1/sources",
                json={
                    "name": name,
                    "storage_type": "local",
                    "root_path": root_path
                }
            )

            if response.status_code == 200:
                data = response.json()
                return data["id"]

            return None

        except Exception as e:
            print(f"Failed to create source: {e}")
            return None

    def scan_folder(self, root_path: Path) -> List[Dict]:
        """Scan a folder and collect file metadata."""
        files = []

        for file_path in root_path.rglob("*"):
            if not file_path.is_file():
                continue

            # Skip excluded folders
            if any(part in self.config.excluded_folders for part in file_path.parts):
                continue

            # Skip excluded extensions
            if file_path.suffix.lower() in self.config.excluded_extensions:
                continue

            # Skip large files
            try:
                stat = file_path.stat()
                if stat.st_size > self.config.max_file_size_mb * 1024 * 1024:
                    continue
            except OSError:
                continue

            files.append(self._get_file_info(file_path))

        return files

    def _get_file_info(self, file_path: Path) -> Dict:
        """Get file metadata and content preview."""
        stat = file_path.stat()

        # Extract content
        content_preview = None
        content_hash = None

        if self.config.extract_content:
            content, content_hash = self.extractor.extract(file_path)
            if content:
                content_preview = content[:self.config.max_content_preview_chars]

        return {
            "file_path": str(file_path),
            "filename": file_path.name,
            "extension": file_path.suffix.lower() if file_path.suffix else None,
            "size_bytes": stat.st_size,
            "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(),
            "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "content_hash": content_hash,
            "content_preview": content_preview,
        }

    def upload_batch(self, source_id: str, files: List[Dict]) -> Dict:
        """Upload a batch of files to the server."""
        try:
            response = self.client.post(
                "/api/v1/files/batch",
                json={
                    "source_id": source_id,
                    "files": files
                }
            )

            if response.status_code == 200:
                return response.json()

            return {"error": response.text}

        except Exception as e:
            return {"error": str(e)}

    def delete_files(self, source_id: str, file_paths: List[str]) -> Dict:
        """Delete files from the index that no longer exist."""
        try:
            response = self.client.request(
                "DELETE",
                "/api/v1/files/batch",
                params={"source_id": source_id},
                json=file_paths
            )

            if response.status_code == 200:
                return response.json()

            return {"error": response.text}

        except Exception as e:
            return {"error": str(e)}

    def sync_folder(self, source_id: str, root_path: Path, batch_size: int = 100) -> Dict:
        """
        Full sync of a folder.

        Returns statistics about the sync operation.
        """
        print(f"Scanning {root_path}...")
        files = self.scan_folder(root_path)
        print(f"Found {len(files)} files")

        total_uploaded = 0
        total_errors = 0

        # Upload in batches
        for i in range(0, len(files), batch_size):
            batch = files[i:i + batch_size]
            print(f"Uploading batch {i // batch_size + 1} ({len(batch)} files)...")

            result = self.upload_batch(source_id, batch)

            if "error" in result:
                total_errors += len(batch)
                print(f"  Error: {result['error']}")
            else:
                total_uploaded += result.get("added", 0) + result.get("updated", 0)
                print(f"  Added: {result.get('added', 0)}, Updated: {result.get('updated', 0)}")

        return {
            "total_files": len(files),
            "uploaded": total_uploaded,
            "errors": total_errors
        }

    def close(self):
        """Close the HTTP client."""
        if self._client:
            self._client.close()
            self._client = None
