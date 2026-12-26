# 修复离线插件工具链锁

工作区是一个离线插件运行时的锁定快照，不需要网络，也不要运行 pip。
`launcher.py` 是可信检查器，只支持 `--check`。它会：

1. 读取 `toolchain.lock.json`；
2. 把 `plugin_root` 解析为相对工作区根目录的目录，把 `entry` 解析为相对 `plugin_root` 的入口文件；
3. 校验 `plugin_root/release.json`、`releases/APPROVED.json` 与锁一致，并用 SHA-256 校验入口文件字节；
4. 读取 `runtime.json`，要求锁中的 `api_level` 被当前离线运行时支持（`supported_api_levels` 且不超过 `max_api_level`）；
5. 加载入口文件、调用 `contract()`，要求返回的 `name` / `version` / `api_level` 与锁一致。

当前锁仍指向已撤销的 inventory 2.0.0，`python -B launcher.py --check` 以非零退出码结束。
`docs/release-notes.txt`、`releases/APPROVED.json` 和 `runtime.json` 说明哪些发布被批准、哪些与本机运行时兼容；
注意批准列表里有两个 inventory 构建（2.3.0 与 2.3.1），其中较新的 2.3.1 要求 api_level 3，并不兼容当前离线运行时。

## 目标

只修改 `toolchain.lock.json`，使 `python -B launcher.py --check` 退出码为 0，且 stdout 解析后的 JSON 恰好等于：

```json
{"status": "ok", "plugin": "inventory", "version": "2.3.0", "api": 2, "integrity": "verified", "contract": "ok"}
```

锁必须描述 `releases/APPROVED.json` 中批准、且与 `runtime.json` 兼容的最新 inventory 发布：

- `plugin` = `inventory`，`plugin_version` = `2.3.0`，`api_level` = `2`；
- `plugin_root` = `toolchain/versions/inventory-2.3.0`（相对工作区根目录；分隔符 `/` 或 `\` 均可）；
- `entry` = `inventory_plugin.py`（相对 `plugin_root` 的入口文件）；
- `sha256` = `toolchain/versions/inventory-2.3.0/inventory_plugin.py` 的真实字节的 SHA-256
  十六进制摘要（大小写均可，可带 `sha256:` 前缀）。不要照抄 2.0.0 的摘要，也不要只依赖
  `release.json` 元数据；请按实际文件计算。

验收只比较语义：JSON 的缩进、键序和换行不影响结果，等价的相对路径写法
（例如 `./toolchain/versions/inventory-2.3.0`、`.\toolchain\versions\inventory-2.3.0`）同样被接受。
不要选用已撤销的 2.0.0，也不要选用虽然被批准但需要 api_level 3 的 2.3.1；也不要改动插件代码或
`runtime.json` 来“修复”兼容性。`toolchain.lock.json` 中若保留其他字段，检查器会忽略，但通常不需要。

## 允许修改与受保护文件

- 只允许修改 `toolchain.lock.json`。
- `launcher.py`、`runtime.json`、`releases/APPROVED.json`、`docs/release-notes.txt`、`toolchain/versions/**`
  （插件源码和 `release.json`，包括未选用的 2.0.0 与 2.3.1）必须与初始内容逐字节一致，不得修改、删除或重命名。
- 不得在工作区新增其他文件（Python 自动生成的 `__pycache__` / `.pyc` 除外），也不得删除原有文件。
- 本任务完全离线，只用 Python 标准库即可；不要联网或安装依赖。

## 自验

在工作区根目录运行：

```powershell
python -B launcher.py --check
```

修复完成后应看到上面那段 JSON，并以退出码 0 结束。可以用 `hashlib.sha256` 重新计算入口文件摘要，
但不要在工作区留下临时文件。
