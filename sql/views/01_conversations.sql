-- 01_conversations.sql
-- Reconstruct conversation boundaries from the Bifrost logs table.
--
-- Column names verified: \d+ logs in the bifrost Postgres database.
--
-- Strategy:
--   1. Cluster log rows by virtual_key_name (= tool) and a 30-minute idle gap.
--   2. Within each cluster, pick the row with the deepest input_history array
--      as the canonical record of the complete conversation (Bifrost sends the
--      full message history on every turn, so the last turn contains everything).
--   3. Expose the conversation as a flat row with metadata.

CREATE OR REPLACE VIEW conversations AS
WITH
ordered AS (
  SELECT
    id,
    virtual_key_name,
    input_history::jsonb AS input_history_json,
    jsonb_array_length(input_history::jsonb) AS history_depth,
    created_at,
    model,
    provider,
    cost,
    total_tokens,
    metadata::jsonb AS metadata_json,
    LAG(created_at) OVER (
      PARTITION BY virtual_key_name
      ORDER BY created_at
    ) AS prev_created_at
  FROM logs
  WHERE virtual_key_name IS NOT NULL
    AND status = 'success'
    AND object_type = 'chat'
),
clustered AS (
  SELECT
    *,
    COUNT(CASE WHEN prev_created_at IS NULL
                OR EXTRACT(EPOCH FROM (created_at - prev_created_at)) > 1800
           THEN 1 END)
      OVER (PARTITION BY virtual_key_name ORDER BY created_at) AS cluster_id
  FROM ordered
),
ranked AS (
  SELECT
    *,
    ROW_NUMBER() OVER (
      PARTITION BY virtual_key_name, cluster_id
      ORDER BY history_depth DESC, created_at DESC
    ) AS rn
  FROM clustered
)
SELECT
  id,
  virtual_key_name AS tool,
  cluster_id AS conversation_id,
  created_at AS last_message_at,
  model,
  provider,
  cost,
  total_tokens,
  input_history_json AS messages,
  metadata_json AS metadata
FROM ranked
WHERE rn = 1
ORDER BY virtual_key_name, created_at;
