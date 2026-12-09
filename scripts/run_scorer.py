"""Run the separately credentialed scorer using the ignored root configuration."""

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

if __name__ == '__main__':
    load_dotenv(ROOT / '.env', override=False)
    from app.scoring import score

    score()
