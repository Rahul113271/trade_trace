"""Apply reviewed forward migrations; never reads the application's .env."""
import os
from pathlib import Path
import sys
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.migrations import migrate

if __name__ == '__main__':
    with psycopg.connect(os.environ['MIGRATION_DATABASE_URL']) as conn:
        versions = migrate(conn)
    print('Applied: ' + (', '.join(versions) or 'already current'))
