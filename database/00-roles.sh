#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=app_password="$APP_DB_PASSWORD" --set=scorer_password="$SCORER_DB_PASSWORD" <<'SQL'
CREATE ROLE tt_app LOGIN PASSWORD :'app_password';
CREATE ROLE tt_scorer LOGIN PASSWORD :'scorer_password';
CREATE ROLE tt_owner NOLOGIN;
GRANT tt_owner TO CURRENT_USER;
SQL
