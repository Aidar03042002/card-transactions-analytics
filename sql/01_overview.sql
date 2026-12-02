-- 01_overview.sql
-- First look at the synthetic card transactions (SQLite).
-- Tables: transactions, incident_log
-- is_declined = 1 when response_code <> '00'


-- 1. Overall decline rate
SELECT
    COUNT(*)                                          AS total_txn,
    SUM(is_declined)                                  AS declined,
    ROUND(100.0 * SUM(is_declined) / COUNT(*), 2)     AS decline_rate_pct
FROM transactions;


-- 2. Decline rate by channel
-- AVG of a 0/1 column equals the share of ones
SELECT
    channel,
    COUNT(*)                          AS txn,
    ROUND(100.0 * AVG(is_declined), 2) AS decline_rate_pct
FROM transactions
GROUP BY channel
ORDER BY decline_rate_pct DESC;


-- 3. Structure of declines: which response codes drive them
SELECT
    response_code,
    decline_reason,
    COUNT(*) AS cnt,
    ROUND(100.0 * COUNT(*) /
          (SELECT COUNT(*) FROM transactions WHERE is_declined = 1), 1) AS share_of_declines_pct
FROM transactions
WHERE is_declined = 1
GROUP BY response_code, decline_reason
ORDER BY cnt DESC;


-- 4. Anomaly hunt, step 1: decline rate per issuer per hour
-- HAVING filters out hours with too few transactions (rates on tiny samples are noise)
SELECT
    issuer_bank,
    strftime('%Y-%m-%d %H:00', timestamp)  AS hour_bucket,
    COUNT(*)                               AS txn,
    SUM(is_declined)                       AS declined,
    ROUND(100.0 * AVG(is_declined), 1)     AS decline_rate_pct
FROM transactions
GROUP BY issuer_bank, hour_bucket
HAVING COUNT(*) >= 30
ORDER BY decline_rate_pct DESC
LIMIT 10;


-- 5. Anomaly hunt, step 2: decline rate per terminal per day (POS and ATM)
SELECT
    terminal_id,
    strftime('%Y-%m-%d', timestamp)        AS day,
    COUNT(*)                               AS txn,
    ROUND(100.0 * AVG(is_declined), 1)     AS decline_rate_pct
FROM transactions
WHERE channel IN ('POS', 'ATM')
GROUP BY terminal_id, day
HAVING COUNT(*) >= 20
ORDER BY decline_rate_pct DESC
LIMIT 8;
