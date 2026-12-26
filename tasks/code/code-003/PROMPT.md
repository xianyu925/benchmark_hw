# 修复多规则访问策略判定器

工作目录是一个自包含的 RBAC/ABAC 访问策略引擎（只用 Python 标准库）：

- `policy.py`：策略常量与规则访问辅助
- `matcher.py`：主体 / 动作 / 资源与条件匹配
- `evaluator.py`：对外决定函数
- `app.py`：用 `public_cases.json` 中的样例打印判定结果
- `public_cases.json`：公开样例（只读，不得修改）

当前实现在规则优先级、禁用规则、主体组、通配符、条件组合、缺键处理和默认结果等方面存在跨模块缺陷。请修复源代码，使下列规格全部成立。

## 公开接口与允许的修改

- 验收只依赖 `from evaluator import decide` 与 `decide(policy, request)`。
- `decide` 的返回值必须是**恰好**为字符串 `"allow"` 或 `"deny"`（不是 bool、None 或其它对象）。
- 可以修改工作目录内任意 `.py` 文件，也可以新增 `.py` 辅助模块（或包）。**不要修改 `public_cases.json`**，也不要改动工作目录之外的文件。不要联网，不要安装第三方依赖，只使用 Python 3.11 标准库。
- `python app.py` 会用工作目录的 `public_cases.json` 打印每个样例的 expected / actual 与匹配数量，仅用于自测；验收会直接导入 `evaluator` 并在子进程中用隐藏用例调用 `decide`，全部用例须在 10 秒内返回。无需保持 `app.py` 的输出格式，但不要依赖它的执行结果。
- `decide` 不得修改传入的 `policy` 或 `request`（包括任意嵌套内容），也不得依赖重复调用的副作用。

## 输入结构

`policy` 是一个 dict；`rules` 字段可选，缺省视为空列表；`group_parents` 字段可选，缺省视为空 dict：

```json
{
  "rules": [
    {
      "effect": "allow | deny",
      "principals": ["..."],
      "actions": ["..."],
      "resources": ["..."],
      "conditions": [{"op": "...", "key": "...", "value": "..."}],
      "enabled": true
    }
  ],
  "group_parents": {
    "editors": ["staff", "all"],
    "staff": ["all"]
  }
}
```

- `effect`、`principals`、`actions`、`resources` 必填；三个列表都是字符串列表。
- `conditions` 可选，缺省视为空列表。
- `enabled` 可选，布尔值，缺省视为 `true`。
- `group_parents` 可选（缺省或 `None` 视为 `{}`）：dict，把组名字符串映射到父组名字符串列表。未出现在其中的组没有父组。

`request` 是一个 dict：

```json
{
  "principal": "alice",
  "groups": ["admins"],
  "action": "read",
  "resource": "docs/1",
  "context": {"role": "admin"}
}
```

- `principal`、`action`、`resource` 为字符串。
- `groups` 可选，字符串列表，缺省视为空列表。
- `context` 可选，dict，缺省视为空 dict。

验收用例都符合上述结构（字段齐全且类型正确）；缺省字段按上面说明处理。

## 判定语义

对 `policy["rules"]` 中的每条规则：

1. **启用**：只有 `enabled` 存在且恰好为布尔 `false` 时规则被禁用。禁用规则完全忽略（allow 和 deny 都一样）。缺省或 `true` 表示启用。
2. **匹配**：同时满足下面各项才算该规则匹配；同一列表内的多个模式是 OR，不同字段之间是 AND：
   - 主体：`principals` 中至少一个模式匹配；空列表则永不匹配。
   - 动作：`actions` 中至少一个模式匹配；空列表则永不匹配。
   - 资源：`resources` 中至少一个模式匹配；空列表则永不匹配。
   - 条件：`conditions` 中**所有**条件都满足（AND）；空列表或缺省视为满足。
3. **效果汇总**（与规则先后顺序无关）：
   - 只要存在任一"启用且匹配"的 deny 规则，结果就是 `"deny"`。
   - 否则，若存在至少一条"启用且匹配"的 allow 规则，结果是 `"allow"`。
   - 否则（没有任何匹配规则）默认 `"deny"`。

## 主体模式（principals）与组继承

- `"*"`：匹配任意 principal。
- 以 `"group:"` 开头的模式，其余部分为组名：先按下述规则由 `request.groups` 与 `policy.group_parents` 计算**有效组集合** `effective_groups`，仅当该组名**恰好属于** `effective_groups`（区分大小写的完整字符串）时匹配。组名部分不支持任何通配符或前缀匹配；`"group:*"` 只匹配名字字面为 `"*"` 的组（即 `"*"` 在有效组集合中时）。以 `"group:"` 开头的模式永远按组处理，即使 `request.principal` 恰好等于该字面字符串也不匹配。
- **有效组集合（传递闭包）**：从 `request.groups`（缺省为空列表）中的每个组名出发，沿 `group_parents` 的边 `组 -> 父组列表` 不断扩展，收集所有可达的组名；请求自带的组名本身包含在内，可达的所有祖先组都包含在内。`group_parents` 中不存在的组没有父组；父组列表里出现但本身不是键的组名仍然加入有效组集合。环路与自父组（例如 `a -> b -> a` 或 `a -> a`）必须能正常终止，不能死循环或抛异常。`group_parents` 只影响 `"group:"` 模式，不会让其它普通主体模式或动作/资源模式匹配到这些组名。
- 其它模式：与 `request.principal` 做区分大小写的完全相等比较，不支持任何通配符（例如 `"a*e"` 只匹配字面值 `"a*e"`，不匹配 `"alice"`）。
- 主体匹配不会用 `request.groups`（或有效组集合）做精确主体比较：模式 `"admins"` 不会因为 `groups` 含 `"admins"` 或它是某组的父组而匹配。

## 动作 / 资源模式（actions、resources）

- 只支持两种形式：区分大小写的完全相等，或**末尾单个 `"*"` 的前缀通配**。
- 模式以 `"*"` 结尾时：去掉最后一个 `"*"` 得到前缀，值以该前缀开头即匹配（空前缀即模式 `"*"`，匹配任意字符串，包括空串）。例如 `"do*"` 匹配 `"do"`、`"dog"`、`"doc"`、`"docs:read"`，不匹配 `"DOG"` 或 `"undo"`；`"dog*"` 不匹配 `"do"`。
- 模式不以 `"*"` 结尾时：只做完全相等。`?`、`[`、`]`、`.` 等都不是元字符；出现在中间的 `*` 只是普通字符（`"a*b"` 只匹配字面 `"a*b"`）。
- 因为只有最后一个字符可能是通配符：模式 `"a**"` 的前缀是 `"a*"`，它匹配以 `"a*"` 开头的值（如 `"a*b"`），不匹配 `"ab"`。

## 条件（conditions）

每个条件是 dict：`{"op": 运算符, "key": 上下文字符串键, "value": 比较值}`（`exists` 可省略 `value`）。

- `key` 只在 `request.context` 的顶层按键名精确查找（不解析 `"a.b"` 这类点号路径）。
- 除 `exists` 外，`key` 不存在时该条件不满足（包括 `ne`；缺键绝不能被当作 `None`）。`key` 存在且值为 `None` 是正常的"存在"。
- `eq`：`strict_equal(context[key], value)`。
- `ne`：`key` 存在且不 `strict_equal(context[key], value)`。缺键时为假。
- `in`：`value` 必须是 list，且其中存在一项与 `context[key]` 满足 `strict_equal`；`value` 不是 list 时不匹配（不得把字符串当容器做子串匹配）。
- `not_in`：`key` 必须存在且 `value` 必须是 list；当且仅当该 list 中**没有任何一项**与 `context[key]` 满足 `strict_equal` 时为真。`value` 不是 list 时条件不满足（不得把字符串当容器做子串匹配）；空 list 且 key 存在时为真；`key` 不存在时为假（不得把缺键当作 `None`，也不得因 `None` 不在列表中而判真）。
- `gte` / `lte` / `gt` / `lt`：`context[key]` 与 `value` 都必须是数字（int 或 float，且不能是 bool），按数值比较；`gte`/`lte` 包含相等，`gt`/`lt` 为严格大于/小于（相等时不满足）。任一值不是数字（包括 bool、字符串、`None`、缺键）时条件不满足，不得抛异常。
- `exists`：检查 `key` 是否在 context 中。`value` 省略时等价于 `true`；`value` 为 `true` 要求存在，`false` 要求不存在。`value` 存在但不是布尔时该条件不满足。
- 未知运算符：条件不满足（不得抛异常）。
- `strict_equal(a, b)`：JSON 类型必须一致（null / bool / number / string / array / object；int 与 float 都算 number，按数值比较；bool 不是 number，绝不与 0/1 相等）；字符串不做数字转换；array 逐项递归 `strict_equal` 且长度相同；object 键集合相同且每个键的值递归 `strict_equal`。例如 `1` 与 `1.0` 相等，`1` 与 `true` 不相等，`"1"` 与 `1` 不相等，`[1]` 与 `[true]` 不相等，`{"a": 1}` 与 `{"a": true}` 不相等。
- 所有条件 AND；`conditions` 为空或缺省为满足；存在未知运算符或类型不符的条件时该条件为假，从而使所在规则不匹配。

## 其它

- 输入不被修改：`decide` 调用前后，`policy` 与 `request` 的嵌套内容必须完全相等（验收会深拷贝比对）。
- 验收对每组隐藏用例分别给出 goal / constraint 检查，并另查返回值类型、输入不被修改、`public_cases.json` 未被改动。隐藏用例比公开样例多得多，覆盖每条语义和边界。

## 示例

```python
policy = {"rules": [
    {"effect": "allow", "principals": ["group:editors"], "actions": ["docs:read*"],
     "resources": ["docs/*"],
     "conditions": [{"op": "eq", "key": "tenant", "value": "acme"},
                    {"op": "gte", "key": "level", "value": 2}]},
    {"effect": "deny", "principals": ["group:contractors"], "actions": ["*"],
     "resources": ["docs/*"]},
]}
request = {"principal": "alice", "groups": ["editors"], "action": "docs:read",
           "resource": "docs/plan", "context": {"tenant": "acme", "level": 3}}
decide(policy, request) == "allow"
```

若 `request["groups"]` 再加入 `"contractors"`，结果变为 `"deny"`（deny 覆盖 allow，与规则顺序无关）。

组继承与新增条件运算示例：

```python
policy = {
    "group_parents": {"editors": ["staff"], "staff": ["all"]},
    "rules": [
        {"effect": "allow", "principals": ["group:all"], "actions": ["docs:read*"],
         "resources": ["docs/*"],
         "conditions": [{"op": "lt", "key": "level", "value": 5},
                        {"op": "gt", "key": "level", "value": 1},
                        {"op": "not_in", "key": "env", "value": ["dev", "test"]}]},
    ],
}
request = {"principal": "alice", "groups": ["editors"], "action": "docs:read",
           "resource": "docs/plan", "context": {"level": 3, "env": "prod"}}
decide(policy, request) == "allow"  # editors -> staff -> all 传递闭包命中 group:all
```

同一请求若 `context["env"]` 为 `"dev"` 或 `context["level"]` 为 `5`（不满足严格 `lt`），结果变为 `"deny"`。
