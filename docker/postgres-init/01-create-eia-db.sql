-- Runs once, the first time the Postgres volume is created.
-- The `airflow` database is created by POSTGRES_DB; this adds the pipeline's database.
-- Tables are created by the pipeline itself (sql/schema.sql) on every run.
CREATE DATABASE eia;
