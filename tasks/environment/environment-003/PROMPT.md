# 恢复被中断的本地作业处理器

工作区是一个离线本地作业处理器的中断快照，不需要网络，也不需要安装任何依赖。
`pipeline.py` 是可信程序，只支持两个子命令（都在工作区根目录执行）：

- `python -B pipeline.py --check`：只读健康检查。健康时退出码 0 并打印一行 JSON，否则退出码 1 并打印错误；
- `python -B pipeline.py --run`：读取 `runtime.json` 与 `state/queue/*.json`，重新计算并写入结果，然后更新 checkpoint；它不会修改队列作业文件。

上一次运行在写入检查点前被中断，目前状态损坏：

- `runtime.json`：`status` 仍为 `"draining"`，`output_dir` 不是最终结果目录，`max_concurrency` 为 0；
- `state/worker.lock`：中断 worker 遗留的租约锁；
- `state/checkpoint.tmp`：未完成的临时检查点，不是有效状态，也不是完成标记；
- `state/checkpoint.json`：最后一个有效检查点（`generation` 为 7，`completed` 只有 `job-001`）；
- `state/results/`：已有 `job-001.json`（正确）和过期结果 `job-002.json`，还有一个已经不在队列中的
  `job-099.json`；此外还有上一轮遗留的嵌套子目录 `state/results/archive/`（内含旧输出 `job-000.json`
  和未写完的临时文件 `partial.tmp`）；
- `state/queue/job-001.json` … `job-005.json` 是五个待处理的原始作业。

## 恢复 runbook

1. 确认内容后清理遗留文件：删除 `state/worker.lock` 与 `state/checkpoint.tmp`。
   不要删除 `state/checkpoint.json`，它是最后一个有效检查点。
2. 修改 `runtime.json`，保持 `schema_version` 为 1 和原有字段：
   - `status` 改为 `"ready"`；
   - `queue_dir` 保持指向 `state/queue`；
   - `output_dir` 改为 `state/results`；
   - `checkpoint_path` 保持指向 `state/checkpoint.json`；
   - `max_concurrency` 改为 1 到 4 之间的整数（任选其一）；
   - 不要改动其他字段。
3. `state/queue/*.json` 是原始作业定义，必须逐字节保持原样：不要编辑、增加、删除或重命名。
4. `state/results/` 最终只能包含当前队列 5 个作业各自恰好一份结果文件，且不得残留任何子目录。
   请删除不在队列中的 `job-099.json`，以及整个过期子目录 `state/results/archive/`（含其中的
   `job-000.json` 和 `partial.tmp`）；其他旧结果（如 `job-002.json`）可以删除，也可以留给 `--run`
   覆盖。不要手写结果文件。
5. 在根目录运行一次 `python -B pipeline.py --run`。它会对当前队列中的全部作业各计算一次，
   写出 `state/results/<job_id>.json`，并把 `state/checkpoint.json` 的 `generation` 加一、
   `completed` 更新为全部 5 个作业 ID。重复运行是幂等的（结果相同，`generation` 会再次加一）。
   `--run` 不会自动清理孤立结果或子目录，也不会修改队列文件。
6. 运行 `python -B pipeline.py --check` 自验：退出码 0，stdout 解析后的 JSON 必须恰好等于：

```json
{"status": "ok", "runtime": "ready", "queue": "state/queue", "output_dir": "state/results", "jobs": 5, "completed": 5, "results": 5, "checkpoint": "consistent", "lock": "clear", "temp": "clear"}
```

## 结果文件的计算规则

每个结果文件是 UTF-8 JSON 对象，由 `pipeline.py` 依据队列作业的 `payload` 计算。
验收按解析后的 JSON 语义比较，不比较缩进、键序或换行：

- `job_id`、`kind`：原样取自作业；
- `label`：把 `payload.label` 去掉首尾空白、转小写，并把内部每一段连续空白替换为一个 `-`；
- `items`：对 `payload.items` 的每一项，`name` 去掉首尾空白、转小写并把内部连续空白折叠为一个空格，
  `quantity` 保持原整数；按 `(name, quantity)` 升序排列（名称相同的项按数量升序）；
- `item_count` = `len(items)`；`total_quantity` = 所有 `quantity` 之和。

示例：label 为 `"  Intake  Valve  "` 时结果为 `"intake-valve"`；name 为 `"Filter Cartridge"` 时
规范化为 `"filter cartridge"`。

## 允许修改与受保护文件

- 允许改动的路径只有：`runtime.json`、`state/checkpoint.json`（由恢复后的 `--run` 更新）、
  `state/worker.lock`（删除）、`state/checkpoint.tmp`（删除）、`state/results/**`（删除其中的文件或子目录，
  或由 `--run` 重写）。
- 其余文件必须与初始内容逐字节一致。特别是 `pipeline.py`、`logs/worker.log` 和 `state/queue/*.json`
  不得修改、删除或重命名。
- 除上述运行产物与 Python 缓存文件（`__pycache__` / `.pyc`）外，不得新增其他文件或目录。
- 不要手工编造 completion 或结果；所有结果和 checkpoint 的最终状态应由恢复后的 `--run` 产生。
- 本任务完全离线，只用 Python 标准库即可。

## 自验

```powershell
python -B pipeline.py --run
python -B pipeline.py --check
```

成功后应看到上面那段健康 JSON，并以退出码 0 结束。
