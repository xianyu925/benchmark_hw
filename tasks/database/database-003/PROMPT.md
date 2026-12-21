# SQLite 订单履约触发器、库存守恒与只追加审计

你是库存数据库工程师。工作目录中的 `inventory.sqlite` 是待加固的工作副本。请编写 SQLite 脚本 `inventory.sql` 并真实执行，使数据库本身（而不是外部程序）强制下面的订单状态机和审计规则。

## 已有表

- `products(sku TEXT PRIMARY KEY, name TEXT NOT NULL, stock INTEGER NOT NULL CHECK(stock >= 0), version INTEGER NOT NULL DEFAULT 0)`
- `orders(order_id TEXT PRIMARY KEY, sku TEXT NOT NULL REFERENCES products(sku), quantity INTEGER NOT NULL CHECK(quantity > 0), status TEXT NOT NULL CHECK(status IN ('new','fulfilled','cancelled')), created_at TEXT NOT NULL)`：初始没有订单。
- `stock_events(seq INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL, action TEXT NOT NULL CHECK(action IN ('created','fulfilled','cancelled')), delta INTEGER NOT NULL, stock_after INTEGER NOT NULL CHECK(stock_after >= 0))`：审计表，初始为空。

不得修改初始产品行的库存或版本，也不得修改表接口。只通过新增 SQLite 触发器实现规则；脚本在全新原始库上执行一次后，所有规则都必须生效，且已应用到工作副本 `inventory.sqlite`。

## 必须由数据库强制执行的规则

1. **只允许新建 `status='new'` 的订单。** 初始直接插入 `fulfilled` 或 `cancelled` 必须失败。
2. **成功插入 new 订单后**，向 `stock_events` 写入一条 `action='created'`、`delta=0`、`stock_after` 为该 SKU 此刻库存的事件。插入的初始状态和库存均不因该审计事件改变。
3. **订单的 `order_id`、`sku`、`quantity`、`created_at` 不可修改。** 试图改变任一字段的 UPDATE 必须失败。
4. **状态只允许从 `new` 变成 `fulfilled` 或 `new` 变成 `cancelled`。** 其他转换（包括同状态更新、从已履约/已取消再变更）必须失败。
5. **履约（new -> fulfilled）必须原子地扣减库存并更新版本。** 若该 SKU 当前 `stock < quantity`，UPDATE 必须失败且不产生任何部分变化。成功时：该 SKU 的 `stock` 减少该订单 `quantity`，`version` 恰好加 1；写入一条 `action='fulfilled'`、`delta=-quantity`、`stock_after` 为扣减后库存的事件。
6. **取消（new -> cancelled）不改变库存或版本。** 成功时写入一条 `action='cancelled'`、`delta=0`、`stock_after` 为当前库存的事件。
7. **订单不可删除；`stock_events` 只可追加。** 对 `stock_events` 的 UPDATE 或 DELETE 必须失败；对 `orders` 的 DELETE 必须失败。`INSERT OR REPLACE` / `REPLACE` 等冲突替换写法也不得绕过这些限制或改写已有订单/事件。
8. 任何应被拒绝的语句都必须抛出 SQLite 错误（如 `RAISE(ABORT, ...)`），并保持语句执行前的订单、库存、版本与事件都不变；成功的状态转换必须留下对应的完整记录。

## 交付物

只提交 `inventory.sql`，并让它已经实际作用于 `inventory.sqlite`。脚本应包含所需全部触发器创建语句，可在原始库的新副本上一次执行成功；触发器名称可以自定。

验收器会在工作副本与新重放的库上运行完整的状态转换、失败原子性和审计场景，不会只检查触发器名称。
