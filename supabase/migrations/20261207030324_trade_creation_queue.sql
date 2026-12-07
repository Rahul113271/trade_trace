-- Additive trade creation and durable advisory work; no ledger changes.
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='tt_creator') THEN CREATE ROLE tt_creator NOLOGIN NOBYPASSRLS; END IF;
END $$;
GRANT tt_creator TO CURRENT_USER;
GRANT USAGE,CREATE ON SCHEMA private TO tt_creator;
ALTER TABLE private.trades ADD COLUMN created_by uuid, ADD COLUMN created_at timestamptz;
CREATE TABLE private.creation_scopes (
 actor uuid NOT NULL, buyer uuid NOT NULL REFERENCES private.accounts, seller uuid NOT NULL REFERENCES private.accounts,
 PRIMARY KEY(actor,buyer,seller), CHECK(buyer<>seller)
);
CREATE TABLE private.creation_requests (
 actor uuid NOT NULL, request_id uuid NOT NULL, payload jsonb NOT NULL,
 trade_id uuid NOT NULL UNIQUE REFERENCES private.trades, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(actor,request_id)
);
CREATE TABLE private.scoring_jobs (
 trade_id uuid PRIMARY KEY REFERENCES private.trades,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','scored','failed','unavailable')),
 reason text, updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE private.creation_scopes OWNER TO tt_creator;
ALTER TABLE private.creation_requests OWNER TO tt_creator;
ALTER TABLE private.scoring_jobs OWNER TO tt_creator;
ALTER TABLE private.creation_scopes ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.creation_scopes FORCE ROW LEVEL SECURITY;
ALTER TABLE private.creation_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.creation_requests FORCE ROW LEVEL SECURITY;
ALTER TABLE private.scoring_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.scoring_jobs FORCE ROW LEVEL SECURITY;
CREATE POLICY scope_self ON private.creation_scopes FOR SELECT TO tt_creator USING(actor=(select private.actor_id()));
CREATE POLICY creation_request_self ON private.creation_requests TO tt_creator USING(actor=(select private.actor_id())) WITH CHECK(actor=(select private.actor_id()));
CREATE POLICY job_creator_read ON private.scoring_jobs FOR SELECT TO tt_creator USING(private.allowed('read',trade_id));
CREATE POLICY job_creator_insert ON private.scoring_jobs FOR INSERT TO tt_creator WITH CHECK(private.allowed('settle',trade_id));
CREATE POLICY job_creator_update ON private.scoring_jobs FOR UPDATE TO tt_creator USING(private.allowed('settle',trade_id)) WITH CHECK(private.allowed('settle',trade_id));
CREATE POLICY job_model ON private.scoring_jobs TO tt_model USING(true) WITH CHECK(true);
GRANT SELECT,UPDATE ON private.scoring_jobs TO tt_model;
CREATE INDEX jobs_pending ON private.scoring_jobs(updated_at,trade_id) WHERE status='pending';
GRANT SELECT,INSERT ON private.trades,private.permissions TO tt_creator;
GRANT SELECT ON private.accounts,private.positions TO tt_creator;
GRANT EXECUTE ON FUNCTION private.actor_id(),private.allowed(text,uuid),private.require_permission(text,uuid) TO tt_creator;
CREATE POLICY creator_permissions_read ON private.permissions FOR SELECT TO tt_creator USING(true);
CREATE POLICY creator_trade_read ON private.trades FOR SELECT TO tt_creator USING(created_by=(select private.actor_id()) OR private.allowed('read',id));
CREATE POLICY creator_trade_insert ON private.trades FOR INSERT TO tt_creator WITH CHECK(
 created_by=(select private.actor_id()) AND EXISTS(SELECT FROM private.creation_scopes s WHERE s.buyer=trades.buyer AND s.seller=trades.seller));
CREATE POLICY creator_permission_insert ON private.permissions FOR INSERT TO tt_creator WITH CHECK(
 EXISTS(SELECT FROM private.trades t WHERE t.id=resource AND t.created_by=(select private.actor_id())) AND permission IN ('read','settle'));
CREATE POLICY creator_accounts ON private.accounts FOR SELECT TO tt_creator USING(private.allowed('read',id));
CREATE POLICY creator_positions ON private.positions FOR SELECT TO tt_creator USING(private.allowed('read',account_id));
-- New creation rights are explicit administrator provisioning, never inferred from email or JWT metadata.
CREATE FUNCTION private.creation_options() RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT coalesce(jsonb_agg(jsonb_build_object('buyer',s.buyer,'buyer_name',b.name,'seller',s.seller,'seller_name',a.name,
 'symbols',(SELECT coalesce(jsonb_agg(p.symbol ORDER BY p.symbol),'[]'::jsonb) FROM private.positions p WHERE p.account_id=s.seller))), '[]'::jsonb)
 FROM private.creation_scopes s JOIN private.accounts b ON b.id=s.buyer JOIN private.accounts a ON a.id=s.seller
 WHERE b.kind='client' AND a.kind='client' AND private.allowed('read',s.buyer) AND private.allowed('read',s.seller)
$$;
CREATE FUNCTION private.create_trade(rid uuid,label text,buyer uuid,seller uuid,symbol text,quantity bigint,price bigint,deadline timestamptz) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE uid uuid:=private.actor_id(); tid uuid; body jsonb; old private.creation_requests;
BEGIN
 IF uid IS NULL OR NOT EXISTS(SELECT FROM private.creation_scopes s WHERE s.actor=uid AND s.buyer=create_trade.buyer AND s.seller=create_trade.seller)
 OR NOT private.allowed('read',buyer) OR NOT private.allowed('read',seller) THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
 IF rid IS NULL THEN RAISE EXCEPTION 'Request ID required' USING ERRCODE='22023'; END IF;
 body:=jsonb_build_object('label',label,'buyer',buyer,'seller',seller,'symbol',symbol,'quantity',quantity,'price',price,'deadline',deadline);
 PERFORM pg_advisory_xact_lock(hashtextextended(uid::text||rid::text,0));
 SELECT * INTO old FROM private.creation_requests r WHERE r.actor=uid AND r.request_id=rid;
 IF FOUND THEN
  IF old.payload<>body THEN RAISE EXCEPTION 'Idempotency conflict' USING ERRCODE='22023'; END IF;
  RETURN jsonb_build_object('trade_id',old.trade_id,'status','created');
 END IF;
 IF label IS NULL OR length(trim(label)) NOT BETWEEN 1 AND 80 OR symbol IS NULL OR symbol!~'^[A-Z][A-Z0-9.]{0,15}$' OR symbol='INR'
 OR quantity IS NULL OR quantity NOT BETWEEN 1 AND 100000000 OR price IS NULL OR price NOT BETWEEN 1 AND 100000000
 OR deadline IS NULL OR deadline<=clock_timestamp() OR deadline>clock_timestamp()+interval '48 hours'
 OR NOT EXISTS(SELECT FROM private.accounts WHERE id=buyer AND kind='client')
 OR NOT EXISTS(SELECT FROM private.accounts WHERE id=seller AND kind='client')
 OR NOT EXISTS(SELECT FROM private.positions p WHERE p.account_id=seller AND p.symbol=create_trade.symbol)
 THEN RAISE EXCEPTION 'Invalid trade' USING ERRCODE='22023'; END IF;
 tid:=gen_random_uuid();
 INSERT INTO private.trades(id,label,buyer,seller,symbol,quantity,price_paise,deadline,created_by,created_at)
 VALUES(tid,trim(label),buyer,seller,symbol,quantity,price,deadline,uid,clock_timestamp());
 INSERT INTO private.permissions VALUES(uid,'settle',tid),(uid,'read',tid);
 INSERT INTO private.permissions(actor,permission,resource)
 SELECT p.actor,'read',tid FROM private.permissions p JOIN private.permissions q ON q.actor=p.actor AND q.permission='read' AND q.resource=seller
 WHERE p.permission='read' AND p.resource=buyer ON CONFLICT DO NOTHING;
 INSERT INTO private.creation_requests(actor,request_id,payload,trade_id) VALUES(uid,rid,body,tid);
 INSERT INTO private.scoring_jobs(trade_id) VALUES(tid);
 RETURN jsonb_build_object('trade_id',tid,'status','created');
END $$;
CREATE FUNCTION private.score_status(tid uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE result jsonb;
BEGIN
 PERFORM private.require_permission('read',tid);
 SELECT jsonb_build_object('status',status,'reason',reason) INTO result FROM private.scoring_jobs WHERE trade_id=tid;
 RETURN coalesce(result,jsonb_build_object('status','unavailable','reason','No scoring job recorded'));
END $$;
CREATE FUNCTION private.retry_score(tid uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 PERFORM private.require_permission('settle',tid);
 IF NOT EXISTS(SELECT FROM private.trades WHERE id=tid AND status='open' AND deadline>clock_timestamp()) THEN RAISE EXCEPTION 'Trade not eligible' USING ERRCODE='22023'; END IF;
 INSERT INTO private.scoring_jobs(trade_id) VALUES(tid) ON CONFLICT(trade_id) DO UPDATE SET status='pending',reason=NULL,updated_at=clock_timestamp() WHERE scoring_jobs.status IN ('failed','unavailable');
END $$;
ALTER FUNCTION private.creation_options() OWNER TO tt_creator;
ALTER FUNCTION private.create_trade(uuid,text,uuid,uuid,text,bigint,bigint,timestamptz) OWNER TO tt_creator;
ALTER FUNCTION private.score_status(uuid) OWNER TO tt_creator;
ALTER FUNCTION private.retry_score(uuid) OWNER TO tt_creator;
REVOKE CREATE ON SCHEMA private FROM tt_creator;
REVOKE ALL ON FUNCTION private.creation_options(),private.create_trade(uuid,text,uuid,uuid,text,bigint,bigint,timestamptz),private.score_status(uuid),private.retry_score(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.creation_options(),private.create_trade(uuid,text,uuid,uuid,text,bigint,bigint,timestamptz),private.score_status(uuid),private.retry_score(uuid) TO tt_app;
-- One job per transaction: lock survives inference; rollback returns it to pending.
CREATE FUNCTION private.next_score_job() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE tid uuid; snapshot jsonb;
BEGIN
 SELECT trade_id INTO tid FROM private.scoring_jobs WHERE status='pending' ORDER BY updated_at,trade_id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF tid IS NULL THEN RETURN NULL; END IF;
 SELECT to_jsonb(f) INTO snapshot FROM private.feature_snapshot f WHERE f.trade_id=tid;
 RETURN jsonb_build_object('trade_id',tid,'snapshot',snapshot);
END $$;
CREATE FUNCTION private.finish_score_job(tid uuid,outcome text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF outcome NOT IN ('scored','failed','unavailable') THEN RAISE EXCEPTION 'Invalid outcome' USING ERRCODE='22023'; END IF;
 UPDATE private.scoring_jobs SET status=outcome,reason=CASE outcome WHEN 'failed' THEN 'Prediction failed; retry is available' WHEN 'unavailable' THEN 'Model unavailable or trade no longer eligible' ELSE NULL END,updated_at=clock_timestamp() WHERE trade_id=tid;
END $$;
GRANT CREATE ON SCHEMA private TO tt_model;
ALTER FUNCTION private.next_score_job() OWNER TO tt_model;
ALTER FUNCTION private.finish_score_job(uuid,text) OWNER TO tt_model;
REVOKE CREATE ON SCHEMA private FROM tt_model;
REVOKE ALL ON FUNCTION private.next_score_job(),private.finish_score_job(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.next_score_job(),private.finish_score_job(uuid,text) TO tt_scorer;
