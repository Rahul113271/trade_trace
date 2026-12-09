"""Durable advisory queue, polled while the web service is awake.
Separate database credential; no settlement/funding permissions.
Each job and its score commit together. Crashes leave the job pending.
"""

import hashlib
import logging
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

logger = logging.getLogger('tradetrace')


def process_jobs(limit=10):
    # Heavy ML imports stay off the request path and are skipped when disabled.
    import joblib

    from .scoring import predict

    artifact = None
    try:
        path = Path(os.environ['MODEL_PATH'])
        if hashlib.sha256(path.read_bytes()).hexdigest() != os.environ['MODEL_SHA256']:
            raise ValueError('Model digest mismatch')
        artifact = joblib.load(path)
    except (OSError, KeyError, ValueError):
        logger.warning('{"event":"scoring_model_unavailable"}')
    processed = 0
    for _ in range(limit):
        with psycopg.connect(os.environ['SCORER_DATABASE_URL'], connect_timeout=5) as conn:
            conn.execute("SET LOCAL statement_timeout='10s'")
            job = conn.execute('SELECT private.next_score_job()').fetchone()[0]
            if not job:
                break
            status = 'unavailable'
            if artifact is not None and job['snapshot'] is not None:
                try:
                    with conn.transaction():
                        probability, details = predict(artifact, job['snapshot'])
                        conn.execute(
                            'SELECT private.save_score(%s,%s,%s,%s,%s)',
                            (
                                job['trade_id'],
                                probability,
                                artifact['version'],
                                job['snapshot']['snapshot_at'],
                                Jsonb(details),
                            ),
                        )
                    status = 'scored'
                except Exception:
                    # No model internals, SQL or credentials in errors presented to users.
                    status = 'failed'
                    logger.warning('{"event":"scoring_prediction_failed"}')
            conn.execute('SELECT private.finish_score_job(%s,%s)', (job['trade_id'], status))
            processed += 1
    return processed


def worker_loop(stop):
    while not stop.is_set():
        try:
            process_jobs()
        except Exception:
            logger.warning('{"event":"scoring_worker_unavailable"}')
        stop.wait(15)
