"""Safe filesystem paths for source storages."""
import shutil
from pathlib import Path

from maru_lang.enums import StorageOwnerType


def get_team_storage_root(root: Path) -> Path:
    return root / "storages"


def get_source_storage_dir(root: Path, storage_id: str) -> Path:
    return get_team_storage_root(root) / storage_id


def get_storage_dir(root: Path, storage) -> Path:
    """Return the physical root for a validated source-storage model."""
    if storage.storage_type == "external":
        if storage.owner_type != StorageOwnerType.SYSTEM or not storage.external_path:
            raise ValueError("External storage must be system-managed")
        path = Path(storage.external_path)
        if not path.is_absolute() or path.is_symlink() or not path.is_dir():
            raise ValueError("External storage path is unavailable or unsafe")
        if path.resolve(strict=True) != path:
            raise ValueError("External storage path must not contain symlinks")
        return path
    if storage.storage_type != "managed":
        raise ValueError("Unknown storage type")
    if storage.owner_type == StorageOwnerType.TEAM:
        return get_source_storage_dir(root, storage.id)
    if storage.owner_type == StorageOwnerType.SYSTEM and storage.system_key:
        return root / "system" / storage.system_key
    raise ValueError("Invalid storage")


def provision_source_storage(root: Path, storage_id: str) -> Path:
    """Create a team-owned source directory."""
    storage_dir = get_source_storage_dir(root, storage_id)
    storage_dir.parent.mkdir(parents=True, exist_ok=True)
    storage_dir.mkdir(exist_ok=True)
    if not storage_dir.is_dir() or storage_dir.is_symlink():
        raise ValueError("Storage path is not a safe directory")
    return storage_dir


def remove_source_storage(root: Path, storage_id: str) -> bool:
    storage_dir = get_source_storage_dir(root, storage_id)
    if not storage_dir.exists():
        return False
    storage_root = get_team_storage_root(root)
    if storage_dir.parent.resolve() != storage_root.resolve():
        raise ValueError("Invalid storage path")
    if not storage_dir.is_dir() or storage_dir.is_symlink():
        raise ValueError("Storage path is not a directory")
    shutil.rmtree(storage_dir)
    return True
