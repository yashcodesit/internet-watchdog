#!/bin/sh
set -e
psql -v ON_ERROR_STOP=1 -U postgres -d watchdog <<'SQL'
\getenv app_password WATCHDOG_DB_PASSWORD
CREATE ROLE watchdog LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE watchdog OWNER TO watchdog;
SQL
