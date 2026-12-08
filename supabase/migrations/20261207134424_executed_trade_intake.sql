-- Additive intake boundary. Historical trades and posted entries are unchanged.
-- Non-superuser migration administrators require this for ownership transfers.
GRANT CREATE ON SCHEMA private TO tt_creator;
CREATE TABLE private.securities (
 symbol text PRIMARY KEY CHECK(symbol ~ '^[A-Z][A-Z0-9.]{0,15}$' AND symbol<>'INR'),
 name text NOT NULL, exchange text NOT NULL, isin text,
 lot_size bigint NOT NULL DEFAULT 1 CHECK(lot_size>0),
 tick_size_paise bigint NOT NULL DEFAULT 5 CHECK(tick_size_paise>0),
 currency text NOT NULL DEFAULT 'INR' CHECK(currency='INR'),
 reference_price_paise bigint NOT NULL CHECK(reference_price_paise>0),
 price_band_bps integer NOT NULL DEFAULT 2000 CHECK(price_band_bps BETWEEN 0 AND 10000),
 active boolean NOT NULL DEFAULT true, synthetic boolean NOT NULL DEFAULT false
);
-- Illustrative fixed prices, not quotations. No guessed identifiers or index shares.
INSERT INTO private.securities(symbol,name,exchange,reference_price_paise) VALUES
 ('RELIANCE','Reliance Industries','NSE',150000),('TCS','Tata Consultancy Services','NSE',400000),
 ('HDFCBANK','HDFC Bank','NSE',180000),('INFY','Infosys','NSE',100000),
 ('ICICIBANK','ICICI Bank','NSE',120000),('SBIN','State Bank of India','NSE',80000),
 ('ITC','ITC','NSE',45000),('LT','Larsen & Toubro','NSE',350000),
 ('BHARTIARTL','Bharti Airtel','NSE',160000),('TITAN','Titan Company','NSE',320000),
 ('TATASTEEL','Tata Steel','NSE',15000),('TATAPOWER','Tata Power','NSE',40000),
 ('JIOFIN','Jio Financial Services','NSE',30000);
-- Retain old symbols as explicit historical/synthetic reference data, never rename ledger assets.
INSERT INTO private.securities(symbol,name,exchange,reference_price_paise,synthetic,active)
 SELECT symbol,'Legacy synthetic security','SIM',max(price_paise),true,false
 FROM private.trades GROUP BY symbol ON CONFLICT DO NOTHING;
INSERT INTO private.securities(symbol,name,exchange,reference_price_paise,synthetic,active)
 SELECT DISTINCT symbol,'Legacy synthetic security','SIM',100000,true,false
 FROM private.positions ON CONFLICT DO NOTHING;
ALTER TABLE private.trades ADD CONSTRAINT trade_security_fk FOREIGN KEY(symbol) REFERENCES private.securities(symbol);
CREATE TABLE private.intake_settings (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 checker_threshold_paise bigint NOT NULL CHECK(checker_threshold_paise>0)
);
INSERT INTO private.intake_settings VALUES(true,50000000);
CREATE TABLE private.trade_intake (
 trade_id uuid PRIMARY KEY REFERENCES private.trades,
 state text NOT NULL DEFAULT 'CAPTURED' CHECK(state IN ('CAPTURED','VALIDATED','FAILED','SETTLED')),
 created_by uuid NOT NULL, checker_required boolean NOT NULL,
 validated_by uuid, settled_by uuid,
 CHECK(state<>'SETTLED' OR settled_by IS NOT NULL),
 CHECK(NOT checker_required OR settled_by IS DISTINCT FROM created_by)
);
CREATE TABLE private.trade_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 trade_id uuid NOT NULL REFERENCES private.trades, actor uuid NOT NULL,
 state text NOT NULL CHECK(state IN ('CAPTURED','VALIDATED','FAILED','SETTLED')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX trade_events_scope ON private.trade_events(trade_id,created_at,id);
CREATE TABLE private.external_trades (
 source text NOT NULL CHECK(source IN ('BROKER_SIM','CSV_SIM','MANUAL')),
 external_trade_ref text NOT NULL CHECK(length(external_trade_ref) BETWEEN 1 AND 80),
 trade_id uuid NOT NULL UNIQUE REFERENCES private.trades, payload jsonb NOT NULL,
 PRIMARY KEY(source,external_trade_ref)
);
CREATE TABLE private.ingestion_log (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, actor uuid NOT NULL,
 source text NOT NULL, external_trade_ref text, trade_id uuid REFERENCES private.trades,
 outcome text NOT NULL CHECK(outcome IN ('received','accepted','duplicate','rejected')),
 field text, reason text, received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX ingestion_actor_time ON private.ingestion_log(actor,received_at DESC,id);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['securities','intake_settings','trade_intake','trade_events','external_trades','ingestion_log'] LOOP
  EXECUTE format('ALTER TABLE private.%I OWNER TO tt_creator',t);
  EXECUTE format('ALTER TABLE private.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE private.%I FORCE ROW LEVEL SECURITY',t);
 END LOOP;
END $$;
CREATE POLICY securities_read ON private.securities FOR SELECT TO tt_creator,tt_owner USING(true);
CREATE POLICY settings_read ON private.intake_settings FOR SELECT TO tt_creator USING(true);
CREATE POLICY intake_read ON private.trade_intake FOR SELECT TO tt_creator,tt_owner USING(private.allowed('read',trade_id));
CREATE POLICY intake_insert ON private.trade_intake FOR INSERT TO tt_creator WITH CHECK(created_by=(select private.actor_id()) AND private.allowed('settle',trade_id));
CREATE POLICY intake_update ON private.trade_intake FOR UPDATE TO tt_owner
 USING(private.allowed('settle',trade_id)) WITH CHECK(private.allowed('settle',trade_id));
CREATE POLICY event_read ON private.trade_events FOR SELECT TO tt_creator,tt_owner USING(private.allowed('read',trade_id));
CREATE POLICY event_insert ON private.trade_events FOR INSERT TO tt_creator,tt_owner
 WITH CHECK(actor=(select private.actor_id()) AND private.allowed('settle',trade_id));
-- Registry is internal to the capture routine: it must detect a global collision before disclosing a trade.
CREATE POLICY external_lookup ON private.external_trades FOR SELECT TO tt_creator USING(true);
CREATE POLICY external_insert ON private.external_trades FOR INSERT TO tt_creator WITH CHECK(private.allowed('settle',trade_id));
CREATE POLICY ingestion_read ON private.ingestion_log FOR SELECT TO tt_creator,tt_owner
 USING(actor=(select private.actor_id()) OR (trade_id IS NOT NULL AND private.allowed('read',trade_id)));
CREATE POLICY ingestion_insert ON private.ingestion_log FOR INSERT TO tt_creator
 WITH CHECK(actor=(select private.actor_id()));
GRANT SELECT ON private.securities TO tt_owner;
GRANT SELECT,UPDATE ON private.trade_intake TO tt_owner;
GRANT SELECT,INSERT ON private.trade_events TO tt_owner;
GRANT SELECT ON private.ingestion_log TO tt_owner;
GRANT USAGE ON SEQUENCE private.trade_events_id_seq TO tt_owner;
CREATE TRIGGER events_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON private.trade_events
 FOR EACH STATEMENT EXECUTE FUNCTION private.reject_ledger_mutation();
CREATE TRIGGER ingestion_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON private.ingestion_log
 FOR EACH STATEMENT EXECUTE FUNCTION private.reject_ledger_mutation();

GRANT SELECT ON private.creation_scopes TO tt_owner;
CREATE POLICY scope_checkers ON private.creation_scopes FOR SELECT TO tt_owner USING(true);
CREATE FUNCTION private.pair_operators(b uuid,s uuid) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT actor FROM private.creation_scopes WHERE buyer=b AND seller=s
 AND EXISTS(SELECT FROM private.creation_scopes WHERE actor=(select private.actor_id()) AND buyer=b AND seller=s)
$$;
ALTER FUNCTION private.pair_operators(uuid,uuid) OWNER TO tt_owner;
REVOKE ALL ON FUNCTION private.pair_operators(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.pair_operators(uuid,uuid) TO tt_creator;

CREATE FUNCTION private.check_capture(b uuid,s uuid,sym text,qty bigint,price bigint,due timestamptz) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
DECLARE sec private.securities;
BEGIN
 IF b=s THEN RAISE EXCEPTION 'Buyer and seller must differ' USING ERRCODE='22023',DETAIL='buyer'; END IF;
 IF qty IS NULL OR qty NOT BETWEEN 1 AND 100000000 THEN RAISE EXCEPTION 'Quantity must be positive whole shares' USING ERRCODE='22023',DETAIL='quantity'; END IF;
 IF price IS NULL OR price NOT BETWEEN 1 AND 100000000 THEN RAISE EXCEPTION 'Price must be positive' USING ERRCODE='22023',DETAIL='price_paise'; END IF;
 IF due IS NULL OR due<=clock_timestamp() OR due>clock_timestamp()+interval '48 hours' THEN RAISE EXCEPTION 'Deadline must be in the next 48 hours' USING ERRCODE='22023',DETAIL='deadline'; END IF;
 SELECT * INTO sec FROM private.securities WHERE symbol=sym AND active;
 IF NOT FOUND THEN RAISE EXCEPTION 'Security is not in the active reference catalogue' USING ERRCODE='22023',DETAIL='symbol'; END IF;
 IF qty%sec.lot_size<>0 THEN RAISE EXCEPTION 'Quantity must match the security lot size' USING ERRCODE='22023',DETAIL='quantity'; END IF;
 IF price%sec.tick_size_paise<>0 THEN RAISE EXCEPTION 'Price must match the illustrative tick size' USING ERRCODE='22023',DETAIL='price_paise'; END IF;
 IF abs(price::numeric-sec.reference_price_paise)*10000>sec.reference_price_paise::numeric*sec.price_band_bps THEN
  RAISE EXCEPTION 'Price is outside the configured illustrative reference band' USING ERRCODE='22023',DETAIL='price_paise';
 END IF;
END $$;
ALTER FUNCTION private.check_capture(uuid,uuid,text,bigint,bigint,timestamptz) OWNER TO tt_creator;
REVOKE ALL ON FUNCTION private.check_capture(uuid,uuid,text,bigint,bigint,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.check_capture(uuid,uuid,text,bigint,bigint,timestamptz) TO tt_owner;

CREATE OR REPLACE FUNCTION private.creation_options() RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT coalesce(jsonb_agg(jsonb_build_object('buyer',s.buyer,'buyer_name',b.name,'seller',s.seller,'seller_name',a.name,
 'symbols',(SELECT jsonb_agg(symbol ORDER BY symbol) FROM private.securities WHERE active AND NOT synthetic))), '[]'::jsonb)
 FROM private.creation_scopes s JOIN private.accounts b ON b.id=s.buyer JOIN private.accounts a ON a.id=s.seller
 WHERE s.actor=(select private.actor_id()) AND b.kind='client' AND a.kind='client' AND private.allowed('read',s.buyer) AND private.allowed('read',s.seller)
$$;
CREATE FUNCTION private.security_options() RETURNS SETOF private.securities
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT * FROM private.securities WHERE active AND NOT synthetic AND private.actor_id() IS NOT NULL ORDER BY symbol
$$;
ALTER FUNCTION private.security_options() OWNER TO tt_creator;
REVOKE ALL ON FUNCTION private.security_options() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.security_options() TO tt_app;

CREATE OR REPLACE FUNCTION private.create_trade(rid uuid,label text,buyer uuid,seller uuid,symbol text,quantity bigint,price bigint,deadline timestamptz) RETURNS jsonb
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
 IF label IS NULL OR length(trim(label)) NOT BETWEEN 1 AND 80 THEN RAISE EXCEPTION 'Trade name is required' USING ERRCODE='22023',DETAIL='label'; END IF;
 IF NOT EXISTS(SELECT FROM private.accounts WHERE id=buyer AND kind='client') OR NOT EXISTS(SELECT FROM private.accounts WHERE id=seller AND kind='client') THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
 PERFORM private.check_capture(buyer,seller,symbol,quantity,price,deadline);
 tid:=gen_random_uuid();
 INSERT INTO private.trades(id,label,buyer,seller,symbol,quantity,price_paise,deadline,created_by,created_at)
 VALUES(tid,trim(label),buyer,seller,symbol,quantity,price,deadline,uid,clock_timestamp());
 INSERT INTO private.permissions(actor,permission,resource)
 SELECT op,'settle',tid FROM private.pair_operators(buyer,seller) op;
 INSERT INTO private.permissions(actor,permission,resource)
 SELECT p.actor,'read',tid FROM private.permissions p JOIN private.permissions q ON q.actor=p.actor AND q.permission='read' AND q.resource=seller
 WHERE p.permission='read' AND p.resource=buyer ON CONFLICT DO NOTHING;
 INSERT INTO private.creation_requests(actor,request_id,payload,trade_id) VALUES(uid,rid,body,tid);
 INSERT INTO private.trade_intake(trade_id,created_by,checker_required)
 SELECT tid,uid,quantity::numeric*price>=checker_threshold_paise FROM private.intake_settings;
 INSERT INTO private.trade_events(trade_id,actor,state) VALUES(tid,uid,'CAPTURED');
 INSERT INTO private.scoring_jobs(trade_id) VALUES(tid);
 RETURN jsonb_build_object('trade_id',tid,'status','created');
END $$;

CREATE FUNCTION private.guard_intake_state() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,private AS $$
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (NEW.trade_id,NEW.created_by,NEW.checker_required) IS DISTINCT FROM (OLD.trade_id,OLD.created_by,OLD.checker_required) THEN RAISE EXCEPTION 'Capture identity is immutable' USING ERRCODE='23514'; END IF;
  IF NOT ((OLD.state IN ('CAPTURED','FAILED') AND NEW.state='VALIDATED') OR (OLD.state='VALIDATED' AND NEW.state IN ('FAILED','SETTLED'))) THEN RAISE EXCEPTION 'Illegal lifecycle transition' USING ERRCODE='23514'; END IF;
 ELSIF NEW.state<>'CAPTURED' THEN RAISE EXCEPTION 'Initial state must be captured' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER intake_transition BEFORE INSERT OR UPDATE ON private.trade_intake FOR EACH ROW EXECUTE FUNCTION private.guard_intake_state();
CREATE FUNCTION private.validate_trade(tid uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE t private.trades; i private.trade_intake;
BEGIN
 PERFORM private.require_permission('settle',tid);
 SELECT * INTO STRICT t FROM private.trades WHERE id=tid FOR UPDATE;
 SELECT * INTO i FROM private.trade_intake WHERE trade_id=tid FOR UPDATE;
 IF NOT FOUND THEN RETURN jsonb_build_object('status','legacy','trade_id',tid); END IF;
 IF i.state='VALIDATED' THEN RETURN jsonb_build_object('status','VALIDATED','trade_id',tid); END IF;
 IF t.status='settled' THEN RAISE EXCEPTION 'Trade is already settled' USING ERRCODE='22023'; END IF;
 PERFORM private.check_capture(t.buyer,t.seller,t.symbol,t.quantity,t.price_paise,t.deadline);
 UPDATE private.trade_intake SET state='VALIDATED',validated_by=private.actor_id() WHERE trade_id=tid;
 INSERT INTO private.trade_events(trade_id,actor,state) VALUES(tid,private.actor_id(),'VALIDATED');
 RETURN jsonb_build_object('status','VALIDATED','trade_id',tid);
END $$;
ALTER FUNCTION private.validate_trade(uuid) OWNER TO tt_owner;
REVOKE ALL ON FUNCTION private.validate_trade(uuid),private.guard_intake_state() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.validate_trade(uuid) TO tt_app;

-- Preserve original journal posting implementation and its request replay behavior.
ALTER FUNCTION private.settle(uuid,uuid) RENAME TO settle_posting;
REVOKE ALL ON FUNCTION private.settle_posting(uuid,uuid) FROM tt_app;
CREATE FUNCTION private.settle(tid uuid,rid uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE t private.trades; i private.trade_intake; result jsonb;
BEGIN
 PERFORM private.require_permission('settle',tid);
 result:=private.begin_request('settle',rid,jsonb_build_object('trade_id',tid));
 IF result IS NOT NULL THEN RETURN result; END IF;
 SELECT * INTO STRICT t FROM private.trades WHERE id=tid FOR UPDATE;
 SELECT * INTO i FROM private.trade_intake WHERE trade_id=tid FOR UPDATE;
 IF FOUND AND t.status<>'settled' THEN
  IF i.state<>'VALIDATED' THEN RAISE EXCEPTION 'Validate the captured trade before settlement' USING ERRCODE='22023'; END IF;
  IF i.checker_required AND i.created_by=private.actor_id() THEN RAISE EXCEPTION 'A different operator must settle this trade' USING ERRCODE='42501'; END IF;
 END IF;
 result:=private.settle_posting(tid,rid);
 IF i.trade_id IS NOT NULL AND t.status<>'settled' THEN
  UPDATE private.trade_intake SET state=CASE WHEN result->>'status'='settled' THEN 'SETTLED' ELSE 'FAILED' END,
   settled_by=CASE WHEN result->>'status'='settled' THEN private.actor_id() ELSE NULL END WHERE trade_id=tid;
  INSERT INTO private.trade_events(trade_id,actor,state) VALUES(tid,private.actor_id(),CASE WHEN result->>'status'='settled' THEN 'SETTLED' ELSE 'FAILED' END);
 END IF;
 RETURN result;
END $$;
ALTER FUNCTION private.settle(uuid,uuid) OWNER TO tt_owner;
REVOKE ALL ON FUNCTION private.settle(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.settle(uuid,uuid) TO tt_app;
-- Restrictive policy supplements the function check, including calls through the internal poster.
CREATE FUNCTION private.intake_settle_allowed(tid uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT NOT EXISTS(SELECT FROM private.trade_intake WHERE trade_id=tid AND
 (state<>'VALIDATED' OR (checker_required AND created_by=(select private.actor_id()))))
$$;
ALTER FUNCTION private.intake_settle_allowed(uuid) OWNER TO tt_owner;
REVOKE ALL ON FUNCTION private.intake_settle_allowed(uuid) FROM PUBLIC;
CREATE POLICY trade_intake_guard ON private.trades AS RESTRICTIVE FOR UPDATE TO tt_owner
 USING(true) WITH CHECK(private.intake_settle_allowed(id));

CREATE VIEW private.intake_view WITH(security_barrier=true) AS
 SELECT * FROM private.trade_intake WHERE trade_id IN(SELECT private.scope_resources('read'));
ALTER VIEW private.intake_view OWNER TO tt_owner;
CREATE VIEW private.event_view WITH(security_barrier=true) AS
 SELECT * FROM private.trade_events WHERE trade_id IN(SELECT private.scope_resources('read'));
ALTER VIEW private.event_view OWNER TO tt_owner;
CREATE VIEW private.ingestion_view WITH(security_barrier=true) AS SELECT * FROM private.ingestion_log;
ALTER VIEW private.ingestion_view OWNER TO tt_owner;
GRANT SELECT ON private.intake_view,private.event_view,private.ingestion_view TO tt_app;

CREATE FUNCTION private.log_ingestion(src text,ref text,tid uuid,outcome text,field text,reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM private.creation_scopes WHERE actor=(select private.actor_id())) THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
 INSERT INTO private.ingestion_log(actor,source,external_trade_ref,trade_id,outcome,field,reason)
 VALUES(private.actor_id(),left(coalesce(src,'UNKNOWN'),32),left(ref,80),tid,outcome,left(field,40),left(reason,160));
END $$;
CREATE FUNCTION private.ingest_trade(src text,ref text,body jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
DECLARE b uuid; s uuid; sym text; qty bigint; price bigint; due timestamptz; label text;
 canonical jsonb; prior private.external_trades; result jsonb; tid uuid; msg text; fld text;
BEGIN
 PERFORM private.log_ingestion(src,ref,NULL,'received',NULL,NULL);
 BEGIN
  IF src IS NULL OR src NOT IN ('BROKER_SIM','CSV_SIM','MANUAL') THEN RAISE EXCEPTION 'Unsupported simulated source' USING ERRCODE='22023',DETAIL='source'; END IF;
  IF ref IS NULL OR ref!~'^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$' THEN RAISE EXCEPTION 'External reference must be 1-80 safe characters' USING ERRCODE='22023',DETAIL='external_trade_ref'; END IF;
  IF jsonb_typeof(body)<>'object' OR octet_length(body::text)>8192 THEN RAISE EXCEPTION 'Invalid executed trade payload' USING ERRCODE='22023'; END IF;
  IF EXISTS(SELECT FROM jsonb_object_keys(body) k WHERE k NOT IN ('buyer','seller','symbol','quantity','price_paise','deadline','label')) THEN RAISE EXCEPTION 'Unexpected trade field' USING ERRCODE='22023'; END IF;
  b:=(body->>'buyer')::uuid; s:=(body->>'seller')::uuid; sym:=body->>'symbol';
  IF coalesce(body->>'quantity','')!~'^[0-9]+$' OR coalesce(body->>'price_paise','')!~'^[0-9]+$' THEN RAISE EXCEPTION 'Quantity and price_paise must be integers' USING ERRCODE='22023',DETAIL='quantity/price_paise'; END IF;
  qty:=(body->>'quantity')::bigint; price:=(body->>'price_paise')::bigint;
  IF coalesce(body->>'deadline','')!~'(Z|[+-][0-9]{2}:[0-9]{2})$' THEN RAISE EXCEPTION 'Deadline must include a timezone' USING ERRCODE='22023',DETAIL='deadline'; END IF;
  due:=(body->>'deadline')::timestamptz; label:=trim(body->>'label');
  IF NOT EXISTS(SELECT FROM private.creation_scopes WHERE actor=(select private.actor_id()) AND buyer=b AND seller=s)
   OR NOT private.allowed('read',b) OR NOT private.allowed('read',s) THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
  canonical:=jsonb_build_object('buyer',b,'seller',s,'symbol',sym,'quantity',qty,'price_paise',price,'deadline',due,'label',label);
  PERFORM pg_advisory_xact_lock(hashtextextended(src||':'||ref,1));
  SELECT * INTO prior FROM private.external_trades WHERE source=src AND external_trade_ref=ref;
  IF FOUND THEN
   IF NOT private.allowed('read',prior.trade_id) THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
   IF prior.payload<>canonical THEN RAISE EXCEPTION 'External reference conflicts with original trade' USING ERRCODE='22023',DETAIL='external_trade_ref'; END IF;
   tid:=prior.trade_id; result:=jsonb_build_object('status','duplicate','trade_id',tid);
  ELSE
   result:=private.create_trade(gen_random_uuid(),label,b,s,sym,qty,price,due);
   tid:=(result->>'trade_id')::uuid;
   INSERT INTO private.external_trades VALUES(src,ref,tid,canonical);
   result:=jsonb_build_object('status','accepted','trade_id',tid);
  END IF;
 EXCEPTION
  WHEN invalid_parameter_value THEN
   GET STACKED DIAGNOSTICS msg=MESSAGE_TEXT,fld=PG_EXCEPTION_DETAIL;
   result:=jsonb_build_object('status','rejected','field',coalesce(nullif(fld,''),'trade'),'error',msg);
  WHEN insufficient_privilege THEN result:=jsonb_build_object('status','rejected','field','scope','error','Permission denied');
  WHEN invalid_text_representation OR numeric_value_out_of_range OR datetime_field_overflow OR invalid_datetime_format THEN
   result:=jsonb_build_object('status','rejected','field','trade','error','Invalid UUID, integer or timestamp');
 END;
 PERFORM private.log_ingestion(src,ref,tid,result->>'status',result->>'field',result->>'error');
 RETURN result;
END $$;
ALTER FUNCTION private.log_ingestion(text,text,uuid,text,text,text) OWNER TO tt_creator;
ALTER FUNCTION private.ingest_trade(text,text,jsonb) OWNER TO tt_creator;
REVOKE ALL ON FUNCTION private.log_ingestion(text,text,uuid,text,text,text),private.ingest_trade(text,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.log_ingestion(text,text,uuid,text,text,text),private.ingest_trade(text,text,jsonb) TO tt_app;

REVOKE CREATE ON SCHEMA private FROM tt_creator;
