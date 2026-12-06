-- Optional platform integration. Standalone PostgreSQL need not ship pg_cron.
-- Disabled until the retention schedule is explicitly approved for the environment.
DO $$ DECLARE jid bigint; BEGIN
 IF EXISTS(SELECT FROM pg_available_extensions WHERE name='pg_cron') THEN
  CREATE EXTENSION IF NOT EXISTS pg_cron;
  SELECT cron.schedule('tradetrace-retire-requests','15 3 * * *',
    'SELECT private.retire_requests()') INTO jid;
  PERFORM cron.alter_job(jid,active:=false);
 END IF;
END $$;
