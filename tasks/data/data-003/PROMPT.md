# 多渠道客户主数据归并与冲突消解

你是客户主数据管理员。工作目录中的 `records.json` 与 `config.json` 是只读输入，不得修改。需要把来自不同系统的客户记录归并为唯一主档，并输出被拒绝的记录。

## 输入

- `records.json`：对象数组，每项有 `record_id`（字符串，唯一）、`source`（`crm`、`billing` 或 `support`）、`name`、`email`、`phone`、`country`（两位国家代码）、`updated_at`（带 `Z` 的 ISO 8601 UTC 时间）、`status`（`active` 或 `deleted`）。
- `config.json`：`source_priority` 是来源到整数的映射，数字越大优先级越高；`dialing_codes` 是国家代码到国际区号（如 `"+86"`）的映射。

## 规范化规则

- `status=deleted` 的记录完全忽略：不参与归并、不进入输出，也不能桥接其他记录。其无效联系方式不报错。
- 邮箱：先做 Unicode NFKC 规范化，再去掉首尾空白并转小写。必须匹配 `^[^@\s]+@[^@\s]+\.[^@\s]+$` 才有效。
- 电话：先做 Unicode NFKC，去掉首尾空白，再删除其中的空格、连字符 `-`、括号 `(` `)` 和点 `.`。若以 `00` 开头，把开头两位替换为 `+`；若结果不以 `+` 开头，则在前面拼接该记录 `country` 对应的 `dialing_codes` 区号。最终必须匹配 `^\+[0-9]{8,15}$` 才有效。无法取得区号或最终格式不符即为无效电话。
- 无效的某个联系方式视为不存在；一条记录只要邮箱、电话至少一个有效，就是可用记录。两者都无效的 active 记录进入拒绝清单。

## 归并规则

1. 对每条 active 记录，分别把有效邮箱、有效电话作为身份键。任意两条记录的有效邮箱相同，或有效电话相同，就属于同一客户；关系可传递（A 与 B 共享邮箱、B 与 C 共享电话，则 A、B、C 同组）。
2. 每个组选择一条主记录：先取 `updated_at` 最晚者；时间相同取 `source_priority` 更高者；仍相同取 `record_id` 字典序更小者。
3. 组的 `email` 取该组按上述优先顺序排序后的第一条拥有有效邮箱的记录的规范化邮箱；`phone` 同理取第一条拥有有效电话的规范化电话；都不存在时为 `null`。`name` 取主记录的 `name`，去掉首尾空白并把连续空白折叠为一个空格。`cluster_id` 等于主记录的 `record_id`。
4. `member_ids`、`all_emails`、`all_phones` 都必须各自按字符串字典序升序排列，且 `all_emails`、`all_phones` 去重。

## 交付物

在工作目录根下生成两个 UTF-8 JSON 文件：

1. `clusters.json`：对象数组，顺序不限。每项严格含：
   - `cluster_id`、`primary_record_id`、`name`：字符串
   - `email`、`phone`：字符串或 `null`
   - `member_ids`、`all_emails`、`all_phones`：字符串数组
2. `rejected.json`：对象数组，顺序不限，列出 active 且两种联系方式均无效的记录；每项严格含 `record_id`（字符串）和 `reason`，此处 `reason` 固定为 `missing_valid_identifier`。

同一 active 记录必须恰好出现在一个聚类或拒绝清单之一。
