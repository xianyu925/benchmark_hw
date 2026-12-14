# 构建采购台账
输入 orders.csv、suppliers.json。所有输入文件只读。
同一 order_id 保留 updated_at 最新的记录；本题时间格式统一为 ISO 日期时间且无并列时间。
供应商使用 suppliers.json 的别名映射；数量必须大于 0；box=10 pcs，pcs=1 pcs。
amount 是该订单总金额，不随单位换算，输出为两位小数字符串。
无法匹配供应商的记录进入异常清单，reason=unknown_supplier；数量不大于0时 reason=nonpositive_quantity。
本题每条异常记录只违反一种规则。
输出 ledger.json：对象数组，每项严格含 order_id、supplier_id、quantity_pcs、amount。
输出 anomalies.json：对象数组，每项含 order_id、reason。两个数组顺序不限。
