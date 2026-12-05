"""Transactional, checksum-verified forward SQL migrations (administrator only)."""
import hashlib
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / 'supabase' / 'migrations'


def migrate(conn, directory=MIGRATIONS):
    applied = []
    with conn.transaction():
        conn.execute('SELECT pg_advisory_xact_lock(742019361)')
        conn.execute('''CREATE TABLE IF NOT EXISTS private.schema_migrations (
            version text PRIMARY KEY, sha256 text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
        conn.execute('REVOKE ALL ON private.schema_migrations FROM PUBLIC,tt_app,tt_scorer')
        conn.execute('ALTER TABLE private.schema_migrations ENABLE ROW LEVEL SECURITY')
        conn.execute('ALTER TABLE private.schema_migrations FORCE ROW LEVEL SECURITY')
        known = dict(conn.execute('SELECT version,sha256 FROM private.schema_migrations').fetchall())
        files = sorted(directory.glob('*.sql'))
        if set(known) - {p.name for p in files}:
            raise RuntimeError('Database has migrations missing from this checkout')
        for path in files:
            source = path.read_text(encoding='utf-8').replace('\r\n', '\n')
            digest = hashlib.sha256(source.encode()).hexdigest()
            if path.name in known:
                if known[path.name] != digest:
                    raise RuntimeError('Applied migration checksum changed: ' + path.name)
                continue
            conn.execute(source)
            conn.execute('INSERT INTO private.schema_migrations(version,sha256) VALUES(%s,%s)',
                         (path.name, digest))
            applied.append(path.name)
    return applied
