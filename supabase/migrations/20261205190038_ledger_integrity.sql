-- Forward-only integrity upgrade; existing invalid data aborts the transaction.
GRANT CREATE ON SCHEMA private TO tt_integrity;
ALTER TABLE private.positions ADD CONSTRAINT position_symbol CHECK(symbol ~ '^[A-Z][A-Z0-9.]{0,15}$' AND symbol<>'INR');
ALTER TABLE private.entries ADD CONSTRAINT entry_asset CHECK(asset ~ '^[A-Z][A-Z0-9.]{0,15}$');
ALTER TABLE private.batches ADD CONSTRAINT batch_shape CHECK(
 (kind='opening' AND trade_id IS NULL AND account_id IS NULL) OR
 (kind='funding' AND trade_id IS NULL AND account_id IS NOT NULL) OR
 (kind='settlement' AND trade_id IS NOT NULL AND account_id IS NULL));
ALTER TABLE private.attempts ADD CONSTRAINT attempt_shape CHECK(
 cash_shortfall_paise>=0 AND shares_shortfall>=0 AND
 ((outcome='settled' AND batch_id IS NOT NULL AND cash_shortfall_paise=0 AND shares_shortfall=0) OR
 (outcome='insufficient_resources' AND batch_id IS NULL AND (cash_shortfall_paise>0 OR shares_shortfall>0))));
ALTER TABLE private.requests ADD CONSTRAINT request_operation CHECK(operation IN ('fund','settle'));
ALTER TABLE private.scores ADD CONSTRAINT score_metadata CHECK(
 length(model_version) BETWEEN 1 AND 100 AND jsonb_typeof(features)='object' AND snapshot_at<=scored_at);
ALTER TABLE private.write_limits ADD CONSTRAINT limit_count CHECK(count>0);
CREATE UNIQUE INDEX attempt_success_once ON private.attempts(trade_id) WHERE outcome='settled';

ALTER TABLE private.batches ADD COLUMN posting_xid xid8 NOT NULL DEFAULT pg_current_xact_id();
GRANT SELECT ON private.batches,private.trades TO tt_integrity;
CREATE POLICY integrity_batches ON private.batches FOR SELECT TO tt_integrity USING(true);
CREATE POLICY integrity_trades ON private.trades FOR SELECT TO tt_integrity USING(true);

CREATE FUNCTION private.reject_ledger_mutation() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
BEGIN RAISE EXCEPTION 'Posted journal and batches are append-only' USING ERRCODE='23514'; END $$;
CREATE TRIGGER entries_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON private.entries
 FOR EACH STATEMENT EXECUTE FUNCTION private.reject_ledger_mutation();
CREATE TRIGGER batches_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON private.batches
 FOR EACH STATEMENT EXECUTE FUNCTION private.reject_ledger_mutation();
CREATE FUNCTION private.check_open_batch() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM private.batches WHERE id=NEW.batch_id AND posting_xid=pg_current_xact_id()) THEN
  RAISE EXCEPTION 'Cannot append to a committed batch' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
ALTER FUNCTION private.check_open_batch() OWNER TO tt_integrity;
CREATE TRIGGER entries_open_batch BEFORE INSERT ON private.entries FOR EACH ROW EXECUTE FUNCTION private.check_open_batch();

CREATE FUNCTION private.validate_batch(bid uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE b private.batches; t private.trades; n bigint;
BEGIN
 SELECT * INTO STRICT b FROM private.batches WHERE id=bid;
 SELECT count(*) INTO n FROM private.entries WHERE batch_id=bid;
 IF n<2 OR EXISTS(SELECT asset FROM private.entries WHERE batch_id=bid GROUP BY asset HAVING sum(delta)<>0) THEN
  RAISE EXCEPTION 'Empty or unbalanced batch' USING ERRCODE='23514';
 END IF;
 IF b.kind='settlement' THEN
  SELECT * INTO STRICT t FROM private.trades WHERE id=b.trade_id;
  IF n<>4 OR (SELECT count(DISTINCT(account_id,asset)) FROM private.entries WHERE batch_id=bid)<>4 OR EXISTS(
   SELECT account_id,asset,sum(delta) FROM private.entries WHERE batch_id=bid GROUP BY account_id,asset
   EXCEPT SELECT * FROM (VALUES(t.buyer,'INR',-(t.quantity*t.price_paise)::numeric),
     (t.seller,'INR',(t.quantity*t.price_paise)::numeric),(t.buyer,t.symbol,t.quantity::numeric),
     (t.seller,t.symbol,-t.quantity::numeric)) expected) THEN
   RAISE EXCEPTION 'Invalid settlement legs' USING ERRCODE='23514';
  END IF;
 ELSIF b.kind='funding' THEN
  IF n<>2 OR EXISTS(SELECT FROM private.entries WHERE batch_id=bid AND asset<>'INR') OR
   NOT EXISTS(SELECT FROM private.entries WHERE batch_id=bid AND account_id=b.account_id AND delta>0) THEN
   RAISE EXCEPTION 'Invalid funding legs' USING ERRCODE='23514';
  END IF;
 END IF;
END $$;
ALTER FUNCTION private.validate_batch(uuid) OWNER TO tt_integrity;
CREATE OR REPLACE FUNCTION private.check_batch() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN PERFORM private.validate_batch(NEW.batch_id); RETURN NULL; END $$;
CREATE FUNCTION private.check_created_batch() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN PERFORM private.validate_batch(NEW.id); RETURN NULL; END $$;
ALTER FUNCTION private.check_created_batch() OWNER TO tt_integrity;
CREATE CONSTRAINT TRIGGER created_batch_complete AFTER INSERT ON private.batches
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION private.check_created_batch();
-- Validate existing history as well as new rows. Failure leaves the old schema intact.
DO $$ DECLARE bid uuid; BEGIN
 FOR bid IN SELECT id FROM private.batches LOOP PERFORM private.validate_batch(bid); END LOOP;
END $$;

-- Retain key + payload forever: forgetting a funding key could credit cash twice.
ALTER TABLE private.requests ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp();
ALTER TABLE private.requests ADD COLUMN retired_at timestamptz;
CREATE INDEX requests_retirement ON private.requests(created_at) WHERE retired_at IS NULL;
CREATE OR REPLACE FUNCTION private.begin_request(op text,rid uuid,body jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
DECLARE r private.requests;
BEGIN
 INSERT INTO private.requests(actor,operation,request_id,payload,result) VALUES(private.actor_id(),op,rid,body,NULL) ON CONFLICT DO NOTHING;
 SELECT * INTO r FROM private.requests WHERE actor=private.actor_id() AND operation=op AND request_id=rid FOR UPDATE;
 IF r.payload<>body THEN RAISE EXCEPTION 'Idempotency conflict' USING ERRCODE='22023'; END IF;
 IF r.retired_at IS NOT NULL THEN RAISE EXCEPTION 'Idempotency key expired; inspect original posting' USING ERRCODE='22023'; END IF;
 RETURN r.result;
END $$;
CREATE FUNCTION private.retire_requests() RETURNS bigint
LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
DECLARE n bigint;
BEGIN
 UPDATE private.requests SET result=NULL,retired_at=clock_timestamp()
 WHERE retired_at IS NULL AND created_at<clock_timestamp()-interval '30 days' AND result IS NOT NULL;
 GET DIAGNOSTICS n=ROW_COUNT; RETURN n;
END $$;

-- Versions are for stale edits/observability, not a replacement for posting locks.
ALTER TABLE private.accounts ADD COLUMN version bigint NOT NULL DEFAULT 0 CHECK(version>=0);
ALTER TABLE private.trades ADD COLUMN version bigint NOT NULL DEFAULT 0 CHECK(version>=0);
CREATE FUNCTION private.bump_version() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
BEGIN NEW.version:=OLD.version+1; RETURN NEW; END $$;
CREATE TRIGGER account_version BEFORE UPDATE ON private.accounts FOR EACH ROW EXECUTE FUNCTION private.bump_version();
CREATE TRIGGER trade_version BEFORE UPDATE ON private.trades FOR EACH ROW EXECUTE FUNCTION private.bump_version();
REVOKE ALL ON FUNCTION private.reject_ledger_mutation(),private.check_open_batch(),private.validate_batch(uuid),
 private.check_created_batch(),private.retire_requests(),private.bump_version() FROM PUBLIC;
REVOKE CREATE ON SCHEMA private FROM tt_integrity;
