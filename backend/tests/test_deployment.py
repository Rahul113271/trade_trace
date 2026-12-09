import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_scorer_deployment_pins_reviewed_artifact_and_separate_credentials():
    config = yaml.safe_load((ROOT / 'render.yaml').read_text())
    assert len(config['services']) == 1
    api = config['services'][0]
    worker = yaml.safe_load((ROOT / 'render.scoring.optional.yaml').read_text())['services'][0]
    env = {item['key']: item for item in worker['envVars']}
    assert worker['type'] == 'cron' and worker['schedule'] == '*/15 * * * *'
    assert 'DATABASE_URL' not in env and env['SCORER_DATABASE_URL']['sync'] is False
    digest = hashlib.sha256((ROOT / 'models/settlement-hgb-v3.joblib').read_bytes()).hexdigest()
    assert env['MODEL_SHA256']['value'] == digest
    assert api['healthCheckPath'] == '/ready'
    compose = yaml.safe_load((ROOT / 'compose.yaml').read_text())
    assert compose['services']['api']['depends_on']['migrate']['condition'] == 'service_completed_successfully'
    assert 'MIGRATION_DATABASE_URL' not in compose['services']['api']['environment']


def test_browser_csp_has_no_inline_script_permission():
    config = json.loads((ROOT / 'frontend/vercel.json').read_text())
    headers = {h['key']: h['value'] for h in config['headers'][0]['headers']}
    assert "script-src 'self';" in headers['Content-Security-Policy']
    assert "frame-ancestors 'none'" in headers['Content-Security-Policy']
