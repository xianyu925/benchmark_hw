# SQLite 冷热事件归档、级联搬迁与只读保全

你是数据平台工程师。工作目录中的 `archive.sqlite` 是可操作的工作副本。请编写并实际执行 `archive.sql`：把截至 **2026-01-01T00:00:00Z 之前（不含该时刻）** 发生的冷事件及其备注搬入归档表，保留热数据、记录批次统计，并让归档表不可再被修改。

## 原始库

- `events(event_id INTEGER PRIMARY KEY, customer_id TEXT NOT NULL, occurred_at TEXT NOT NULL, kind TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0))`。`occurred_at` 是带 `Z` 或时区偏移的 ISO 8601 时间，必须按**绝对时刻**与截止时刻比较，不能直接比较字符串日期。
- `event_notes(note_id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES events(event_id), author TEXT NOT NULL, body TEXT NOT NULL)`。
- `archive_batches(batch_id TEXT PRIMARY KEY, cutoff TEXT NOT NULL, archived_events INTEGER NOT NULL, archived_notes INTEGER NOT NULL, archived_amount_cents INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)`，初始为空。

## 归档要求

1. 新表 `events_archive` 必须与 `events` 有相同的列名、类型、主键、非空和金额约束，并保留被归档事件的原始值（含原 `event_id` 与原始时间字符串）。新表 `event_notes_archive` 必须与 `event_notes` 有相同的列名、类型和主键，但其 `event_id` 外键必须引用 `events_archive(event_id)`。
2. 冷事件定义：`occurred_at` 的 UTC 绝对时刻严格早于 `cutoff = '2026-01-01T00:00:00Z'`。恰好等于截止时刻或晚于它的留在热表。
3. 把所有冷事件原样复制到 `events_archive`；把所有属于冷事件的备注原样复制到 `event_notes_archive`。随后从热表 `event_notes` 和 `events` 中删除这些已归档记录，保留其余热数据不变。不得丢失或重复任何事件/备注。
4. 向 `archive_batches` 插入恰好一条批次记录：`batch_id='2026Q1'`、`cutoff='2026-01-01T00:00:00Z'`、`archived_events` 为归档事件数、`archived_notes` 为归档备注数、`archived_amount_cents` 为归档事件 `amount_cents` 之和；`created_at` 使用表默认值。
5. 归档完成后，`events_archive` 与 `event_notes_archive` 都必须**只读**：数据库必须拒绝任何对这两张归档表的 INSERT、UPDATE、DELETE（通过触发器或等效机制抛出 SQLite 错误）。热表不被只读触发器阻塞。

## 交付物

- 工作副本 `archive.sqlite` 已实际完成归档；
- `archive.sql` 可在全新原始库上一次执行成功并完成全部结构、数据、批次记录与只读触发器；
- `report.json`：对象，严格含 `batch_id`、`cutoff`（字符串）、`archived_events`、`archived_notes`、`archived_amount_cents`、`remaining_events`、`remaining_notes`（均为整数），数值与迁移后的数据库一致。

验收器会检查工作副本、在原始库新副本上重放脚本、核对归档/热数据行集合与批次统计，并实际尝试修改归档表验证只读性。
