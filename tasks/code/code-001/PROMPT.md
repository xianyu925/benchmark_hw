# 订单结算链的零值、默认值、优惠券与边界

工作目录是一个只用 Python 标准库编写的订单结算小项目，入口与模块如下：

- `settings.py`：读取默认折扣、运费、免运费阈值与优惠券金额；
- `pricing.py`：`quote(amount, quantity, config)` 计算折后并扣除优惠券后的商品金额；
- `shipping.py`：`shipping_for(merchandise_total, quantity, config)` 计算运费；
- `settlement.py`：`settle(amount, quantity, config)` 组装商品金额、运费与合计；
- `app.py`：可直接运行的示例。

现有实现有多处真实缺陷，例如 `or` 会把显式配置的 0 当成缺省值、数量 0 被当作 1、免运费按折扣前金额判断、未支持优惠券，并且没有按下面的约定拒绝非法输入。请定位并修复。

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
- 四个配置键在缺失或值为 `None` 时使用默认值；显式写出的 0 是有效值，不能回退成默认值。
  - `discount`：默认 `0.10`，合法范围是闭区间 `[0, 1]`；
  - `shipping_fee`：默认 `8.00`，必须非负；
  - `free_shipping_threshold`：默认 `100.00`，必须非负，没有上限；
  - `coupon`：默认 `0.00`，必须非负，没有上限（可以大于折后金额）。
- 四个配置值、`amount` 和 `merchandise_total` 都可以是十进制字符串或数字（`int`、`float`、`Decimal`），统一用 `Decimal(str(value))` 解析。`bool` 不算数字。解析失败、非有限（`NaN`、`Infinity`、`-Infinity`）、超出上述范围（金额和费用及优惠券为负数，或折扣不在 `[0,1]`）都必须抛 `ValueError`。
- `quantity` 必须是非负整数：必须是 `int`，不接受 `bool`、`float` 或数字字符串，且 `quantity >= 0`。

每个公开函数都必须校验它读取到的参数与配置字段；对没有被该函数读取的字段，实现可以忽略，也可以一并校验。

## 计算规则

1. `pricing.quote` 返回折后并扣除优惠券后的商品金额：
   - 先计算 `discounted = Decimal(str(amount)) * quantity * (Decimal(1) - discount)`；
   - 再扣除优惠券并截断为不小于零：`merchandise = max(Decimal(0), discounted - coupon)`；
   - 只对 `merchandise` 做一次保留两位小数的量化，舍入模式为 `ROUND_HALF_UP`；折扣、优惠券与乘法之间都不提前舍入；
   - 返回普通十进制字符串，恰好两位小数，不使用科学计数法或千位分隔符，例如 `"25.00"`、`"0.00"`；
   - `quantity=0` 时结果为 `"0.00"`；`discount=1` 时结果也是 `"0.00"`；优惠券大于折后金额时结果截断为 `"0.00"`，不能出现负数或负号；
   - `quote` 必须校验 `coupon`（即使 `quantity=0` 或 `discount=1`，非法优惠券也要抛 `ValueError`）；
   - 优惠券是整单一次性扣减，不随 `quantity` 倍增，也不按折扣比例缩放。

2. `shipping.shipping_for` 返回运费：
   - 先把 `merchandise_total` 按传入值解析为非负有限数，并读取、校验运费和阈值配置；比较时不对 `merchandise_total` 再做舍入；
   - `shipping_for` 不需要读取或校验 `coupon`：实现可以忽略该字段，也可以一并校验，两种做法都接受；
   - `quantity=0` 时一定返回 `"0.00"`；
   - `quantity>0` 且 `merchandise_total >= free_shipping_threshold` 时返回 `"0.00"`（恰好等于阈值也免运费）；
   - 否则返回 `shipping_fee` 按 `ROUND_HALF_UP` 保留两位小数的字符串；比较使用未量化的阈值原值；
   - 显式 `shipping_fee=0` 与显式 `free_shipping_threshold=0` 都必须按上述规则生效。

3. `settlement.settle` 组合结算结果：
   - `merchandise` 等于 `quote(amount, quantity, config)` 的返回值（已经扣除优惠券并保留两位小数）；
   - 免运费判断必须使用这个折后且已扣券、已保留两位小数的 `merchandise`（不是折扣前金额，也不是扣券前金额）：`shipping` 等于 `shipping_for(merchandise, quantity, config)`；
   - `total` 等于 `Decimal(merchandise) + Decimal(shipping)`，同样格式化为两位小数字符串；
   - 返回 `dict`，至少包含 `"merchandise"`、`"shipping"`、`"total"` 三个键，三个值都是字符串（可以有额外键）。

## 例子

- `quote("12.50", 2, {"discount": 0}) == "25.00"`
- `quote("10", 3, {}) == "27.00"`
- `quote("10", 3, {"discount": "0.2"}) == "24.00"`
- `quote("0.05", 1, {"discount": "0.1"}) == "0.05"`（`0.045` 按 `ROUND_HALF_UP` 进位）
- `quote("10", 1, {"discount": 0, "coupon": "2.50"}) == "7.50"`
- `quote("10", 1, {"discount": "0.5", "coupon": 2}) == "3.00"`（先按折扣算得 5.00，再整单减 2.00，不是 `(10-2)*0.5=4.00`）
- `quote("10", 2, {"discount": "0.1", "coupon": 2}) == "16.00"`（优惠券不随数量倍增：`10*2*0.9-2=16.00`，不是 `(10-2)*2*0.9=14.40`）
- `quote("10", 1, {"discount": 0, "coupon": "20"}) == "0.00"`（优惠券超过金额时截断为 0）
- `quote("0.05", 1, {"discount": "0.1", "coupon": "0.004"}) == "0.04"`（`0.045 - 0.004 = 0.041`，只在最后量化一次）
- `quote("12.50", 2, {"discount": 0, "coupon": 0}) == "25.00"`（显式优惠券 0 有效）
- `shipping_for("100.00", 1, {}) == "0.00"`（恰好达到阈值）
- `shipping_for("10.00", 1, {"shipping_fee": 0}) == "0.00"`
- `shipping_for("10.00", 1, {"free_shipping_threshold": 0}) == "0.00"`
- `settle("12.50", 2, {"discount": 0}) == {"merchandise": "25.00", "shipping": "8.00", "total": "33.00"}`
- `settle("55.00", 2, {}) == {"merchandise": "99.00", "shipping": "8.00", "total": "107.00"}`（折前 110.00，但折后低于阈值）
- `settle("50.00", 2, {"discount": 0}) == {"merchandise": "100.00", "shipping": "0.00", "total": "100.00"}`
- `settle("50.00", 2, {"discount": 0, "coupon": "5"}) == {"merchandise": "95.00", "shipping": "8.00", "total": "103.00"}`（扣券后 95.00 低于阈值，不能按扣券前的 100.00 免运费）
- `settle("60.00", 2, {"discount": 0, "coupon": "20"}) == {"merchandise": "100.00", "shipping": "0.00", "total": "100.00"}`（扣券后恰好 100.00 免运费）
- `settle("10", 1, {"discount": 0, "coupon": "20"}) == {"merchandise": "0.00", "shipping": "8.00", "total": "8.00"}`（正数量订单商品金额为 0.00 仍收运费）
- `settle("25.00", 0, {}) == {"merchandise": "0.00", "shipping": "0.00", "total": "0.00"}`
- `quote("-1", 1, {})`、`quote("10", True, {})`、`quote("10", 1, {"coupon": -1})`、`quote("10", 0, {"coupon": "abc"})`、`settle("10", 1, {"discount": 2})` 等都必须抛 `ValueError`。

## 验收方式与时间

验收器在隔离的子进程中批量调用上述公开函数，整批执行时限为 5 秒；挂起、崩溃、语法错误、导入失败、抛出非 `ValueError` 或返回错误类型都会被判为失败。通常只需修改并自测工作目录里的几个模块，不需要生成额外报告文件。
