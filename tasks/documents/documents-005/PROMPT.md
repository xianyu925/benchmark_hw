# 按采购补遗复核分包报价

按每个标包输出 lot、winner（中选供应商）、total（中选总价，元）、excluded（资格或报价不合格的供应商编号数组，不重复）。合格落选者不可列入 excluded。

资源：`notice.md`、`addendum.md`、`lots.json`、`certs.json`、`quotes.json`。均为自拟材料，所有输入文件只读。仅使用当前工作区内的文件和本地终端，禁止联网。

在工作区根目录写入 `awards.json`，使用 UTF-8 JSON 对象数组，字段严格按题面给出，不加额外字段，数值均为整数，标识符为字符串。除明确要求的排序外，行序不限。
