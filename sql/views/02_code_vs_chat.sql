-- 02_code_vs_chat.sql
-- Classify each conversation row as code or chat using cheap heuristics.
--
-- Column names verified: \d+ logs in the bifrost Postgres database.
-- This view depends on 01_conversations.sql having been applied first.
--
-- Heuristics (in priority order):
--   1. Code-fence density: if >=2 code fences or fence lines / total lines > 10% → code
--   2. File-path patterns: presence of paths like src/, /tmp/, *.py, *.ts, etc.
--   3. Stack-trace / error-line markers: "at ", "File \"", "Traceback", "Error:"
--   4. Language keywords typical of code review: "LGTM", "refactor", "merge", "PR", "commit"
--   5. Otherwise → chat
--
-- Confidence: low/medium/high based on how many signals fired.

CREATE OR REPLACE VIEW code_vs_chat AS
WITH
combined AS (
  SELECT
    c.*,
    COALESCE(c.messages::text, '') AS content
  FROM conversations c
),
signals AS (
  SELECT
    *,
    -- Code fences (``` markers)
    (content ~ '```') AS has_fence,
    (SELECT COUNT(*) FROM regexp_matches(content, '```', 'g')) % 2 = 0
      AND content ~ '```' AS has_even_fences,

    -- File paths
    content ~ '(src/|/tmp/|/usr/|/var/|/opt/|\.(py|ts|js|rs|go|rb|cpp|h|java|kt)["\s:])' AS has_file_path,

    -- Stack traces / errors
    content ~ '(Traceback \(most recent call last\)|File "|Error:|Exception:|at\s+\S+\.\S+:\d+)' AS has_stack_trace,

    -- Code-review language
    content ~ '\b(LGTM|refactor|merge\s+request|PR\s|commit\s|code\s+review)\b' AS has_code_review_language,

    -- Chat markers (inverse signal — lowers confidence)
    content ~ '\b(thanks|great|awesome|sure|hello|hi\b|how are you|tell me about)\b' AS has_chat_language
  FROM combined
)
SELECT
  id,
  tool,
  conversation_id,
  last_message_at,
  model,
  cost,
  total_tokens,
  messages,
  metadata,

  -- Classification
  CASE
    WHEN has_even_fences THEN 'code'
    WHEN has_file_path AND has_stack_trace THEN 'code'
    WHEN has_file_path AND has_code_review_language THEN 'code'
    WHEN has_stack_trace THEN 'code'
    WHEN has_code_review_language THEN 'code'
    WHEN has_fence AND has_chat_language THEN 'mixed'
    WHEN NOT has_fence AND NOT has_file_path AND NOT has_stack_trace AND NOT has_code_review_language THEN 'chat'
    ELSE 'low_confidence'
  END AS classification,

  -- Confidence
  CASE
    WHEN has_even_fences THEN 'high'
    WHEN has_file_path AND has_stack_trace THEN 'high'
    WHEN has_file_path AND has_code_review_language THEN 'high'
    WHEN has_stack_trace THEN 'medium'
    WHEN has_code_review_language THEN 'medium'
    WHEN has_fence AND has_chat_language THEN 'low'
    WHEN NOT has_fence AND NOT has_file_path AND NOT has_stack_trace AND NOT has_code_review_language THEN 'high'
    ELSE 'low'
  END AS confidence,

  -- Signal breakdown for debugging
  jsonb_build_object(
    'has_fence', has_fence,
    'has_even_fences', has_even_fences,
    'has_file_path', has_file_path,
    'has_stack_trace', has_stack_trace,
    'has_code_review_language', has_code_review_language,
    'has_chat_language', has_chat_language
  ) AS signals
FROM signals;
