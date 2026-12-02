#!/bin/sh
# Runs ONCE, only when the postgres_data volume is created for the first time.
# n8n (optional, profile "automation") expects a database called "n8n".
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
  SELECT 'CREATE DATABASE n8n' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'n8n')\gexec
SQL
