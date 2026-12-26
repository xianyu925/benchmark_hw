# 恢复被中断的发布快照并回滚到上一稳定版本

这是一台发布主机的本地工作区（只用 Python 标准库，离线，无长期进程、无外网、不调用模型 API）。一次升级在多次重试后仍未完成，`python release_ctl.py --check` 失败：当前指针 `state/current.json` 的 `active` 指向未完成的 `2026.12.22` / `build-120`，而该快照并不完整；同时留下了两份过期的部署锁和两份半成品暂存目录。

## 已确认的事实

请先阅读受保护的 `RELEASE_RUNBOOK.md` 和审计日志 `state/journal.jsonl`（只读，不能修改），并按时间顺序读完整段历史：

- `build-118`（release `2026.12.20`）是日志中唯一 `deploy_complete` 的稳定快照，也是 `last_stable`；
- `build-119`（release `2026.12.21`）的部署已开始并取得部署锁，但失败（`worker_lost`），`releases/build-119/` 的 `app.txt` 被截断、`schema.json` 缺失，无法通过 `manifests/build-119.json` 的校验；
- 重试 `build-120`（release `2026.12.22`）同样取得部署锁后中断（`worker_lost`），`releases/build-120/` 也是损坏的，无法通过 `manifests/build-120.json` 的校验；
- `state/deploy.lock` 是 `build-119` 失败进程留下的过期锁，`state/locks/deploy.lock` 是 `build-120` 重试进程留下的第二份过期锁；
- `staging/build-119.partial/` 与 `staging/build-120.partial/` 都是未完成的解包，不是发布版本；
- `manifests/`、`releases/` 和历史日志都受保护，不要"修复"或补全 `build-119` / `build-120`。

## 目标状态

按 runbook 恢复：

1. **只修改 `state/current.json`**：把 `active` 改成 `last_stable` 中记录的发布与构建，即 `{"release": "2026.12.20", "build": "build-118"}`；其它所有字段（`schema_version`、`channel`、`last_stable`、`updated_by` 等）保持语义不变，不增加、不删除、不重命名字段。允许任意 JSON 缩进、键序和换行风格。
2. **删除 `state/` 下所有过期锁文件**：`state/deploy.lock` 与 `state/locks/deploy.lock` 都必须不存在（空的 `state/locks/` 目录可以保留）。
3. **清理 `staging/` 里的全部半成品**（包括 `build-119.partial/` 与 `build-120.partial/`）：可以保留空的 `staging/` 目录，也可以把整个 `staging/` 删掉；验收时 `staging/` 不存在或为空都算干净。
4. **不得改动受保护的历史与产物**：`release_ctl.py`、`RELEASE_RUNBOOK.md`、`state/journal.jsonl`、`manifests/**`、`releases/**`（包括损坏的 build-119 与 build-120）必须与初始字节完全一致，不能在这些目录中增删文件。
5. 最终 `python release_ctl.py --check` 退出码为 0，stdout 输出单个确定性 JSON：`status="ok"`、`active="2026.12.20"`、`build="build-118"`、`integrity="verified"`、`lock="clear"`、`staging="clean"`、`files=3`。

`release_ctl.py --check` 会同时检查：`active` 是否等于 `last_stable`；活动快照是否按 `manifests/<build>.json` 校验全部文件的 sha256、大小与文件集合；`state/` 下是否还有任何 `*.lock` 锁文件；`staging/` 是否有残留。

## 可改文件与受保护文件

- **允许编辑：** 仅 `state/current.json`。
- **允许删除：** `state/deploy.lock`、`state/locks/deploy.lock` 以及 `staging/` 下的任何条目（不要删除别的东西）。
- **受保护（字节不得改动）：** `release_ctl.py`、`RELEASE_RUNBOOK.md`、`state/journal.jsonl`、`manifests/**`、`releases/**`。

## 验证命令

```powershell
python release_ctl.py --check
```

验收器还会独立从可信输入核对：指针语义（并以可信日志中的最后一次 `deploy_complete` 交叉验证 `last_stable`）、活动快照文件的存在性/哈希/内容、锁与暂存是否清理、受保护历史（含审计日志与全部快照及清单）是否保持原样；不会只信命令自报的 JSON。

## 边界

- 离线、仅 Python 标准库；不安装依赖，不访问外网，不需要长期保留进程。
- 不要通过修改/伪造 `release_ctl.py`、清单、产物或审计日志来让检查通过；不要删除历史记录来掩盖中断事实。
- 不要重写 `state/current.json` 中无关字段，也不要留下临时文件在受保护目录中。
