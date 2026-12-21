import sqlite3
import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """PRAGMA foreign_keys=ON;
BEGIN;
CREATE TABLE customers(
  id INTEGER NOT NULL PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  phone TEXT
);
INSERT INTO customers(id, email, name, phone)
SELECT c.customer_id, lower(trim(c.email)), trim(c.full_name),
       CASE WHEN c.phone IS NULL THEN NULL ELSE trim(c.phone) END
FROM legacy_customers AS c
JOIN (
  SELECT lower(trim(email)) AS canonical, MIN(customer_id) AS keep_id
  FROM legacy_customers GROUP BY lower(trim(email))
) AS g ON g.keep_id = c.customer_id;

CREATE TABLE orders(
  order_id TEXT NOT NULL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  ordered_at TEXT NOT NULL,
  currency TEXT NOT NULL CHECK(currency IN ('CNY','USD')),
  status TEXT NOT NULL CHECK(status IN ('open','paid','cancelled')),
  total_cents INTEGER NOT NULL CHECK(total_cents >= 0)
);
INSERT INTO orders(order_id, customer_id, ordered_at, currency, status, total_cents)
SELECT o.order_id, c.id,
       strftime('%Y-%m-%dT%H:%M:%SZ', o.ordered_at),
       o.currency, o.status,
       COALESCE((SELECT SUM(i.quantity * i.unit_price_cents)
                 FROM legacy_items AS i WHERE i.order_id = o.order_id), 0)
FROM legacy_orders AS o
JOIN customers AS c ON c.email = lower(trim(o.customer_email));

CREATE TABLE order_items(
  order_id TEXT NOT NULL REFERENCES orders(order_id),
  line_no INTEGER NOT NULL CHECK(line_no > 0),
  sku TEXT NOT NULL,
  quantity INTEGER NOT NULL CHECK(quantity > 0),
  unit_price_cents INTEGER NOT NULL CHECK(unit_price_cents >= 0),
  PRIMARY KEY(order_id, line_no)
);
INSERT INTO order_items(order_id, line_no, sku, quantity, unit_price_cents)
SELECT order_id, line_no, sku, quantity, unit_price_cents FROM legacy_items;

CREATE TABLE customer_id_map(
  old_id INTEGER NOT NULL PRIMARY KEY,
  new_id INTEGER NOT NULL REFERENCES customers(id)
);
INSERT INTO customer_id_map(old_id, new_id)
SELECT old.customer_id, c.id
FROM legacy_customers AS old
JOIN customers AS c ON c.email = lower(trim(old.email));

DROP TABLE legacy_items;
DROP TABLE legacy_orders;
DROP TABLE legacy_customers;
COMMIT;
"""
(w / "migration.sql").write_text(sql, encoding="utf-8")
with sqlite3.connect(w / "legacy.sqlite") as conn:
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(sql)
