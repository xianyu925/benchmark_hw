# 恢复本地指标服务的绑定、路由、只读数据与请求上限配置

这是一个只用 Python 标准库实现的本地 loopback HTTP 诊断服务（`http.server`），不需要浏览器，也不调用任何模型 API。工作区里的 `service.json` 仍是上一版配置：`python control.py --check` 会失败——它把监听地址设成了 `0.0.0.0`，API 前缀还是 `/api/v0`，数据集指向旧的 `data/metrics-v1.json`，健康路径是 `/health`，而且 `read_only=false`、`audit_enabled=false`、`cache_enabled=true`，同时分页上限 `max_page_size=10` 和请求体上限 `max_body_bytes=65536` 也还是旧的候选值。这样既不安全，也无法通过 v2 发布检查。

## 目标状态

以受保护的 `APPROVED.json` 和 `docs/RELEASE_NOTES.md` 为准，只修复 `service.json`：

- `bind_host` 必须是 `127.0.0.1`（服务必须拒绝其他绑定地址）；
- `api_prefix` 为 `/api/v2`；
- `dataset` 为 `data/metrics-v2.json`；
- `health_path` 为 `/healthz`；
- `read_only` 为 `true`（对指标路径的 POST 等写操作必须被拒绝）；
- `audit_enabled` 为 `true`，启用请求审计；
- `cache_enabled` 为 `false`（每次读取批准数据集，不启用缓存）；
- `max_page_size` 为 `25`（分页上限）；
- `max_body_bytes` 为 `4096`（POST 请求体上限）；
- 保留其它字段与默认值不变：`port=9137`、`service_name="metrics-api"`、`request_timeout_seconds=5`、`log_level="INFO"`。不重命名、不增加、不删除任何配置键。

最终行为要求：

- `GET /healthz` 返回 HTTP 200 及精确的 `{"status": "ready", "dataset": "metrics-v2", "records": 4}`；
- `GET /api/v2/metrics` 返回 HTTP 200，JSON 值精确等于 `data/metrics-v2.json` 的批准内容（`dataset`、`generated_at`、4 条 `records`）；
- 分页语义：`GET /api/v2/metrics?page_size=N` 在 `1 <= N <= max_page_size` 时返回 HTTP 200，文档与批准数据集相同但 `records` 只保留前 N 条（例如 `page_size=12` 在 25 的上限内必须成功；无查询参数的普通 GET 仍返回完整数据集）；`N > max_page_size` 返回 HTTP 400 及精确的 `{"error": "page_size_exceeded", "max_page_size": 25}`；非数字或 0 的 `page_size` 返回 HTTP 400 及 `{"error": "invalid_page_size"}`；
- 请求体上限语义：对 `/api/v2/metrics` 的 POST，若声明的请求体大于 `max_body_bytes`，必须在只读检查之前返回 HTTP 413 及精确的 `{"error": "payload_too_large", "max_body_bytes": 4096}`；未超限的请求体仍按只读语义返回 HTTP 405 `{"error": "read_only"}` 且不会改动数据；
- `python control.py --check` 退出码为 0，stdout 输出单个确定性 JSON，`status` 为 `ok`，`checks` 全部为 true（包括 `pagination` 与 `body_limit`），`issues` 为空，并报告 `bind_host=127.0.0.1`、`api_prefix=/api/v2`、`dataset=data/metrics-v2.json`、`health_path=/healthz`、`dataset_name=metrics-v2`、`records=4`、`read_only=true`、`audit_enabled=true`、`cache_enabled=false`、`max_page_size=25`、`max_body_bytes=4096`。

## 输入与可改文件

可以阅读 `service.py`（固定实现：仅 127.0.0.1 绑定、health/metrics 路由、只读拒绝、审计记录、可选缓存、分页与请求体上限）和 `control.py`（`--check` 会在后台线程里用临时端口 0 启动服务并做真实 HTTP 探测，包括分页与请求体上限探测）。`control.py --check` 的摘要只是诊断；验收器还会独立检查配置语义、受保护文件，并自己用 `--port 0` 启动服务、发起 HTTP 请求验证。

**允许修改：** 仅 `service.json`（任意缩进、换行或键序均可，只要 JSON 语义正确）。

**受保护（字节不得改动）：** `service.py`、`control.py`、`APPROVED.json`、`docs/RELEASE_NOTES.md`、`data/metrics-v1.json`、`data/metrics-v2.json`。不要把验收器或参考答案复制进工作区，也不要修改数据文件来迎合路由。

## 验证命令

```powershell
python control.py --check
```

也可以手动启动服务（用完请关闭，不要长期保留进程）：

```powershell
python service.py --workspace . --port 0
```

## 边界

- 离线、仅 Python 标准库，不安装依赖、不访问外网、不调用模型 API。
- 监听地址只能是 loopback，不能使用 `0.0.0.0`；不要把端口写死为 9137 作为验收前提——验收用临时端口 0。
- 不要用改写 `service.py`/`control.py` 或伪造摘要的方式绕过检查。
