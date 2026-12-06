-- Transactionally maintained summary: no stale refresh window for balances.
CREATE TABLE private.journal_totals (
 account_id uuid NOT NULL REFERENCES private.accounts,
 asset text NOT NULL, journal_balance numeric NOT NULL,
 PRIMARY KEY(account_id,asset)
);
ALTER TABLE private.journal_totals OWNER TO tt_owner;
ALTER TABLE private.journal_totals ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.journal_totals FORCE ROW LEVEL SECURITY;
CREATE POLICY total_read ON private.journal_totals FOR SELECT TO tt_owner
 USING(private.allowed('read',account_id));
CREATE POLICY total_integrity ON private.journal_totals TO tt_integrity
 USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON private.journal_totals TO tt_integrity;
INSERT INTO private.journal_totals SELECT account_id,asset,sum(delta) FROM private.entries GROUP BY account_id,asset;
CREATE FUNCTION private.accumulate_entry() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 INSERT INTO private.journal_totals VALUES(NEW.account_id,NEW.asset,NEW.delta)
 ON CONFLICT(account_id,asset) DO UPDATE SET journal_balance=private.journal_totals.journal_balance+EXCLUDED.journal_balance;
 RETURN NEW;
END $$;
GRANT CREATE ON SCHEMA private TO tt_integrity;
ALTER FUNCTION private.accumulate_entry() OWNER TO tt_integrity;
REVOKE CREATE ON SCHEMA private FROM tt_integrity;
REVOKE ALL ON FUNCTION private.accumulate_entry() FROM PUBLIC;
CREATE TRIGGER entry_summary AFTER INSERT ON private.entries FOR EACH ROW EXECUTE FUNCTION private.accumulate_entry();
CREATE OR REPLACE VIEW private.reconciliation_view WITH(security_barrier=true) AS
 SELECT a.id AS account_id,'INR'::text AS asset,a.cash_paise AS balance,
 coalesce(j.journal_balance,0) AS journal_balance
 FROM private.accounts a LEFT JOIN private.journal_totals j ON j.account_id=a.id AND j.asset='INR'
 WHERE private.allowed('read',a.id)
 UNION ALL
 SELECT p.account_id,p.symbol,p.quantity,coalesce(j.journal_balance,0)
 FROM private.positions p LEFT JOIN private.journal_totals j ON j.account_id=p.account_id AND j.asset=p.symbol
 WHERE private.allowed('read',p.account_id);
-- Evaluate scope sets once, rather than executing a definer lookup for every row.
CREATE FUNCTION private.scope_resources(perm text) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT resource FROM private.permissions WHERE actor=(select private.actor_id()) AND permission=perm
$$;
ALTER FUNCTION private.scope_resources(text) OWNER TO tt_owner;
REVOKE ALL ON FUNCTION private.scope_resources(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.scope_resources(text) TO tt_app;
ALTER POLICY trade_read ON private.trades USING(
 id IN(SELECT private.scope_resources('read')) OR id IN(SELECT private.scope_resources('settle')));
CREATE OR REPLACE VIEW private.trade_view WITH(security_barrier=true) AS
 SELECT t.id,t.label,t.buyer,t.seller,t.symbol,t.quantity,t.price_paise,t.deadline,t.status,
 t.id IN(SELECT private.scope_resources('settle')) AS can_settle
 FROM private.trades t WHERE t.id IN(SELECT private.scope_resources('read'));
-- Existing permissions PK and trade PK support scoped lookups. A deadline-only
-- index was tested and rejected: it did not improve the security-barrier plan.
