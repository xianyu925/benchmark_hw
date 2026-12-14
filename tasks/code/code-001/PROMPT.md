# 修复报价工具的零值处理
工作目录含 settings.py、pricing.py、app.py。修复报价计算，保持 quote(amount, quantity, config) 接口。
amount 为非负金额字符串；quantity 为非负整数；config.discount 为 [0,1] 内的数字或数字字符串。
缺少 discount 键时默认折扣为 0.10；显式传入 0 必须表示无折扣；quantity=0 时总额为 0。
返回字符串，金额保留两位小数，使用 ROUND_HALF_UP；原有正数数量和非零折扣仍应正常工作。
可以修改工作目录内的源代码。无需增加新的外部依赖，不要修改已有默认折扣 0.10。
示例：quote("12.50", 2, {"discount": 0}) == "25.00"。
完成代码修改后自行验证，并简要说明修改。
