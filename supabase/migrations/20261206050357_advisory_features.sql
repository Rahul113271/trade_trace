GRANT SELECT ON private.batches,private.scores TO tt_model;
CREATE POLICY model_batches ON private.batches FOR SELECT TO tt_model USING(true);
CREATE POLICY model_score_history ON private.scores FOR SELECT TO tt_model USING(true);
CREATE OR REPLACE VIEW private.feature_snapshot AS
 SELECT t.id AS trade_id,statement_timestamp() AS snapshot_at,t.deadline,
 least(a.cash_paise::numeric/(t.quantity*t.price_paise),2)::float8 AS cash_coverage,
 least(coalesce(p.quantity,0)::numeric/t.quantity,2)::float8 AS share_coverage,
 greatest(extract(epoch FROM(t.deadline-statement_timestamp()))/3600,0)::float8 AS hours_remaining,
 ((coalesce(h.buyer_misses,0)+0.5)/(h.buyer_count+5.0)+
  (coalesce(h.seller_misses,0)+0.5)/(h.seller_count+5.0))::float8/2 AS counterparty_late_rate,
 ln(1+t.quantity*t.price_paise/100.0)::float8 AS log_trade_value,
 extract(hour FROM statement_timestamp() AT TIME ZONE 'UTC')::float8 AS snapshot_hour_utc
 FROM private.trades t JOIN private.accounts a ON a.id=t.buyer
 LEFT JOIN private.positions p ON p.account_id=t.seller AND p.symbol=t.symbol
 CROSS JOIN LATERAL (
  SELECT count(*) FILTER(WHERE old.buyer=t.buyer) AS buyer_count,
   count(*) FILTER(WHERE old.seller=t.seller) AS seller_count,
   sum(CASE WHEN b.created_at<=old.deadline THEN 0 ELSE 1 END) FILTER(WHERE old.buyer=t.buyer) AS buyer_misses,
   sum(CASE WHEN b.created_at<=old.deadline THEN 0 ELSE 1 END) FILTER(WHERE old.seller=t.seller) AS seller_misses
  FROM private.trades old LEFT JOIN private.batches b ON b.trade_id=old.id AND b.kind='settlement'
  WHERE old.id<>t.id AND (old.buyer=t.buyer OR old.seller=t.seller)
   AND (old.deadline<=statement_timestamp() OR b.created_at<=statement_timestamp())
 ) h
 WHERE t.status='open' AND statement_timestamp()<t.deadline;
CREATE FUNCTION private.unscored_snapshots(version text) RETURNS SETOF private.feature_snapshot
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,private AS $$
 SELECT f.* FROM private.feature_snapshot f WHERE NOT EXISTS(
  SELECT FROM private.scores s WHERE s.trade_id=f.trade_id AND s.model_version=version
   AND s.scored_at>statement_timestamp()-interval '15 minutes')
 ORDER BY f.deadline,f.trade_id LIMIT 1000
$$;
GRANT CREATE ON SCHEMA private TO tt_model;
ALTER FUNCTION private.unscored_snapshots(text) OWNER TO tt_model;
REVOKE CREATE ON SCHEMA private FROM tt_model;
REVOKE ALL ON FUNCTION private.unscored_snapshots(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.unscored_snapshots(text) TO tt_scorer;
