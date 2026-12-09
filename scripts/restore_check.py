"""Restore a private-schema backup into a pre-created empty rehearsal database."""

import os
import subprocess
import tempfile
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict


def client_env(url):
    parsed = conninfo_to_dict(url)
    env = os.environ.copy()
    mapping = {
        'host': 'PGHOST',
        'port': 'PGPORT',
        'user': 'PGUSER',
        'password': 'PGPASSWORD',
        'dbname': 'PGDATABASE',
        'sslmode': 'PGSSLMODE',
        'sslrootcert': 'PGSSLROOTCERT',
    }
    # Do not accidentally reuse a source password, database, or connection service
    # when the target deliberately omits that setting (e.g. local trust auth).
    for name in list(env):
        if name.startswith('PG'):
            env.pop(name)
    for key, value in parsed.items():
        if key in mapping:
            env[mapping[key]] = value
    return env


def main():
    source = os.environ['BACKUP_SOURCE_URL']
    target = os.environ['BACKUP_TARGET_URL']
    if not conninfo_to_dict(target).get('dbname', '').endswith('_restore_test'):
        raise RuntimeError('Target name must end with _restore_test')
    if source == target:
        raise RuntimeError('Source and target must differ')
    with psycopg.connect(target) as conn:
        if conn.execute("SELECT 1 FROM pg_namespace WHERE nspname='private'").fetchone():
            raise RuntimeError('Target already contains private schema; refusing overwrite')
    with tempfile.TemporaryDirectory(prefix='tradetrace-restore-') as temp:
        backup = Path(temp) / 'private.dump'
        subprocess.run(['pg_dump', '-Fc', '--schema=private', '-f', str(backup)], env=client_env(source), check=True)
        subprocess.run(
            [
                'pg_restore',
                '--exit-on-error',
                '--single-transaction',
                '-d',
                conninfo_to_dict(target)['dbname'],
                str(backup),
            ],
            env=client_env(target),
            check=True,
        )
    with psycopg.connect(target) as conn:
        unbalanced = conn.execute(
            'SELECT count(*) FROM (SELECT batch_id,asset FROM private.entries GROUP BY batch_id,asset HAVING sum(delta)<>0) q'
        ).fetchone()[0]
        cash_bad = conn.execute(
            "SELECT count(*) FROM private.accounts a WHERE cash_paise<>coalesce((SELECT sum(delta) FROM private.entries e WHERE e.account_id=a.id AND asset='INR'),0)"
        ).fetchone()[0]
        shares_bad = conn.execute(
            'SELECT count(*) FROM private.positions p WHERE quantity<>coalesce((SELECT sum(delta) FROM private.entries e WHERE e.account_id=p.account_id AND asset=p.symbol),0)'
        ).fetchone()[0]
        if unbalanced or cash_bad or shares_bad:
            raise RuntimeError('Restored database failed reconciliation')
        batches = conn.execute('SELECT count(*) FROM private.batches').fetchone()[0]
        entries = conn.execute('SELECT count(*) FROM private.entries').fetchone()[0]
    print(f'Restore and reconciliation passed: {batches} batches, {entries} entries')


if __name__ == '__main__':
    main()
