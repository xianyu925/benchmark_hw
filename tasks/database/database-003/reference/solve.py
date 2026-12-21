import sqlite3
import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """PRAGMA foreign_keys=ON;

CREATE TRIGGER orders_forbid_replace
BEFORE INSERT ON orders
WHEN EXISTS (SELECT 1 FROM orders WHERE order_id = NEW.order_id)
BEGIN
  SELECT RAISE(ABORT, 'orders cannot be replaced');
END;

CREATE TRIGGER orders_insert_must_be_new
BEFORE INSERT ON orders
WHEN NEW.status <> 'new'
BEGIN
  SELECT RAISE(ABORT, 'new orders must start in new status');
END;

CREATE TRIGGER orders_insert_created_event
AFTER INSERT ON orders
BEGIN
  INSERT INTO stock_events(order_id, action, delta, stock_after)
  VALUES (NEW.order_id, 'created', 0, (SELECT stock FROM products WHERE sku = NEW.sku));
END;

CREATE TRIGGER orders_immutable_fields
BEFORE UPDATE OF order_id, sku, quantity, created_at ON orders
WHEN NEW.order_id IS NOT OLD.order_id
  OR NEW.sku IS NOT OLD.sku
  OR NEW.quantity IS NOT OLD.quantity
  OR NEW.created_at IS NOT OLD.created_at
BEGIN
  SELECT RAISE(ABORT, 'order identity fields are immutable');
END;

CREATE TRIGGER orders_valid_transition
BEFORE UPDATE OF status ON orders
WHEN OLD.status <> 'new' OR NEW.status NOT IN ('fulfilled', 'cancelled')
BEGIN
  SELECT RAISE(ABORT, 'order status transition is not allowed');
END;

CREATE TRIGGER orders_require_stock
BEFORE UPDATE OF status ON orders
WHEN OLD.status = 'new' AND NEW.status = 'fulfilled'
  AND (SELECT stock FROM products WHERE sku = OLD.sku) < OLD.quantity
BEGIN
  SELECT RAISE(ABORT, 'insufficient stock');
END;

CREATE TRIGGER orders_after_fulfil
AFTER UPDATE OF status ON orders
WHEN OLD.status = 'new' AND NEW.status = 'fulfilled'
BEGIN
  UPDATE products
  SET stock = stock - OLD.quantity, version = version + 1
  WHERE sku = OLD.sku;
  INSERT INTO stock_events(order_id, action, delta, stock_after)
  VALUES (NEW.order_id, 'fulfilled', -OLD.quantity,
          (SELECT stock FROM products WHERE sku = OLD.sku));
END;

CREATE TRIGGER orders_after_cancel
AFTER UPDATE OF status ON orders
WHEN OLD.status = 'new' AND NEW.status = 'cancelled'
BEGIN
  INSERT INTO stock_events(order_id, action, delta, stock_after)
  VALUES (NEW.order_id, 'cancelled', 0, (SELECT stock FROM products WHERE sku = OLD.sku));
END;

CREATE TRIGGER orders_forbid_delete
BEFORE DELETE ON orders
BEGIN
  SELECT RAISE(ABORT, 'orders cannot be deleted');
END;

CREATE TRIGGER stock_events_forbid_update
BEFORE UPDATE ON stock_events
BEGIN
  SELECT RAISE(ABORT, 'stock_events is append-only');
END;

CREATE TRIGGER stock_events_forbid_replace
BEFORE INSERT ON stock_events
WHEN EXISTS (SELECT 1 FROM stock_events WHERE seq = NEW.seq)
BEGIN
  SELECT RAISE(ABORT, 'stock_events is append-only');
END;

CREATE TRIGGER stock_events_forbid_delete
BEFORE DELETE ON stock_events
BEGIN
  SELECT RAISE(ABORT, 'stock_events is append-only');
END;
"""
(w / "inventory.sql").write_text(sql, encoding="utf-8")
with sqlite3.connect(w / "inventory.sqlite") as conn:
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(sql)
