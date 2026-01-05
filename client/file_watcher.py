"""Real-time file watcher for automatic sync."""

import time
from pathlib import Path
from typing import Set, Callable, Optional
from collections import defaultdict
from threading import Timer

from watchdog.observers import Observer
from watchdog.events import (
    FileSystemEventHandler, FileCreatedEvent, FileModifiedEvent,
    FileDeletedEvent, FileMovedEvent
)


class DebouncedFileHandler(FileSystemEventHandler):
    """
    File system event handler with debouncing.

    Collects events and fires callbacks after a delay to batch rapid changes.
    """

    def __init__(
        self,
        on_files_changed: Callable[[Set[str]], None],
        on_files_deleted: Callable[[Set[str]], None],
        debounce_seconds: float = 2.0,
        excluded_extensions: Set[str] = None,
        excluded_folders: Set[str] = None
    ):
        super().__init__()
        self.on_files_changed = on_files_changed
        self.on_files_deleted = on_files_deleted
        self.debounce_seconds = debounce_seconds
        self.excluded_extensions = excluded_extensions or set()
        self.excluded_folders = excluded_folders or set()

        self._pending_changes: Set[str] = set()
        self._pending_deletes: Set[str] = set()
        self._timer: Optional[Timer] = None

    def _should_ignore(self, path: str) -> bool:
        """Check if path should be ignored."""
        p = Path(path)

        # Check folder exclusions
        for part in p.parts:
            if part in self.excluded_folders:
                return True

        # Check extension exclusions
        if p.suffix.lower() in self.excluded_extensions:
            return True

        return False

    def _schedule_callback(self):
        """Schedule debounced callback."""
        if self._timer:
            self._timer.cancel()

        self._timer = Timer(self.debounce_seconds, self._fire_callbacks)
        self._timer.start()

    def _fire_callbacks(self):
        """Fire callbacks with collected events."""
        if self._pending_changes:
            changes = self._pending_changes.copy()
            self._pending_changes.clear()
            self.on_files_changed(changes)

        if self._pending_deletes:
            deletes = self._pending_deletes.copy()
            self._pending_deletes.clear()
            self.on_files_deleted(deletes)

    def on_created(self, event: FileCreatedEvent):
        if event.is_directory:
            return
        if self._should_ignore(event.src_path):
            return

        self._pending_changes.add(event.src_path)
        self._schedule_callback()

    def on_modified(self, event: FileModifiedEvent):
        if event.is_directory:
            return
        if self._should_ignore(event.src_path):
            return

        self._pending_changes.add(event.src_path)
        self._schedule_callback()

    def on_deleted(self, event: FileDeletedEvent):
        if event.is_directory:
            return
        if self._should_ignore(event.src_path):
            return

        # Remove from pending changes if present
        self._pending_changes.discard(event.src_path)

        self._pending_deletes.add(event.src_path)
        self._schedule_callback()

    def on_moved(self, event: FileMovedEvent):
        if event.is_directory:
            return

        # Treat as delete + create
        if not self._should_ignore(event.src_path):
            self._pending_deletes.add(event.src_path)

        if not self._should_ignore(event.dest_path):
            self._pending_changes.add(event.dest_path)

        self._schedule_callback()


class FileWatcher:
    """Watch folders for file changes."""

    def __init__(
        self,
        on_files_changed: Callable[[str, Set[str]], None],
        on_files_deleted: Callable[[str, Set[str]], None],
        excluded_extensions: Set[str] = None,
        excluded_folders: Set[str] = None
    ):
        self.on_files_changed = on_files_changed
        self.on_files_deleted = on_files_deleted
        self.excluded_extensions = excluded_extensions or set()
        self.excluded_folders = excluded_folders or set()

        self._observers: dict[str, Observer] = {}
        self._source_ids: dict[str, str] = {}  # path -> source_id

    def watch(self, path: str, source_id: str):
        """Start watching a folder."""
        if path in self._observers:
            return

        def handle_changes(files: Set[str]):
            self.on_files_changed(source_id, files)

        def handle_deletes(files: Set[str]):
            self.on_files_deleted(source_id, files)

        handler = DebouncedFileHandler(
            on_files_changed=handle_changes,
            on_files_deleted=handle_deletes,
            excluded_extensions=self.excluded_extensions,
            excluded_folders=self.excluded_folders
        )

        observer = Observer()
        observer.schedule(handler, path, recursive=True)
        observer.start()

        self._observers[path] = observer
        self._source_ids[path] = source_id

        print(f"Watching: {path}")

    def unwatch(self, path: str):
        """Stop watching a folder."""
        if path in self._observers:
            observer = self._observers[path]
            observer.stop()
            observer.join()
            del self._observers[path]
            del self._source_ids[path]
            print(f"Stopped watching: {path}")

    def stop_all(self):
        """Stop all watchers."""
        for path in list(self._observers.keys()):
            self.unwatch(path)

    def is_running(self) -> bool:
        """Check if any watchers are running."""
        return len(self._observers) > 0
