"""Command-line interface for CloudFileIndex client."""

import sys
import argparse
from pathlib import Path
import getpass

from .config import ClientConfig
from .sync_client import SyncClient
from .tray_app import TrayApplication


def cmd_setup(args):
    """Set up the client with server credentials."""
    config = ClientConfig.load()

    print("CloudFileIndex Client Setup")
    print("=" * 40)

    # Get server URL
    server_url = input(f"Server URL [{config.server_url}]: ").strip()
    if server_url:
        config.server_url = server_url

    # Get user credentials
    email = input("Email: ").strip()
    password = getpass.getpass("Password: ")

    # Login to get token
    import httpx

    print("\nLogging in...")
    try:
        response = httpx.post(
            f"{config.server_url}/api/v1/auth/login",
            data={"username": email, "password": password}
        )

        if response.status_code != 200:
            print(f"Login failed: {response.text}")
            return 1

        token = response.json()["access_token"]
        print("Login successful!")

    except Exception as e:
        print(f"Connection error: {e}")
        return 1

    # Register device
    print("\nRegistering device...")
    device_name = input(f"Device name [{config.device_name or 'My Computer'}]: ").strip()
    config.device_name = device_name or "My Computer"

    client = SyncClient(config)
    if client.register_device(token):
        print(f"Device registered: {config.device_name}")
        print(f"Device ID: {config.device_id}")
    else:
        print("Failed to register device")
        return 1

    # Save config
    config.save()
    print(f"\nConfiguration saved to: {config.get_config_path()}")

    return 0


def cmd_add_folder(args):
    """Add a folder to watch."""
    config = ClientConfig.load()

    if not config.is_configured():
        print("Please run 'setup' first")
        return 1

    folder_path = Path(args.path).resolve()

    if not folder_path.exists():
        print(f"Folder does not exist: {folder_path}")
        return 1

    if not folder_path.is_dir():
        print(f"Not a folder: {folder_path}")
        return 1

    path_str = str(folder_path)

    if path_str in config.watch_paths:
        print(f"Folder already added: {path_str}")
        return 1

    # Create source on server
    client = SyncClient(config)
    source_id = client.create_source(
        name=args.name or folder_path.name,
        root_path=path_str
    )

    if not source_id:
        print("Failed to create source on server")
        return 1

    # Add to config
    config.watch_paths.append(path_str)
    config.save()

    print(f"Added folder: {path_str}")
    print(f"Source ID: {source_id}")

    # Optionally sync now
    if args.sync:
        print("\nStarting initial sync...")
        result = client.sync_folder(source_id, folder_path)
        print(f"Synced {result['uploaded']} files")

    return 0


def cmd_sync(args):
    """Sync all folders."""
    config = ClientConfig.load()

    if not config.is_configured():
        print("Please run 'setup' first")
        return 1

    client = SyncClient(config)

    for path in config.watch_paths:
        folder_path = Path(path)
        if not folder_path.exists():
            print(f"Skipping (not found): {path}")
            continue

        print(f"\nSyncing: {path}")
        # Note: In a real implementation, you'd track source IDs
        # For now, we'll need to create/get the source
        source_id = client.create_source(folder_path.name, str(folder_path))
        if source_id:
            result = client.sync_folder(source_id, folder_path)
            print(f"  Files: {result['total_files']}, Uploaded: {result['uploaded']}")

    return 0


def cmd_watch(args):
    """Start watching folders for changes."""
    app = TrayApplication()
    app.run()
    return 0


def cmd_status(args):
    """Show current status."""
    config = ClientConfig.load()

    print("CloudFileIndex Client Status")
    print("=" * 40)
    print(f"Server: {config.server_url}")
    print(f"Device: {config.device_name or 'Not registered'}")
    print(f"Device ID: {config.device_id or 'None'}")
    print(f"API Key: {'Configured' if config.api_key else 'Not configured'}")
    print()
    print("Watched Folders:")
    if config.watch_paths:
        for path in config.watch_paths:
            exists = "✓" if Path(path).exists() else "✗"
            print(f"  {exists} {path}")
    else:
        print("  (none)")

    return 0


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="CloudFileIndex sync client"
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # Setup command
    setup_parser = subparsers.add_parser("setup", help="Set up client credentials")

    # Add folder command
    add_parser = subparsers.add_parser("add", help="Add a folder to watch")
    add_parser.add_argument("path", help="Folder path to add")
    add_parser.add_argument("--name", help="Custom name for the folder")
    add_parser.add_argument("--sync", action="store_true", help="Sync immediately")

    # Sync command
    sync_parser = subparsers.add_parser("sync", help="Sync all folders")

    # Watch command
    watch_parser = subparsers.add_parser("watch", help="Start watching for changes")

    # Status command
    status_parser = subparsers.add_parser("status", help="Show current status")

    args = parser.parse_args()

    if args.command == "setup":
        return cmd_setup(args)
    elif args.command == "add":
        return cmd_add_folder(args)
    elif args.command == "sync":
        return cmd_sync(args)
    elif args.command == "watch":
        return cmd_watch(args)
    elif args.command == "status":
        return cmd_status(args)
    else:
        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
