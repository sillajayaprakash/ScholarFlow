"""SQLite online backup, verification, and guarded restore for ScholarFlow.

Uses the built-in ``sqlite3.Connection.backup`` API so snapshots are consistent
even when WAL has uncheckpointed committed data. Raw file copying is never used.

Restore is guarded: it verifies the backup, writes to a temporary database in the
target directory, verifies the temporary database, and only then atomically
replaces the target. The application server must be stopped before restoring.
"""

import os
import sqlite3
import tempfile
import threading
from datetime import datetime
from typing import List, Optional, Tuple

DEFAULT_BACKUP_DIR = "backups"

# Same-process guard so concurrent restores to the same destination serialize.
_RESTORE_LOCKS: dict = {}
_RESTORE_LOCKS_GUARD = threading.Lock()


def _restore_lock(target: str) -> threading.Lock:
    with _RESTORE_LOCKS_GUARD:
        lock = _RESTORE_LOCKS.get(target)
        if lock is None:
            lock = threading.Lock()
            _RESTORE_LOCKS[target] = lock
        return lock


def default_backup_dir() -> str:
    return os.path.abspath(DEFAULT_BACKUP_DIR)


def timestamped_name(prefix: str = "scholarflow-") -> str:
    return f"{prefix}{datetime.now().strftime('%Y%m%dT%H%M%S')}.db"


def _source_path(db_path: Optional[str]) -> str:
    if db_path:
        return db_path
    return os.getenv("DATABASE_PATH", "scholarflow.db")


def backup_database(
    dest_path: Optional[str] = None,
    db_path: Optional[str] = None,
    directory: Optional[str] = None,
) -> str:
    """Create a consistent online backup and return its path.

    Refuses to overwrite an existing destination file.
    """
    if dest_path is None:
        target_dir = os.path.abspath(directory or DEFAULT_BACKUP_DIR)
        os.makedirs(target_dir, exist_ok=True)
        dest_path = os.path.join(target_dir, timestamped_name())
    dest_path = os.path.abspath(dest_path)
    if os.path.exists(dest_path):
        raise FileExistsError(f"Backup destination already exists: {dest_path}")

    source_path = _source_path(db_path)
    source = sqlite3.connect(source_path)
    dest = None
    try:
        dest = sqlite3.connect(dest_path)
        source.backup(dest)
        dest.commit()
    finally:
        if dest is not None:
            dest.close()
        source.close()
    return dest_path


def verify_backup(backup_path: str) -> Tuple[bool, List[str]]:
    """Verify a backup without modifying it. Returns (ok, errors).

    Never creates a file as a side effect of verification: missing paths,
    directories, and empty files are rejected before SQLite ever opens the
    path (sqlite3.connect would otherwise create an empty database file).
    """
    errors: List[str] = []
    if not os.path.exists(backup_path):
        return False, []
    if os.path.isdir(backup_path):
        return False, []
    try:
        if os.path.getsize(backup_path) == 0:
            return False, []
    except OSError:
        return False, []
    conn = None
    try:
        conn = sqlite3.connect(backup_path)
        integrity = conn.execute("PRAGMA integrity_check;").fetchone()
        if not integrity or str(integrity[0]).lower() != "ok":
            errors.append(f"integrity_check failed: {integrity}")
        violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if violations:
            errors.append(f"foreign_key_check found {len(violations)} violation(s)")
    except (sqlite3.Error, OSError) as exc:
        errors.append(f"verification error: {exc}")
    finally:
        if conn is not None:
            conn.close()
    return (not errors), errors


def restore_backup(
    backup_path: str,
    target_path: Optional[str] = None,
) -> str:
    """Restore a verified backup into a NEW destination database file.

    Refuses to overwrite an existing target (no force option): existing-target
    restoration must be done manually after stopping the server. The original
    target and any ``-wal``/``-shm`` sidecars are never modified or deleted.
    Temporary files are always cleaned up on failure.
    """
    ok, errors = verify_backup(backup_path)
    if not ok:
        raise ValueError("Backup verification failed: " + "; ".join(errors))

    target = os.path.realpath(os.path.abspath(target_path or _source_path(None)))
    if os.path.exists(target):
        raise FileExistsError(
            f"Restore target already exists; refusing to overwrite: {target}"
        )

    target_dir = os.path.dirname(target) or "."
    os.makedirs(target_dir, exist_ok=True)
    lock = _restore_lock(target)
    with lock:
        # Re-check under the lock to avoid a same-process race.
        if os.path.exists(target):
            raise FileExistsError(
                f"Restore target already exists; refusing to overwrite: {target}"
            )
        fd, temp_path = tempfile.mkstemp(prefix=".restore-", suffix=".db", dir=target_dir)
        os.close(fd)
        try:
            source = None
            dest = None
            try:
                source = sqlite3.connect(backup_path)
                dest = sqlite3.connect(temp_path)
                source.backup(dest)
                dest.commit()
            finally:
                if dest is not None:
                    dest.close()
                if source is not None:
                    source.close()

            ok, errors = verify_backup(temp_path)
            if not ok:
                raise ValueError(
                    "Restored temporary database failed verification: " + "; ".join(errors)
                )

            os.replace(temp_path, target)
            temp_path = None
        finally:
            if temp_path is not None:
                _safe_remove(temp_path)
    return target


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass