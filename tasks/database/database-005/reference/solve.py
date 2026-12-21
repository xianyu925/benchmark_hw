import sqlite3
import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """DROP TABLE IF EXISTS customer_history;
CREATE TABLE customer_history(
  customer_id TEXT NOT NULL,
  valid_from TEXT NOT NULL,
  valid_to TEXT,
  name TEXT NOT NULL,
  tier TEXT NOT NULL,
  region TEXT NOT NULL,
  is_current INTEGER NOT NULL CHECK(is_current IN (0, 1)),
  PRIMARY KEY(customer_id, valid_from)
);

WITH ordered AS (
  SELECT snapshot_date, customer_id, name, tier, region,
         ROW_NUMBER() OVER (
           PARTITION BY customer_id ORDER BY snapshot_date
         ) AS row_number,
         LAG(name) OVER (
           PARTITION BY customer_id ORDER BY snapshot_date
         ) AS previous_name,
         LAG(tier) OVER (
           PARTITION BY customer_id ORDER BY snapshot_date
         ) AS previous_tier,
         LAG(region) OVER (
           PARTITION BY customer_id ORDER BY snapshot_date
         ) AS previous_region
  FROM customer_snapshots
), marked AS (
  SELECT *,
         CASE WHEN row_number = 1
                   OR name IS NOT previous_name
                   OR tier IS NOT previous_tier
                   OR region IS NOT previous_region
              THEN 1 ELSE 0 END AS starts_version
  FROM ordered
), grouped AS (
  SELECT *,
         SUM(starts_version) OVER (
           PARTITION BY customer_id ORDER BY snapshot_date
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
         ) AS version_number
  FROM marked
), versions AS (
  SELECT customer_id, MIN(snapshot_date) AS valid_from,
         name, tier, region, version_number
  FROM grouped
  GROUP BY customer_id, version_number, name, tier, region
), bounded AS (
  SELECT customer_id, valid_from,
         LEAD(valid_from) OVER (
           PARTITION BY customer_id ORDER BY valid_from
         ) AS valid_to,
         name, tier, region
  FROM versions
)
INSERT INTO customer_history(customer_id, valid_from, valid_to, name, tier, region, is_current)
SELECT customer_id, valid_from, valid_to, name, tier, region,
       CASE WHEN valid_to IS NULL THEN 1 ELSE 0 END
FROM bounded
ORDER BY customer_id, valid_from;
"""
(w / "history.sql").write_text(sql, encoding="utf-8")
with sqlite3.connect(w / "snapshots.sqlite") as conn:
    conn.executescript(sql)
