# SQLite 原子批量入账、持久幂等与并发串行

你是支付账务系统的数据库工程师。工作目录中的 `ledger.sqlite` 是只读种子账本（不得修改），请新建可在任意账本副本上调用的 Python 模块 `ledger.py`，实现持久化、原子且幂等的批量入账。只使用 Python 3.11+ 标准库。

## 种子数据库

- `accounts(account_id TEXT PRIMARY KEY, balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0))`
- `postings(event_id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(account_id), kind TEXT NOT NULL CHECK(kind IN ('credit','debit')), amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), occurred_at TEXT NOT NULL)`

`accounts` 保存当前余额，`postings` 保存已入账事件。已有数据保证合法；数据库开启 `PRAGMA foreign_keys=ON`。不要改动表结构或预置已有余额/流水。

## 必须实现的接口

`ledger.py` 必须导出函数：

```python
apply_batch(db_path, events) -> dict
```

- `db_path`：SQLite 数据库文件路径，可能是 `str` 或 `pathlib.Path`。调用方会传入工作副本的路径。
- `events`：事件对象组成的 `list`，每个事件是 `dict`。函数不得修改传入列表、事件字典或其值。
- 返回严格形如 `{"applied": 整数, "skipped": 整数}` 的字典。`applied` 是本次新入账事件数，`skipped` 是因幂等已存在而跳过的事件数。

## 事件格式与规范化

每个事件必须包含：

- `event_id`：非空字符串，账本内唯一幂等键。
- `account_id`：非空字符串，且必须存在于 `accounts`。
- `kind`：`"credit"`（入账，增加余额）或 `"debit"`（出账，减少余额）。
- `amount_cents`：正整数，类型必须是 `int`，不接受 `bool`、`float` 或字符串。
- `occurred_at`：带 `Z` 或明确时区偏移的有效 ISO 8601 时间字符串。入库前必须换算为 UTC 的 `YYYY-MM-DDTHH:MM:SSZ` 规范形式。

额外字段允许存在但忽略。任何字段缺失、类型错误、未知账户、非法时间、金额非正、`events` 不是 list 或元素不是 dict，都必须抛出 `ValueError`（允许其子类），且不得留下任何部分写入。

## 原子、幂等与顺序

1. 按 `events` 列表顺序依次处理。所有新事件与余额更新必须在**同一个事务**中提交；任何一条失败（包括后续事件透支）都必须回滚整批，数据库保持调用前完全一致，并抛出 `ValueError`。
2. 每个 `event_id` 以规范化后的五个字段 `(event_id, account_id, kind, amount_cents, occurred_at)` 作为事件内容。若该 `event_id` 已在 `postings` 中：内容相同则整条跳过、不计入 `applied`、不改变余额、加入 `skipped`；内容有任何不同则视为冲突，抛 `ValueError` 并回滚整批。
3. 同一批内重复出现同一 `event_id` 也按第 2 条处理：相同则第二次算 `skipped`，不同则整批失败回滚。
4. 新 `credit` 将账户余额增加 `amount_cents`；新 `debit` 将余额减少 `amount_cents`。处理到 debit 时若当前余额小于金额，必须抛 `ValueError` 并回滚整批（后面即使有 credit 也不能先借后还）。
5. 多个线程或进程可能同时对同一数据库文件调用 `apply_batch`。实现必须用 SQLite 事务/锁把写操作串行化：同一条新事件并发提交时恰好入账一次，其余调用等待后按幂等跳过，不能重复记账、丢更新或留下半成品，也不应因正常竞争向调用方抛数据库锁错误。

## 交付与验收

只提交 `ledger.py`。验收器会在多个种子账本的临时副本上导入模块并调用公开函数，核对返回值、余额、流水规范化、失败回滚、冲突、顺序透支与并发重放；也会检查 `ledger.sqlite` 原始种子未被修改。
