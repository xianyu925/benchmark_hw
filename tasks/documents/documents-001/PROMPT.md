# 审核设备借用申请
阅读 rules_v1.md、rules_v2.md、requests.json。这些均为本题自拟材料，全部输入只读。
对每个申请输出决定 approve/reject 和依据条款ID；规则版本以申请日期判断，v2 生效后替代 v1。
输出 decisions.json，为对象数组，每项含 request_id、decision、evidence；evidence 是条款ID数组。
evidence 必须包括决定所必需的条款，可包含其他适用条款，不得引用失效版本或不适用的例外条款。
本题只进行规则判断，不修改预约系统。无需输出自由文本长报告。
