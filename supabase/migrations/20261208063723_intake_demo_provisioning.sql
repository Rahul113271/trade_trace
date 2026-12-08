-- Demo-only additive provisioning, explicitly tied to the user-approved Auth identity.
-- Empty standalone installations use seed_demo.py instead. No credentials are stored.
DO $$
DECLARE checker uuid:='152fc57c-ba0a-4a91-ad8b-9fc949de0438';
 buyer_id uuid:='10000000-0000-0000-0000-000000000001';
 seller_id uuid:='10000000-0000-0000-0000-000000000002';
 equity_id uuid:='10000000-0000-0000-0000-000000000004';
 opening_id uuid:='91000000-0000-0000-0000-000000000001'; sec record;
BEGIN
 IF to_regclass('auth.users') IS NULL THEN RETURN; END IF;
 IF NOT EXISTS(SELECT FROM auth.users WHERE id=checker AND lower(email)='operator2@gmail.com') THEN RETURN; END IF;
 IF NOT EXISTS(SELECT FROM private.accounts WHERE id=buyer_id AND kind='client') OR
    NOT EXISTS(SELECT FROM private.accounts WHERE id=seller_id AND kind='client') OR
    NOT EXISTS(SELECT FROM private.accounts WHERE id=equity_id AND kind='equity') THEN RETURN; END IF;
 INSERT INTO private.permissions(actor,permission,resource) VALUES(checker,'read',buyer_id),(checker,'read',seller_id) ON CONFLICT DO NOTHING;
 INSERT INTO private.creation_scopes VALUES(checker,buyer_id,seller_id) ON CONFLICT DO NOTHING;
 INSERT INTO private.permissions(actor,permission,resource)
 SELECT checker,'read',id FROM private.trades WHERE buyer=buyer_id AND seller=seller_id ON CONFLICT DO NOTHING;
 INSERT INTO private.permissions(actor,permission,resource)
 SELECT checker,'settle',t.id FROM private.trades t JOIN private.trade_intake i ON i.trade_id=t.id
 WHERE t.buyer=buyer_id AND t.seller=seller_id AND t.status='open' ON CONFLICT DO NOTHING;
 IF EXISTS(SELECT FROM private.batches WHERE id=opening_id) THEN RETURN; END IF;
 -- New inventory is a balanced opening batch, never a rewrite of ACME history.
 -- Zero UUID is the documented migration-system actor, not a claimed human action.
 INSERT INTO private.batches(id,kind,actor,request_id)
 VALUES(opening_id,'opening','00000000-0000-0000-0000-000000000000',opening_id);
 FOR sec IN SELECT symbol FROM private.securities WHERE active AND NOT synthetic ORDER BY symbol LOOP
  INSERT INTO private.positions(account_id,symbol,quantity) VALUES(buyer_id,sec.symbol,0) ON CONFLICT DO NOTHING;
  INSERT INTO private.positions(account_id,symbol,quantity) VALUES(seller_id,sec.symbol,1000),(equity_id,sec.symbol,-1000)
  ON CONFLICT(account_id,symbol) DO UPDATE SET quantity=positions.quantity+excluded.quantity;
  INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(opening_id,seller_id,sec.symbol,1000),(opening_id,equity_id,sec.symbol,-1000);
 END LOOP;
END $$;

-- Audit helper must not attach a log entry to a trade outside the verified actor's scope.
CREATE OR REPLACE FUNCTION private.log_ingestion(src text,ref text,tid uuid,outcome text,field text,reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,private AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM private.creation_scopes WHERE actor=(select private.actor_id()))
 OR (tid IS NOT NULL AND NOT private.allowed('read',tid)) THEN RAISE EXCEPTION 'Forbidden' USING ERRCODE='42501'; END IF;
 INSERT INTO private.ingestion_log(actor,source,external_trade_ref,trade_id,outcome,field,reason)
 VALUES(private.actor_id(),left(coalesce(src,'UNKNOWN'),32),left(ref,80),tid,outcome,left(field,40),left(reason,160));
END $$;
