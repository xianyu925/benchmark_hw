import shutil
import sqlite3
import tempfile
from pathlib import Path
from bench.checks import check

EXPECTED = [(1, "pump", "Acme", "a@example.test"), (2, "scope", "Acme", "a@example.test"), (3, "sensor", "North", "n@example.test")]

def inspect(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as conn:
        asset_columns = conn.execute("PRAGMA table_info(assets)").fetchall()
        supplier_columns = conn.execute("PRAGMA table_info(suppliers)").fetchall()
        schema = {r[1] for r in asset_columns} == {"id", "name", "supplier_id"} and {r[1] for r in supplier_columns} == {"id", "name", "email"}
        rows = conn.execute("SELECT a.id,a.name,s.name,s.email FROM assets a JOIN suppliers s ON a.supplier_id=s.id ORDER BY a.id").fetchall()
        foreign = conn.execute("PRAGMA foreign_key_list(assets)").fetchall()
        has_fk = any(r[2] == "suppliers" and r[3] == "supplier_id" and r[4] == "id" for r in foreign)
        not_null = any(r[1] == "supplier_id" and r[3] == 1 for r in asset_columns)
        unique = False
        for index in conn.execute("PRAGMA index_list(suppliers)").fetchall():
            quoted = index[1].replace('"', '""')
            cols = [r[2] for r in conn.execute('PRAGMA index_info("' + quoted + '")')]
            unique |= bool(index[2]) and cols == ["email"] and not index[4]
        count = conn.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0]
        integrity = not conn.execute("PRAGMA foreign_key_check").fetchall()
        return schema, rows == EXPECTED and count == 2, has_fk and not_null and unique and integrity

def evaluate(workspace, task_dir):
    try:
        schema, rows, constraints = inspect(workspace / "assets.sqlite")
    except (sqlite3.Error, OSError, ValueError):
        schema = rows = constraints = False
    replay = False
    try:
        sql = (workspace / "migration.sql").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "assets.sqlite"
            shutil.copyfile(task_dir / "input" / "assets.sqlite", fresh)
            with sqlite3.connect(fresh) as conn:
                conn.executescript(sql)
            replay = all(inspect(fresh))
    except (sqlite3.Error, OSError, ValueError):
        pass
    return [check("new_schema", schema, "目标表结构"), check("history", rows, "历史设备与供应商关联保持", "constraint"),
            check("integrity", constraints, "唯一、非空及外键约束", "constraint"), check("migration_replay", replay, "迁移脚本在原始输入上可复现")]
