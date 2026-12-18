-- 0001: the vector type for embeddings (stage 3 stores document chunks with it).
-- Applied once in order by number: docker-entrypoint-initdb.d locally, psql in CI.
-- Never edit an applied migration; add the next number instead.
CREATE EXTENSION IF NOT EXISTS vector;
