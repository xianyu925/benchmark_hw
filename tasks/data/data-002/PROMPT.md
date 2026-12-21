# 多仓库存批次 FIFO 核销与结存

你是库存核算人员。工作目录中有 `receipts.csv`、`issues.csv`、`warehouses.json`，三者均为只读输入，不得修改。请按事件发生顺序，按仓库和 SKU 分别维护批次库存，完成出库成本核销。

## 输入与时间

- `warehouses.json`：仓库代码到仓库名称的映射。只有映射中存在的仓库才合法。
- `receipts.csv`：列 `receipt_id,sku,warehouse,received_at,qty,unit_cost_cents`。每条是入库批次；`unit_cost_cents` 是每件的整数成本（分）。`receipt_id` 全局唯一。
- `issues.csv`：列 `issue_id,sku,warehouse,issued_at,qty`。每条是出库请求；`issue_id` 全局唯一。
- 所有时间都是带 `Z` 或明确时区偏移的 ISO 8601 时间。必须按绝对时刻（UTC）比较，不能按字符串或本地时间比较。不同仓库、不同 SKU 的库存互相独立。

## 事件顺序与处理

1. 首先校验每条记录：仓库未知记为 `unknown_warehouse`；`qty` 必须是正整数（不接受小数、0、负数或非数字），否则记为 `invalid_quantity`。一条记录只报一个异常，优先级为 `unknown_warehouse` > `invalid_quantity`。无效记录不改变库存。
2. 每个 `(sku, warehouse)` 独立处理其有效入库和有效出库。按 `(UTC时刻, 类型, 编号)` 升序处理：同一时刻**入库先于出库**；同为入库或同为出库时按 `receipt_id` 或 `issue_id` 的字典序升序。
3. 入库把该批次按接收顺序排在 FIFO 队尾，批次剩余数量初始为 `qty`，单位成本固定为 `unit_cost_cents`。
4. 出库请求到达时，如果该 SKU 在该仓库当前所有批次的剩余数量之和小于请求 `qty`，则**整笔拒绝**，不消耗任何批次，记录异常原因 `insufficient_stock`；即使稍后有新入库，也不会追溯完成这笔出库。
5. 库存足够时，从当前最早入库且仍有剩余的批次开始依次扣减（FIFO；批次顺序见第 2 条）。同一出库可以跨多个批次。出库成本 `cost_cents = Σ 分配数量 × 该批次 unit_cost_cents`，全部为整数分。
6. 部分批次的剩余数量可以为 0，但仍保留在结存结果中。

## 交付物

在工作目录根下生成下列三个 UTF-8 JSON 文件，数组顺序均不限：

1. `fulfilled_issues.json`：成功出库的数组。每项严格含：
   - `issue_id`、`sku`、`warehouse`：字符串
   - `qty`、`cost_cents`：整数
   - `allocations`：数组，按本次 FIFO 实际扣减顺序列出对象，每个对象严格含 `receipt_id`（字符串）和 `qty`（正整数）；同一对象内各 `qty` 之和等于本次出库 `qty`，且不出现数量为 0 的分配项。
2. `exceptions.json`：对象数组，每项严格含 `record_id`（字符串，原入库/出库 ID）、`record_type`（`"receipt"` 或 `"issue"`）、`reason`（`unknown_warehouse`、`invalid_quantity` 或 `insufficient_stock`）。入库不会产生 `insufficient_stock`。
3. `stock.json`：所有通过校验的入库批次结存，每项严格含 `receipt_id`、`sku`、`warehouse`（字符串）、`remaining_qty`、`remaining_cost_cents`（非负整数）。`remaining_cost_cents = remaining_qty × unit_cost_cents`。不要包含因仓库或数量非法而被拒绝的入库。

只需交付结果文件，不要求修改源 CSV 或编写额外报告。
