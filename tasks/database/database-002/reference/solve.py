import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """WITH RECURSIVE
cfg AS (
  SELECT
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'max_transactions') AS max_transactions,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'fee_cents') AS fee_cents,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'cooldown_days') AS cooldown_days,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'max_hold_days') AS max_hold_days
),
numbered AS (
  SELECT symbol, trade_date, price_cents,
         ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date) AS rn
  FROM prices
),
symbols AS (
  SELECT DISTINCT symbol FROM prices
),
paths(symbol, step, last_rn, profit, buy_dates, sell_dates) AS (
  SELECT symbol, 0, 0, 0, '', ''
  FROM symbols
  UNION ALL
  SELECT p.symbol,
         paths.step + 1,
         p.rn,
         paths.profit + CASE
           WHEN paths.step % 2 = 0 THEN -p.price_cents
           ELSE p.price_cents - cfg.fee_cents
         END,
         CASE
           WHEN paths.step % 2 = 0 THEN
             CASE WHEN paths.buy_dates = '' THEN p.trade_date
                  ELSE paths.buy_dates || ',' || p.trade_date END
           ELSE paths.buy_dates
         END,
         CASE
           WHEN paths.step % 2 = 1 THEN
             CASE WHEN paths.sell_dates = '' THEN p.trade_date
                  ELSE paths.sell_dates || ',' || p.trade_date END
           ELSE paths.sell_dates
         END
  FROM paths
  JOIN cfg ON paths.step < 2 * cfg.max_transactions
  JOIN numbered AS p
    ON p.symbol = paths.symbol AND p.rn > paths.last_rn
   AND (
     (paths.step % 2 = 0 AND (paths.step = 0 OR p.rn - paths.last_rn > cfg.cooldown_days))
     OR (paths.step % 2 = 1 AND p.rn - paths.last_rn <= cfg.max_hold_days)
   )
),
completed AS (
  SELECT symbol, profit, buy_dates, sell_dates
  FROM paths
  WHERE step % 2 = 0
),
ranked AS (
  SELECT symbol, profit, buy_dates, sell_dates,
         ROW_NUMBER() OVER (
           PARTITION BY symbol ORDER BY profit DESC, buy_dates, sell_dates
         ) AS position
  FROM completed
)
SELECT symbol,
       profit AS max_profit_cents,
       buy_dates,
       sell_dates
FROM ranked
WHERE position = 1
ORDER BY symbol;
"""
(w / "report.sql").write_text(sql, encoding="utf-8")
