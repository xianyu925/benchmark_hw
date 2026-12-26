# 升级事件账本：逻辑时间、冻结延期与自动到期、分次扣款、释放与冲正的状态机重放

工作目录是一个纯 Python 标准库小项目，包含 `models.py`、`ledger.py`、`app.py` 和只读样例 `data/events.json`。现有原型按输入列表顺序遍历事件，把所有事件都当成同一种加款操作，也不校验序号、余额或引用。请按下面的规格重写账本计算，实现一个带**逻辑时间、冻结额度延期与自动到期、分次扣款、释放和冲正**的单账户状态机；实现还必须能在大规模事件账本上于公开时限内完成。

## 公开接口

```python
# ledger.py
class LedgerError(Exception): ...

def rebuild(events):
    ...
```

- `ledger` 模块必须导出异常类 `LedgerError`：`ledger.LedgerError` 是一个继承 `Exception`（或 `ValueError`）的类，类名必须为 `LedgerError`。下面定义的所有业务校验失败（包括输入结构、字段、引用、余额、状态）都必须抛出 `LedgerError` 的实例，不能换成 `KeyError`、`TypeError`、内置 `ValueError` 或静默返回。
- `rebuild(events)` 返回嵌套字典 `dict[str, dict[str, int]]`：
  - 外层键是去重后**至少有一条有效事件**的 `account`（`str`）；没有事件的账户不要出现。`events == []` 时返回 `{}`。出现的账户即使最终 `available` 与 `held` 都是 `0` 也保留。
  - 每个账户的值必须**恰好**包含 `"available"` 与 `"held"` 两个键，值都是普通 `int`（`type(x) is int`；`bool` 不算），且都非负。
  - 例：`{"alice": {"available": 7, "held": 2}, "bob": {"available": 0, "held": 0}}`。
- 只使用 Python 标准库，不访问网络或文件。验收只通过 `ledger.rebuild` 和 `ledger.LedgerError` 检查；`models.py`、`app.py` 是内部模块和手工演示入口，可以重写、合并或拆分，但必须保证 `ledger.rebuild` 可导入。`app.py` 的输出不作为验收项。
- 验收接受任何等价实现，不比较源码文本或内部数据结构。

## 事件结构、类型与字段校验

`events` 必须是 `list`（元组、字符串、`None`、`dict` 等都非法），其中每个元素必须是 `dict`（`isinstance(event, dict)`）；否则抛 `LedgerError`。对每个事件先做完整字段校验，**即使它之后会被当作重复副本忽略**：

- `"event_id"`：长度大于 0 的字符串（`isinstance(x, str)` 且 `x != ""`；不做 strip）。
- `"account"`：长度大于 0 的字符串，规则同上。
- `"seq"`：正整数，必须是 `type(seq) is int` 且 `seq > 0`。`bool`（`True`/`False`）、浮点数、数字字符串和 `None` 都非法。
- `"at"`：逻辑时间，必须是非负整数：`type(at) is int` 且 `at >= 0`。`bool`（`True`/`False`）、浮点数、字符串、`None` 和负数都非法。每条事件都必须有 `at`（重复副本也必须有）。
- `"type"`：必须是字符串，且是下面七种之一（大小写敏感）：`"credit"`、`"debit"`、`"hold"`、`"capture"`、`"release"`、`"reversal"`、`"extend"`。其它任何字符串或非字符串都非法。

各类型还必须具备下列**业务字段**（缺字段、类型不对或取值非法都抛 `LedgerError`）：

| `type` | 必需的业务字段 |
|---|---|
| `credit`、`debit` | `"amount"`：`type(amount) is int` 且 `amount > 0`。零、负数、`bool`、浮点数、字符串和 `None` 都非法。 |
| `hold` | `"amount"`：规则同上；另外可选 `"expires_at"`（不是必需）。若 `hold` 事件里出现 `expires_at`，它必须是非负整数且严格大于该 hold 自己的 `at`，否则抛 `LedgerError`。 |
| `capture` | `"amount"`：规则同上；并且 `"target"`：长度大于 0 的字符串。 |
| `release` | `"target"`：长度大于 0 的字符串。`release` 不要求 `amount`。 |
| `reversal` | `"reverses"`：长度大于 0 的字符串。`reversal` 不要求 `amount`。 |
| `extend` | `"target"`：长度大于 0 的字符串；并且 `"expires_at"`：非负整数（`type(...) is int` 且 `>= 0`），且必须严格大于该 extend 事件自己的 `at`，否则抛 `LedgerError`。`extend` 不要求 `amount`。 |

关于额外键和字段用途：

- 除上面按类型列出的必需字段外，允许出现**任意额外键**，其值可以是任意类型（包括 `amount`、`target`、`reverses` 这些名字）。额外键不参与字段校验、余额计算或引用查找，但属于“完整事件内容”的一部分，参与下面的重复比较。
- `"reverses"` 只用于 `reversal`，`"target"` 用于 `capture`、`release` 和 `extend`，`"expires_at"` 用于 `hold` 和 `extend`。某类型未把某字段列为必需时，该字段即使存在（包括值的类型完全不对，例如 `reversal` 上的 `amount: [1, 2]`、`hold` 上的 `target: 123` 或 `reverses: ""`、`credit`/`debit`/`capture`/`release`/`reversal` 上的 `expires_at: "soon"` 或 `expires_at: -3`、`extend` 上的 `amount: [1, 2]`）也只是额外键，必须忽略：不报错，也不影响业务。特别地，非 `hold`/`extend` 类型上的 `expires_at` 不触发任何到期或延期逻辑。
- 反过来，必需引用不能用另一个字段代替：例如 `capture` 必须有自己的非空字符串 `target`，即使同时带了 `reverses` 也仍须有 `target`；`release` 带 `amount` 也不能代替 `target`；`reversal` 带 `target` 也不能代替 `reverses`；`extend` 带 `amount` 或 `reverses` 也不能代替 `target`，也不能省略 `expires_at`。必需字段缺失、为空串或类型错误时抛 `LedgerError`。

## 重复 `event_id`

`event_id` 在整批事件中标识一个逻辑事件：

- 如果同一个 `event_id` 出现多次，**完整事件内容相同**则视为同一事件的副本：只保留一份，后续副本幂等忽略。完整内容的比较就是 Python 字典的 `==`：键集合和每个对应值相等，不依赖字典键的插入顺序；额外键也参与比较。数字类型按 Python 的 `==` 处理（例如额外键里 `5 == 5.0` 为真），但必需字段在比较之前已经按上面规则校验，`amount=5.0` 的事件本身非法。
- 如果同一个 `event_id` 的内容不同（任意必需字段或额外键不同），必须抛 `LedgerError`，不能取第一条或最后一条。
- 字段校验先于重复判断：每个副本（包括重复出现的那个）都要先通过完整字段校验，包括 `at` 是否存在且合法、`hold.expires_at` 出现时是否严格大于 `at`、`extend.expires_at` 是否存在/合法且严格大于 `at`。例如第一条是合法的 `hold amount=5, at=0`，第二条同 `event_id` 却是 `hold amount=True`、缺少 `at`、`at=True`，或 `hold expires_at=0`（不大于 `at`），都按字段错误抛 `LedgerError`，不会因为重复而被跳过。
- 重复判断先于序号连续性判断。例如 `seq=1` 的同一事件出现两次只是副本，去重后账户中仍然可以只有连续的 `1..n`。
- 去重后，每个 `event_id` 只对应一个事件，并且事件可以属于不同账户。

## 序号与跨账户

- 对每个 `account` 单独收集去重后的事件，按 `seq` 从小到大重放，而不是按它们在输入列表中的顺序。
- 同一账户内按 `seq` 排序后的序号列表必须恰好是 `1, 2, ..., n`（`n` 是该账户去重后的事件数）。缺失、重复、从 0 或 2 开始、出现空洞等任何偏差都抛 `LedgerError`。
- 去重并**按 `seq` 排序后**，同一账户内 `at` 必须非递减：`seq` 较小的相邻事件必须满足 `at <= 下一事件的 at`；允许相等，不允许下降。`at` 的检查用 `seq` 顺序，不用输入列表顺序。不同账户的时钟互相独立。
- 不同账户的编号互相独立：账户 A 和账户 B 都可以各自有 `1..n`，状态互不影响。账户之间没有跨账户的全局顺序要求。
- 不得依赖输入列表顺序或字典键顺序进行业务判断；乱序输入必须得到与升序输入相同的结果。

## 逻辑时间与自动到期

每个事件都带逻辑时间 `at`。同一账户内 `at` 按 `seq` 非递减（见上）；不同账户的时钟独立，不要求跨账户可比。`hold` 可以选择带 `expires_at`：若该键出现在 `hold` 上，必须是 `type(expires_at) is int`、`expires_at >= 0` 且 `expires_at > hold.at`，否则抛 `LedgerError`。没有 `expires_at` 的 `hold` 永不自动到期；`extend` 事件可以只为已有期限的 `hold` 把期限严格推迟（见下）。非 `hold`/`extend` 事件上的 `expires_at` 只是额外键，必须忽略。

自动到期规则（按账户独立模拟）：

- 按 `seq` 递增处理事件。**在每一个事件执行它自己的动作之前**，设当前事件的 `at = t`，先扫描该账户中所有带 `expires_at`、尚未 release 且尚未标记 expired 的 hold，把满足 `expires_at <= t` 的**全部**一次性到期：对每个这样的 hold，把它的剩余冻结额 `R` 全部转回 `available`（`available += R`、`held -= R`，并把 `remaining` 置为 0）、标记 `expired = True`。`R == 0`（例如已被完全 capture）的 hold 到期时没有资金移动，但同样标记 expired、之后不能再 capture/release。已经主动 release 的 hold 是已关闭记录，扫描时跳过。
- 这个扫描是**批量**的：一次事件之前所有已到期的 hold 都要处理，不能只处理其中一个，也不能只处理当前事件引用到的或最近创建的 hold；同时到期的多个 hold 处理先后不影响最终状态。到期不是显式事件：不增加、删除或重排事件，也不占用 `seq`（`seq` 仍必须恰好是 `1..n`）。
- 扫描在当前事件动作**之前**，所以在 `t == expires_at` 这个时刻该 hold 已经到期：同一 `at` 的后续 `capture`/`release` 指向它都会抛 `LedgerError`；而在 `t = expires_at - 1` 的 capture 仍可成功。触发条件是 `<=`，不是 `<`。
- 已到期的 hold 不能再被 capture 或 release（即使到期前曾被部分 capture）；它的剩余金额已在到期时放回 `available`，不能再次释放。到期后这些金额可能被后续的 `debit`、`hold` 使用，或用来满足冲正 `credit` 所需的 `available`，也可能留在最终 `available` 中。
- 自动到期只发生在处理某个事件之前。**最后一个事件处理完毕之后，即使逻辑时间还会继续向前，也不会再额外到期**；返回值就是处理完最后一个事件后的 `{available, held}`。如果第一个事件之前没有活跃 hold，扫描没有效果。
- 当前事件本身若是 `hold`，它在本事件的到期扫描之后才创建，并且 `expires_at > at`，所以不会被立即到期；下一个 `at` 相同的事件到来时，`expires_at` 仍严格大于该 `at`，也还不到期。
- 当前事件本身若是 `extend`，它同样在本事件的到期扫描之后执行：若目标 hold 的旧期限在本次 `at` 已经到期（`expires_at <= at`），它已在本事件前被标记 expired，因此 extend 失败。
- 到期可能使 `available` 增加，从而让后面的 `debit`、`hold` 或冲正 `credit` 变得可执行；能否成功取决于到期发生的确切时间。`at` 非递减与 `expires_at > at` 都是静态校验，不满足就抛 `LedgerError`，与余额无关。

## 重放状态机

每个账户独立维护状态。初始 `available = 0`、`held = 0`。每个 `hold` 还对应一条冻结记录：`remaining`（尚未 capture 且尚未 release 的冻结额）、`released` 标记、`expired` 标记，以及 `expires_at`（没有该键时为“永不自动到期”）。`hold` 成功时创建记录：`remaining = amount`、`released = False`、`expired = False`、`expires_at = event["expires_at"]`（若存在）。`extend` 成功时只更新目标冻结记录的 `expires_at`，不改变 `available`、`held` 或 `remaining`。

按 `seq` 递增，每次只处理一个事件：先按上一节对当前 `at` 做完自动到期扫描，再执行本事件的动作。**每一步成功之后的任何时点都必须满足 `available >= 0`、`held >= 0`**（且始终是整数）。规则如下：

- **`credit`**：`available += amount`。
- **`debit`**：要求 `available >= amount`，否则抛 `LedgerError`；然后 `available -= amount`。只能使用 `available`，不能使用 `held`。
- **`hold`**：要求 `available >= amount`，否则抛 `LedgerError`；然后 `available -= amount`、`held += amount`，并为该事件创建冻结记录（`remaining = amount`、`released = False`、`expired = False`、`expires_at` 如上有无）。多个 `hold` 的冻结额累加在 `held` 中。
- **`capture`**：`target` 必须指向同账户中 `seq` 严格更早、已经重放过的 `hold` 事件（引用规则见下）。设该冻结记录当前剩余 `R`：若它已 release、已 expired，或 `R < amount`，抛 `LedgerError`；否则 `R -= amount`、`held -= amount`。`available` 不变：这笔钱真正花掉、不再回到 `available`，账本总价值减少。同一 `hold` 可以被多次部分 capture，累计 capture 额不得超过原始 `amount`（恰好等于允许）；capture 到 `R == 0` 后，继续 capture 或 release 都会失败。
- **`release`**：`target` 必须指向同账户中 `seq` 严格更早、已经重放过的 `hold` 事件。若该 hold 已经 release 过或已 expired，抛 `LedgerError`；若 `R == 0`（例如已被完全 capture），也抛 `LedgerError`（要求 `R > 0`）。否则 `available += R`、`held -= R`，把 `remaining` 置为 `0` 并标记 `released = True`。每个 hold 最多成功 release 一次；成功 release 之后，这个 hold 不能再被 capture 或 release。
- **`reversal`**：`reverses` 必须指向同账户中 `seq` 严格更早、类型为 `credit` 或 `debit` 的原始事件（引用规则见下）；该原始事件在整个账本中最多被冲正一次。冲正 `credit` 时要求 `available >= 原始 amount`，否则抛 `LedgerError`，然后 `available -= 原始 amount`；冲正 `debit` 时 `available += 原始 amount`。`reversal` 自己不读取 `amount`（它上面的 `amount` 只是额外键）。原始事件仍保留在历史中。已冻结或已消费的钱不在 `available` 中：冲正 `credit` 不能动用 `held` 补足，`available` 不足就失败。
- **`extend`**：`target` 必须指向同账户中 `seq` 严格更早、已经重放过的 `hold` 事件（引用规则见下）。该 hold 必须带 `expires_at`（没有期限、永不自动到期的 hold 不能 extend）、尚未 release、尚未 expired；否则抛 `LedgerError`。`extend` 的 `expires_at` 必须**严格大于**该 hold 当前的 `expires_at`（当前期限可能已被之前的 extend 更新），相等或更小都抛 `LedgerError`。成功后只把该 hold 的当前期限改成新值；可以连续多次 extend，每次都必须严格递增。`extend` 不改变余额，`remaining == 0`（已被完全 capture）但尚未 release/expired 的 hold 也允许 extend。`extend` 失败（例如新期限不够晚）不能留下任何部分修改。

### 引用关系

`capture`/`release`/`extend` 用 `target` 找 hold，`reversal` 用 `reverses` 找原始事件。任何引用都必须满足：目标 `event_id` 属于**同一账户**（按去重后的该账户事件查找），目标类型正确（`capture`/`release`/`extend` 只能是 `hold`；`reversal` 只能是 `credit` 或 `debit`），且目标的 `seq` **严格小于**当前事件的 `seq`（即目标已按更早序号重放过）。未知 id、跨账户、指向未来（`seq` 更大）、指向自身、指向错误类型都抛 `LedgerError`。不要用输入列表顺序代替 `seq`：输入里排在前面的更高 `seq` 事件仍是“未来事件”。

### 不变量与失败语义

- 任何一步违反上述规则都立刻抛 `LedgerError`；后面的 `credit` 也不能挽救此前已经发生的透支、过度 capture 或错误引用。失败时整体不返回任何部分账户结果。
- 设 `total = available + held`，它是账本剩余价值：`credit`、冲正 `debit` 增加 `total`；`debit`、冲正 `credit` 减少 `total`；`hold` 与 `release` 只在 `available` 与 `held` 之间转移、不改变 `total`；`capture` 使 `total` 减少 `amount`。
- `rebuild` 只做校验和计算，不得修改传入的 `events` 列表、其中的事件字典或事件内的嵌套值（包括排序、`pop`、`setdefault`、原地改写等）。可以在局部副本上工作。

只有通过以上全部校验才返回结果。

## 例子

以下 id 只为说明，实际 `event_id` 是任意非空字符串；所有例子都假设同一账户，`seq` 可以不按书写顺序出现在输入列表里。为简洁，例 A–D 省略 `at` 字段（实际每条事件都必须带 `at`；这些例子可以按“同一账户内任意非递减的非负整数”理解）；例 E 展示 `at` 与 `expires_at`。

**A. 多次部分 capture、释放后不能再动（合法路径）**

| seq | 事件 | 处理后 `(available, held)` | 说明 |
|---:|---|---|---|
| 1 | `credit amount=100` | `(100, 0)` | |
| 2 | `hold amount=60` | `(40, 60)` | 新冻结记录 `e2`：`R=60` |
| 3 | `capture target=e2 amount=25` | `(40, 35)` | `e2.R=35`，花掉 25 |
| 4 | `hold amount=20` | `(20, 55)` | 新冻结记录 `e4`：`R=20` |
| 5 | `release target=e2` | `(55, 20)` | `e2` 释放剩余 35 并标记 released；`e4` 仍冻结 20 |
| 6 | `capture target=e4 amount=20` | `(55, 0)` | `e4.R=0`，恰好耗尽 |

最终返回 `{"available": 55, "held": 0}`。此后 `capture target=e2`（已 released）、`release target=e2`（已 released）、`release target=e4`（`R=0`，已完全 capture）都会抛 `LedgerError`。如果把 seq 6 换成 `capture e4 amount=19`，则 `e4.R=1`，还可以再 `release e4` 把 1 放回 `available`；一旦又 `capture e4 amount=1`，`e4.R=0` 后再 `release e4` 就失败。

**B. `available` 不足（即使 `held` 里有钱）**

- `seq 1 credit 30` → `(30, 0)`；`seq 2 hold 20` → `(10, 20)`；`seq 3 debit 11` → `LedgerError`，因为 `available=10 < 11`；`seq 3 hold 11` 同样失败。
- `x1 credit 10` → `(10,0)`；`x2 hold 10` → `(0,10)`；`x3 reversal reverses=x1` → `LedgerError`：冲正 `credit` 需要从 `available` 扣 10，而 `available=0`、`held=10`。`held` 不是 `available`。
- `x1 credit 10`；`x2 hold 8` → `(2,8)`；`x3 debit 3` 和冲正 `x1` 都失败，原因相同。

**C. 引用必须指向正确的更早事件**

- `credit 10`（seq 1）、`hold 4`（seq 2）、`capture amount=1 target=<seq1 的 credit id>` → `LedgerError`：capture 只能指向 `hold`。
- `credit 10`、`reversal reverses=<hold id>` → `LedgerError`：只有 `credit`/`debit` 能被冲正。
- `credit 20`（seq 1）、`hold 5`（seq 2）、`capture amount=1 target=<seq4 的 hold id>`（seq 3）、`hold 3`（seq 4）→ `LedgerError`：seq 3 不能指向未来的 seq 4；`release target="不存在"` → `LedgerError`。
- A 账户的 `hold` 不能被 B 账户的 `capture`/`release`/`reversal` 引用。
- `capture amount=1 target=<合法 hold id> reverses="ghost"` 是合法的：这里的 `reverses` 只是额外键，与引用无关。`release` 上带 `amount=999` 也不影响释放金额（释放的永远是 hold 当前剩余 `remaining`）。

**D. 原功能回归：乱序、重复、冲正**

一个账户内去重后的 `seq 1..5` 依次为 `credit 10`、`debit 4`、`credit 5`、`reversal reverses=<seq2 的 debit>`、`debit 3`。重放得 `available=12, held=0`。同一 `event_id` 的完全副本只会保留一份；内容不同的同 id 事件（包括只有额外键不同）抛 `LedgerError`。每个账户的 `seq` 必须各自恰好为 `1..n`。

**E. 逻辑时间与自动到期**

- **边界 `t == expires_at` 与动作之前扫描。** `seq 1: credit 20, at=0` → `(20,0)`；`seq 2: hold 10, at=0, expires_at=10` → `(10,10)`；`seq 3: capture target=e2 amount=3, at=9` → `(10,7)`（`9 < 10`，仍可 capture）。接着 `seq 4: credit 1, at=10`：处理 seq 4 前先自动到期 e2，把剩余 7 放回 `available`（`(17,0)`），再记 credit → `(18,0)`。如果把 seq 4 换成 `capture target=e2 amount=1, at=10` 或 `release target=e2, at=10`，该 hold 已到期，都会抛 `LedgerError`；若把该 capture 的 `at` 改为 9，则成功并得到 `(10,6)`。
- **到期可恢复冲正信用所需的 `available`。** `seq 1: credit 30, at=0`；`seq 2: hold 20, at=0, expires_at=20` → `(10,20)`。`seq 3: reversal reverses=seq1, at=10` 会失败（`10 < 20`，e2 还没到期，`available=10 < 30`）；若 seq 3 的 `at=20`，处理前 e2 到期使 `available=30, held=0`，随后冲正 credit 30 成功，得到 `(0,0)`。这说明结果取决于事件时间，不是只看“该 hold 是否存在过期字段”。
- **批量扫描所有到期 hold，且只到期一次。** `seq 1: credit 50, at=0`；`seq 2: hold 30, at=0, expires_at=10`；`seq 3: hold 15, at=0, expires_at=10` → `(5,45)`。`seq 4: credit 1, at=10` 前两个 hold 都已到期：`available=5+30+15=50, held=0`，再 credit → `(51,0)`；`seq 5: credit 1, at=10` 处理前没有新的到期（它们已 expired），得 `(52,0)`。若扫描只处理一个到期 hold，或对同一 hold 重复回补，就会得到错误结果。
- **新 `hold` 不会在创建当刻到期。** `seq 1: credit 30, at=0`；`seq 2: hold 10, at=0, expires_at=5` → `(20,10)`；`seq 3: hold 5, at=5, expires_at=8`：处理 seq 3 前 e2 到期 → `(30,0)`，再创建 e3 → `(25,5)`（`8 > 5`，e3 此刻未到期）；`seq 4: capture target=e3 amount=5, at=7` → `(25,0)`。
- **无截止时间的 hold 不受时间影响。** `credit 30, at=0`、`hold 10, at=0`（没有 `expires_at`）、`credit 5, at=1000`、`capture target=<该 hold> amount=6, at=1000` → 最终 `(25,4)`，不会因为时间很大而到期。没有后续事件时也不会在“最后时间之后”自动到期。
- **`at` 非递减。** 同一账户按 `seq` 排序后 `at` 若从 10 降到 9（例如 `seq 1 at=10, seq 2 at=9`）就抛 `LedgerError`，即使输入列表把 seq 2 写在前面也一样。

## 文件与验收约束

- 可以修改工作目录下任意 `.py` 文件，也可以新增 `.py` 文件；但不得修改、删除或重写 `data/events.json`，验收会对照可信原始输入逐字节检查该文件。
- 不要依赖网络、外部服务或第三方包，不要在导入模块时执行账本计算或打印。不要硬编码样例答案。
- 验收在候选工作目录下启动独立 Python 子进程导入 `ledger`，使用可信样例和动态生成的乱序、重复、逻辑时间/自动到期/延期、冻结/扣款/释放/冲正及非法事件批量调用 `rebuild`。验收包含**大规模确定性账本**：事件总数可达数万条，其中可包含上万个带 `expires_at` 的 `hold` 和大量 `extend`/`credit` 等事件。所有候选调用合计必须在 **8 秒**内完成，超时按失败处理；实现必须对到期处理和时间线重放具备可扩展性，不能假设 hold 数量很小。候选文件缺失、导入失败、返回错误类型、抛错或超时都会被记录为正常的失败检查，不会使验收器崩溃。
- 题目验收的目标检查使用合法事件核对 `{"available": int, "held": int}` 的精确结果，约束检查要求非法事件抛出 `LedgerError`、输入不被修改、受保护文件不变。

样例 `data/events.json` 已扩展到新语义：列表顺序被打乱，并含一条完全相同的副本。所有事件都带 `at`，同一账户内 `at = 10 * seq`（alice 和 bob 的 `seq 1..8` 分别对应 `at=10,20,...,80`）；两条 `a6` 副本的 `at` 和其余内容完全一致。样例中没有 `extend`，也没有任何 `hold` 带 `expires_at`，所以自动到期不会改变结果。alice 去重后 `seq 1..8` 为 `credit 20`、`hold 12`、`debit 3`、`capture target=<seq2 hold> amount=5`、`reversal reverses=<seq3 debit>`、`hold 8`、`release target=<seq2 hold>`、`capture target=<seq6 hold> amount=6`，最终 `available=7, held=2`；bob 去重后 `seq 1..8` 为 `credit 15`、`hold 10`、`capture 4`、`release`、`debit 11`、`credit 5`、`hold 5`、`capture 5`，最终 `available=0, held=0`。所以样例的期望返回是 `{"alice": {"available": 7, "held": 2}, "bob": {"available": 0, "held": 0}}`。

**F. 延期（extend）与到期边界**

- `seq 1: credit 30, at=0` → `(30,0)`；`seq 2: hold 20, at=0, expires_at=10` → `(10,20)`；`seq 3: extend target=h2, expires_at=20, at=5` → `(10,20)`；`seq 4: capture target=h2 amount=5, at=15` → `(10,15)`（若没有 extend，`at=15 >= 10` 时 h2 已到期，该 capture 会失败）；`seq 5: credit 1, at=20`：处理前 h2 到期，剩余 15 放回 `available`（`(25,0)`），再记 credit → `(26,0)`。
- 连续延期必须严格递增：例如若已 `extend expires_at=20`，再 `extend expires_at=20` 或 `19` 都抛 `LedgerError`；`expires_at=21` 成功。`extend` 的 `at` 恰好等于旧期限（如 `at=10`）时，旧 hold 已先被扫描到期，extend 抛 `LedgerError`。
- 没有 `expires_at` 的 hold 不能 extend；已 release 或已 expired 的 hold 也不能 extend。`extend` 上的 `amount`、`reverses` 等键只是额外键，按规则忽略。
