-- 02_anomaly_detection.sql
-- Baseline-aware anomaly detection on decline rates (SQLite).
--
-- Idea: a window is unusual not when its decline rate is high in absolute terms,
-- but when it is high compared with what we EXPECT for that channel and time of day,
-- given how many transactions the window has.
--
--   expected  = n * p            (p = normal decline rate for this channel and time of day)
--   z         = (declined - expected) / sqrt(n * p * (1 - p))
--
-- This is the normal approximation of a one-sample test for a proportion:
-- z around 3 or more is rare by chance (about 0.1% one-sided).
-- Note: the baseline p is computed on all data, so it includes the incidents themselves.
-- With only a few incident hours out of 720 this contamination is small.
--
-- Requires the sqrt() function. Check first with:  SELECT sqrt(16);


-- 1. Channel x hour windows
WITH baseline AS (
    SELECT
        channel,
        CAST(strftime('%H', timestamp) AS INTEGER) AS hod,      -- hour of day, 0-23
        AVG(is_declined)                           AS p
    FROM transactions
    GROUP BY channel, hod
),
hourly AS (
    SELECT
        channel,
        strftime('%Y-%m-%d %H:00', timestamp)      AS hour_bucket,
        CAST(strftime('%H', timestamp) AS INTEGER) AS hod,
        COUNT(*)                                   AS n,
        SUM(is_declined)                           AS declined
    FROM transactions
    GROUP BY channel, hour_bucket
)
SELECT
    h.channel,
    h.hour_bucket,
    h.n,
    h.declined,
    ROUND(h.n * b.p, 1)                                                  AS expected,
    ROUND((h.declined - h.n * b.p) / sqrt(h.n * b.p * (1 - b.p)), 1)    AS z
FROM hourly h
JOIN baseline b ON b.channel = h.channel AND b.hod = h.hod
WHERE h.n >= 15                                   -- too few transactions = unreliable
ORDER BY z DESC
LIMIT 12;


-- 2. Channel x 4-hour blocks
-- Wider windows collect more transactions, so smaller effects become detectable.
WITH t AS (
    SELECT
        channel,
        is_declined,
        date(timestamp)                                AS day,
        CAST(strftime('%H', timestamp) AS INTEGER) / 4 AS blk   -- 0..5, integer division
    FROM transactions
),
baseline AS (
    SELECT channel, blk, AVG(is_declined) AS p
    FROM t
    GROUP BY channel, blk
),
blocks AS (
    SELECT channel, day, blk, COUNT(*) AS n, SUM(is_declined) AS declined
    FROM t
    GROUP BY channel, day, blk
)
SELECT
    b.channel,
    b.day,
    b.blk * 4                                                            AS start_hour,
    b.n,
    b.declined,
    ROUND(b.n * p.p, 1)                                                  AS expected,
    ROUND((b.declined - b.n * p.p) / sqrt(b.n * p.p * (1 - p.p)), 1)    AS z
FROM blocks b
JOIN baseline p ON p.channel = b.channel AND p.blk = b.blk
WHERE b.n >= 15
ORDER BY z DESC
LIMIT 12;
