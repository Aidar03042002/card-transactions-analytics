-- 03_by_dimension.sql
-- Same z-score idea as in 02_anomaly_detection.sql, but cut by a different dimension.
-- Different failures hide in different cuts:
--   issuer outage     -> issuer x hour
--   faulty terminal   -> terminal x day
-- Requires sqrt(). z = (declined - n*p) / sqrt(n*p*(1-p)), see 02_anomaly_detection.sql.


-- 1. Issuer x hour
-- Baseline p = overall decline rate of the issuer.
-- Filter: expected declines >= 5, otherwise the normal approximation is unreliable.
WITH baseline AS (
    SELECT issuer_bank, AVG(is_declined) AS p
    FROM transactions
    GROUP BY issuer_bank
),
w AS (
    SELECT
        issuer_bank,
        strftime('%Y-%m-%d %H:00', timestamp) AS hour_bucket,
        COUNT(*)                              AS n,
        SUM(is_declined)                      AS declined
    FROM transactions
    GROUP BY issuer_bank, hour_bucket
)
SELECT
    w.issuer_bank,
    w.hour_bucket,
    w.n,
    w.declined,
    ROUND(w.n * b.p, 1)                                                AS expected,
    ROUND((w.declined - w.n * b.p) / sqrt(w.n * b.p * (1 - b.p)), 1)  AS z
FROM w
JOIN baseline b USING (issuer_bank)
WHERE w.n * b.p >= 5
ORDER BY z DESC
LIMIT 8;


-- 2. Terminal x day (POS and ATM)
-- Baseline p = overall decline rate of the terminal's channel.
-- A single POS terminal has only ~50 transactions a day, so the filter is on n, not on expected.
WITH baseline AS (
    SELECT channel, AVG(is_declined) AS p
    FROM transactions
    GROUP BY channel
),
w AS (
    SELECT
        channel,
        terminal_id,
        date(timestamp)  AS day,
        COUNT(*)         AS n,
        SUM(is_declined) AS declined
    FROM transactions
    WHERE channel IN ('POS', 'ATM')
    GROUP BY channel, terminal_id, day
)
SELECT
    w.terminal_id,
    w.day,
    w.n,
    w.declined,
    ROUND(w.n * b.p, 1)                                                AS expected,
    ROUND((w.declined - w.n * b.p) / sqrt(w.n * b.p * (1 - b.p)), 1)  AS z
FROM w
JOIN baseline b USING (channel)
WHERE w.n >= 20
ORDER BY z DESC
LIMIT 8;
