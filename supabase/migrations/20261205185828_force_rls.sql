-- Additive upgrade of the original 10-schema.sql baseline. No data is removed.
-- Separate NOLOGIN roles prevent the scoring/integrity paths from inheriting posting powers.
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='tt_model') THEN
  CREATE ROLE tt_model NOLOGIN NOBYPASSRLS;
 END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='tt_integrity') THEN
  CREATE ROLE tt_integrity NOLOGIN NOBYPASSRLS;
 END IF;
END $$;
-- CREATEROLE alone does not guarantee SET ROLE on managed PostgreSQL.
GRANT tt_model,tt_integrity TO CURRENT_USER;
GRANT USAGE ON SCHEMA private TO tt_model,tt_integrity;
GRANT SELECT ON private.trades,private.accounts,private.positions TO tt_model;
GRANT INSERT ON private.scores TO tt_model;
GRANT USAGE ON SEQUENCE private.scores_id_seq TO tt_model;
GRANT SELECT ON private.entries TO tt_integrity;
GRANT CREATE ON SCHEMA private TO tt_model,tt_integrity;
ALTER VIEW private.feature_snapshot OWNER TO tt_model;
ALTER FUNCTION private.save_score(uuid,float8,text,timestamptz,jsonb) OWNER TO tt_model;
ALTER FUNCTION private.check_batch() OWNER TO tt_integrity;
REVOKE CREATE ON SCHEMA private FROM tt_model,tt_integrity;

-- Psycopg is not PostgREST: FastAPI supplies this claim only after JWT verification.
-- app.actor remains a transitional compatibility path for existing callers/tests.
CREATE OR REPLACE FUNCTION private.actor_id() RETURNS uuid
LANGUAGE sql STABLE SET search_path=pg_catalog,private AS $$
 SELECT coalesce(nullif(current_setting('request.jwt.claim.sub',true),''),
                 nullif(current_setting('app.actor',true),''))::uuid
$$;
CREATE OR REPLACE FUNCTION private.allowed(p_permission text,p_resource uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT EXISTS(SELECT FROM private.permissions WHERE actor=(select private.actor_id())
               AND permission=p_permission AND resource=p_resource)
$$;

CREATE FUNCTION private.can_move_account(aid uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT private.allowed('fund',aid) OR EXISTS(
   SELECT FROM private.trades t WHERE (t.buyer=aid OR t.seller=aid) AND private.allowed('settle',t.id))
$$;
ALTER FUNCTION private.can_move_account(uuid) OWNER TO tt_owner;
REVOKE ALL ON FUNCTION private.can_move_account(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.can_move_account(uuid) TO tt_app;

CREATE POLICY permission_self ON private.permissions FOR SELECT TO tt_owner
 USING(actor=(select private.actor_id()));
CREATE POLICY trade_read ON private.trades FOR SELECT TO tt_owner
 USING(private.allowed('read',id) OR private.allowed('settle',id));
CREATE POLICY trade_settle ON private.trades FOR UPDATE TO tt_owner
 USING(private.allowed('settle',id)) WITH CHECK(private.allowed('settle',id));

CREATE POLICY account_read ON private.accounts FOR SELECT TO tt_owner
 USING(private.allowed('read',id) OR private.can_move_account(id) OR
 (kind='reserve' AND EXISTS(SELECT FROM private.permissions WHERE permission='fund')));
CREATE POLICY account_post ON private.accounts FOR UPDATE TO tt_owner
 USING(private.can_move_account(id) OR (kind='reserve' AND EXISTS(SELECT FROM private.permissions WHERE permission='fund')))
 WITH CHECK(private.can_move_account(id) OR (kind='reserve' AND EXISTS(SELECT FROM private.permissions WHERE permission='fund')));
CREATE POLICY position_read ON private.positions FOR SELECT TO tt_owner
 USING(private.allowed('read',account_id) OR private.can_move_account(account_id));
CREATE POLICY position_insert ON private.positions FOR INSERT TO tt_owner
 WITH CHECK(private.can_move_account(account_id));
CREATE POLICY position_post ON private.positions FOR UPDATE TO tt_owner
 USING(private.can_move_account(account_id)) WITH CHECK(private.can_move_account(account_id));

CREATE POLICY batch_read ON private.batches FOR SELECT TO tt_owner
 USING(private.allowed('read',coalesce(trade_id,account_id)) OR
       private.allowed('settle',trade_id) OR private.allowed('fund',account_id));
CREATE POLICY batch_post ON private.batches FOR INSERT TO tt_owner
 WITH CHECK(actor=(select private.actor_id()) AND
 ((kind='settlement' AND private.allowed('settle',trade_id)) OR
  (kind='funding' AND private.allowed('fund',account_id))));
CREATE POLICY entry_read ON private.entries FOR SELECT TO tt_owner
 USING(private.allowed('read',account_id) OR EXISTS(SELECT FROM private.batches b WHERE b.id=batch_id));
CREATE POLICY entry_post ON private.entries FOR INSERT TO tt_owner
 WITH CHECK(EXISTS(SELECT FROM private.batches b WHERE b.id=batch_id AND b.actor=(select private.actor_id())
   AND ((b.kind='settlement' AND private.allowed('settle',b.trade_id)) OR
        (b.kind='funding' AND private.allowed('fund',b.account_id)))));

CREATE POLICY request_read ON private.requests FOR SELECT TO tt_owner
 USING(actor=(select private.actor_id()));
CREATE POLICY request_insert ON private.requests FOR INSERT TO tt_owner
 WITH CHECK(actor=(select private.actor_id()) AND
 ((operation='settle' AND private.allowed('settle',(payload->>'trade_id')::uuid)) OR
  (operation='fund' AND private.allowed('fund',(payload->>'account_id')::uuid))));
CREATE POLICY request_update ON private.requests FOR UPDATE TO tt_owner
 USING(actor=(select private.actor_id()))
 WITH CHECK(actor=(select private.actor_id()) AND
 ((operation='settle' AND private.allowed('settle',(payload->>'trade_id')::uuid)) OR
  (operation='fund' AND private.allowed('fund',(payload->>'account_id')::uuid))));
CREATE POLICY attempt_read ON private.attempts FOR SELECT TO tt_owner
 USING(private.allowed('read',trade_id) OR private.allowed('settle',trade_id));
CREATE POLICY attempt_post ON private.attempts FOR INSERT TO tt_owner
 WITH CHECK(actor=(select private.actor_id()) AND private.allowed('settle',trade_id));
CREATE POLICY score_read ON private.scores FOR SELECT TO tt_owner USING(private.allowed('read',trade_id));
CREATE POLICY limit_read ON private.write_limits FOR SELECT TO tt_owner USING(actor=(select private.actor_id()));
CREATE POLICY limit_insert ON private.write_limits FOR INSERT TO tt_owner WITH CHECK(actor=(select private.actor_id()));
CREATE POLICY limit_update ON private.write_limits FOR UPDATE TO tt_owner
 USING(actor=(select private.actor_id())) WITH CHECK(actor=(select private.actor_id()));

-- System roles have only the narrowly granted operations above, never settlement.
CREATE POLICY model_trades ON private.trades FOR SELECT TO tt_model USING(true);
CREATE POLICY model_accounts ON private.accounts FOR SELECT TO tt_model USING(true);
CREATE POLICY model_positions ON private.positions FOR SELECT TO tt_model USING(true);
CREATE POLICY model_scores ON private.scores FOR INSERT TO tt_model WITH CHECK(true);
CREATE POLICY integrity_entries ON private.entries FOR SELECT TO tt_integrity USING(true);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['permissions','accounts','positions','trades','batches','entries','requests','attempts','scores','write_limits'] LOOP
  EXECUTE format('ALTER TABLE private.%I FORCE ROW LEVEL SECURITY',t);
 END LOOP;
END $$;
-- permissions PK already indexes (actor,permission,resource); positions PK covers account.
CREATE INDEX trades_buyer ON private.trades(buyer);
CREATE INDEX trades_seller ON private.trades(seller);
CREATE INDEX batches_account ON private.batches(account_id);
