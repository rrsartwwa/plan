CREATE ROLE gateway_delete_test NOLOGIN NOBYPASSRLS;
GRANT USAGE ON SCHEMA public, app TO gateway_delete_test;
GRANT SELECT, DELETE ON tasks TO gateway_delete_test;