-- VoltBay history views for a dashboard (Looker Studio or the BigQuery console).
-- Every logbook row keeps its "try" (practice run) number, so resets never lose history.
-- Create with:  bq query --use_legacy_sql=false < dashboard.sql   (project YOUR_PROJECT_ID)

CREATE OR REPLACE VIEW `YOUR_PROJECT_ID.voltbay.chats` AS
SELECT
  COALESCE(SAFE_CAST(JSON_VALUE(payload, '$.try') AS INT64), 1)        AS try_no,
  TIMESTAMP_MILLIS(CAST(ts * 1000 AS INT64))                             AS happened_at,
  JSON_VALUE(payload, '$.day')                                           AS day,
  SAFE_CAST(JSON_VALUE(payload, '$.version') AS INT64)                   AS bot_version,
  JSON_VALUE(payload, '$.source')                                        AS source,
  JSON_VALUE(payload, '$.question')                                      AS question,
  JSON_VALUE(payload, '$.answer')                                        AS answer,
  ARRAY_LENGTH(JSON_QUERY_ARRAY(payload, '$.steps'))                     AS tool_steps,
  (SELECT COUNTIF(JSON_VALUE(s, '$.ok') = 'false') FROM UNNEST(JSON_QUERY_ARRAY(payload, '$.steps')) s) AS failed_steps,
  (SELECT COUNTIF(SAFE_CAST(JSON_VALUE(s, '$.ms') AS INT64) > 2000) FROM UNNEST(JSON_QUERY_ARRAY(payload, '$.steps')) s) AS slow_steps,
  JSON_VALUE(payload, '$.handed_to_human') = 'true'                      AS handed_to_human,
  JSON_VALUE(payload, '$.error') IS NOT NULL                             AS error,
  SAFE_CAST(JSON_VALUE(payload, '$.ms') AS INT64) / 1000                 AS reply_seconds,
  SAFE_CAST(JSON_VALUE(payload, '$.cost_usd') AS FLOAT64)                AS cost_usd
FROM `YOUR_PROJECT_ID.voltbay.logbook`
WHERE event = 'chat_turn' AND COALESCE(JSON_VALUE(payload, '$.source'), '') != 'compare';

CREATE OR REPLACE VIEW `YOUR_PROJECT_ID.voltbay.tool_calls` AS
SELECT
  COALESCE(SAFE_CAST(JSON_VALUE(payload, '$.try') AS INT64), 1)        AS try_no,
  TIMESTAMP_MILLIS(CAST(ts * 1000 AS INT64))                             AS happened_at,
  JSON_VALUE(payload, '$.day')                                           AS day,
  SAFE_CAST(JSON_VALUE(payload, '$.version') AS INT64)                   AS bot_version,
  JSON_VALUE(payload, '$.tool')                                          AS tool,
  JSON_VALUE(payload, '$.ok') = 'true'                                   AS ok,
  SAFE_CAST(JSON_VALUE(payload, '$.ms') AS INT64) / 1000                 AS seconds,
  TO_JSON_STRING(JSON_QUERY(payload, '$.args'))                          AS args
FROM `YOUR_PROJECT_ID.voltbay.logbook`
WHERE event = 'tool_call';

CREATE OR REPLACE VIEW `YOUR_PROJECT_ID.voltbay.daily_summary` AS
SELECT
  try_no, day, MIN(bot_version) AS bot_version, MIN(happened_at) AS started,
  COUNT(*)                                        AS chats,
  ROUND(AVG(tool_steps), 2)                       AS steps_per_chat,
  SUM(failed_steps)                               AS failed_lookups,
  COUNTIF(failed_steps > 0 AND NOT handed_to_human) AS failed_not_handed,
  SUM(slow_steps)                                 AS slow_steps,
  ROUND(100 * COUNTIF(handed_to_human) / COUNT(*), 1) AS handed_to_staff_pct,
  ROUND(AVG(reply_seconds), 2)                    AS avg_reply_s,
  ROUND(AVG(cost_usd), 6)                         AS cost_per_chat_usd,
  COUNTIF(error)                                  AS errors
FROM `YOUR_PROJECT_ID.voltbay.chats`
GROUP BY try_no, day;

CREATE OR REPLACE VIEW `YOUR_PROJECT_ID.voltbay.decisions` AS
SELECT
  COALESCE(SAFE_CAST(JSON_VALUE(payload, '$.try') AS INT64), 1)        AS try_no,
  TIMESTAMP_MILLIS(CAST(ts * 1000 AS INT64))                             AS happened_at,
  event,
  JSON_VALUE(payload, '$.decision')                                      AS decision,
  SAFE_CAST(JSON_VALUE(payload, '$.version') AS INT64)                   AS bot_version,
  JSON_VALUE(payload, '$.note')                                          AS note
FROM `YOUR_PROJECT_ID.voltbay.logbook`
WHERE event IN ('fix_decision', 'setup_changed', 'audit_done', 'reset');
