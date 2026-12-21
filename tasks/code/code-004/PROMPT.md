# 修复 Webhook 签名校验与防重放

工作目录是一个自包含的本地 webhook 接收端校验库（只用 Python 标准库）：

- `signing.py`：HMAC-SHA256 签名相关辅助
- `replay.py`：时间戳新鲜度与 nonce 缓存辅助
- `webhooks.py`：对外校验函数
- `app.py`：用 `sample_webhooks.json` 中的样例打印结果
- `sample_webhooks.json`：公开样例（只读，不得修改）

当前实现在字节编码、头大小写、签名格式、时间窗边界、未来时间、nonce 记录顺序、常量时间比较等方面存在跨模块缺陷。请修复源代码，使下列规格全部成立。

## 公开接口与允许的修改

- 验收只依赖 `from webhooks import verify` 与调用：

  ```python
  verify(headers, raw_body, secret, now, nonces, tolerance=300) -> bool
  ```

- 返回值必须是真正的 `bool`（`True` / `False`），不是 1/0 或字符串。
- 对任何不符合下面要求的输入，`verify` 必须返回 `False`，**不得抛出异常**（包括类型错误、缺键、格式错误、非法十六进制等）。验收会把候选异常记为失败。
- 可以修改工作目录内任意 `.py` 文件，也可以新增 `.py` 辅助模块（或包）。**不要修改 `sample_webhooks.json`**，也不要改动工作目录之外的文件。不要联网，不要安装第三方依赖，只使用 Python 3.11 标准库。
- `python app.py` 会用工作目录的 `sample_webhooks.json` 打印每个样例的 expected / actual，仅用于自测；验收会直接导入 `webhooks` 并在隔离的子进程中用隐藏用例调用 `verify`，全部用例须在 10 秒内返回。无需保持 `app.py` 的输出格式，但不要依赖它的执行结果。
- **常量时间比较**：必须用 `hmac.compare_digest`（或等价的 `secrets.compare_digest`）比较摘要，不得用 `==` 比较摘要。验收会在工作目录的 `.py` 源码中静态检查是否出现 `compare_digest`。
- `verify` 不得修改传入的 `headers`、`raw_body`、`secret`；`nonces` 只有在请求被接受时才允许修改（见下）。

## 参数与基本类型要求

| 参数 | 要求 | 不满足时 |
|---|---|---|
| `headers` | `dict`（键为 str，取值任意） | 返回 `False` |
| `raw_body` | `bytes` 或 `bytearray`（原始字节，不解析、不解码） | 返回 `False` |
| `secret` | **非空**的 `bytes` 或 `bytearray` | 返回 `False` |
| `now` | `int`（不能是 `bool`），Unix 秒 | 返回 `False` |
| `nonces` | `dict`（可变重放缓存，键为 str，值为接受时的 `now`） | 返回 `False` |
| `tolerance` | 非负 `int`（不能是 `bool`），默认 `300` | 返回 `False` |

- `secret` 为 `str`、`None`、`int` 或空 `b""` 都必须返回 `False`。
- `raw_body` 为 `str`、`None` 等必须返回 `False`；`bytearray` 必须可用且按字节内容参与签名。
- HMAC 的 key 是 `bytes(secret)`；`secret`/`raw_body` 为 `bytearray` 时按其字节内容处理。

## 请求头（大小写不敏感）

`headers` 中以下三个头参与校验，名字不区分大小写（`X-Signature`、`x-signature`、`X-SIGNATURE` 等价），其它头忽略：

- `X-Signature`：签名头。
- `X-Timestamp`：时间戳头。
- `X-Nonce`：防重放随机串。

任一所需头缺失，或其值不是 `str`，返回 `False`。头名重复（仅大小写不同）不在验收输入范围内。

### X-Signature 格式

- 值必须严格匹配正则 `\Av1=([0-9a-fA-F]{64})\Z`：小写前缀 `v1=`，之后恰好 64 个十六进制字符（大小写均可），除此之外没有任何字符。
- 因此 `v1=` 后为空、长度不是 64、含非十六进制字符、含空格/换行/前导或尾随空白、使用 `V1=` 或 `v0=`、缺少前缀、带逗号的多个段（如 `v1=<hex>,v1=<hex>` 或 `v1=<hex>,v2=...`）全部返回 `False`。
- 合法时，把提供方十六进制转小写，与本地计算的 64 位小写十六进制摘要用 `hmac.compare_digest` 常量时间比较；不相等返回 `False`。

### X-Timestamp 格式与签名原文

- 值必须是非空、仅由 ASCII 数字 `0-9` 组成的字符串（正则 `\A[0-9]+\Z`）。
- 拒绝：`+`/`-` 号、前后空白、小数点或小数部分、指数形式、下划线、字母、非 ASCII 数字（如阿拉伯-印度数字），以及非 `str` 的值（包括 `int`、`bool`、`None`）。
- 允许前导零：例如 `"001704000000"` 表示 1704000000。解析为整数秒 `ts = int(text)`。
- **签名原文是头部里的原始数字文本，不是重新格式化后的整数**：取 `X-Timestamp` 头的原始字符串，按 ASCII 编码为字节，后面依次拼接单个 `b"."` 和 `raw_body` 的原始字节。即

  ```python
  signed = ts_text.encode("ascii") + b"." + bytes(raw_body)
  expected_hex = hmac.new(bytes(secret), signed, hashlib.sha256).hexdigest()
  ```

  不得解析或重序列化 JSON，不得改变 `raw_body` 的编码或换行，不得把时间戳先 `int` 再 `str()` 归一化。
- 签名通过后仍须检查新鲜度。

### 新鲜度时间窗

- 令 `ts = int(X-Timestamp 文本)`。要求 `abs(now - ts) <= tolerance`，**恰好等于边界也接受**。
- 默认 `tolerance=300`：`ts == now - 300` 与 `ts == now + 300` 都接受；`ts == now - 301` 或 `ts == now + 301` 拒绝（无论签名是否正确）。
- 未来时间同样受 `tolerance` 限制：超过 `now + tolerance` 的时间戳拒绝。
- `tolerance` 可显式传入（包括 `0`）：`tolerance=10` 时 `±10` 接受、`±11` 拒绝；`tolerance=0` 时只有 `ts == now` 接受。

### X-Nonce

- 必须存在、是 `str`，且 `nonce.strip() != ""`（至少含一个非空白字符）。空串 `""` 和纯空白（空格、制表符、换行）返回 `False`。
- 非空即有效，包括 `"0"`；存入缓存的是**原样字符串**，不 strip：`"  abc  "` 与 `"abc"` 是两个不同的 nonce。
- 非 `str` 值（如 `int`、`None`）返回 `False`。

## 防重放与 `nonces` 状态

`nonces` 是调用方传入的可变 dict：`{nonce 字符串: 接受该请求时的 now}`。每次调用对状态的影响必须精确如下：

1. 先完成所有校验（类型、头、时间戳格式、新鲜度、签名格式、签名常量时间比较、nonce 有效性）。
2. 若以上任一校验失败：立即返回 `False`，**`nonces` 必须保持原样**（不新增、不删除、不改值）。包括：签名错误、时间戳过期/未来、缺 nonce、空白 nonce、replay 被拒。
3. 校验全部通过后，检查该 `nonce` 是否已在 `nonces` 中且仍"活跃"：条目活跃当且仅当 `now - nonces[nonce] <= 2 * tolerance`（即使存储时间在 `now` 之后也算活跃）。若活跃则是重放，返回 `False`，`nonces` 保持原样。
4. 否则请求被接受：
   - 先从 `nonces` 中删除所有满足 `now - 存储值 > 2 * tolerance` 的过期条目（**严格大于**才算过期：`now - stored == 2 * tolerance` 仍活跃、仍会拦截重放）；
   - 再写入 `nonces[nonce] = now`；返回 `True`。
   过期条目只有在请求被接受时才会被清理；被拒绝的请求不得清理它们。已过期 nonce 在后续合法请求中可以再次使用。
5. 多个不同 nonce 可以并存，互不阻塞；已有其它 nonce 不影响新 nonce 被接受。

**只有被接受的请求才修改 `nonces`**；被拒绝的请求（含重放）一律不修改它。

## 验收说明

- 验收用可信代码动态生成合法签名并计算期望，覆盖：正确签名 / 篡改 body / 篡改时间戳 / 错误 secret / 缺头 / 头大小写 / 前缀与多段 / 非十六进制 / `bytes` 与 `bytearray` / 边界 `±tolerance` 与 `±(tolerance+1)` / 重放 / 被拒绝请求不消耗 nonce / 多个 nonce 并存 / secret 与 body 类型 / 非法的 `now`、`tolerance`、`nonces` / 过期清理边界 / 原样 nonce 等。
- 每组隐藏用例分别产出 goal / constraint 检查；另有对 `sample_webhooks.json` 未被改动、返回值为 `bool`、源码含 `compare_digest` 的约束检查。隐藏用例比公开样例多得多。

## 示例

```python
import hashlib, hmac

ts_text = "1704000000"
raw = b'{"event":"order.created","id":"evt_1001"}'
hex_digest = hmac.new(b"whsec_demo_key", ts_text.encode("ascii") + b"." + raw, hashlib.sha256).hexdigest()
headers = {"X-Timestamp": ts_text, "X-Signature": "v1=" + hex_digest, "X-Nonce": "nonce-1"}
nonces = {}
verify(headers, raw, b"whsec_demo_key", 1704000000, nonces) is True   # 接受
verify(headers, raw, b"whsec_demo_key", 1704000000, nonces) is False  # 同一 nonce 重放
```
