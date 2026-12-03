"""Tortoise ORM 1.x context lifecycle."""
from __future__ import annotations

from contextlib import asynccontextmanager

from tortoise import Tortoise
from tortoise.context import TortoiseContext

MODELS = ["maru_lang.core.relation_db.models"]

_POSTGRES_PREFIXES = ("postgres://", "postgresql://", "asyncpg://")

# Constraints that ``generate_schemas`` cannot express. They are applied only
# when missing, so a normal start performs catalog lookups instead of DDL.
_OWNER_CHECK = """ALTER TABLE source_storage
    ADD CONSTRAINT source_storage_owner_check CHECK (
        (
            owner_type = 'system'
            AND owner_team_id IS NULL
            AND system_key IS NOT NULL
        )
        OR
        (
            owner_type = 'team'
            AND owner_team_id IS NOT NULL
            AND system_key IS NULL
        )
    )"""

_TYPE_CHECK = """ALTER TABLE source_storage
    ADD CONSTRAINT source_storage_type_check CHECK (
        (storage_type = 'managed' AND external_path IS NULL)
        OR (storage_type = 'external' AND external_path IS NOT NULL
            AND owner_type = 'system' AND owner_team_id IS NULL AND auto_attach = FALSE)
    )"""

_PERSONAL_INDEX = """CREATE UNIQUE INDEX uidx_team_personal_manager
    ON team (manager_id)
    WHERE is_personal = TRUE"""

_OWNER_NOT_NULL = "ALTER TABLE source_storage ALTER COLUMN owner_type SET NOT NULL"


async def _missing_schema_statements(connection) -> list[str]:
    """Return the one-time PostgreSQL statements this database still needs."""
    tables = {
        row["relname"]
        for row in await connection.execute_query_dict(
            "SELECT relname FROM pg_class "
            "WHERE relname IN ('source_storage', 'team') AND relkind = 'r'"
        )
    }
    if "source_storage" not in tables:
        # Schema bootstrap has not run yet; nothing can be altered.
        return []

    constraints = {
        row["conname"]
        for row in await connection.execute_query_dict(
            "SELECT c.conname FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid "
            "WHERE t.relname = 'source_storage'"
        )
    }
    not_null_rows = await connection.execute_query_dict(
        "SELECT a.attnotnull FROM pg_attribute a "
        "JOIN pg_class t ON t.oid = a.attrelid "
        "WHERE t.relname = 'source_storage' AND a.attname = 'owner_type' "
        "AND a.attnum > 0"
    )
    index_rows = await connection.execute_query_dict(
        "SELECT 1 AS present FROM pg_indexes "
        "WHERE tablename = 'team' AND indexname = 'uidx_team_personal_manager'"
    )

    statements: list[str] = []
    if not (not_null_rows and not_null_rows[0]["attnotnull"]):
        statements.append(_OWNER_NOT_NULL)
    if "source_storage_owner_check" not in constraints:
        statements.append(_OWNER_CHECK)
    if "source_storage_type_check" not in constraints:
        statements.append(_TYPE_CHECK)
    if not index_rows:
        statements.append(_PERSONAL_INDEX)
    return statements


async def ensure_postgres_schema(connection) -> bool:
    """Apply missing one-time constraints; return whether DDL was executed."""
    statements = await _missing_schema_statements(connection)
    if not statements:
        return False
    # Bounded lock acquisition keeps startup from hanging behind long transactions.
    await connection.execute_script(
        "SET lock_timeout = '5s';\n" + ";\n".join(statements)
        + ";\nRESET lock_timeout;"
    )
    return True


async def open_database(
    database_url: str, *, enable_global_fallback: bool = False
) -> TortoiseContext:
    """Open a DB context; ASGI servers opt into cross-task access."""
    return await Tortoise.init(
        db_url=database_url,
        modules={"models": MODELS},
        use_tz=True,
        _enable_global_fallback=enable_global_fallback,
    )


@asynccontextmanager
async def database_context(
    database_url: str,
    *,
    generate_schemas: bool = False,
    enable_global_fallback: bool = False,
):
    """Enter and close a Tortoise 1.x context explicitly."""
    context = await open_database(
        database_url, enable_global_fallback=enable_global_fallback
    )
    async with context:
        if generate_schemas:
            await context.generate_schemas()
            if database_url.startswith(_POSTGRES_PREFIXES):
                # Initial setup only. Until a migration runner exists, each
                # start repairs missing constraints but never rewrites them.
                await ensure_postgres_schema(context.db("default"))
        yield context
