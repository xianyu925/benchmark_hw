# 遗留订单库规范化迁移、派生总额与可重放脚本

你是数据库迁移工程师。工作目录中的 `legacy.sqlite` 是只读原始数据的**工作副本**：允许你在它上面执行迁移并覆盖保存，但必须保留其中所有可追溯业务信息。请提交能在全新原始库上一次成功执行的 `migration.sql`，并实际完成对工作副本的迁移。

## 原始库

- `legacy_customers(customer_id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT)`。
- `legacy_orders(order_id TEXT PRIMARY KEY, customer_email TEXT NOT NULL, ordered_at TEXT NOT NULL, currency TEXT NOT NULL, status TEXT NOT NULL, total_cents INTEGER NOT NULL)`。
- `legacy_items(order_id TEXT NOT NULL, line_no INTEGER NOT NULL, sku TEXT NOT NULL, quantity INTEGER NOT NULL, unit_price_cents INTEGER NOT NULL, PRIMARY KEY(order_id,line_no), FOREIGN KEY(order_id) REFERENCES legacy_orders(order_id))`。

客户邮箱可能有大小写和首尾空格差异；`legacy_orders.customer_email` 与客户表中的邮箱按同样规则规范化后对应。`ordered_at` 是带时区偏移或 `Z` 的 ISO 时间；订单总额缓存 `legacy_orders.total_cents` 可能已过期，**不可信**。

## 迁移后的必需表与数据

迁移后数据库里只能保留下列四张业务表（加 SQLite 必要的内部对象）；三张 `legacy_*` 表必须删除。列名与类型按下面定义，所列主键、非空、外键与 CHECK 约束必须由数据库机械强制执行。

1. `customers(id INTEGER NOT NULL PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, phone TEXT)`：
   - 按 `lower(trim(email))` 合并客户。新 `id` 取该组原 `customer_id` 的最小值；`email` 是规范化后的小写去首尾空格邮箱。
   - `name` 取最小原 `customer_id` 那行的 `trim(full_name)`；`phone` 同理取该行的 `trim(phone)`；原 phone 为 NULL 时保持 NULL。
2. `orders(order_id TEXT NOT NULL PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), ordered_at TEXT NOT NULL, currency TEXT NOT NULL CHECK(currency IN ('CNY','USD')), status TEXT NOT NULL CHECK(status IN ('open','paid','cancelled')), total_cents INTEGER NOT NULL CHECK(total_cents >= 0))`：
   - `customer_id` 通过规范化邮箱映射到新客户；`ordered_at` 必须换算成 UTC 并输出为 `YYYY-MM-DDTHH:MM:SSZ`。
   - `total_cents` 必须重新按该订单所有明细行 `SUM(quantity * unit_price_cents)` 派生；没有明细的订单为 0。
3. `order_items(order_id TEXT NOT NULL REFERENCES orders(order_id), line_no INTEGER NOT NULL CHECK(line_no > 0), sku TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0), unit_price_cents INTEGER NOT NULL CHECK(unit_price_cents >= 0), PRIMARY KEY(order_id, line_no))`：逐行保留原始明细。
4. `customer_id_map(old_id INTEGER NOT NULL PRIMARY KEY, new_id INTEGER NOT NULL REFERENCES customers(id))`：为每个原 `customer_id` 保留一条 `old_id -> new_id` 映射。不要创建用于合并信息的其他业务表。

## 迁移脚本要求

- `migration.sql` 是 SQLite 脚本，必须能在**全新原始库**上通过一次执行完成全部建表、数据复制、映射记录和旧表删除；不得依赖 Python 或其他程序在脚本外补数据。
- 请在你的工作副本 `legacy.sqlite` 上真实执行该脚本，使最终库与脚本重放结果一致。不要把原始数据从别的路径重新拷入。
- 迁移前数据满足目标外键/唯一性所需条件；无需处理不存在的邮箱或非法原金额。

验收器会检查最终库结构和数据、机械约束行为，并在原始库的新副本上重放 `migration.sql` 后再次核对。
