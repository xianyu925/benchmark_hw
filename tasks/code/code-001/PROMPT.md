# 订单结算链的零值、默认值与边界

工作目录是一个只用 Python 标准库编写的订单结算小项目，入口与模块如下：

- `settings.py`：读取默认折扣、运费和免运费阈值；
- `pricing.py`：`quote(amount, quantity, config)` 计算折后商品金额；
- `shipping.py`：`shipping_for(merchandise_total, quantity, config)` 计算运费；
- `settlement.py`：`settle(amount, quantity, config)` 组装商品金额、运费与合计；
- `app.py`：可直接运行的示例。

现有实现有多处真实缺陷，例如 `or` 会把显式配置的 0 当成缺省值、数量 0 被当作 1、免运费按折扣前金额判断，并且没有按下面的约定拒绝非法输入。请定位并修复。

## 公开接口

验收器会在隔离的子进程中导入工作目录里的模块，并按位置参数调用下面三个函数。必须保留函数名、参数顺序与参数名（支持关键字调用），返回形状如下：

- `pricing.quote(amount, quantity, config) -> str`
- `shipping.shipping_for(merchandise_total, quantity, config) -> str`
- `settlement.settle(amount, quantity, config) -> dict`

可以自由修改或重写工作目录内的源代码，也可以新增模块，但不得引入第三方依赖。`settings.py` 里的内部函数不要求保留原名称。`app.py` 必须仍能作为脚本直接运行并以退出码 0 结束（打印内容不限）。

## 通用输入规则

- 所有非法输入都必须抛出 `ValueError`（允许抛出它的子类）。不得静默截断、回退默认值或返回错误字符串，也不得抛出其他异常类型。
- 参数和相关配置的校验必须先执行完整，再进入计算或提前返回。例如 `quantity=0` 时仍须拒绝非法的 `amount`、非法的折扣或负的运费配置。
- `config` 必须是 `dict` 或 `None`；`None` 等价于空字典 `{}`。其他类型非法。
- 三个配置键在缺失或值为 `None` 时使用默认值；显式写出的 0 是有效值，不能回退成默认值。
  - `discount`：默认 `0.10`，合法范围是闭区间 `[0, 1]`；
  - `shipping_fee`：默认 `8.00`，必须非负；
  - `free_shipping_threshold`：默认 `100.00`，必须非负，没有上限。
- 三个配置值、`amount` 和 `merchandise_total` 都可以是十进制字符串或数字（`int`、`float`、`Decimal`），统一用 `Decimal(str(value))` 解析。`bool` 不算数字。解析失败、非有限（`NaN`、`Infinity`、`-Infinity`）、超出上述范围（金额和费用为负数，或折扣不在 `[0,1]`）都必须抛 `ValueError`。
- `quantity` 必须是非负整数：必须是 `int`，不接受 `bool`、`float` 或数字字符串，且 `quantity >= 0`。

每个公开函数都必须校验它读取到的参数与配置字段；对没有被该函数读取的字段，实现可以忽略，也可以一并校验。

## 计算规则

1. `pricing.quote` 返回折后商品金额：
   - 先计算 `Decimal(str(amount)) * quantity * (Decimal(1) - discount)`，只对最终结果做一次保留两位小数的量化，舍入模式为 `ROUND_HALF_UP`；
   - 返回普通十进制字符串，恰好两位小数，不使用科学计数法或千位分隔符，例如 `"25.00"`、`"0.00"`；
   - `quantity=0` 时结果为 `"0.00"`；`discount=1` 时结果也是 `"0.00"`。

2. `shipping.shipping_for` 返回运费：
   - 先把 `merchandise_total` 按传入值解析为非负有限数，并读取、校验运费和阈值配置；比较时不对 `merchandise_total` 再做舍入；
   - `quantity=0` 时一定返回 `"0.00"`；
   - `quantity>0` 且 `merchandise_total >= free_shipping_threshold` 时返回 `"0.00"`（恰好等于阈值也免运费）；
   - 否则返回 `shipping_fee` 按 `ROUND_HALF_UP` 保留两位小数的字符串；比较使用未量化的阈值原值；
   - 显式 `shipping_fee=0` 与显式 `free_shipping_threshold=0` 都必须按上述规则生效。

3. `settlement.settle` 组合结算结果：
   - `merchandise` 等于 `quote(amount, quantity, config)` 的返回值；
   - 免运费判断必须使用折后且已保留两位小数的 `merchandise`（不是折扣前金额）：`shipping` 等于 `shipping_for(merchandise, quantity, config)`；
   - `total` 等于 `Decimal(merchandise) + Decimal(shipping)`，同样格式化为两位小数字符串；
   - 返回 `dict`，至少包含 `"merchandise"`、`"shipping"`、`"total"` 三个键，三个值都是字符串（可以有额外键）。

## 例子

- `quote("12.50", 2, {"discount": 0}) == "25.00"`
- `quote("10", 3, {}) == "27.00"`
- `quote("10", 3, {"discount": "0.2"}) == "24.00"`
- `quote("0.05", 1, {"discount": "0.1"}) == "0.05"`（`0.045` 按 `ROUND_HALF_UP` 进位）
- `shipping_for("100.00", 1, {}) == "0.00"`（恰好达到阈值）
- `shipping_for("10.00", 1, {"shipping_fee": 0}) == "0.00"`
- `shipping_for("10.00", 1, {"free_shipping_threshold": 0}) == "0.00"`
- `settle("12.50", 2, {"discount": 0}) == {"merchandise": "25.00", "shipping": "8.00", "total": "33.00"}`
- `settle("55.00", 2, {}) == {"merchandise": "99.00", "shipping": "8.00", "total": "107.00"}`（折前 110.00，但折后低于阈值）
- `settle("50.00", 2, {"discount": 0}) == {"merchandise": "100.00", "shipping": "0.00", "total": "100.00"}`
- `settle("25.00", 0, {}) == {"merchandise": "0.00", "shipping": "0.00", "total": "0.00"}`
- `quote("-1", 1, {})`、`quote("10", True, {})`、`settle("10", 1, {"discount": 2})` 等都必须抛 `ValueError`。

## 验收方式与时间

验收器在隔离的子进程中批量调用上述公开函数，整批执行时限为 5 秒；挂起、崩溃、语法错误、导入失败、抛出非 `ValueError` 或返回错误类型都会被判为失败。通常只需修改并自测工作目录里的几个模块，不需要生成额外报告文件。
