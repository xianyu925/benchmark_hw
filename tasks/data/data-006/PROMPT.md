# 订阅合同变更、撤销与按日收入确认

你是订阅业务收入会计。工作目录中的 `contracts.json`、`amendments.csv`、`settings.json` 是只读输入。请根据合同和修订记录，计算报告期内每个有效合同的按日确认收入。

## 输入

- `contracts.json`：合同数组，每项含 `contract_id`、`customer_id`、`start_date`、`end_date`（不含当天的结束日期）、`monthly_fee_cents`（整数分/月）、`status`（`active` 或 `void`）。`contract_id` 唯一。日期均为 `YYYY-MM-DD`。
- `amendments.csv`：列 `amendment_id,contract_id,submitted_at,effective_date,action,new_monthly_fee_cents`。同一 `amendment_id` 可有多条修订，`submitted_at`（带 `Z` 或时区偏移的 ISO 时间，无并列）最新者才是最终修订。`action` 为 `change` 或 `cancel`。
- `settings.json`：`period_start`、`period_end`，均含首不含尾，定义报告期 `[period_start, period_end)`。

## 修订校验

只检查每个 `amendment_id` 的最终修订，并按以下优先级只报一种异常：

1. `contract_id` 不存在或对应 `void` 合同：`unknown_contract`。
2. `action` 不是 `change`/`cancel`，或 `action=change` 时 `new_monthly_fee_cents` 不是非负整数（不接受布尔值、小数、负数）：`invalid_amendment`。
3. `effective_date` 不在该合同的 `[start_date, end_date)` 内：`outside_contract`。

无效修订不生效，进入 `anomalies.json`。`cancel` 行不读取新费用，可以为空。

## 计费规则

1. `void` 合同不参与计费也不出现在收入明细中。
2. 对有效合同，最早的有效 `cancel` 生效日决定合同提前终止：生效日当天及之后不再有收入天数，即合同实际结束日取原 `end_date` 与最早取消生效日中的较早者。有效 `change` 从 `effective_date` 当天起生效；若同一合同多个有效 `change` 落在同一生效日，取 `submitted_at` 最晚者；不同生效日则各按当时生效的费用。
3. 已取消合同的生效日当天及之后的 `change` 不生效，也**不**报异常。报告期内合同的有效计费日为：从 `max(period_start, 合同 start_date)` 到 `min(period_end, 合同 end_date, 最早取消生效日)` 的每个自然日，仍为含首不含尾。
4. 某天的月度费用取该日当时生效的 `monthly_fee_cents`（无变更则原合同费用）。当天确认金额 = `当天月度费用 / 该日所在日历月的总天数`，以**分**为单位用十进制精确累加。对每个合同，先累加报告期内全部计费日的精确值，最后用 ROUND_HALF_UP 取整到分，得到整数 `amount_cents`。
5. 报告期内没有任何计费日的合同不进入 `contracts` 数组。

## 交付物

在工作目录根下生成两个 UTF-8 JSON 文件：

1. `revenue.json`：对象，严格含：
   - `period_start`、`period_end`：与设置相同
   - `contracts`：数组，顺序不限；每项严格含 `contract_id`、`customer_id`（字符串）、`active_days`（正整数）、`amount_cents`（非负整数）
   - `total_cents`：整数，等于各合同 `amount_cents` 之和
2. `anomalies.json`：对象数组，顺序不限；每项严格含被拒绝最终修订的 `amendment_id`（字符串）与 `reason`（上述三种原因之一）。

不要修改输入或输出额外报告。
