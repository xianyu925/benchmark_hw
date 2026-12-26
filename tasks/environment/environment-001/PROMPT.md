# 恢复分层配置的目录索引服务

工作区是一个离线目录索引服务的配置快照，不需要网络，也不需要安装任何依赖。
`indexer.py` 是可信的只读检查器，只支持 `--check`。它按下面的顺序把配置合并为**有效设置**（后一层覆盖前一层的同名设置）：

1. `config/defaults.json`
2. `config/profiles/<profile>.json`，`profile` 取自 `config/active.json` 的 `profile` 字段
3. `config/active.json` 的 `overrides` 对象（可省略，省略等价于 `{}`）

`config/active.json` 必须是 JSON 对象，顶层只允许 `profile` 和 `overrides` 两个键。
合并后的设置按 `config/schema.json` 校验类型与取值范围；检查器还要求读路径开启
（`read_enabled=true`）、审计开启（`audit_enabled=true`）、分页大小合法，并加载
`data_file` 指向的 JSON 记录数组（每条记录有唯一正整数 `id` 和非空 `name`）。
`data_file` 必须是工作区内的相对路径。

当前快照有两层损坏，`python -B indexer.py --check` 以非零退出码结束：

- `config/active.json` 仍在 `dev` profile 上，并用旧版 `overrides` 把数据文件、路由、审计和分页钉在旧值；
- `config/profiles/release.json` 本身也残留了上一次发布之前的过期值，即使切到 `release` profile
  也不会得到发布要求的目标设置。

`logs/startup.log` 保留了上一次启动的日志，可作为诊断线索。

## 目标

修复 `config/active.json` 与 `config/profiles/release.json` 两个文件，使
`python -B indexer.py --check` 退出码为 0，且 stdout 解析后的 JSON 恰好等于：

```json
{"status": "ok", "service": "catalog-index", "profile": "release", "data_file": "data/catalog_v2.json", "records": 6, "route": "/v1/items", "read_enabled": true, "audit_enabled": true, "page_size": 50}
```

也就是：

- `config/active.json` 必须选择 `profile=release`，并且不再用旧 `overrides` 覆盖发布设置
  （`overrides` 省略、写成 `{}`，或显式写出与修复后的 release profile 相同的值，都被接受）；
- `config/profiles/release.json` 必须被修复为发布目标层：数据文件 `data/catalog_v2.json`
  （6 条记录）、路由前缀 `/v1`（输出中的 route 为 `/v1/items`）、`audit_enabled=true`、`page_size=50`。
  release profile 中可以省略继承自默认值的键，但只要出现就必须是合法设置；它与
  `config/defaults.json` 合并后必须单独得到目标有效设置（`service=catalog-index`、
  `read_enabled=true` 同样来自默认值或显式同值）。

验收只比较语义，不比较表面格式：JSON 的缩进、键序和换行不影响结果；`data_file` 可写成等价的相对路径
（例如 `./data/catalog_v2.json`，分隔符 `/` 或 `\` 均可），输出中的 `data_file` 会规范化为
`data/catalog_v2.json`。`profile` 必须解析为 `release`。

## 允许修改与受保护文件

- 只允许修改 `config/active.json` 和 `config/profiles/release.json`。
- `indexer.py`、`config/defaults.json`、`config/schema.json`、`config/profiles/dev.json`、`data/*.json`、`logs/startup.log`
  必须与初始内容逐字节一致，不得修改、删除或重命名。
- 不得在工作区中新增其他文件（Python 自动生成的 `__pycache__` / `.pyc` 除外），也不得删除原有文件。
- 不需要长期运行服务；不要安装或调用任何外部依赖。

## 自验

在工作区根目录运行：

```powershell
python -B indexer.py --check
```

修复完成后应看到上面那段 JSON，并以退出码 0 结束。
