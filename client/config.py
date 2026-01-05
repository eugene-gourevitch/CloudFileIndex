"""Client configuration."""

import json
from pathlib import Path
from typing import Optional, List
from dataclasses import dataclass, field, asdict
import appdirs

APP_NAME = "CloudFileIndex"
APP_AUTHOR = "CloudFileIndex"


@dataclass
class ClientConfig:
    """Configuration for the sync client."""

    # Server connection
    server_url: str = "http://localhost:8000"
    api_key: Optional[str] = None

    # Device info
    device_id: Optional[str] = None
    device_name: str = ""

    # Sync settings
    watch_paths: List[str] = field(default_factory=list)
    excluded_extensions: List[str] = field(default_factory=lambda: [
        ".tmp", ".temp", ".bak", ".swp", ".lock",
        ".git", ".svn", ".DS_Store", "Thumbs.db"
    ])
    excluded_folders: List[str] = field(default_factory=lambda: [
        ".git", ".svn", "__pycache__", "node_modules",
        ".venv", "venv", ".idea", ".vscode"
    ])
    max_file_size_mb: int = 100
    sync_interval_seconds: int = 300  # 5 minutes

    # Content extraction
    extract_content: bool = True
    max_content_preview_chars: int = 5000

    @classmethod
    def get_config_path(cls) -> Path:
        """Get path to config file."""
        config_dir = Path(appdirs.user_config_dir(APP_NAME, APP_AUTHOR))
        config_dir.mkdir(parents=True, exist_ok=True)
        return config_dir / "config.json"

    @classmethod
    def load(cls) -> "ClientConfig":
        """Load configuration from file."""
        config_path = cls.get_config_path()

        if config_path.exists():
            try:
                with open(config_path, 'r') as f:
                    data = json.load(f)
                return cls(**data)
            except Exception:
                pass

        return cls()

    def save(self) -> None:
        """Save configuration to file."""
        config_path = self.get_config_path()
        with open(config_path, 'w') as f:
            json.dump(asdict(self), f, indent=2)

    def is_configured(self) -> bool:
        """Check if client is properly configured."""
        return bool(self.api_key and self.device_id and self.watch_paths)
