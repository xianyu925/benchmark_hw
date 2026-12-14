PRAGMA foreign_keys=ON;
BEGIN;
CREATE TABLE suppliers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE);
INSERT INTO suppliers(name,email) SELECT supplier_name,supplier_email FROM assets GROUP BY supplier_email;
ALTER TABLE assets RENAME TO assets_old;
CREATE TABLE assets(id INTEGER PRIMARY KEY, name TEXT NOT NULL, supplier_id INTEGER NOT NULL REFERENCES suppliers(id));
INSERT INTO assets SELECT a.id,a.name,s.id FROM assets_old a JOIN suppliers s ON a.supplier_email=s.email;
DROP TABLE assets_old;
COMMIT;