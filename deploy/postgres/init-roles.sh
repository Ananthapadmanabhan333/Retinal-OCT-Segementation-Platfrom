#!/bin/sh
# First-start initialisation of the RLS database (runs once, as the PostgreSQL superuser).
# Two roles (RLS-SEC-001 gap G-02):
#   rls_owner  owns the schema; used ONLY by the one-shot `migrate` service
#   rls_app    used by api / worker / inference; gets least-privilege grants after migration
# Passwords come from Docker secrets; nothing is echoed.
set -eu

owner_pw="$(cat /run/secrets/db_owner_password)"
app_pw="$(cat /run/secrets/db_app_password)"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v owner_pw="$owner_pw" -v app_pw="$app_pw" <<'SQL'
CREATE ROLE rls_owner LOGIN PASSWORD :'owner_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE rls_app   LOGIN PASSWORD :'app_pw'   NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE rls OWNER rls_owner;
REVOKE ALL ON DATABASE rls FROM PUBLIC;
GRANT CONNECT ON DATABASE rls TO rls_owner, rls_app;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname rls <<'SQL'
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO rls_owner;
GRANT USAGE ON SCHEMA public TO rls_app;
SQL
