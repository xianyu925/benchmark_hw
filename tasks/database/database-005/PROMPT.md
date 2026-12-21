# SQLite 客户快照拉链历史（SCD Type 2）

你是数据仓库工程师。工作目录中的 `snapshots.sqlite` 是可操作的工作副本，其中只有客户属性快照表。请编写并实际执行 `history.sql`，从快照构建客户维度的 Type 2 拉链历史表。

## 输入快照

`customer_snapshots(snapshot_date TEXT NOT NULL, customer_id TEXT NOT NULL, name TEXT NOT NULL, tier TEXT NOT NULL, region TEXT NOT NULL, PRIMARY KEY(snapshot_date, customer_id))`

- `snapshot_date` 为 `YYYY-MM-DD`，同一客户同一天至多一行。按日期升序看该客户的各行；未出现某客户的快照日期不代表该客户发生变化。
- 受跟踪属性为 `(name, tier, region)` 三元组。

## 历史构建规则

1. 每个客户的快照按 `snapshot_date` 升序排列。相邻快照的 `(name, tier, region)` 完全相同时属于同一版本；三元组任一字段变化就开始一个新版本。某属性改回旧值也算新版本（例如 A→B→A 产生三段，而不是合并前后两段）。
2. 每个版本输出一行：
   - `customer_id`：客户 ID
   - `valid_from`：该版本第一张快照的 `snapshot_date`
   - `valid_to`：该客户下一版本的 `valid_from`；该客户最后一个版本为 `NULL`。区间语义为含首不含尾 `[valid_from, valid_to)`。
   - `name`、`tier`、`region`：该版本快照中的三元组
   - `is_current`：最后一个版本为整数 `1`，其余为整数 `0`
3. 结果表必须名为 `customer_history`，列与约束为：

```sql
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
```

4. 不得修改 `customer_snapshots` 的任何行或结构。可以保留额外的辅助表，但不得改变上述 `customer_history` 的定义。查询需按通用规则处理任意合规快照数据。

## 交付物

- 工作副本 `snapshots.sqlite` 中已实际创建并填充正确的 `customer_history`；
- `history.sql` 是完整 SQLite 脚本，必须能在只有 `customer_snapshots` 原始表的新数据库上一次执行成功，创建并填充同结构的 `customer_history`。可使用窗口函数等 SQLite 内置能力。

验收器会在工作副本、原始库新副本和未展示的合规快照夹具上执行并核对版本区间、当前标志、表结构与 CHECK 约束。
