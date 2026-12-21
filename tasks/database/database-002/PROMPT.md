# SQLite 回款池按到期顺序核销报表

你是财务数据工程师。工作目录中的 `billing.sqlite` 是只读输入，不得修改。请编写一个 SQLite 查询 `report.sql`，按统一规则把截至 **2026-03-31** 的客户回款池核销到应收账款发票，并输出账龄明细。

## 数据库

- `customers(customer_id TEXT PRIMARY KEY, name TEXT NOT NULL)`
- `invoices(invoice_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, issued_date TEXT NOT NULL, due_date TEXT NOT NULL, amount_cents INTEGER NOT NULL)`：日期为 `YYYY-MM-DD`，金额为整数分。
- `payments(payment_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, paid_date TEXT NOT NULL, amount_cents INTEGER NOT NULL)`：金额为整数分。

## 计算规则

1. 只考虑 `issued_date <= '2026-03-31'` 的发票；只考虑 `paid_date <= '2026-03-31'` 的回款。未来日期的发票或回款完全忽略。
2. 对每个客户，将其全部有效回款金额求和，得到该客户的回款池。回款不区分具体发票，可以在发票开具前预付。
3. 将该客户的**有效发票**按 `(due_date 升序, invoice_id 字典序升序)` 排序，用回款池依次核销：每张发票最多被付到它的 `amount_cents`；池的余额再给下一张。池不足以付完时为部分核销；池有剩余而发票已付完时，剩余不再分配给其他客户，也不产生负数。
4. 输出该客户的每张有效发票，即使完全没有回款。
5. `paid_cents` 为核销到该发票的金额；`outstanding_cents = amount_cents - paid_cents`。
6. `status`：`outstanding_cents = 0` 时为 `"paid"`；否则 `paid_cents > 0` 为 `"partial"`，`paid_cents = 0` 为 `"open"`。
7. `overdue_days`：仅当 `outstanding_cents > 0` 时，等于 `max(0, 2026-03-31 与 due_date 相差的自然日数)`；已付清的发票该列为 0。日期差用公历日期计算。
8. 没有任何有效发票的客户不产生输出行。

## 交付物

只提交 `report.sql`。它必须是**单条 SQLite `SELECT` 语句**（可用 `WITH`、窗口函数、子查询等；不要多个语句，不要 `CREATE`、`UPDATE`、`DELETE`、`PRAGMA` 等）。

该查询必须返回恰好以下七列，列名和顺序固定：

`customer_id, invoice_id, amount_cents, paid_cents, outstanding_cents, status, overdue_days`

结果必须按 `customer_id` 升序、再按 `invoice_id` 升序排列。查询将在只读数据库上执行，并会在若干未展示的合规测试数据库上运行，因此必须实现通用规则，不能只硬编码当前可见数据。整数列返回整数，`status` 返回小写文本。
