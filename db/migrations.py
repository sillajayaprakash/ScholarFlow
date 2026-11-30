"""Schema version inspection, classification, and versioned migrations.

Importing this module and calling :func:`classify_database` performs no writes.
The registered migration callables mutate only the caller-supplied connection
and only when invoked by the runner inside an explicit transaction.
"""

import sqlite3
from collections.abc import Iterable
from typing import Any, Dict, List, Tuple

BASELINE_VERSION = 1
APP_SCHEMA_VERSION = 2

FRESH = "fresh"
LEGACY = "legacy"
PARTIAL_LEGACY = "partial_legacy"
PARTIAL_LEGACY_UNSAFE = "partial_legacy_unsafe"
LEGACY_INVALID_DATA = "legacy_invalid_data"
INCOMPATIBLE = "incompatible"
UNRELATED = "unrelated"
CURRENT_VALID = "current_valid"
CURRENT_INVALID = "current_invalid"
FUTURE = "future"
CORRUPT = "corrupt"


class SchemaInspectionError(Exception):
    """Raised when the database metadata cannot be inspected safely."""


class VersionTransitionError(Exception):
    """Raised when a schema version change is not forward-only by one step."""


class RegistryError(Exception):
    """Raised when the migration registry is structurally invalid."""


def add_autonomous_settings(connection: sqlite3.Connection) -> None:
    """Create the singleton autonomous research configuration table (v2).

    Adds ``autonomous_settings`` with exactly one row (``id = 1``) and
    autonomous mode disabled by default. Existing tables and rows are never
    modified. The caller owns the transaction; this function never commits.
    """
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS autonomous_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
            topic TEXT NOT NULL DEFAULT '',
            frequency_seconds INTEGER NOT NULL DEFAULT 3600,
            next_run_at TEXT,
            last_run_at TEXT,
            last_outcome TEXT,
            status TEXT NOT NULL DEFAULT 'OFF',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.execute(
        "INSERT OR IGNORE INTO autonomous_settings (id) VALUES (1);"
    )


# Migration registry: tuples of (version, name, callable). Baseline version 1
# is not an entry; entries start at version 2 and must be contiguous.
MIGRATIONS: Tuple[Tuple[int, str, Any], ...] = (
    (2, "add_autonomous_settings", add_autonomous_settings),
)


# column: (name, declared type, notnull, primary key)
_COLUMNS: Dict[str, Tuple[Tuple[str, str, bool, bool], ...]] = {
    "papers": (
        ("id", "INTEGER", False, True),
        ("arxiv_id", "TEXT", False, False),
        ("title", "TEXT", True, False),
        ("authors", "TEXT", True, False),
        ("abstract", "TEXT", True, False),
        ("published_date", "TEXT", False, False),
        ("updated_date", "TEXT", False, False),
        ("source", "TEXT", True, False),
        ("paper_url", "TEXT", False, False),
        ("pdf_url", "TEXT", False, False),
        ("categories", "TEXT", False, False),
        ("relevance_score", "REAL", False, False),
        ("status", "TEXT", True, False),
        ("is_favorite", "INTEGER", True, False),
        ("created_at", "TIMESTAMP", False, False),
    ),
    "analyses": (
        ("id", "INTEGER", False, True),
        ("paper_id", "INTEGER", True, False),
        ("summary", "TEXT", True, False),
        ("research_problem", "TEXT", False, False),
        ("methodology", "TEXT", True, False),
        ("key_findings", "TEXT", True, False),
        ("limitations", "TEXT", True, False),
        ("contributions", "TEXT", False, False),
        ("relevance_explanation", "TEXT", False, False),
        ("model_name", "TEXT", True, False),
        ("created_at", "TIMESTAMP", False, False),
    ),
    "reading_plans": (
        ("id", "INTEGER", False, True),
        ("paper_id", "INTEGER", True, False),
        ("scheduled_date", "TEXT", True, False),
        ("priority", "TEXT", True, False),
        ("status", "TEXT", True, False),
        ("estimated_minutes", "INTEGER", False, False),
        ("progress_percent", "INTEGER", True, False),
        ("notes", "TEXT", False, False),
        ("created_at", "TIMESTAMP", False, False),
        ("completed_at", "TIMESTAMP", False, False),
    ),
    "weekly_briefs": (
        ("id", "INTEGER", False, True),
        ("week_start", "TEXT", True, False),
        ("week_end", "TEXT", True, False),
        ("content", "TEXT", True, False),
        ("papers_analyzed", "INTEGER", True, False),
        ("created_at", "TIMESTAMP", False, False),
    ),
    "agent_logs": (
        ("id", "INTEGER", False, True),
        ("run_id", "TEXT", True, False),
        ("event_type", "TEXT", True, False),
        ("tool_name", "TEXT", True, False),
        ("message", "TEXT", True, False),
        ("input_summary", "TEXT", False, False),
        ("output_summary", "TEXT", False, False),
        ("status", "TEXT", True, False),
        ("duration_ms", "INTEGER", False, False),
        ("created_at", "TIMESTAMP", False, False),
    ),
}

# table: ((from_column, references_table, references_column, on_delete), ...)
_FOREIGN_KEYS: Dict[str, Tuple[Tuple[str, str, str, str], ...]] = {
    "papers": (),
    "analyses": (("paper_id", "papers", "id", "CASCADE"),),
    "reading_plans": (("paper_id", "papers", "id", "CASCADE"),),
    "weekly_briefs": (),
    "agent_logs": (),
}

# table: (unique column tuples,)
_UNIQUE_COLUMNS: Dict[str, Tuple[Tuple[str, ...], ...]] = {
    "papers": (("arxiv_id",),),
    "analyses": (),
    "reading_plans": (),
    "weekly_briefs": (),
    "agent_logs": (),
}

TABLE_NAMES: Tuple[str, ...] = tuple(_COLUMNS)


def _validate_version_value(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise VersionTransitionError(f"{label} must be an integer, got {value!r}")
    if value < 0:
        raise VersionTransitionError(f"{label} must be non-negative, got {value!r}")
    return value


def set_version(connection: sqlite3.Connection, new_version: int) -> None:
    """Set ``PRAGMA user_version`` with forward-only, single-step enforcement.

    This function mutates the supplied connection and the underlying database.
    It must only be called inside the caller's transaction and only against an
    authorized database. The caller must use an explicit transaction
    (``isolation_level=None`` plus ``BEGIN IMMEDIATE``); otherwise SQLite may
    auto-commit the ``PRAGMA`` write. It never commits, rolls back, or starts a
    transaction itself.

    Allowed transitions: ``0 -> 1`` and ``N -> N + 1`` for ``N >= 1``.
    Rejected: same version, downgrades, skipped versions, and invalid values.

    Raises:
        VersionTransitionError: if the transition is not allowed.
        SchemaInspectionError: if the current version cannot be read.
    """
    current = read_user_version(connection)
    target = _validate_version_value(new_version, "new_version")
    if target == current:
        raise VersionTransitionError(
            f"refusing same-version assignment: {current} -> {target}"
        )
    if current == 0:
        if target != BASELINE_VERSION:
            raise VersionTransitionError(
                f"refusing {current} -> {target}; only 0 -> {BASELINE_VERSION} is allowed"
            )
    elif target != current + 1:
        raise VersionTransitionError(
            f"refusing {current} -> {target}; only single forward steps are allowed"
        )
    connection.execute(f"PRAGMA user_version = {target};")


def validate_registry(
    registry: Iterable[Any] = MIGRATIONS,
    app_version: int = APP_SCHEMA_VERSION,
) -> None:
    """Validate the migration registry structure and version coverage.

    Baseline version 1 is not a registry entry. Entries must start at version 2,
    be unique, strictly ascending, and contiguous through ``app_version``.

    Raises:
        RegistryError: if the registry or app version is invalid.
    """
    if isinstance(app_version, bool) or not isinstance(app_version, int):
        raise RegistryError(f"app_version must be an integer, got {app_version!r}")
    if app_version < BASELINE_VERSION:
        raise RegistryError(
            f"app_version must be >= {BASELINE_VERSION}, got {app_version!r}"
        )
    if isinstance(registry, (str, bytes)) or not isinstance(registry, Iterable):
        raise RegistryError("registry must be an iterable of migration entries")

    versions: List[int] = []
    for entry in registry:
        if isinstance(entry, (str, bytes)) or not isinstance(entry, Iterable):
            raise RegistryError(f"invalid registry entry: {entry!r}")
        parts = tuple(entry)
        if len(parts) < 2:
            raise RegistryError(f"registry entry needs (version, name, ...): {entry!r}")
        version = parts[0]
        if isinstance(version, bool) or not isinstance(version, int):
            raise RegistryError(f"migration version must be an integer: {version!r}")
        if version < BASELINE_VERSION + 1:
            raise RegistryError(
                f"migration versions must start at {BASELINE_VERSION + 1}: {version!r}"
            )
        if version > app_version:
            raise RegistryError(
                f"migration version {version} exceeds app_version {app_version}"
            )
        versions.append(version)

    if app_version == BASELINE_VERSION:
        if versions:
            raise RegistryError(
                f"app_version {app_version} requires an empty registry, got {versions}"
            )
        return

    expected = list(range(BASELINE_VERSION + 1, app_version + 1))
    if versions != expected:
        raise RegistryError(
            f"registry versions {versions} do not match required contiguous "
            f"sequence {expected}"
        )


def read_user_version(connection: sqlite3.Connection) -> int:
    """Return ``PRAGMA user_version`` without modifying the database.

    Raises:
        SchemaInspectionError: if the value is missing, not an integer, or
            negative (corrupt metadata).
    """
    try:
        row = connection.execute("PRAGMA user_version").fetchone()
    except sqlite3.DatabaseError as exc:
        raise SchemaInspectionError(f"unable to read user_version: {exc}") from exc
    value = row[0] if row else 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise SchemaInspectionError(f"invalid user_version: {value!r}")
    return value


def _table_names(connection: sqlite3.Connection) -> set:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table';"
    ).fetchall()
    return {row[0] for row in rows}


def _columns(connection: sqlite3.Connection, table: str) -> List[Tuple[str, str, bool, bool]]:
    rows = connection.execute(f'PRAGMA table_info("{table}");').fetchall()
    return [(row[1], str(row[2]).upper(), bool(row[3]), bool(row[5])) for row in rows]


def _is_compatible_table(connection: sqlite3.Connection, table: str) -> bool:
    expected = _COLUMNS[table]
    actual = _columns(connection, table)
    actual_by_name = {column[0]: column for column in actual}
    position = 0
    for name, type_name, notnull, primary_key in expected:
        column = actual_by_name.get(name)
        if column is None:
            return False
        if column[1] != type_name or column[2] != notnull or column[3] != primary_key:
            return False
        found = next(
            (index for index, entry in enumerate(actual) if entry[0] == name), None
        )
        if found is None or found < position:
            return False
        position = found
    if not _has_unique(connection, table):
        return False
    if not _has_foreign_keys(connection, table):
        return False
    return True


def _has_unique(connection: sqlite3.Connection, table: str) -> bool:
    required = set(_UNIQUE_COLUMNS.get(table, ()))
    if not required:
        return True
    for row in connection.execute(f'PRAGMA index_list("{table}");').fetchall():
        index_name, is_unique = row[1], bool(row[2])
        if not is_unique:
            continue
        columns = tuple(
            entry[2]
            for entry in connection.execute(
                f'PRAGMA index_info("{index_name}");'
            ).fetchall()
        )
        required.discard(columns)
    return not required


def _has_foreign_keys(connection: sqlite3.Connection, table: str) -> bool:
    expected = set(_FOREIGN_KEYS.get(table, ()))
    if not expected:
        return True
    for row in connection.execute(f'PRAGMA foreign_key_list("{table}");').fetchall():
        actual = (row[3], row[2], row[4], str(row[6]).upper())
        expected.discard(actual)
    return not expected


def _has_foreign_key_violations(connection: sqlite3.Connection) -> bool:
    try:
        return bool(connection.execute("PRAGMA foreign_key_check;").fetchall())
    except sqlite3.DatabaseError as exc:
        raise SchemaInspectionError(f"unable to run foreign_key_check: {exc}") from exc


def _complete_and_compatible(connection: sqlite3.Connection, present: Iterable[str]) -> bool:
    present = set(present)
    if not present.issuperset(TABLE_NAMES):
        return False
    return all(_is_compatible_table(connection, table) for table in TABLE_NAMES)


def schema_is_complete(connection: sqlite3.Connection) -> bool:
    """Return True if all baseline tables exist with compatible structure."""
    return _complete_and_compatible(connection, _table_names(connection))


def classify_database(connection: sqlite3.Connection) -> str:
    """Classify an already-open database without writing anything.

    Returns one of the module-level classification constants. Raises
    :class:`SchemaInspectionError` for corrupt metadata.
    """
    try:
        version = read_user_version(connection)
        if version > APP_SCHEMA_VERSION:
            return FUTURE
        tables = _table_names(connection)
        recognized = tables.intersection(TABLE_NAMES)
        if version == 0:
            if not tables:
                return FRESH
            if not recognized:
                return UNRELATED
            if not all(_is_compatible_table(connection, t) for t in recognized):
                return INCOMPATIBLE
            if "papers" not in recognized:
                return PARTIAL_LEGACY_UNSAFE
            if _has_foreign_key_violations(connection):
                return LEGACY_INVALID_DATA
            if recognized == set(TABLE_NAMES):
                return LEGACY
            return PARTIAL_LEGACY
        if version <= APP_SCHEMA_VERSION and _complete_and_compatible(
            connection, recognized
        ):
            # A complete, compatible schema at or below the app version is valid;
            # if it is older than the app version it is simply pending migration.
            return CURRENT_VALID
        return CURRENT_INVALID
    except SchemaInspectionError:
        raise
    except sqlite3.DatabaseError as exc:
        raise SchemaInspectionError(f"corrupt database metadata: {exc}") from exc