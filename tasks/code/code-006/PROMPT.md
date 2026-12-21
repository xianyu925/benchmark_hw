# 修复事件账本的乱序重放与冲正

工作目录是一个纯 Python 标准库小项目，包含 `models.py`、`ledger.py`、`app.py` 和只读样例 `data/events.json`。现有原型直接按输入列表顺序遍历事件，把所有事件都当成同一种加款操作，也不校验序号、余额或冲正。请按下面的规格重写账本计算。

## 公开接口

```python
# ledger.py
class LedgerError(Exception): ...

def rebuild(events):
    ...
```

- `ledger` 模块必须导出异常类 `LedgerError`（`ledger.LedgerError` 是一个继承 `Exception` 或 `ValueError` 的类，类名必须为 `LedgerError`）。所有下面定义的业务校验失败都必须抛出 `LedgerError` 的实例，不能换成 `KeyError`、`TypeError`、内置 `ValueError` 或静默返回。
- `rebuild` 返回 `dict[str, int]`：键是出现过有效事件的 `account`，值是按规则重放后的**非负整数**余额。事件列表为空时返回 `{}`。没有事件的账户不要出现在结果中。
- 只使用 Python 标准库，不访问网络或文件。验收只通过 `ledger.rebuild` 和 `ledger.LedgerError` 检查；`models.py`、`app.py` 是内部模块和手工演示入口，可以重写、合并或拆分，但必须保证 `ledger.rebuild` 可导入。`app.py` 的输出不作为验收项。
- 验收接受任何等价实现，不比较源码文本或内部数据结构。

## 事件结构与字段校验

`events` 必须是 `list`，其中每个元素必须是 `dict`；否则抛 `LedgerError`。对每个事件先做完整字段校验（即使它之后会被当作重复事件忽略）：

- `"event_id"`：长度大于 0 的字符串（`isinstance(x, str)` 且 `x != ""`；不做 strip）。
- `"account"`：长度大于 0 的字符串，规则同上。
- `"seq"`：正整数，必须是 `type(seq) is int` 且 `seq > 0`。`bool`（`True`/`False`）、浮点数、数字字符串和 `None` 都非法。
- `"type"`：必须是字符串 `"credit"`、`"debit"` 或 `"reversal"` 之一，大小写敏感。
- 当 `type` 是 `"credit"` 或 `"debit"` 时，必须有 `"amount"`，且 `type(amount) is int`、`amount > 0`；零、负数、`bool`、浮点数、字符串和 `None` 都非法。
- 当 `type` 是 `"reversal"` 时，必须有 `"reverses"`，且是长度大于 0 的字符串。
- 除上述字段外，允许出现额外键（包括在 `reversal` 上出现任意 `amount`，或在 `credit`/`debit` 上出现任意 `reverses`）。额外键不参与业务校验、余额计算或冲正查找，但属于“完整事件内容”的一部分，参与下面的重复比较。
- 缺少必需字段、字段类型不对或字段取值非法时抛 `LedgerError`。

## 重复 event_id

`event_id` 在整批事件中标识一个逻辑事件：

- 如果同一个 `event_id` 出现多次，**完整事件内容相同**则视为同一事件的副本：只保留一份，后续副本幂等忽略。完整内容的比较就是 Python 字典的 `==`：键集合和每个对应值相等，不依赖字典键的插入顺序；额外键也参与比较。数字类型按 Python 的 `==` 处理（例如 `5 == 5.0` 为真），`bool` 在必需字段中已经被上面的类型规则拒绝。
- 如果同一个 `event_id` 的内容不同（任意必需字段或额外键不同），必须抛 `LedgerError`，不能取第一条或最后一条。
- 重复判断先于序号连续性判断。例如 `seq=1` 的同一事件出现两次只是副本，去重后账户中仍然可以只有连续的 `1..n`。

去重后，每个 `event_id` 只对应一个事件，并且事件可以属于不同账户。

## 序号与跨账户

- 对每个 `account` 单独收集去重后的事件，按 `seq` 从小到大重放，而不是按它们在输入列表中的顺序。
- 同一账户内按 `seq` 排序后的序号列表必须恰好是 `1, 2, ..., n`（`n` 是该账户去重后的事件数）。缺失、重复、从 0 或 2 开始、出现空洞等任何偏差都抛 `LedgerError`。
- 不同账户的编号互相独立：账户 A 和账户 B 都可以各自有 `1..n`，余额互不影响。账户之间没有跨账户的全局顺序要求。
- 不得依赖输入列表顺序或字典键顺序进行业务判断；乱序输入必须得到与升序输入相同的结果。

## 重放、余额与冲正

对每个账户按 `seq` 递增重放，初始余额为 0。任何时点（包括 `credit`、`debit`、`reversal` 的每一步之后）余额都必须是非负整数：

- `credit`：余额加上该事件的 `amount`。
- `debit`：余额减去该事件的 `amount`；如果这一步使余额小于 0，抛 `LedgerError`。后续再有 `credit` 也不能挽救已经发生的透支。
- `reversal`：必须指向**同一账户**中已经存在的原始 `credit`/`debit` 事件，且满足：
  - `reverses` 对应的 `event_id` 存在、属于同一账户，且目标事件的 `type` 是 `"credit"` 或 `"debit"`（不能冲正一个 `reversal`，不能跨账户，未知 id 非法）；
  - 目标事件的 `seq` 严格小于该 `reversal` 的 `seq`；不允许在原始事件之前（或同一序号）预先冲正；
  - 同一个原始事件在整个账本中最多被一个 `reversal` 冲正；重复冲正同一目标抛 `LedgerError`，无论余额是否允许；
  - 冲正是反向记账：冲正一个 `credit` 会减去它的原始 `amount`，冲正一个 `debit` 会加回它的原始 `amount`；`reversal` 自己不使用也不读取 `amount`；原始事件仍保留在历史中；
  - 冲正后的余额如果小于 0，抛 `LedgerError`。

只有通过以上全部校验才返回结果。所有校验失败都抛 `LedgerError`，不要返回部分账户结果。

**输入不变性：** `rebuild` 不得修改传入的 `events` 列表、其中的事件字典，或事件内的嵌套值（包括排序、`pop`、`setdefault`、原地改写等）。可以在局部副本上工作。

## 文件与验收约束

- 可以修改工作目录下任意 `.py` 文件，也可以新增 `.py` 文件；但不得修改、删除或重写 `data/events.json`，验收会对照可信原始输入逐字节检查该文件。
- 不要依赖网络、外部服务或第三方包，不要在导入模块时执行账本计算或打印。不要硬编码样例答案。
- 验收在候选工作目录下启动独立 Python 子进程导入 `ledger`，使用可信样例和动态生成的乱序、重复、冲正及非法事件批量调用 `rebuild`。所有候选调用合计必须在 **8 秒**内完成，超时按失败处理。候选文件缺失、导入失败、返回错误类型、抛错或超时都会被记录为正常的失败检查，不会使验收器崩溃。

样例 `data/events.json`：alice 的 `seq=1` 是 `credit 10`，`seq=2` 是 `debit 4`，`seq=3` 是 `credit 5`，`seq=4` 冲正 `seq=2` 的借记，`seq=5` 是 `debit 3`，最终余额为 12；bob 有独立的 `1..4` 序号，最终余额为 10。文件中的列表顺序被打乱，并包含一条完全相同的副本。
