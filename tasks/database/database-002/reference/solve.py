import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """WITH RECURSIVE
cfg AS (
  SELECT
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'max_transactions') AS max_transactions,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'fee_cents') AS fee_cents,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'cooldown_days') AS cooldown_days,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'max_hold_days') AS max_hold_days,
    (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'global_max_transactions') AS global_max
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
  SELECT symbol, step / 2 AS used, profit, buy_dates, sell_dates
  FROM paths
  WHERE step % 2 = 0
),
ranked_paths AS (
  SELECT symbol, used, profit, buy_dates, sell_dates,
         ROW_NUMBER() OVER (
           PARTITION BY symbol, used
           ORDER BY profit DESC, buy_dates, sell_dates
         ) AS position
  FROM completed
),
best_options AS (
  SELECT symbol, used, profit, buy_dates, sell_dates
  FROM ranked_paths
  WHERE position = 1
),
ordered_symbols AS (
  SELECT symbol, ROW_NUMBER() OVER (ORDER BY symbol) AS ord
  FROM symbols
),
portfolio(ord, used, total, picks) AS (
  SELECT o.ord, b.used, b.profit,
         json_array(json_object(
           'symbol', b.symbol, 'profit', b.profit,
           'buy_dates', b.buy_dates, 'sell_dates', b.sell_dates
         ))
  FROM ordered_symbols AS o
  JOIN best_options AS b ON b.symbol = o.symbol
  JOIN cfg ON b.used <= cfg.global_max
  WHERE o.ord = 1
  UNION ALL
  SELECT o.ord, p.used + b.used, p.total + b.profit,
         json_insert(p.picks, '$[#]', json_object(
           'symbol', b.symbol, 'profit', b.profit,
           'buy_dates', b.buy_dates, 'sell_dates', b.sell_dates
         ))
  FROM portfolio AS p
  JOIN ordered_symbols AS o ON o.ord = p.ord + 1
  JOIN best_options AS b ON b.symbol = o.symbol
  JOIN cfg ON p.used + b.used <= cfg.global_max
),
final_ord AS (
  SELECT MAX(ord) AS ord FROM ordered_symbols
),
best_portfolio AS (
  SELECT picks
  FROM portfolio
  WHERE ord = (SELECT ord FROM final_ord)
  ORDER BY total DESC, picks
  LIMIT 1
)
SELECT json_extract(item.value, '$.symbol') AS symbol,
       json_extract(item.value, '$.profit') AS max_profit_cents,
       json_extract(item.value, '$.buy_dates') AS buy_dates,
       json_extract(item.value, '$.sell_dates') AS sell_dates
FROM best_portfolio, json_each(best_portfolio.picks) AS item
ORDER BY symbol;
"""
(w / "report.sql").write_text(sql, encoding="utf-8")
