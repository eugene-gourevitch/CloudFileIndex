"""System tray application for CloudFileIndex sync client."""

import sys
import threading
import time
from pathlib import Path
from typing import Set
import webbrowser

try:
    import pystray
    from PIL import Image, ImageDraw
    HAS_TRAY = True
except ImportError:
    HAS_TRAY = False

from .config import ClientConfig
from .sync_client import SyncClient
from .file_watcher import FileWatcher


def create_icon_image(color: str = "green") -> "Image":
    """Create a simple icon image."""
    colors = {
        "green": "#4CAF50",
        "yellow": "#FFC107",
        "red": "#F44336",
        "gray": "#9E9E9E"
    }

    size = 64
    image = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Draw a filled circle
    fill_color = colors.get(color, colors["gray"])
    draw.ellipse([4, 4, size - 4, size - 4], fill=fill_color)

    # Draw "CFI" text
    draw.text((size // 4, size // 3), "CFI", fill="white")

    return image


class TrayApplication:
    """System tray application for CloudFileIndex."""

    def __init__(self):
        self.config = ClientConfig.load()
        self.sync_client = SyncClient(self.config)
        self.file_watcher = None
        self.icon = None

        self._running = False
        self._sync_thread = None
        self._status = "idle"
        self._last_sync = None

        # Source tracking
        self._sources: dict[str, str] = {}  # path -> source_id

    def _create_menu(self):
        """Create the tray menu."""
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: f"Status: {self._status}",
                None,
                enabled=False
            ),
            pystray.MenuItem(
                lambda item: f"Last sync: {self._last_sync or 'Never'}",
                None,
                enabled=False
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Sync Now", self._on_sync_now),
            pystray.MenuItem("Add Folder...", self._on_add_folder),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Search", self._on_open_search),
            pystray.MenuItem("Settings...", self._on_settings),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._on_quit),
        )

    def _on_sync_now(self, icon, item):
        """Trigger immediate sync."""
        self._status = "syncing"
        self._update_icon("yellow")

        def sync():
            try:
                for path, source_id in self._sources.items():
                    self.sync_client.sync_folder(source_id, Path(path))
                self._status = "idle"
                self._last_sync = time.strftime("%H:%M")
                self._update_icon("green")
            except Exception as e:
                self._status = f"error: {e}"
                self._update_icon("red")

        threading.Thread(target=sync, daemon=True).start()

    def _on_add_folder(self, icon, item):
        """Add a new folder to watch."""
        # This would normally open a folder picker dialog
        # For now, we'll print instructions
        print("To add a folder, edit the config file or use the CLI:")
        print(f"  Config: {self.config.get_config_path()}")

    def _on_open_search(self, icon, item):
        """Open the web search interface."""
        webbrowser.open(f"{self.config.server_url}/docs")

    def _on_settings(self, icon, item):
        """Open settings."""
        config_path = self.config.get_config_path()
        if sys.platform == "win32":
            import os
            os.startfile(config_path)
        else:
            print(f"Config file: {config_path}")

    def _on_quit(self, icon, item):
        """Quit the application."""
        self._running = False
        if self.file_watcher:
            self.file_watcher.stop_all()
        icon.stop()

    def _update_icon(self, color: str):
        """Update icon color."""
        if self.icon:
            self.icon.icon = create_icon_image(color)

    def _on_files_changed(self, source_id: str, files: Set[str]):
        """Handle file changes."""
        print(f"Files changed: {len(files)} files")

        self._status = "syncing"
        self._update_icon("yellow")

        try:
            # Get file info for changed files
            file_infos = []
            for file_path in files:
                if Path(file_path).exists():
                    file_infos.append(self.sync_client._get_file_info(Path(file_path)))

            if file_infos:
                result = self.sync_client.upload_batch(source_id, file_infos)
                print(f"Uploaded: {result}")

            self._status = "idle"
            self._last_sync = time.strftime("%H:%M")
            self._update_icon("green")

        except Exception as e:
            self._status = f"error"
            self._update_icon("red")
            print(f"Sync error: {e}")

    def _on_files_deleted(self, source_id: str, files: Set[str]):
        """Handle file deletions."""
        print(f"Files deleted: {len(files)} files")

        try:
            result = self.sync_client.delete_files(source_id, list(files))
            print(f"Deleted from index: {result}")
        except Exception as e:
            print(f"Delete error: {e}")

    def _setup_watchers(self):
        """Set up file watchers for configured paths."""
        self.file_watcher = FileWatcher(
            on_files_changed=self._on_files_changed,
            on_files_deleted=self._on_files_deleted,
            excluded_extensions=set(self.config.excluded_extensions),
            excluded_folders=set(self.config.excluded_folders)
        )

        for path in self.config.watch_paths:
            # Create source if needed
            source_id = self._sources.get(path)
            if not source_id:
                source_id = self.sync_client.create_source(
                    name=Path(path).name,
                    root_path=path
                )
                if source_id:
                    self._sources[path] = source_id

            if source_id:
                self.file_watcher.watch(path, source_id)

    def _periodic_sync(self):
        """Periodic full sync."""
        while self._running:
            time.sleep(self.config.sync_interval_seconds)

            if not self._running:
                break

            self._on_sync_now(None, None)

    def run(self):
        """Run the tray application."""
        if not HAS_TRAY:
            print("pystray not installed. Running in console mode.")
            self._run_console()
            return

        if not self.config.is_configured():
            print("Client not configured. Please run setup first.")
            return

        self._running = True

        # Set up file watchers
        self._setup_watchers()

        # Start periodic sync thread
        self._sync_thread = threading.Thread(target=self._periodic_sync, daemon=True)
        self._sync_thread.start()

        # Create and run tray icon
        self.icon = pystray.Icon(
            "CloudFileIndex",
            create_icon_image("green"),
            "CloudFileIndex",
            self._create_menu()
        )

        self._status = "idle"
        self.icon.run()

    def _run_console(self):
        """Run in console mode without tray icon."""
        if not self.config.is_configured():
            print("Client not configured.")
            return

        self._running = True
        self._setup_watchers()

        print("CloudFileIndex sync running. Press Ctrl+C to stop.")

        try:
            while self._running:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self._running = False
            if self.file_watcher:
                self.file_watcher.stop_all()


def main():
    """Main entry point."""
    app = TrayApplication()
    app.run()


if __name__ == "__main__":
    main()
