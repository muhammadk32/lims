"""One-time migration: copy all data from the SQLite database into PostgreSQL.

Run this on the NEW server AFTER:
  1. .env has DATABASE_URL=postgresql://...
  2. `pip install psycopg2-binary` is done
  3. `flask db upgrade` has created the empty schema in Postgres

Usage:
    python -m scripts.migrate_sqlite_to_pg --sqlite instance/database.db
    python -m scripts.migrate_sqlite_to_pg --sqlite instance/database.db --dry-run

Notes:
- Reads through SQLAlchemy so SQLite values (datetimes, booleans, JSON)
  are converted to proper Python types before being written to Postgres.
- Tables are inserted in foreign-key dependency order.
- `alembic_version` is skipped (Postgres schema is already stamped).
- Postgres sequences are reset afterwards so new inserts don't collide.
"""
import argparse
import os
import sys

from sqlalchemy import create_engine, inspect, text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--sqlite', default='instance/database.db',
        help='Path to the SQLite database file (default: instance/database.db)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Report row counts without writing anything')
    args = parser.parse_args()

    if not os.path.exists(args.sqlite):
        sys.exit(f'ERROR: SQLite file not found: {args.sqlite}')

    # Force-import every module's models.py — some models (e.g. results)
    # are only imported lazily inside route functions, so a plain
    # create_app() does not register their tables in db.metadata.
    import importlib
    import pkgutil
    import modules
    for m in pkgutil.iter_modules(modules.__path__):
        name = 'modules.' + m.name
        try:
            pkg = importlib.import_module(name)
            if hasattr(pkg, '__path__'):
                for sub in pkgutil.iter_modules(pkg.__path__):
                    if sub.name == 'models':
                        importlib.import_module(name + '.models')
        except Exception:
            pass
    import core.models  # noqa: F401

    from app import create_app
    from extensions import db

    app = create_app()
    app.app_context().push()

    pg_engine = db.engine
    sqlite_engine = create_engine(f'sqlite:///{os.path.abspath(args.sqlite)}')

    metadata = db.metadata
    sqlite_tables = set(inspect(sqlite_engine).get_table_names())
    pg_tables = set(inspect(pg_engine).get_table_names())

    tables = [t for t in metadata.sorted_tables if t.name != 'alembic_version']

    total_rows = 0
    with pg_engine.begin() as pg_conn, sqlite_engine.connect() as lite_conn:
        # SQLite never enforced FK constraints, so the source DB contains
        # orphaned rows (dead links to deleted parents). Postgres validates
        # FKs on insert, so disable trigger-based FK checks for the load.
        # Requires a superuser connection (run with DATABASE_URL=postgres...).
        pg_conn.execute(text("SET session_replication_role = 'replica'"))
        try:
            for table in tables:
                name = table.name
                if name not in sqlite_tables:
                    print(f'  skip {name}: not present in SQLite')
                    continue
                if name not in pg_tables:
                    print(f'  skip {name}: not present in Postgres schema')
                    continue

                rows = lite_conn.execute(table.select()).mappings().all()
                if not rows:
                    print(f'  {name}: 0 rows')
                    continue

                if args.dry_run:
                    print(f'  {name}: {len(rows)} rows (dry-run)')
                    total_rows += len(rows)
                    continue

                # Insert in chunks; bind params use column names shared by both DBs.
                # Strip NUL bytes — Postgres text fields reject 0x00, SQLite allows them.
                for i in range(0, len(rows), 500):
                    chunk = [
                        {k: (v.replace('\x00', '') if isinstance(v, str) else v)
                         for k, v in r.items()}
                        for r in rows[i:i + 500]
                    ]
                    pg_conn.execute(table.insert(), chunk)
                print(f'  {name}: {len(rows)} rows inserted')
                total_rows += len(rows)

            if not args.dry_run:
                _reset_sequences(pg_conn, metadata)
        finally:
            pg_conn.execute(text("SET session_replication_role = 'origin'"))

    print(f'\nDone. {total_rows} rows {"would be " if args.dry_run else ""}copied.')
    if args.dry_run:
        print('Re-run without --dry-run to actually migrate.')


def _reset_sequences(pg_conn, metadata):
    """Advance Postgres sequences past the max imported id values."""
    for table in metadata.sorted_tables:
        for col in table.columns:
            if not col.primary_key:
                continue
            seq = pg_conn.execute(text(
                "SELECT pg_get_serial_sequence(:tbl, :col)"
            ), {'tbl': table.name, 'col': col.name}).scalar()
            if not seq:
                continue
            max_id = pg_conn.execute(text(
                f'SELECT MAX("{col.name}") FROM "{table.name}"'
            )).scalar()
            if max_id is not None:
                pg_conn.execute(text(
                    "SELECT setval(:seq, :val)"), {'seq': seq, 'val': max_id})
                print(f'  sequence {table.name}.{col.name} -> {max_id}')


if __name__ == '__main__':
    main()
