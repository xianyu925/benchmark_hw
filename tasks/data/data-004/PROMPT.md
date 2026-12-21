# 广告转化归因：触点去重、时区窗口与择优规则

你是增长数据工程师。工作目录中的 `touchpoints.jsonl`、`conversions.jsonl`、`config.json` 均为只读输入。请清洗事件流，为每个有效转化选择应归功的广告触点。

## 输入与数据校验

- `touchpoints.jsonl`：每行一个 JSON 对象，含 `event_id`、`user_id`、`kind`（`click` 或 `view`）、`channel`、`campaign`、`occurred_at`（带 `Z` 或时区偏移的 ISO 8601 时间）。
- `conversions.jsonl`：每行一个 JSON 对象，含 `conversion_id`、`user_id`、`occurred_at`、`revenue_cents`（正整数，单位分）。
- `config.json`：`click_window_hours`、`view_window_hours` 为整数小时；`excluded_channels` 为不参与归因的渠道名称数组。
- 空行忽略，但物理行号仍从 1 开始计数。无法解析为 JSON 的非空行记为 `invalid_json`；能解析为 JSON 但不是对象的内容继续按下一项记为 `invalid_record`。
- 一个对象只有在所有必需字段类型正确、非空字符串字段非空、`occurred_at` 是带有效时区的 ISO 时间、`kind` 属于允许值、`revenue_cents` 是**正整数**（不接受布尔值、浮点或字符串）时才有效，否则记 `invalid_record`。额外字段允许存在。
- 对有效记录按文件出现顺序去重：第一次看到的有效 `event_id` / `conversion_id` 保留；之后再次出现的有效记录即使内容完全相同也分别记为 `duplicate_event_id` / `duplicate_conversion_id`。无效记录不占用 ID。
- 每个无效/重复的非空行在 `quarantine.json` 中生成一项，严格含 `source`（触点行用 `"touch"`，转化行用 `"conversion"`）、`line`（该文件的物理行号，整数）和 `reason`（上述四种之一）。顺序不限。

## 归因规则

1. 对每个保留下来的转化，只看同一 `user_id` 的保留触点，并且触点 `channel` 不在 `excluded_channels` 中。
2. 触点时刻不能晚于转化时刻。按触点类型检查回看窗口：`click` 要求 `转化时刻 - 触点时刻 <= click_window_hours 小时`；`view` 使用 `view_window_hours`。恰好等于窗口上界仍有效；窗口外无效。所有时间先按绝对时刻比较和相减。
3. 在所有有效候选中，取 `occurred_at` 最晚者；若时刻相同，优先 `click`（高于 `view`）；若仍相同，取 `event_id` 字典序更小者。
4. 没有有效候选的转化仍输出，但归因为自然流量：`channel="organic"`、`campaign=null`、`touch_event_id=null`、`kind=null`。

## 交付物

在工作目录根下生成两个 UTF-8 JSON 文件（数组顺序不限）：

1. `attributed.json`：每个保留下来的有效转化恰好一项，严格含：
   - `conversion_id`、`user_id`：字符串
   - `revenue_cents`：整数，保持原值
   - `channel`：字符串（自然流量时为 `"organic"`）
   - `campaign`：命中的 campaign 字符串，或 `null`
   - `touch_event_id`：命中的触点 `event_id`，或 `null`
   - `kind`：`"click"`、`"view"` 或 `null`
2. `quarantine.json`：每项严格含 `source`、`line`、`reason` 三个字段。

不要修改输入或输出额外报告。
