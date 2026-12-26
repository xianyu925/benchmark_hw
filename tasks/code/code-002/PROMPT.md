# 共享实验室设备的半开区间峰值并发容量与幂等预占

工作目录是一个只用 Python 标准库编写的实验室设备预约小项目。`intervals.py` 提供区间相交判断，`availability.py` 统计已占用容量，`reservation.py` 是唯一需要验收的公开入口，`app.py` 是示例脚本。现有代码有真实缺陷：相接的区间端点被误判为重叠、占用统计忽略每条记录的 `quantity`、容量判断忽略新请求数量、把与请求时间上互不重叠的已有记录的占用简单相加而不是按同时刻峰值计算，并且幂等查找发生在容量检查之后；输入校验也不完整。请按下面的完整契约修复。

## 公开接口

验收器只通过下面的入口检查行为：

`reservation.reserve(existing, request, capacities) -> (new_record, new_state)`

必须保留该函数名、参数顺序与参数名（支持关键字调用）。可以修改或重写工作目录内的源代码，包括 `intervals.py`、`availability.py` 的内部函数，也可以新增模块，也可以把逻辑集中到 `reservation.py`；不要求保留内部辅助函数的名称。不得引入第三方依赖。`app.py` 必须仍能作为脚本直接运行并以退出码 0 结束（打印内容不限）。

## 数据模型

- `existing`：已有的预约记录列表（`list`）。每条记录是一个 `dict`，至少有 `request_id`、`resource`、`start`、`end`、`quantity`、`status` 键。可以假定 `existing` 中每条记录结构合法且 `request_id` 不重复；函数不得修改 `existing` 列表或其中的任何记录对象。
- `request`：本次请求，`dict` 至少包含 `request_id`、`resource`、`start`、`end`、`quantity`。请求可以带其他额外键。
- `capacities`：`dict`，把资源名（`str`）映射到该资源的总容量（非负整数）。容量按资源独立计算。
- 成功时返回二元组 `(new_record, new_state)`。
  - `new_record` 是新建的 `dict`，至少包含从请求复制来的 `request_id`、`resource`、`start`、`end`、`quantity`，以及 `status`，其值必须为 `"confirmed"`。即使请求自带 `status`，新记录也必须是 `"confirmed"`。新记录可以有额外键，但不要求复制请求的额外键。
  - `new_state` 是 `list`：前面依次是 `existing` 的全部记录（顺序和内容不变），最后追加 `new_record`。实现不得修改 `existing`；可以返回新列表，新列表可以复用原有记录对象。
- `reserve` 不得修改传入的 `existing` 列表、`existing` 中的记录、`request` 或 `capacities`。失败时不能留下任何部分写入。

## 幂等规则（最先执行）

- 若 `existing` 中存在 `request_id` 与请求相同的记录，则立即按幂等命中返回：`new_record` 必须就是那条已有记录的内容（包括它的 `status`、额外键和所有字段原样不变），`new_state` 必须与 `existing` 等长、同序且逐项内容相同，不追加记录。无论已有记录是 `"confirmed"` 还是 `"cancelled"`、当前容量是否已满，都这样返回，不消耗新容量。
- 幂等查找只由 `request_id` 决定，并且优先于其他校验。命中时不再校验请求的 `resource`、`start`、`end`、`quantity` 或 `capacities`：即使重试携带了不同的、未知的资源或非法的其他字段，也返回已有记录。请求仍必须是 `dict`，且 `request_id` 必须是非空字符串，否则抛 `ValueError`。
- `existing` 中同一 `request_id` 至多出现一次，这是调用前置条件。

## 校验规则（未命中幂等时）

任何不满足以下条件的输入都必须抛 `ValueError`（允许抛它的子类），不能抛其他异常类型，也不得返回部分结果：

- `request` 必须是 `dict`；`request_id` 必须是非空字符串；`resource` 必须是非空字符串。缺少必需字段同样非法。
- `capacities` 必须是 `dict`，且 `resource` 必须是它的键（未知资源非法）。对应容量必须是 `int`（不接受 `bool`、`float`、字符串）且 `>= 0`。
- `start` 和 `end` 必须是非负整数分钟数：必须是 `int`，不接受 `bool`、`float`、字符串或 `None`，且 `0 <= start < end`。因此零长度区间（`start == end`）和反向区间都非法。
- `quantity` 必须是正整数：必须是 `int`，不接受 `bool`、`float` 或字符串，且 `quantity >= 1`。

## 区间与容量规则

- 时间区间一律是半开区间 `[start, end)`。两个区间 `[a, b)` 与 `[c, d)` 只有在 `a < d` 且 `c < b` 时才真正相交；`end == start`（首尾相接）不算相交，完全分离或只共享一个端点都不算。
- 只有 `resource` 相同且 `status == "confirmed"` 的已有记录才可能占用容量；`"cancelled"` 或任何其他状态都不计入占用，也不参与冲突判断。不同资源的记录互不影响，即使时间完全相同。
- 容量按**同一时刻的峰值并发占用**判断，而不是把所有与请求区间相交的记录的 `quantity` 直接相加：
  - 只考虑与请求区间 `[start, end)` 相交（即 `record.start < end` 且 `start < record.end`）的、同资源的 `confirmed` 已有记录；把每条这样的记录裁剪到请求区间内，得到裁剪后的半开区间 `[max(record.start, start), min(record.end, end))`（长度必为正）。
  - 对请求区间内的任意时刻 `t ∈ [start, end)`，定义
    `occupancy(t) = quantity + Σ 覆盖 t 的裁剪后已有记录的 quantity`。
    一条裁剪后记录 `[a, b)` 覆盖 `t` 当且仅当 `a <= t < b`。
  - 令 `peak = max_{t ∈ [start, end)} occupancy(t)`。当且仅当 `peak <= capacities[resource]` 时请求成功；恰好等于容量是允许的，超过则因容量不足拒绝并抛 `ValueError`。
  - 等价地：把每条裁剪后记录拆成时间轴上若干区间端点，按时间扫描并维护当前占用之和（同一坐标处先处理结束事件 `-quantity`、再处理开始事件 `+quantity`），其中已有记录的并发占用最大值记为 `peak_existing`；要求 `peak_existing + quantity <= capacity`。
  - 没有已有记录重叠时 `peak_existing = 0`，只要求 `quantity <= capacity`。
  - 与请求区间不相交的已有记录（包括首尾相接或完全分离的记录）完全无关，不参与裁剪也不参与峰值计算，即使它们在其他时段占用了该资源的全部容量。
  - 关键区别示例：existing 中有同资源 `confirmed` 记录 `[0,10)` 数量 2 和 `[20,30)` 数量 2，容量为 3，请求 `[0,30)` 数量 1。两条已有记录虽然都与请求相交，但它们从不同时叠加，`peak_existing = 2`，`2 + 1 = 3 <= 3`，请求应**成功**；若错误地把相交记录的 `quantity` 求和会得到 `2 + 2 + 1 = 5 > 3` 而误拒。
  - 彼此首尾相接的已有记录也不会在同一时刻叠加：例如 `[0,5)` 数量 3 与 `[5,10)` 数量 1，容量 4，请求 `[0,10)` 数量 1，已有的并发峰值只有 3，`3 + 1 = 4 <= 4`，应成功。
- 不重叠的已有记录不计入本次请求的占用，即使它们在其他时段占用了该资源的全部容量。仅有区间重叠本身并不拒绝请求：只要请求覆盖时段内叠加的已有占用峰值加上新请求数量不超过容量，就应成功新增。
- 成功新增时，`new_record` 包含请求的五个字段并设 `status="confirmed"`，`new_state` 为 `existing` 后追加它；失败时不得改动任何输入对象。

## 例子

- `existing=[]`，请求 `{"request_id": "r1", "resource": "microscope", "start": 0, "end": 30, "quantity": 2}`，`capacities={"microscope": 4}`：成功返回一条 `"confirmed"` 记录和只有该记录的状态列表。
- 已有 `confirmed` 记录占用 `[0,30)`、`quantity=4`，容量为 4；新请求占用 `[30,60)`、`quantity=4`：首尾相接不相交，应成功。
- 已有 `confirmed` 记录占用 `[0,30)`、`quantity=4`，容量为 4；新请求占用 `[15,45)`、`quantity=1`：重叠时段占用 4，加 1 超过 4，应抛 `ValueError`。
- 已有 `confirmed` 记录占用 `[0,30)`、`quantity=2`，容量为 3；新请求占用 `[15,45)`、`quantity=1`：2 + 1 恰好等于 3，应成功。
- 已有 `confirmed` 记录 `[0,10)`、`quantity=2` 与 `[20,30)`、`quantity=2`，容量为 3；新请求 `[0,30)`、`quantity=1`：不同时叠加，峰值 2 + 1 = 3，应成功。
- 已有 `confirmed` 记录 `[0,10)`、`quantity=3` 与 `[5,15)`、`quantity=2`，容量为 4；新请求 `[0,15)`、`quantity=2`：`[5,10)` 处叠加为 5，加 2 超过 4，应抛 `ValueError`（即使请求只覆盖部分时段也一样按峰值计算）。
- 已有 `cancelled` 记录 `[0,60)`、`quantity=9`，容量为 2；新请求 `[0,60)`、`quantity=2`：取消记录不占容量，应成功。
- 已有 `confirmed` 记录 `r1` 占用 `[0,60)`、`quantity=5`，容量为 5；再次以 `request_id="r1"` 请求（无论其他字段是什么）：应返回原来的 `r1` 记录且状态列表不变。
- `quantity=0`、`quantity=True`、`start=-1`、`start==end`、`start>end`、未知资源、容量为 `True` 等都必须抛 `ValueError`。

## 验收方式与时间

验收器在隔离的子进程中批量调用 `reservation.reserve`，整批执行时限为 5 秒；挂起、崩溃、语法错误、导入失败、抛出非 `ValueError`、返回错误结构或修改输入对象都会被判为失败。不需要生成额外报告文件。
