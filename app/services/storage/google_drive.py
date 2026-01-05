"""Google Drive integration service."""

import secrets
from typing import Optional, Dict, Any, List, Tuple
import httpx

from ...core.config import get_settings

settings = get_settings()


class GoogleDriveService:
    """Service for Google Drive operations."""

    AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    DRIVE_URL = "https://www.googleapis.com/drive/v3"
    SCOPES = [
        "https://www.googleapis.com/auth/drive.readonly",
        "https://www.googleapis.com/auth/userinfo.email",
    ]

    def __init__(self):
        self.client_id = settings.google_client_id
        self.client_secret = settings.google_client_secret

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def get_auth_url(self, user_id: str) -> Tuple[str, str]:
        """Get OAuth authorization URL."""
        state = secrets.token_urlsafe(32)

        params = {
            "client_id": self.client_id,
            "redirect_uri": "http://localhost:8000/api/v1/sources/oauth/gdrive/callback",
            "response_type": "code",
            "scope": " ".join(self.SCOPES),
            "access_type": "offline",
            "state": f"{user_id}:{state}",
            "prompt": "consent",
        }

        query = "&".join(f"{k}={v}" for k, v in params.items())
        return f"{self.AUTH_URL}?{query}", state

    async def exchange_code(self, code: str) -> Optional[Dict[str, Any]]:
        """Exchange authorization code for tokens."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": "http://localhost:8000/api/v1/sources/oauth/gdrive/callback",
                    "grant_type": "authorization_code",
                }
            )

            if response.status_code == 200:
                return response.json()
            return None

    async def refresh_token(self, refresh_token: str) -> Optional[Dict[str, Any]]:
        """Refresh access token."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                }
            )

            if response.status_code == 200:
                return response.json()
            return None

    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """Get Google user info."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"}
            )
            return response.json() if response.status_code == 200 else {}

    async def list_files(
        self,
        access_token: str,
        folder_id: str = "root",
        page_token: Optional[str] = None,
        page_size: int = 100
    ) -> Tuple[List[Dict], Optional[str]]:
        """List files in Google Drive."""
        async with httpx.AsyncClient() as client:
            files = []
            next_page_token = page_token

            while True:
                params = {
                    "pageSize": page_size,
                    "fields": "nextPageToken,files(id,name,mimeType,size,createdTime,modifiedTime,md5Checksum,parents)",
                    "q": f"'{folder_id}' in parents and trashed = false" if folder_id != "root" else "trashed = false",
                }

                if next_page_token:
                    params["pageToken"] = next_page_token

                response = await client.get(
                    f"{self.DRIVE_URL}/files",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params=params
                )

                if response.status_code != 200:
                    break

                data = response.json()
                files.extend(data.get("files", []))

                next_page_token = data.get("nextPageToken")
                if not next_page_token:
                    break

            return files, next_page_token

    async def list_all_files(
        self,
        access_token: str,
        include_folders: bool = False
    ) -> List[Dict]:
        """List all files in Google Drive."""
        async with httpx.AsyncClient() as client:
            files = []
            next_page_token = None

            while True:
                params = {
                    "pageSize": 1000,
                    "fields": "nextPageToken,files(id,name,mimeType,size,createdTime,modifiedTime,md5Checksum,parents,webViewLink)",
                }

                if not include_folders:
                    params["q"] = "mimeType != 'application/vnd.google-apps.folder' and trashed = false"
                else:
                    params["q"] = "trashed = false"

                if next_page_token:
                    params["pageToken"] = next_page_token

                response = await client.get(
                    f"{self.DRIVE_URL}/files",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params=params
                )

                if response.status_code != 200:
                    break

                data = response.json()
                files.extend(data.get("files", []))

                next_page_token = data.get("nextPageToken")
                if not next_page_token:
                    break

            return files

    async def get_file_content(
        self,
        access_token: str,
        file_id: str,
        max_size: int = 10 * 1024 * 1024
    ) -> Optional[bytes]:
        """Download file content."""
        async with httpx.AsyncClient() as client:
            # Get file metadata first
            response = await client.get(
                f"{self.DRIVE_URL}/files/{file_id}",
                headers={"Authorization": f"Bearer {access_token}"},
                params={"fields": "size,mimeType"}
            )

            if response.status_code != 200:
                return None

            metadata = response.json()

            # Handle Google Docs export
            mime_type = metadata.get("mimeType", "")
            if mime_type.startswith("application/vnd.google-apps"):
                # Export Google Docs to text
                export_mime = "text/plain"
                if "spreadsheet" in mime_type:
                    export_mime = "text/csv"

                response = await client.get(
                    f"{self.DRIVE_URL}/files/{file_id}/export",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"mimeType": export_mime}
                )
            else:
                # Regular file download
                size = int(metadata.get("size", 0))
                if size > max_size:
                    return None

                response = await client.get(
                    f"{self.DRIVE_URL}/files/{file_id}",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"alt": "media"}
                )

            if response.status_code == 200:
                return response.content
            return None

    async def get_changes(
        self,
        access_token: str,
        start_page_token: Optional[str] = None
    ) -> Tuple[List[Dict], str]:
        """Get file changes since last sync."""
        async with httpx.AsyncClient() as client:
            # Get start token if not provided
            if not start_page_token:
                response = await client.get(
                    f"{self.DRIVE_URL}/changes/startPageToken",
                    headers={"Authorization": f"Bearer {access_token}"}
                )
                if response.status_code == 200:
                    start_page_token = response.json().get("startPageToken")
                else:
                    return [], ""

            # Get changes
            changes = []
            page_token = start_page_token
            new_start_token = start_page_token

            while page_token:
                response = await client.get(
                    f"{self.DRIVE_URL}/changes",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={
                        "pageToken": page_token,
                        "fields": "nextPageToken,newStartPageToken,changes(fileId,removed,file(id,name,mimeType,size,modifiedTime,md5Checksum))"
                    }
                )

                if response.status_code != 200:
                    break

                data = response.json()
                changes.extend(data.get("changes", []))

                page_token = data.get("nextPageToken")
                if "newStartPageToken" in data:
                    new_start_token = data["newStartPageToken"]

            return changes, new_start_token
