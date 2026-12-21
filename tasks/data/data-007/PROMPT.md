# 馆藏 ISBN 校验、十转十三与跨馆聚合

你是图书馆联合目录的数据管理员。工作目录中的 `catalog.csv` 是只读输入，请清洗馆藏记录并按 ISBN-13 聚合各馆藏量。

## 输入

`catalog.csv` 列：`holding_id,library,isbn,title,author,acquired_at,copies,status`。

- `holding_id` 唯一；`status` 为 `active` 或 `withdrawn`。
- `withdrawn` 记录整行忽略，不校验、不报错、不计入输出。
- 对 `active` 记录，`copies` 必须是正整数（不接受 0、负数或非数字）。
- `acquired_at` 是 `YYYY-MM-DD` 日期。

## ISBN 规范化与校验

1. 删除 `isbn` 中的空格 ` ` 与连字符 `-`，并把小写 `x` 转为大写 `X`。规范化后必须是 10 位或 13 位，否则无效。
2. **ISBN-10**：前 9 位必须是数字，末位是数字或 `X`（`X` 表示 10）。计算 `Σ(10-i) × digit_i`（i 从 0 到 9）必须能被 11 整除。
3. **ISBN-13**：13 位必须全部是数字。前 12 位从左到右交替乘 1、3（第 1 位乘 1），其和加末位校验码必须能被 10 整除。
4. 有效 ISBN-10 要转换为 ISBN-13：在去掉末位校验码后的前 9 位前加 `978` 得到 12 位，再按 ISBN-13 规则计算新的第 13 位；有效 ISBN-13（含 `978`、`979` 前缀）保持原样。
5. 只对 active 记录按以下优先级报一种异常：ISBN 无效记 `invalid_isbn`；否则若 `copies` 不是正整数记 `invalid_copies`。异常记录不参与聚合。

## 聚合规则

1. 对通过校验的 active 记录按规范化后的 13 位 ISBN 分组。
2. `total_copies` 是该 ISBN 在所有馆的所有有效馆藏 `copies` 之和。
3. `libraries` 按 `library` 字典序升序排列，每个馆一项，`copies` 为该 ISBN 在该馆全部有效馆藏之和。馆名取记录中的原值。
4. `title` 与 `author` 取该组中 `acquired_at` 最晚的记录的值（保留原字符串）；日期相同时取 `holding_id` 字典序更小者。该记录的 `holding_id` 作为 `representative_holding_id`。

## 交付物

在工作目录根下生成两个 UTF-8 JSON 文件：

1. `inventory.json`：对象数组，顺序不限。每个 ISBN-13 恰好一项，严格含：
   - `isbn13`、`title`、`author`、`representative_holding_id`：字符串
   - `total_copies`：正整数
   - `libraries`：数组，每项严格含 `library`（字符串）与 `copies`（正整数），且按 `library` 升序
2. `anomalies.json`：对象数组，顺序不限。每项严格含 `holding_id`（字符串）与 `reason`（`invalid_isbn` 或 `invalid_copies`）。

被忽略的 withdrawn 记录不得出现在任何输出中。不要修改输入或输出额外报告。
