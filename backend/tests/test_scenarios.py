import psycopg
import pytest
from app.scenarios import seed_scenarios
from conftest import AUDITOR, FUNDER, OPERATOR, call


@pytest.mark.integration
def test_scenarios_are_balanced_and_cannot_duplicate_funding(db):
    with psycopg.connect(db) as conn:
        assert len(seed_scenarios(conn, OPERATOR, FUNDER, AUDITOR)) == 4
    assert call(db, AUDITOR, 'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance') == 0
    assert call(db, OPERATOR, 'SELECT count(*) FROM private.trade_view') == 5
    with psycopg.connect(db) as conn, pytest.raises(RuntimeError, match='already exist'):
        seed_scenarios(conn, OPERATOR, FUNDER, AUDITOR)
