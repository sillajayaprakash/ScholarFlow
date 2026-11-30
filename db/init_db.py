"""Database initialization script for ScholarFlow.

Initializes the SQLite database with the full relational schema.
"""
import os
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Optional

from db import backup as backup_utils
from db import migrations as migration_utils
from db.connection import create_connection, get_db_context, get_db_path
from db.migrations import (
    BASELINE_VERSION,
    CURRENT_INVALID,
    CURRENT_VALID,
    LEGACY,
    classify_database,
    read_user_version,
    schema_is_complete,
    set_version,
)
from db.schema import apply_schema


class FreshInitializationError(RuntimeError):
    """Raised when a fresh-database initialization is refused or fails."""


class LegacyAdoptionError(RuntimeError):
    """Raised when legacy adoption is refused or fails."""


def initialize_fresh_database(connection: sqlite3.Connection) -> str:
    """Initialize a brand-new database on an already-open connection.

    Refuses every classification other than ``fresh`` without writing anything.
    On success the baseline schema and ``user_version`` are committed in one
    explicit transaction and the result is re-verified with the read-only
    classifier.

    The caller must not be inside an existing transaction. This helper never
    restores, adopts, or repairs an existing database.

    Returns:
        The classification reported after commit (``current_valid``).

    Raises:
        FreshInitializationError: if the database is not fresh, or if
            initialization or post-commit verification fails.
    """
    classification = classify_database(connection)
    if classification != "fresh":
        raise FreshInitializationError(
            f"refusing fresh initialization of a '{classification}' database"
        )

    previous_isolation = connection.isolation_level
    connection.isolation_level = None
    try:
        connection.execute("BEGIN IMMEDIATE;")
        try:
            apply_schema(connection)
            set_version(connection, BASELINE_VERSION)
            connection.execute("COMMIT;")
        except Exception as exc:
            rollback_error: Optional[sqlite3.DatabaseError] = None
            try:
                connection.execute("ROLLBACK;")
            except sqlite3.DatabaseError as rollback_exc:
                rollback_error = rollback_exc
            if connection.in_transaction:
                raise FreshInitializationError(
                    f"fresh initialization failed: {exc}; transaction cleanup "
                    "could not be guaranteed"
                ) from exc
            detail = f"; rollback error: {rollback_error}" if rollback_error else ""
            raise FreshInitializationError(
                f"fresh initialization failed: {exc}{detail}"
            ) from exc

        result = classify_database(connection)
        if result != CURRENT_VALID:
            raise FreshInitializationError(
                "post-commit verification failed: expected "
                f"'{CURRENT_VALID}', got '{result}'; manual recovery required"
            )
        return result
    finally:
        connection.isolation_level = previous_isolation


def _database_path(connection: sqlite3.Connection) -> str:
    rows = connection.execute("PRAGMA database_list;").fetchall()
    for row in rows:
        if row[1] == "main" and row[2]:
            return row[2]
    raise LegacyAdoptionError("unable to resolve the main database path")


def _reserve_backup_path(directory: str) -> str:
    os.makedirs(directory, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    base = f"scholarflow-premigrate-{stamp}-{os.getpid()}"
    for counter in range(1, 1000):
        suffix = "" if counter == 1 else f"-{counter}"
        path = os.path.join(directory, f"{base}{suffix}.db")
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        os.close(handle)
        return path
    raise LegacyAdoptionError("unable to reserve a unique backup destination")


def _safe_remove_empty(path: str) -> None:
    try:
        if os.path.exists(path) and os.path.getsize(path) == 0:
            os.remove(path)
    except OSError:
        pass


def _backup_to_reserved_path(source_path: str, dest_path: str) -> None:
    """Create a consistent online backup into a self-reserved empty file."""
    source = None
    dest = None
    try:
        source = sqlite3.connect(source_path)
        dest = sqlite3.connect(dest_path)
        source.backup(dest)
        dest.commit()
    finally:
        if dest is not None:
            dest.close()
        if source is not None:
            source.close()


class MigrationError(RuntimeError):
    """Raised when versioned migration execution is refused or fails."""


def _verify_backup_contents(
    backup_path: str,
    connection: sqlite3.Connection,
    expected: tuple = (LEGACY,),
) -> None:
    ok, errors = backup_utils.verify_backup(backup_path)
    if not ok:
        raise LegacyAdoptionError(
            "backup verification failed: " + ("; ".join(errors) or "unknown error")
        )
    uri = "file:" + backup_path.replace("\\", "/") + "?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True)
        backup_classification = classify_database(conn)
        if backup_classification not in expected:
            raise LegacyAdoptionError(
                "backup schema verification failed: unexpected classification "
                f"'{backup_classification}'"
            )
        for table in migration_utils.TABLE_NAMES:
            expected_count = connection.execute(
                f'SELECT COUNT(*) FROM "{table}";'
            ).fetchone()[0]
            actual_count = conn.execute(
                f'SELECT COUNT(*) FROM "{table}";'
            ).fetchone()[0]
            if expected_count != actual_count:
                raise LegacyAdoptionError(
                    "backup data verification failed: "
                    f"{table} count mismatch ({expected_count} vs {actual_count})"
                )
    except sqlite3.DatabaseError as exc:
        raise LegacyAdoptionError(f"backup verification error: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def adopt_legacy_database(
    connection: sqlite3.Connection, backup_dir: Optional[str] = None
) -> str:
    """Adopt a verified legacy database as baseline version 1.

    Refuses every classification other than ``legacy``. A verified online backup
    is created before any write. The adoption itself only sets ``user_version``
    inside one explicit transaction; schema and data are never modified.

    Returns:
        The post-adoption classification (``current_valid``).

    Raises:
        LegacyAdoptionError: if adoption is refused or any step fails.
    """
    classification = classify_database(connection)
    if classification != LEGACY:
        raise LegacyAdoptionError(
            f"refusing legacy adoption of a '{classification}' database"
        )

    db_path = _database_path(connection)
    backup_path = _reserve_backup_path(backup_dir or backup_utils.DEFAULT_BACKUP_DIR)
    try:
        _backup_to_reserved_path(db_path, backup_path)
        _verify_backup_contents(backup_path, connection)
    except Exception as exc:
        _safe_remove_empty(backup_path)
        if isinstance(exc, LegacyAdoptionError):
            raise
        raise LegacyAdoptionError(f"backup failed: {exc}") from exc

    previous_isolation = connection.isolation_level
    connection.isolation_level = None
    try:
        connection.execute("BEGIN IMMEDIATE;")
        try:
            set_version(connection, BASELINE_VERSION)
            connection.execute("COMMIT;")
        except Exception as exc:
            rollback_error: Optional[sqlite3.DatabaseError] = None
            try:
                connection.execute("ROLLBACK;")
            except sqlite3.DatabaseError as rollback_exc:
                rollback_error = rollback_exc
            if connection.in_transaction:
                raise LegacyAdoptionError(
                    f"legacy adoption failed: {exc}; transaction cleanup "
                    "could not be guaranteed"
                ) from exc
            detail = f"; rollback error: {rollback_error}" if rollback_error else ""
            raise LegacyAdoptionError(
                f"legacy adoption failed: {exc}{detail}"
            ) from exc

        result = classify_database(connection)
        if result != CURRENT_VALID:
            raise LegacyAdoptionError(
                "post-adoption verification failed: expected "
                f"'{CURRENT_VALID}', got '{result}'; manual recovery required"
            )
        return result
    finally:
        connection.isolation_level = previous_isolation


def run_migrations(
    connection: sqlite3.Connection, backup_dir: Optional[str] = None
) -> int:
    """Apply pending versioned migrations sequentially to an initialized DB.

    Accepts only a ``current_valid`` database. Fresh, unadopted legacy,
    incompatible, unrelated, and future databases are refused before any write.
    A verified backup is created before the first pending step. Each step runs
    in its own explicit transaction together with its version update, and is
    validated before commit.

    Returns:
        The resulting schema version.

    Raises:
        MigrationError: if execution is refused or any step fails.
    """
    app_version = migration_utils.APP_SCHEMA_VERSION
    migration_utils.validate_registry(migration_utils.MIGRATIONS, app_version)

    classification = classify_database(connection)
    current = read_user_version(connection)
    older_supported = (
        classification == CURRENT_INVALID
        and current < app_version
        and schema_is_complete(connection)
    )
    if classification != CURRENT_VALID and not older_supported:
        raise MigrationError(
            f"refusing migrations on a '{classification}' database"
        )

    if current >= app_version:
        return current

    pending = [entry for entry in migration_utils.MIGRATIONS if entry[0] > current]
    if not pending:
        raise MigrationError(
            f"no migration registered for version {current + 1}; registry is incomplete"
        )

    db_path = _database_path(connection)
    backup_path = _reserve_backup_path(backup_dir or backup_utils.DEFAULT_BACKUP_DIR)
    try:
        _backup_to_reserved_path(db_path, backup_path)
        _verify_backup_contents(
            backup_path,
            connection,
            expected=(CURRENT_VALID, LEGACY, CURRENT_INVALID),
        )
    except Exception as exc:
        _safe_remove_empty(backup_path)
        if isinstance(exc, LegacyAdoptionError):
            raise MigrationError(str(exc)) from exc
        raise MigrationError(f"backup failed: {exc}") from exc

    previous_isolation = connection.isolation_level
    connection.isolation_level = None
    try:
        for version, _name, operation in pending:
            if version != current + 1:
                raise MigrationError(
                    f"refusing non-sequential migration {current} -> {version}"
                )
            connection.execute("BEGIN IMMEDIATE;")
            try:
                operation(connection)
                set_version(connection, version)
                if read_user_version(connection) != version or not schema_is_complete(
                    connection
                ):
                    raise MigrationError(
                        f"post-migration validation failed for version {version}"
                    )
                connection.execute("COMMIT;")
            except Exception as exc:
                rollback_error: Optional[sqlite3.DatabaseError] = None
                try:
                    connection.execute("ROLLBACK;")
                except sqlite3.DatabaseError as rollback_exc:
                    rollback_error = rollback_exc
                if connection.in_transaction:
                    raise MigrationError(
                        f"migration {current} -> {version} failed: {exc}; "
                        "transaction cleanup could not be guaranteed"
                    ) from exc
                detail = f"; rollback error: {rollback_error}" if rollback_error else ""
                raise MigrationError(
                    f"migration {current} -> {version} failed: {exc}{detail}"
                ) from exc
            current = version
        return current
    finally:
        connection.isolation_level = previous_isolation


def initialize_database_lifecycle(
    custom_path: Optional[str] = None, backup_dir: Optional[str] = None
) -> str:
    """Run the explicit startup database lifecycle for the configured path.

    Classification decides the path: fresh databases are initialized, verified
    legacy databases are adopted (with a verified backup), and versioned
    databases receive pending migrations. Unknown, incompatible, unrelated, and
    future databases are refused rather than modified.

    Returns:
        The post-startup classification.

    Raises:
        RuntimeError: if the database cannot be classified or prepared safely.
    """
    db_path = get_db_path(custom_path)
    connection = create_connection(db_path)
    try:
        classification = classify_database(connection)
        if classification == "fresh":
            initialize_fresh_database(connection)
            run_migrations(connection, backup_dir=backup_dir)
        elif classification == LEGACY:
            adopt_legacy_database(connection, backup_dir=backup_dir)
            run_migrations(connection, backup_dir=backup_dir)
        elif classification in (CURRENT_VALID, CURRENT_INVALID):
            run_migrations(connection, backup_dir=backup_dir)
        else:
            raise FreshInitializationError(
                f"refusing startup on a '{classification}' database"
            )
        return classify_database(connection)
    finally:
        connection.close()


def initialize_database(custom_path: Optional[str] = None) -> str:
    """Initialize database tables and indexes at the specified path or default.
    
    Args:
        custom_path: Optional custom path to SQLite database.
        
    Returns:
        str: Absolute or resolved database path initialized.
    """
    db_path = get_db_path(custom_path)
    with get_db_context(db_path) as conn:
        apply_schema(conn)
    return db_path


if __name__ == "__main__":
    target_path = sys.argv[1] if len(sys.argv) > 1 else None
    initialized_path = initialize_database(target_path)
    print(f"ScholarFlow database successfully initialized at: {initialized_path}")
