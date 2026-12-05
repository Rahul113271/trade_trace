"""Start the local FastAPI service using the project's ignored root .env."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from dotenv import load_dotenv
import uvicorn

if __name__ == '__main__':
    load_dotenv(ROOT / '.env', override=False)
    if not os.getenv('DATABASE_URL'):
        raise SystemExit('Database connection is not configured yet. Set DATABASE_URL in the root .env using the dedicated tt_app role.')
    uvicorn.run('app.main:app', host='127.0.0.1', port=8000, access_log=False)
