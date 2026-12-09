"""Replay only complete transactions that PostgreSQL conclusively aborted."""

import random
import time

import psycopg


def run_transaction(open_connection, operation, attempts=3):
    """operation must have no external effects; preserve its idempotency key.

    The context must commit on exit. 40001/40P01 mean no transaction committed.
    Network, lock-timeout and unknown-commit errors deliberately propagate.
    """
    if not 1 <= attempts <= 5:
        raise ValueError('Retry budget must be between one and five')
    for attempt in range(attempts):
        try:
            with open_connection() as conn:
                result = operation(conn)
            return result
        except (psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected):
            if attempt == attempts - 1:
                raise
            time.sleep(random.uniform(0.01, 0.03) * 2**attempt)
