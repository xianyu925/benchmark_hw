# SQLite 多账户转账、资金冻结扣款与并发结算

你是支付账务系统的数据库工程师。工作目录中的 `ledger.sqlite` 是只读种子账本，请新建可在任意账本副本上调用的 Python 模块 `ledger.py`，实现入账、出账、转账、资金冻结/释放/扣款、冲正、幂等和并发串行语义。只使用 Python 3.11+ 标准库。

## 种子数据库

- `accounts(account_id TEXT PRIMARY KEY, balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0), held_cents INTEGER NOT NULL DEFAULT 0 CHECK(held_cents >= 0 AND held_cents <= balance_cents), version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0))`
- `journal(event_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('deposit','withdraw','transfer','hold','release','capture','reversal')), account_id TEXT, from_account TEXT, to_account TEXT, amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), occurred_at TEXT NOT NULL, reverses TEXT)`；`reverses` 的非空值有唯一索引，一条目标事件至多被引用一次。

账户的**可用余额**定义为 `balance_cents - held_cents`。`journal` 保存全部已生效事件；种子里已包含一笔被冲正的历史存款（`E-SEED-2` 被 `E-SEED-REV` 冲正）。不要修改表结构或种子数据。

## 必须实现的接口

`ledger.py` 必须导出：

```python
apply_batch(db_path, events) -> dict
```

- `db_path`：SQLite 数据库文件路径，可能是 `str` 或 `pathlib.Path`。
- `events`：事件字典组成的 `list`；函数不得修改传入的列表、字典或其值。
- 返回严格形如 `{"applied": 整数, "skipped": 整数}` 的字典：`applied` 是本次新入账事件数，`skipped` 是命中幂等而跳过的事件数。

## 事件格式与规范化

每个事件必须有 `event_id`（非空字符串）、`kind`、`amount_cents`（类型必须为 `int` 的正整数，不接受布尔值/浮点/字符串）和带 `Z` 或明确时区偏移的有效 ISO 8601 `occurred_at`；入库时统一转成 UTC 的 `YYYY-MM-DDTHH:MM:SSZ`。额外字段忽略。

- `deposit` / `withdraw` / `hold`：必须有非空字符串 `account_id`；`from_account`、`to_account`、`reverses` 存为 `NULL`。
- `transfer`：必须有非空且不同的 `from_account`、`to_account`；`account_id`、`reverses` 存为 `NULL`。
- `release`：必须有 `account_id` 与 `reverses`（被释放的 `hold` 事件 ID）；`from_account`、`to_account` 存为 `NULL`。
- `capture`：必须有 `account_id`（被冻结的付款账户）、非空且不同于 `account_id` 的 `to_account`（收款账户）与 `reverses`（被扣款的 `hold` 事件 ID）；`from_account` 存为 `NULL`。
- `reversal`：必须有 `reverses`（原事件 ID）；`account_id`、`from_account`、`to_account` 存为 `NULL`；`amount_cents` 必须等于原事件金额。

`journal` 的列 `(event_id,kind,account_id,from_account,to_account,amount_cents,occurred_at,reverses)` 必须保存上述规范化事件。任何字段缺失/类型错误、未知账户、同账户转账、非法时间、非法金额、`events` 不是 list 或元素不是 dict 都必须抛 `ValueError`（允许子类），且不得留下部分写入。

## 幂等、余额、冻结与冲正语义

1. **按列表顺序处理；整批单事务。** 任一事件失败（含后续事件余额/可用余额不足）必须回滚整批，数据库保持调用前完全一致，并抛 `ValueError`。成功时一次提交。
2. **持久幂等键为 `event_id`。** 同一事件按规范化八元组比较：与 `journal` 已有内容完全相同则跳过（`skipped += 1`，不改余额/冻结/版本）；内容不同则冲突并抛 `ValueError` 回滚整批。同一批内重复同一 `event_id` 同样处理。
3. `deposit` 增加该账户 `balance_cents`。`withdraw` 减少 `balance_cents`，但必须有足够**可用余额**（`balance_cents - held_cents >= amount_cents`）。`transfer` 从 `from_account` 转出并给 `to_account` 增加余额，转出账户必须有足够可用余额。
4. `hold` 冻结该账户 `amount_cents`：`balance_cents` 不变，`held_cents` 增加，要求此前可用余额足够。`release` 只能作用于此前成功生效、尚未被任何 `release`/`capture`/`reversal` 引用的 `hold` 事件，且须账户和金额一致；它使 `held_cents` 减少该金额，不改变 `balance_cents`。`capture` 同样作用于这样的 `hold`，账户、收款账户、金额和 `to_account != account_id` 都必须合法；它使该付款账户的 `held_cents` 与 `balance_cents` **同时减少**该金额，并把同额增加到收款账户的 `balance_cents`。一个 `hold` 只能被释放或扣款一次；释放/扣款操作本身不能撤销。
5. **冲正**只允许作用于同一账本中先前已成功生效、`kind` 为 `deposit`/`withdraw`/`transfer`、尚未被任何冲正引用的原事件，且金额必须与原事件一致：
   - 原事件是 `deposit`：从原 `account_id` 再扣掉该金额，要求当前**可用余额**足够；
   - 原事件是 `withdraw`：向原 `account_id` 退回该金额（增加 `balance_cents`）；
   - 原事件是 `transfer`：从原 `to_account` 转回原 `from_account` 该金额，转出方须有足够**可用余额**。
   缺失目标、目标在批尾才出现、目标是冲正/冻结/释放/扣款、目标已被引用或金额不符都必须失败并回滚整批。原事件可以是种子账本中的事件或本批中较早成功应用的事件。同一批内先冲正再重复提交同一冲正事件时，重复项按幂等跳过。
6. **版本：** 每个新生效事件使每一张实际发生 `balance_cents` 或 `held_cents` 变化的账户 `version` 恰好加 1（`transfer`、冲正原转账、`capture` 使两张不同账户各加 1；其他事件只加相关账户一次）；幂等跳过不改变版本。
7. 多个线程/进程可能同时对同一数据库文件调用 `apply_batch`。必须用 SQLite 写事务/锁串行化：同一新事件并发提交恰好入账一次，其余等待后按幂等跳过，不能重复记账、丢更新或返回锁错误。

## 交付与验收

只提交 `ledger.py`。验收器会在种子账本临时副本上导入并调用公开函数，核对返回值、余额、冻结额、版本、规范化 `journal`、混合成功路径（含冻结/释放/扣款）、持久与批内幂等、冲突、全部无效场景的整批回滚、已有冲正目标、四进程并发转账以及 `ledger.sqlite` 种子不被修改。
