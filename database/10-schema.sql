BEGIN;
CREATE SCHEMA private AUTHORIZATION tt_owner;
SET ROLE tt_owner;
SET search_path = private, pg_catalog;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
CREATE TABLE permissions (
  actor uuid NOT NULL, permission text NOT NULL CHECK(permission IN ('read','settle','fund')),
  resource uuid NOT NULL, PRIMARY KEY(actor, permission, resource)
);
CREATE TABLE accounts (
  id uuid PRIMARY KEY, name text NOT NULL, kind text NOT NULL CHECK(kind IN ('client','reserve','equity')),
  cash_paise bigint NOT NULL CHECK(kind='equity' OR cash_paise >= 0)
);
CREATE TABLE positions (
  account_id uuid REFERENCES accounts, symbol text NOT NULL,
  quantity bigint NOT NULL, PRIMARY KEY(account_id,symbol)
);
CREATE TABLE trades (
  id uuid PRIMARY KEY, label text NOT NULL, buyer uuid NOT NULL REFERENCES accounts,
  seller uuid NOT NULL REFERENCES accounts, symbol text NOT NULL CHECK(symbol ~ '^[A-Z][A-Z0-9.]{0,15}$' AND symbol<>'INR'),
  quantity bigint NOT NULL CHECK(quantity > 0 AND quantity <= 100000000),
  price_paise bigint NOT NULL CHECK(price_paise > 0 AND price_paise <= 100000000),
  deadline timestamptz NOT NULL, status text NOT NULL DEFAULT 'open' CHECK(status IN ('open','settled')),
  CHECK(buyer <> seller)
);
CREATE TABLE batches (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), trade_id uuid UNIQUE REFERENCES trades,
  account_id uuid REFERENCES accounts, kind text NOT NULL CHECK(kind IN ('opening','funding','settlement')),
  actor uuid NOT NULL, request_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE entries (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, batch_id uuid NOT NULL REFERENCES batches,
  account_id uuid NOT NULL REFERENCES accounts, asset text NOT NULL, delta bigint NOT NULL CHECK(delta <> 0)
);
CREATE TABLE requests (
  actor uuid NOT NULL, operation text NOT NULL, request_id uuid NOT NULL,
  payload jsonb NOT NULL, result jsonb, PRIMARY KEY(actor,operation,request_id)
);
CREATE TABLE attempts (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, trade_id uuid NOT NULL REFERENCES trades,
  actor uuid NOT NULL, request_id uuid NOT NULL, outcome text NOT NULL,
  cash_shortfall_paise bigint NOT NULL DEFAULT 0, shares_shortfall bigint NOT NULL DEFAULT 0,
  batch_id uuid REFERENCES batches, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE scores (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, trade_id uuid NOT NULL REFERENCES trades,
  probability double precision NOT NULL CHECK(probability BETWEEN 0 AND 1),
  model_version text NOT NULL, snapshot_at timestamptz NOT NULL, scored_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  features jsonb NOT NULL
);
CREATE TABLE write_limits (actor uuid PRIMARY KEY, window_start timestamptz NOT NULL, count integer NOT NULL);
CREATE FUNCTION check_position() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
BEGIN
 IF NEW.quantity<0 AND NOT EXISTS(SELECT 1 FROM private.accounts WHERE id=NEW.account_id AND kind='equity') THEN
  RAISE EXCEPTION 'Negative client position' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER positive_position BEFORE INSERT OR UPDATE ON positions FOR EACH ROW EXECUTE FUNCTION check_position();
CREATE FUNCTION actor_id() RETURNS uuid LANGUAGE sql STABLE SET search_path=pg_catalog,private AS $$
 SELECT nullif(current_setting('app.actor',true),'')::uuid
$$;
CREATE FUNCTION allowed(p_permission text, p_resource uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT EXISTS(SELECT 1 FROM private.permissions WHERE actor=private.actor_id() AND permission=p_permission AND resource=p_resource)
$$;
CREATE FUNCTION require_permission(p_permission text,p_resource uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF NOT private.allowed(p_permission,p_resource) THEN
  RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501';
 END IF;
END $$;
CREATE FUNCTION consume_write_limit() RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE n integer;
BEGIN
 IF private.actor_id() IS NULL THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
 INSERT INTO private.write_limits VALUES(private.actor_id(),clock_timestamp(),1)
 ON CONFLICT(actor) DO UPDATE SET
 count=CASE WHEN write_limits.window_start < clock_timestamp()-interval '1 minute' THEN 1 ELSE write_limits.count+1 END,
 window_start=CASE WHEN write_limits.window_start < clock_timestamp()-interval '1 minute' THEN clock_timestamp() ELSE write_limits.window_start END
 RETURNING count INTO n;
 RETURN n<=30;
END $$;
CREATE FUNCTION begin_request(op text, rid uuid, body jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
DECLARE r private.requests;
BEGIN
 INSERT INTO private.requests VALUES(private.actor_id(),op,rid,body,NULL) ON CONFLICT DO NOTHING;
 SELECT * INTO r FROM private.requests WHERE actor=private.actor_id() AND operation=op AND request_id=rid FOR UPDATE;
 IF r.payload<>body THEN RAISE EXCEPTION 'Idempotency conflict' USING ERRCODE='22023'; END IF;
 RETURN r.result;
END $$;
CREATE FUNCTION settle(tid uuid,rid uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
<<posting>>
DECLARE t private.trades; result jsonb; bid uuid; cash bigint; shares bigint; cost bigint; short_cash bigint; short_shares bigint;
BEGIN
 PERFORM private.require_permission('settle',tid);
 result:=private.begin_request('settle',rid,jsonb_build_object('trade_id',tid));
 IF result IS NOT NULL THEN RETURN result; END IF;
 SELECT * INTO STRICT t FROM private.trades WHERE id=tid FOR UPDATE;
 IF t.status='settled' THEN
  SELECT id INTO bid FROM private.batches WHERE trade_id=tid;
  result:=jsonb_build_object('status','settled','batch_id',bid);
 ELSE
  -- All posting paths lock accounts first, ascending UUID, then positions.
  PERFORM id FROM private.accounts WHERE id IN(t.buyer,t.seller) ORDER BY id FOR UPDATE;
  INSERT INTO private.positions VALUES(t.buyer,t.symbol,0),(t.seller,t.symbol,0) ON CONFLICT DO NOTHING;
  PERFORM account_id FROM private.positions WHERE account_id IN(t.buyer,t.seller) AND symbol=t.symbol ORDER BY account_id,symbol FOR UPDATE;
  SELECT cash_paise INTO cash FROM private.accounts WHERE id=t.buyer;
  SELECT quantity INTO shares FROM private.positions WHERE account_id=t.seller AND symbol=t.symbol;
  cost:=t.quantity*t.price_paise;
  short_cash:=greatest(0,cost-cash); short_shares:=greatest(0,t.quantity-shares);
  IF short_cash>0 OR short_shares>0 THEN
   INSERT INTO private.attempts(trade_id,actor,request_id,outcome,cash_shortfall_paise,shares_shortfall)
   VALUES(tid,private.actor_id(),rid,'insufficient_resources',short_cash,short_shares);
   result:=jsonb_build_object('status','insufficient_resources','cash_shortfall_paise',short_cash,'shares_shortfall',short_shares);
  ELSE
   INSERT INTO private.batches(trade_id,kind,actor,request_id) VALUES(tid,'settlement',private.actor_id(),rid) RETURNING id INTO bid;
   INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES
    (bid,t.buyer,'INR',-cost),(bid,t.seller,'INR',cost),
    (bid,t.buyer,t.symbol,t.quantity),(bid,t.seller,t.symbol,-t.quantity);
   UPDATE private.accounts SET cash_paise=cash_paise+CASE WHEN id=t.buyer THEN -cost ELSE cost END WHERE id IN(t.buyer,t.seller);
   UPDATE private.positions SET quantity=quantity+CASE WHEN account_id=t.buyer THEN t.quantity ELSE -t.quantity END
    WHERE account_id IN(t.buyer,t.seller) AND symbol=t.symbol;
   UPDATE private.trades SET status='settled' WHERE id=tid;
   INSERT INTO private.attempts(trade_id,actor,request_id,outcome,batch_id) VALUES(tid,private.actor_id(),rid,'settled',bid);
   result:=jsonb_build_object('status','settled','batch_id',bid);
  END IF;
 END IF;
 UPDATE private.requests SET result=posting.result WHERE actor=private.actor_id() AND operation='settle' AND request_id=rid;
 RETURN result;
END $$;
CREATE FUNCTION top_up(aid uuid,amount bigint,rid uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
<<posting>>
DECLARE reserve_id uuid; bid uuid; result jsonb; available bigint;
BEGIN
 PERFORM private.require_permission('fund',aid);
 IF amount<=0 OR amount>10000000000 THEN RAISE EXCEPTION 'Invalid amount' USING ERRCODE='22023'; END IF;
 result:=private.begin_request('fund',rid,jsonb_build_object('account_id',aid,'amount_paise',amount));
 IF result IS NOT NULL THEN RETURN result; END IF;
 SELECT id INTO STRICT reserve_id FROM private.accounts WHERE kind='reserve';
 IF NOT EXISTS(SELECT 1 FROM private.accounts WHERE id=aid AND kind='client') THEN RAISE EXCEPTION 'Invalid target' USING ERRCODE='22023'; END IF;
 PERFORM id FROM private.accounts WHERE id IN(aid,reserve_id) ORDER BY id FOR UPDATE;
 SELECT cash_paise INTO available FROM private.accounts WHERE id=reserve_id;
 IF available<amount THEN RAISE EXCEPTION 'Reserve exhausted' USING ERRCODE='22023'; END IF;
 INSERT INTO private.batches(account_id,kind,actor,request_id) VALUES(aid,'funding',private.actor_id(),rid) RETURNING id INTO bid;
 INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(bid,reserve_id,'INR',-amount),(bid,aid,'INR',amount);
 UPDATE private.accounts SET cash_paise=cash_paise+CASE WHEN id=aid THEN amount ELSE -amount END WHERE id IN(aid,reserve_id);
 result:=jsonb_build_object('status','funded','batch_id',bid);
 UPDATE private.requests SET result=posting.result WHERE actor=private.actor_id() AND operation='fund' AND request_id=rid;
 RETURN result;
END $$;
-- A deferred check verifies every newly posted batch is balanced per asset.
CREATE FUNCTION check_batch() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF EXISTS(SELECT asset FROM private.entries WHERE batch_id=NEW.batch_id GROUP BY asset HAVING sum(delta)<>0) THEN
  RAISE EXCEPTION 'Unbalanced batch' USING ERRCODE='23514';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER balanced_batch AFTER INSERT ON entries DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_batch();
CREATE VIEW trade_view WITH(security_barrier=true) AS
 SELECT t.*,private.allowed('settle',t.id) AS can_settle FROM trades t WHERE private.allowed('read',t.id);
CREATE VIEW account_view WITH(security_barrier=true) AS
 SELECT a.*,private.allowed('fund',a.id) AS can_fund FROM accounts a WHERE private.allowed('read',a.id);
CREATE VIEW timeline_view WITH(security_barrier=true) AS
 SELECT a.* FROM attempts a WHERE private.allowed('read',a.trade_id);
CREATE VIEW score_view WITH(security_barrier=true) AS
 SELECT s.* FROM scores s WHERE private.allowed('read',s.trade_id);
CREATE VIEW batch_view WITH(security_barrier=true) AS
 SELECT b.*, (SELECT count(*) FROM entries e WHERE e.batch_id=b.id AND asset='INR') AS cash_entries,
 (SELECT count(*) FROM entries e WHERE e.batch_id=b.id AND asset<>'INR') AS securities_entries,
 NOT EXISTS(SELECT asset FROM entries e WHERE e.batch_id=b.id GROUP BY asset HAVING sum(delta)<>0) AS balanced
 FROM batches b WHERE private.allowed('read',coalesce(b.trade_id,b.account_id));
CREATE VIEW reconciliation_view WITH(security_barrier=true) AS
 SELECT a.id AS account_id,'INR'::text AS asset,a.cash_paise AS balance,
 coalesce((SELECT sum(delta) FROM entries e WHERE e.account_id=a.id AND e.asset='INR'),0) AS journal_balance
 FROM accounts a WHERE private.allowed('read',a.id)
 UNION ALL
 SELECT p.account_id,p.symbol,p.quantity,coalesce((SELECT sum(delta) FROM entries e WHERE e.account_id=p.account_id AND e.asset=p.symbol),0)
 FROM positions p WHERE private.allowed('read',p.account_id);
CREATE VIEW feature_snapshot AS
 SELECT t.id AS trade_id,clock_timestamp() AS snapshot_at,t.deadline,
 least(a.cash_paise::numeric/(t.quantity*t.price_paise),2)::float8 AS cash_coverage,
 least(coalesce(p.quantity,0)::numeric/t.quantity,2)::float8 AS share_coverage,
 greatest(extract(epoch FROM(t.deadline-clock_timestamp()))/3600,0)::float8 AS hours_remaining
 FROM trades t JOIN accounts a ON a.id=t.buyer LEFT JOIN positions p ON p.account_id=t.seller AND p.symbol=t.symbol
 WHERE t.status='open' AND clock_timestamp()<t.deadline;
CREATE FUNCTION save_score(tid uuid,prob float8,version text,snapshot timestamptz,features jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM private.trades WHERE id=tid AND snapshot<deadline AND snapshot<=clock_timestamp())
  OR snapshot<clock_timestamp()-interval '5 minutes' OR length(version)>100 THEN
  RAISE EXCEPTION 'Invalid snapshot' USING ERRCODE='22023';
 END IF;
 INSERT INTO private.scores(trade_id,probability,model_version,snapshot_at,features) VALUES(tid,prob,version,snapshot,features);
END $$;
CREATE UNIQUE INDEX one_reserve ON accounts(kind) WHERE kind='reserve';
CREATE INDEX entries_account_asset ON entries(account_id,asset);
CREATE INDEX entries_batch ON entries(batch_id);
CREATE INDEX attempts_trade ON attempts(trade_id,created_at);
CREATE INDEX scores_trade ON scores(trade_id,scored_at);
-- Deny direct row access as defense in depth. Owner-controlled private views
-- and posting routines remain the API boundary; these tables have no public policies.
ALTER TABLE permissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE positions ENABLE ROW LEVEL SECURITY;
ALTER TABLE trades ENABLE ROW LEVEL SECURITY;
ALTER TABLE batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE write_limits ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON SCHEMA private FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA private FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA private FROM PUBLIC;
GRANT USAGE ON SCHEMA private TO tt_app,tt_scorer;
GRANT SELECT ON trade_view,account_view,timeline_view,score_view,batch_view,reconciliation_view TO tt_app;
GRANT EXECUTE ON FUNCTION actor_id(),allowed(text,uuid),require_permission(text,uuid),consume_write_limit(),settle(uuid,uuid),top_up(uuid,bigint,uuid) TO tt_app;
GRANT SELECT ON feature_snapshot TO tt_scorer;
GRANT EXECUTE ON FUNCTION save_score(uuid,float8,text,timestamptz,jsonb) TO tt_scorer;
RESET ROLE;
COMMIT;
