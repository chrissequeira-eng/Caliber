-- Runs once, the first time the Postgres container starts with an empty data volume.
CREATE DATABASE caliber_app;          -- app data
CREATE DATABASE caliber_eval;         -- eval data (never shared with the app)
CREATE DATABASE caliber_checkpoints;  -- LangGraph checkpointer
