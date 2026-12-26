-- Somente para o volume novo da demonstração local.
\getenv senha_web APP_DB_PASSWORD
CREATE ROLE presenca_web LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'senha_web';
