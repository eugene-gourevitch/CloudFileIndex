"""OneDrive integration service using Microsoft Graph API."""

import secrets
from typing import Optional, Dict, Any, List, Tuple
import httpx

from ...core.config import get_settings

settings = get_settings()


class OneDriveService:
    """Service for OneDrive operations via Microsoft Graph API."""

    AUTHORITY = "https://login.microsoftonline.com"
    GRAPH_URL = "https://graph.microsoft.com/v1.0"
    SCOPES = ["Files.Read", "Files.Read.All", "User.Read", "offline_access"]

    def __init__(self):
        self.client_id = settings.microsoft_client_id
        self.client_secret = settings.microsoft_client_secret
        self.tenant_id = settings.microsoft_tenant_id

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def get_auth_url(self, user_id: str) -> Tuple[str, str]:
        """Get OAuth authorization URL."""
        state = secrets.token_urlsafe(32)

        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": "http://localhost:8000/api/v1/sources/oauth/onedrive/callback",
            "scope": " ".join(self.SCOPES),
            "state": f"{user_id}:{state}",
            "response_mode": "query",
        }

        auth_url = f"{self.AUTHORITY}/{self.tenant_id}/oauth2/v2.0/authorize"
        query = "&".join(f"{k}={v}" for k, v in params.items())

        return f"{auth_url}?{query}", state

    async def exchange_code(self, code: str) -> Optional[Dict[str, Any]]:
        """Exchange authorization code for tokens."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.AUTHORITY}/{self.tenant_id}/oauth2/v2.0/token",
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": "http://localhost:8000/api/v1/sources/oauth/onedrive/callback",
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
                f"{self.AUTHORITY}/{self.tenant_id}/oauth2/v2.0/token",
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
        """Get OneDrive user info."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.GRAPH_URL}/me",
                headers={"Authorization": f"Bearer {access_token}"}
            )
            return response.json() if response.status_code == 200 else {}

    async def list_files(
        self,
        access_token: str,
        folder_id: str = "root",
        delta_token: Optional[str] = None
    ) -> Tuple[List[Dict], Optional[str]]:
        """
        List files in OneDrive folder.

        Returns files and a delta token for incremental sync.
        """
        async with httpx.AsyncClient() as client:
            if delta_token:
                # Incremental sync
                url = delta_token
            else:
                # Full sync
                url = f"{self.GRAPH_URL}/me/drive/{folder_id}/delta"

            files = []
            next_link = url

            while next_link:
                response = await client.get(
                    next_link,
                    headers={"Authorization": f"Bearer {access_token}"}
                )

                if response.status_code != 200:
                    break

                data = response.json()
                files.extend(data.get("value", []))

                # Check for pagination
                next_link = data.get("@odata.nextLink")

                # Get delta token for next sync
                if "@odata.deltaLink" in data:
                    delta_token = data["@odata.deltaLink"]

            return files, delta_token

    async def get_file_content(
        self,
        access_token: str,
        file_id: str,
        max_size: int = 10 * 1024 * 1024  # 10MB
    ) -> Optional[bytes]:
        """Download file content."""
        async with httpx.AsyncClient() as client:
            # Get file metadata first
            response = await client.get(
                f"{self.GRAPH_URL}/me/drive/items/{file_id}",
                headers={"Authorization": f"Bearer {access_token}"}
            )

            if response.status_code != 200:
                return None

            metadata = response.json()
            if metadata.get("size", 0) > max_size:
                return None  # Skip large files

            # Download content
            response = await client.get(
                f"{self.GRAPH_URL}/me/drive/items/{file_id}/content",
                headers={"Authorization": f"Bearer {access_token}"},
                follow_redirects=True
            )

            if response.status_code == 200:
                return response.content
            return None

    async def setup_webhook(
        self,
        access_token: str,
        notification_url: str
    ) -> Optional[Dict[str, Any]]:
        """Set up webhook for file change notifications."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.GRAPH_URL}/subscriptions",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json"
                },
                json={
                    "changeType": "created,updated,deleted",
                    "notificationUrl": notification_url,
                    "resource": "/me/drive/root",
                    "expirationDateTime": "2024-12-31T00:00:00Z",
                    "clientState": secrets.token_urlsafe(16)
                }
            )

            if response.status_code in (200, 201):
                return response.json()
            return None
