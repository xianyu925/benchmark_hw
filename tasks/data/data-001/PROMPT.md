# 多币种采购订单修订、退货冲销与异常对账

你是采购结算人员。工作目录包含 `orders.csv`、`returns.csv`、`suppliers.json`、`fx_rates.csv`；全部输入只读，不得修改或删除。请按下列规则构建本次采购的结算台账。

## 输入

- `orders.csv`：同一 `order_id` 可能有多条修订，`updated_at` 最新的记录是最终版本（时间为带 `Z` 或时区偏移的 ISO 8601 时间，不存在并列）。最终版本 `status=cancelled` 的订单整单忽略；只有 `status=active` 才进入后续处理。`unit_price` 是**每个 pcs** 的单价，币种为该订单的 `currency`。
- `returns.csv`：同一 `return_id` 也可能有多条修订，以 `updated_at` 最新者为准。只有最终 `status=approved` 的退货计入；`rejected` 等状态忽略。退货的 `qty` 按该行的 `unit` 换算为 pcs。指向已取消或不存在的订单的退货忽略。
- `suppliers.json`：把订单最终版本的 `supplier_alias` 映射为 `supplier_id`。
- `fx_rates.csv`：`currency,effective_date,rate_to_cny`。对每笔订单，取该币种中 `effective_date <= order_date` 的最新一条汇率；`rate_to_cny` 表示 1 单位外币折合多少 CNY。
- 单位换算固定为：`pcs=1`、`pack=5`、`box=10`，均指 pcs。

## 结算规则

1. 对每个最终为 active 的订单，先检查 `qty` 是否为正整数、`unit` 是否为上述三种单位之一；不满足则记为 `invalid_order`。
2. 用最终版本的 `supplier_alias` 查 `suppliers.json`，查不到则为 `unknown_supplier`。
3. 将该订单全部最终状态为 approved 的退货按单位换算后求和，得到 `returned_pcs`。若它大于订单的 `ordered_pcs`，则为 `over_return`（不允许部分接受）。等于时允许，净数量为 0。
4. 查找该订单币种在 `order_date` 当时有效的汇率；找不到则为 `missing_rate`。
5. 一个异常订单只在 `anomalies.json` 中出现一次，原因优先级固定为：`unknown_supplier` > `invalid_order` > `over_return` > `missing_rate`。异常订单不进入 `ledger.json`。
6. 正常订单的 `net_pcs = ordered_pcs - returned_pcs`。其 CNY 金额为 `net_pcs × unit_price × rate_to_cny`，使用十进制精确计算并用 ROUND_HALF_UP 四舍五入到 0.01 CNY，输出为恰好两位小数的字符串（如 `"0.00"`）。无论退货发生在何时，均按订单当时的有效汇率对该币种计价。

## 交付物

在工作目录根下生成以下三个 UTF-8 JSON 文件：

1. `ledger.json`：对象数组。每项**严格只含**以下字段：
   - `order_id`：字符串
   - `supplier_id`：字符串
   - `sku`：字符串（取最终订单行）
   - `ordered_pcs`：整数
   - `returned_pcs`：整数
   - `net_pcs`：整数
   - `amount_cny`：两位小数字符串
   数组顺序不限，同一 `order_id` 只能出现一次。
2. `anomalies.json`：对象数组。每项严格只含 `order_id`（字符串）与 `reason`（上述四种原因之一），顺序不限。
3. `summary.json`：对象，严格含：
   - `ledger_count`：整数，等于台账行数
   - `anomaly_count`：整数，等于异常行数
   - `total_amount_cny`：两位小数字符串，等于 `ledger.json` 中各 `amount_cny` 的十进制总和

不需要生成报告或修改输入。验收器会按只读原始输入独立重算并核对三个输出文件。
