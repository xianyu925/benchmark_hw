# 共享实验室设备的半开区间峰值并发容量、幂等预占与带冲突多方案收益规划

工作目录是一个只用 Python 标准库编写的实验室设备预约小项目。`intervals.py` 提供区间相交判断，`availability.py` 统计已占用容量，`reservation.py` 是唯一需要验收的公开入口，`app.py` 是示例脚本。现有 `reserve` 代码有真实缺陷：相接的区间端点被误判为重叠、占用统计忽略每条记录的 `quantity`、容量判断忽略新请求数量、把与请求时间上互不重叠的已有记录的占用简单相加而不是按同时刻峰值计算，并且幂等查找发生在容量检查之后；输入校验也不完整。

除了修复 `reserve`，还必须新增一个带冲突的多方案收益规划入口 `reservation.plan`：从若干候选中为每个候选至多选择一个方案（或跳过），在峰值并发容量与冲突图约束下最大化总收益。规模可达约 30 个候选、每个候选最多 4 个方案，并要求精确最优；朴素全枚举会超时，需要真正的剪枝/上界/传播/分解等算法。

## 公开接口

验收器只通过下面的入口检查行为：

```python
# reservation.py
def reserve(existing, request, capacities):
    ...

def plan(existing, candidates, capacities, conflicts=None):
    ...
```

- 必须保留 `reserve(existing, request, capacities) -> (new_record, new_state)` 的函数名、参数顺序与参数名（支持关键字调用），语义与下面所有小节完全一致。
- 必须新增 `plan(existing, candidates, capacities, conflicts=None) -> (selected_records, total_profit)`，函数名、参数顺序与参数名必须与上面一致，支持关键字调用。`conflicts` 是可选第 4 参数：省略或显式传 `None` 等价于 `[]`。
- 可以修改或重写工作目录内的源代码，包括 `intervals.py`、`availability.py` 的内部函数，也可以新增模块（例如新增 `planner.py`），也可以把逻辑集中到 `reservation.py`；不要求保留内部辅助函数的名称。不得引入第三方依赖，不得访问网络或依赖环境变量。
- `app.py` 必须仍能作为脚本直接运行并以退出码 0 结束（打印内容不限）；不要破坏 `app.py` 或 `README.md`。

## `reserve` 数据模型

- `existing`：已有的预约记录列表（`list`）。每条记录是一个 `dict`，至少有 `request_id`、`resource`、`start`、`end`、`quantity`、`status` 键。可以假定 `existing` 中每条记录结构合法且 `request_id` 不重复；函数不得修改 `existing` 列表或其中的任何记录对象。
- `request`：本次请求，`dict` 至少包含 `request_id`、`resource`、`start`、`end`、`quantity`。请求可以带其他额外键。
- `capacities`：`dict`，把资源名（`str`）映射到该资源的总容量（非负整数）。容量按资源独立计算。
- 成功时返回二元组 `(new_record, new_state)`。
  - `new_record` 是新建的 `dict`，至少包含从请求复制来的 `request_id`、`resource`、`start`、`end`、`quantity`，以及 `status`，其值必须为 `"confirmed"`。即使请求自带 `status`，新记录也必须是 `"confirmed"`。新记录可以有额外键，但不要求复制请求的额外键。
  - `new_state` 是 `list`：前面依次是 `existing` 的全部记录（顺序和内容不变），最后追加 `new_record`。实现不得修改 `existing`；可以返回新列表，新列表可以复用原有记录对象。
- `reserve` 不得修改传入的 `existing` 列表、`existing` 中的记录、`request` 或 `capacities`。失败时不能留下任何部分写入。

### `reserve` 幂等规则（最先执行）

- 若 `existing` 中存在 `request_id` 与请求相同的记录，则立即按幂等命中返回：`new_record` 必须就是那条已有记录的内容（包括它的 `status`、额外键和所有字段原样不变），`new_state` 必须与 `existing` 等长、同序且逐项内容相同，不追加记录。无论已有记录是 `"confirmed"` 还是 `"cancelled"`、当前容量是否已满，都这样返回，不消耗新容量。
- 幂等查找只由 `request_id` 决定，并且优先于其他校验。命中时不再校验请求的 `resource`、`start`、`end`、`quantity` 或 `capacities`：即使重试携带了不同的、未知的资源或非法的其他字段，也返回已有记录。请求仍必须是 `dict`，且 `request_id` 必须是非空字符串，否则抛 `ValueError`。
- `existing` 中同一 `request_id` 至多出现一次，这是调用前置条件。

### `reserve` 校验规则（未命中幂等时）

任何不满足以下条件的输入都必须抛 `ValueError`（允许抛它的子类），不能抛其他异常类型，也不得返回部分结果：

- `request` 必须是 `dict`；`request_id` 必须是非空字符串；`resource` 必须是非空字符串。缺少必需字段同样非法。
- `capacities` 必须是 `dict`，且 `resource` 必须是它的键（未知资源非法）。对应容量必须是 `int`（不接受 `bool`、`float`、字符串）且 `>= 0`。
- `start` 和 `end` 必须是非负整数分钟数：必须是 `int`，不接受 `bool`、`float`、字符串或 `None`，且 `0 <= start < end`。因此零长度区间（`start == end`）和反向区间都非法。
- `quantity` 必须是正整数：必须是 `int`，不接受 `bool`、`float` 或字符串，且 `quantity >= 1`。

### `reserve` 区间与容量规则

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

## `plan` 数据模型

- `existing`：与 `reserve` 相同的记录列表模型：结构合法、`request_id` 唯一。可以假定它是合法的已有预约状态，即其中 `confirmed` 记录自身在任何资源任何时刻的并发占用都不超过对应容量。只有 `resource` 相同且 `status == "confirmed"` 的已有记录占用容量；`"cancelled"` 或其他状态不占容量；不同资源互不影响。`plan` 不得修改 `existing` 及其中的记录。
- `candidates`：候选列表，必须是 `list`，每个元素必须是 `dict`，且**恰好**含 `request_id`、`profit`、`options` 三个键（缺少任何键或多出未知键都抛 `ValueError`）：
  - `request_id`：非空字符串；在所有候选中必须唯一（重复抛 `ValueError`）；不能与任何 `existing` 记录的 `request_id` 相同（即使该已有记录是 `"cancelled"` 也算碰撞，抛 `ValueError`）。
  - `profit`：正整数（`int` 且 `>= 1`；`bool`、`float`、字符串都非法）。
  - `options`：`list`，长度必须为 1 到 4（含端点）。每个元素必须是 `dict`，且**恰好**含 `resource`、`start`、`end`、`quantity` 四个键（缺少或多出未知键都抛 `ValueError`）。字段校验规则与 `reserve` 完全相同：
    - `resource` 必须是非空字符串，并且存在于 `capacities` 中；
    - `capacities` 必须是 `dict`；每个被 option 引用的资源对应的容量必须是 `int`（不接受 `bool`、`float`、字符串）且 `>= 0`；未被任何 option 引用的 `capacities` 条目不检查；
    - `start`、`end` 必须是非负 `int`（不接受 `bool`、`float`、字符串、`None`），且 `0 <= start < end`（零长度或反向区间非法）；
    - `quantity` 必须是 `int`（不接受 `bool`、`float`、字符串、`None`）且 `>= 1`。
    - option 相对 `existing` 或当前容量是否装得下**不是**校验错误：不可行的 option 只是不能被选中；整个候选没有可行 option 时该候选会被跳过，这是正常结果而不是错误。
- `conflicts`：可选第 4 参数，缺省或为 `None` 等价于 `[]`。否则必须是 `list`；每个元素必须是长度为 2 的 `list`（`[id_a, id_b]`），两个元素都必须是字符串，且都是某个候选的 `request_id`：
  - 不允许自冲突 `[id, id]`（抛 `ValueError`）；
  - 引用未知候选 id（包括引用 `existing` 记录的 id）抛 `ValueError`；
  - 重复的冲突对、顺序颠倒的冲突对 `[b, a]` 与 `[a, b]` 都是合法的，规范化后表示同一条无向冲突边；
  - 冲突针对候选而不是 option：只要两个候选之间存在冲突，它们就不能同时被选中，无论各自选择哪个 option（即使两个 option 在资源和时间上完全不重叠）。
- `plan` 不得修改 `existing`、`candidates`、`capacities` 或 `conflicts` 及其中的任何嵌套列表/字典。任何非法输入（错误的类型、形状、未知资源、非法数值、重复/碰撞 id、非法冲突等）都必须抛 `ValueError`（允许其子类），不能抛其他异常，也不能返回部分结果。

## `plan` 选择规则与返回值

- 每个候选至多选择一个 option，也可以跳过。选中的候选贡献其 `profit` 一次（无论选择哪个 option）；跳过或冲突/容量导致无法选中的候选不贡献收益。
- 冲突约束：任何冲突对的两个候选不能同时被选中。
- 容量约束：对所有资源 `r` 和所有时刻 `t`，
  `existing 中同资源 confirmed 记录在 t 的占用之和 + 所选选项中同资源且 start <= t < end 的 quantity 之和 <= capacities[r]`。
  时间区间为半开区间 `[start, end)`；首尾相接（`end == start`）不算同时占用；必须按同一时刻的峰值并发计算，不能把不同时重叠的占用相加。不同资源独立计算。等价地，对每个资源把所有 confirmed 已有记录与所选选项的起止端点排序，同一坐标先处理结束事件 `-quantity`、再处理开始事件 `+quantity`，扫描过程中占用不得超过容量。
- 目标：最大化所选候选的 `profit` 总和。可能存在多个不同的最优选择；验收器接受任意一个可行且总收益达到最优值的方案，不要求与参考实现选择相同。
- 返回二元组 `(selected_records, total_profit)`：
  - `total_profit` 必须是普通 `int`（不是 `bool`），等于所选候选的 `profit` 总和，且必须等于最优值。空选择时为 `0`。
  - `selected_records` 是 `list`，按 `request_id` 的 Python 字符串字典序（码点序）**升序**排列；每个元素必须是一个**新建的** `dict`，且**恰好**包含六个键：`request_id`、`resource`、`start`、`end`、`quantity`、`status`。其中 `request_id` 取自候选，`resource`、`start`、`end`、`quantity` 必须等于该候选被选中的某个 option 的对应值，`status` 必须为 `"confirmed"`。不要包含 `profit` 或其他额外键。不得直接复用输入中的 option 字典或已有记录字典对象。

## `plan` 例子

- `candidates == []`：返回 `([], 0)`，即使 `existing` 或 `capacities` 非空。
- 单候选 `{"request_id": "c1", "profit": 7, "options": [{"resource": "microscope", "start": 0, "end": 10, "quantity": 2}]}`，`capacities={"microscope": 4}`：返回该 confirmed 记录和 `7`。
- 峰值而非求和：`existing` 有 `microscope` 的 confirmed `[0,10)` 数量 2 和 `[20,30)` 数量 2，容量 3；候选 a 的 option `[0,30)` 数量 1 可行（峰值 2+1=3），候选 b 的 option `[30,60)` 数量 3 与 `[20,30)` 首尾相接也单独可行；若两者时间不重叠且容量允许，可同时选中。
- `cancelled` 既有记录不占容量；不同资源的容量互不影响。
- 冲突与选项无关：a（profit 9）有显微镜和离心机两个 option，b（profit 6）只在很晚时段用显微镜；冲突 `[["a","b"]]` 下不能同时选 a 和 b，最优为选 a 得 9。
- 贪心陷阱一：容量 2，同一时段上 `big` profit 10 占 `quantity=2`，`s1`、`s2` 各 profit 6 占 `quantity=1`。贪心选 `big` 得 10，最优为 `s1+s2` 得 12。
- 贪心陷阱二：容量 1，A profit 11 有 `[0,3)` 与 `[4,8)` 两个 option，B profit 9 有 `[0,4)`。贪心按最小占用先选 A 的 `[0,3)` 会挡住 B；最优为 A 选 `[4,8)` 与 B 相邻共存，得 20。
- 冲突去重：`conflicts=[["b","a"],["a","b"]]` 与 `[["a","b"]]` 等价；输出按 `request_id` 升序，例如 id 为 `"b","A","10","2","a","Z"` 时顺序为 `"10","2","A","Z","a","b"`。
- 非法示例：候选缺 `profit` 或多出未知键、`profit=0` 或 `profit=True`、`options=[]` 或有 5 个 option、option 缺字段或多出未知键、未知资源、`start==end`、`quantity=0`、候选 id 重复或与已有（含 cancelled）id 碰撞、冲突对长度不为 2、自冲突、冲突引用未知 id 等，都必须抛 `ValueError`。
- 某候选所有 option 相对 `existing`/容量都不可行不是错误：跳过它即可，其他候选仍正常优化。

## 验收方式与时间

- 验收器在隔离的子进程中批量调用 `reservation.reserve` 和 `reservation.plan`（两个独立批次）：
  - `reserve` 全部调用的整批时限为 **5 秒**；
  - `plan` 全部调用的整批时限为 **8 秒**，包含校验用例、随机小规模用例和多个大规模对抗用例。`plan` 的调用规模可达约 30 个候选、每个候选最多 4 个 option、多个资源、既有记录与冲突；朴素全枚举（例如 5^30 种组合）必然超时。实现应采用精确且高效的搜索，例如分支定界结合可行性传播、冲突团/上界估计、按容量/时间段的背包上界、连通分量分解、剪枝/支配选项消除或记忆化等；不需要固定算法，只要精确最优并在时限内完成。
- 挂起、崩溃、语法错误、导入失败、抛出非 `ValueError`、返回错误结构、非最优收益、不可行选择、违反冲突、违反容量、`selected_records` 未排序或字段不符、修改输入对象或复用输入 option 对象，都会判为失败。
- 验收器会用独立的穷举 oracle 校验小规模用例，并用独立可行性检查与已知最优值校验大规模用例；接受任何可行且达到最优值的方案。不需要生成额外报告文件。
