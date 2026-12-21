# 传感器温标换算、修订清洗与缺口插值

你是环境监测数据工程师。工作目录中的 `sensors.json` 与 `readings.csv` 是只读输入。请把多批次上报的温度读数清洗为固定时间网格上的序列。

## 输入

- `sensors.json`：
  - `grid_start`、`grid_end`：带 `Z` 的 UTC 时间；网格是左闭右开 `[grid_start, grid_end)`。
  - `step_minutes`：正整数分钟步长；从 `grid_start` 起每步一个槽位，直到（不含）`grid_end`。
  - `max_gap_steps`：正整数，插值允许的最大单侧槽位距离。
  - `sensors`：传感器 ID 到 `{ "unit": "C", "low": 下限字符串, "high": 上限字符串 }` 的映射。本题所有目标单位均为 C。
- `readings.csv`：列 `reading_id,sensor_id,observed_at,value,unit,submitted_at`。同一 `reading_id` 可有多次提交，`submitted_at`（带时区偏移或 `Z` 的 ISO 时间）最新的一次是最终修订，早先修订完全忽略。无并列时间。`value` 是十进制数字字符串；`unit` 可以是 `C`、`F` 或 `K`。所有 `submitted_at` 本身合法。

## 清洗规则

对每个 `reading_id` 只处理最终修订，并按下列顺序检查；记录只报最先命中的一种异常：

1. `sensor_id` 不在 `sensors` 映射中：`unknown_sensor`。
2. `value` 不是有限十进制数：`invalid_value`。
3. `unit` 不是 `C`、`F`、`K`：`invalid_unit`。
4. `observed_at` 不是带有效时区的 ISO 时间，或不精确等于某个网格槽位时刻：`outside_grid`。
5. 按公式换算为 C：`C` 原值；`F -> (value - 32) × 5 / 9`；`K -> value - 273.15`。使用十进制精确计算，不提前舍入。若换算值小于该传感器 `low` 或大于 `high`：`out_of_range`。

通过全部检查的读数按其 UTC 槽位归属到对应的 `(sensor_id, 槽位)`。

## 形成时间序列

- 同一传感器在同一槽位可能有多条有效读数：取它们的十进制换算值的算术平均，再用 ROUND_HALF_UP 四舍五入到 0.01，状态为 `"observed"`。
- 没有任何有效读数的槽位如果位于两个 observed 槽位之间，且到左、右最近 observed 槽位的槽位索引距离都 `<= max_gap_steps`，则用这两个 observed **最终两位小数值**按索引距离线性插值，再 ROUND_HALF_UP 到 0.01，状态为 `"interpolated"`。例如左右距离分别为 1 和 2 时，取 `左值 + (右值 - 左值) × 1 / 3`。
- 其余空槽位状态为 `"missing"`，`value` 为 `null`。位于网格两端的空槽不能在网格外推。

## 交付物

在工作目录根下生成两个 UTF-8 JSON 文件：

1. `series.json`：每个传感器、每个网格槽位恰好一项（包括 missing），建议按 `sensor_id` 升序、槽位时间升序排列。每项严格含：
   - `sensor_id`：字符串
   - `slot`：UTC 槽位标签，格式 `YYYY-MM-DDTHH:MM:SSZ`
   - `value`：两位小数的字符串（负数保留负号），或 `null`
   - `status`：`"observed"`、`"interpolated"` 或 `"missing"`
2. `anomalies.json`：每个被拒绝的最终修订一项，顺序不限。每项严格含 `reading_id`（字符串）和 `reason`（上述五种原因之一）。被拒绝的记录不参与平均或插值。

不要修改输入或输出额外报告。
