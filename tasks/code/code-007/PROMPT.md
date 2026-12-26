# 修复为快照一致的双向自包含游标分页查询

工作目录是一个纯 Python 标准库小项目，包含 `query.py`、`cursor.py`、`app.py` 和只读样例 `data/`。现有原型会把 `min_score` 当成排他条件、只按排序列表的第一项排序、没有自动追加 `id` 破平，并用可伪造的下标式游标且不校验请求。请修复为下面的完整规格。

**本次升级的核心语义**：第一次调用（没有游标）时，把当时经过完整校验的整份 `rows` 冻结为这次分页的快照。之后的调用即使调用方原地修改、增删或重排 `rows`（包括嵌套对象），甚至把 `rows` 换成完全不同的合法数据集，也必须继续分页读取**首次快照**，不能因为当前数据变了就报错，也不能用当前数据重新排序或重算当前页或总数。分页必须支持**双向导航**：每个结果同时给出 `next_cursor` 和 `prev_cursor`，二者都可以作为下一次请求的 `cursor` 返回相邻页，并附带精确的页元数据（`total_items`、`total_pages`、`page_number`）。为了让旧游标在新 Python 进程里也能继续，游标必须自包含快照（或足以恢复首次快照分页结果的信息）、目标页位置、规范化查询参数和完整性校验信息。实现还必须能扩展到大规模数据和多页连续读取：验收会使用上万行数据、连续数百页的场景，所有候选调用合计必须在下面的公开时限内完成。注意双向游标在回到前面的页时也需要能取到首次快照的数据；可以把首次快照压缩一次后在正向/反向游标中复用，避免每页重新排序或重新编码整份快照。

## 公开接口

```python
# query.py
class QueryError(Exception): ...

def paginate(rows, request):
    ...
```

- `query` 模块必须导出异常类 `QueryError`（`query.QueryError` 是继承 `Exception` 或 `ValueError`、类名为 `QueryError` 的类）。下面所有请求、数据、游标校验失败都必须抛出 `QueryError` 的实例，不能是 `TypeError`、`KeyError`、内置 `ValueError` 或静默忽略。
- 只使用 Python 标准库，不访问网络或文件、不依赖环境变量或第三方包。验收只通过 `query.paginate` 与 `query.QueryError` 检查；`cursor.py`、`app.py` 是内部模块与手工演示入口，可以重写、合并或拆分，但必须保证 `query.paginate` 可导入。导入模块时不要执行查询或打印。`app.py` 的输出不作为验收项。
- 验收接受任意合法实现和任意不透明游标编码，不会匹配源码文本或参考实现的游标字符串；游标只作为候选自己此前返回的 `next_cursor`/`prev_cursor` 传给后续调用，验收不解析具体编码。游标可以较大（例如把快照压缩后放进去），没有硬性长度上限。
- `paginate` 在**每一次**调用都不能修改 `rows`、`request` 及其中的嵌套列表/字典；首次调用不能保留对输入行对象的可变引用当作快照。
- 所有候选调用（跨多个子进程合计）必须在 **15 秒**内完成，超时按失败处理。验收包含大规模场景：`rows` 可达上万行、每次调用仍需对当前 `rows` 做完整校验，且同一快照可能连续读取数百页；不能假设行数很小或页数只有几页。实现应让逐行校验保持高效，并避免每页重复排序或重新序列化整个快照。

## rows 数据模型

`rows` 必须是 `list`，每个元素必须是 `dict`（记录）。每条记录必须含以下字段：

- `"id"`：长度大于 0 的字符串，在整个 `rows` 中**唯一**。验收只要求非空字符串（不做 strip），按 Python 字符串的码点字典序比较。
- `"status"`：长度大于 0 的字符串。
- `"score"`：整数，要求 `type(score) is int`；可以是负数、零或正数，`bool`、浮点数和字符串非法。
- `"created_at"`：可以是 `type(created_at) is int` 的整数（`bool` 非法），也可以是长度大于 0 的字符串（按 Python 字符串字典序比较；不验证日期语义，ISO 风格字符串即可）。**同一次调用的所有记录必须统一为整数或统一为字符串**，混用类型抛 `QueryError`。
- 其他额外键允许出现。整条记录（键和额外值）必须是 JSON 兼容数据：`None`、`bool`、`int`、有限的 `float`、`str`、`list`、`dict`；`dict` 的键必须是字符串；不允许元组、集合、自定义对象、`NaN`/`Infinity`、循环引用；行的键也必须是字符串。额外键原样进入返回的 item，也原样进入首次快照。额外的有限浮点数、布尔、`null`、列表和嵌套字典都是合法的。

`rows` 不是 `list`、元素不是 `dict`、缺少任何必需字段、字段类型/取值非法、`id` 重复或含非 JSON 兼容值时抛 `QueryError`。这些校验对全部行生效，即使某行会被过滤掉或不会出现在当前页。**带非 None 游标的调用也必须对当前 `rows` 完成同样的完整校验**（否则 `QueryError`）；校验通过后，当前 `rows` 的内容就不再参与本次分页。

## request 结构

`request` 必须是 `dict`，只允许出现 `filters`、`sort`、`page_size`、`cursor` 四个键；出现其他键抛 `QueryError`。`sort` 与 `page_size` 必填。

- `filters`：可省略；省略等价于 `{}`。出现时必须是 `dict`（`None` 非法），只允许键 `status`、`status_not`、`status_in`、`min_score`、`max_score`（可同时出现任意组合，均为可选；其他键抛 `QueryError`）：
  - `status`：非空字符串；与记录的 `status` **完全相等**才算匹配；
  - `status_not`：非空字符串；与记录的 `status` **完全相等**时才被排除（即要求 `row["status"] != status_not`）；
  - `status_in`：必须是 `list`，长度 1 到 10，每个元素都必须是**非空字符串**（`type(element) is str` 且 `!= ""`）；`None`、字符串、字典、空列表、超过 10 个元素、含整数/布尔/`None`/列表/字典/空字符串元素都抛 `QueryError`。匹配条件是 `row["status"]` 在列表中（集合成员关系）。**规范化规则**：列表元素的顺序和重复项在校验和游标绑定中被忽略，即按去重后的排序列表处理，例如 `["b", "a", "a"]` 与 `["a", "b"]` 是同一个规范化过滤条件；但 `["a", "b"]` 与 `["a", "c"]` 或 `["a", "b", "c"]` 是不同的过滤条件；
  - `min_score`：整数（`type(...) is int`，`bool` 非法）；匹配条件是 `row["score"] >= min_score`，**包含等于**；
  - `max_score`：整数（`type(...) is int`，`bool` 非法）；匹配条件是 `row["score"] <= max_score`，**包含等于**；
  - 所有给出的条件按逻辑与组合（`status_in` 与其他条件也按与组合）。`filters: {}` 表示不过滤。条件可以互相矛盾（例如 `status` 与 `status_not` 相同，`status_in` 只含 `status_not` 的值，或 `min_score > max_score`）：请求本身仍然合法，只是过滤结果为空；不要把矛盾条件当作校验错误。
- `sort`：必填、非空列表，长度 1 到 3，不允许重复字段。每项必须是**恰含** `field`、`direction` 两个键的 `dict`；`field` ∈ `{"score", "created_at", "id"}`，`direction` ∈ `{"asc", "desc"}`，大小写敏感。非法字段、方向、重复字段、缺少或多余键都抛 `QueryError`。
- `page_size`：必填；`type(page_size) is int` 且 `1 <= page_size <= 100`。`bool`、浮点数、字符串、越界值都抛 `QueryError`。
- `cursor`：省略或显式为 `None` 表示从第一页开始（并在此次调用建立新快照）。否则必须是本函数此前返回的、属于同一规范化查询参数的非空字符串 `next_cursor` **或** `prev_cursor`，并导航到该游标对应的相邻页（`next_cursor` 指向下一页，`prev_cursor` 指向上一页）。非字符串、空字符串、损坏/篡改的字符串、来自其他查询参数的游标都必须抛 `QueryError`，不能当作第一页，也不能返回空页掩盖错误。具体规则见下文。

## 总排序

先按过滤条件筛出匹配记录，再按 `sort` 指定的字段顺序逐项比较：

1. 先比较第一个排序字段（`asc` 升序、`desc` 降序）；值相等才继续比较第二个，依此类推。每个字段的方向独立生效。
2. 如果 `sort` 中没有 `id`，则在所有显式排序字段之后自动追加 `id asc` 作为最后的破平条件。
3. 如果 `sort` 中已经出现 `id`（无论位于哪一项、方向是什么），就不再追加额外的 `id`；此时按列表中的 `id` 项及其方向比较。由于 `id` 唯一，整个总排序是唯一确定的稳定全序，不受输入 `rows` 列表顺序影响。

字段顺序影响排序时，`score` 按整数比较，`created_at` 按上面规则比较，`id` 按字符串字典序比较。

## 首次调用的快照

当且仅当 `request` 中 `cursor` 省略或为 `None` 时，本次调用是首次调用：

1. 先对当前 `rows` 完成上文的全部校验，对 `request`（除游标外）完成全部校验。
2. 把**这一整份经校验的 `rows`** 固定为本次分页的快照，包含所有行的全部额外字段以及这些字段当时的嵌套值。这个快照必须与调用方之后对原 `rows` 列表、记录字典、嵌套列表/字典的原地修改隔离（例如深拷贝或立即序列化）；之后即使调用方增删改排原数据，也不能影响快照。
3. 从快照计算匹配记录总数、过滤、排序和第一页。若还有下一页，返回的 `next_cursor` 必须自包含足够的信息，让后续调用（包括**全新 Python 进程**中的调用）能继续返回这个快照的下一段、保持同一排序，且不重不漏；`prev_cursor` 为 `None`。快照与页元数据不能依赖模块级缓存、临时文件、随机进程密钥或调用方保留旧 `rows`。
4. 如果本次调用过滤后没有匹配记录（包括 `rows == []`），必须返回 `items == []`、`next_cursor is None`、`prev_cursor is None`、`total_items == 0`、`total_pages == 0`、`page_number == 0`。
5. 如果过滤后恰好只有一页（`0 < total_items <= page_size`），返回该页的 `items`，`next_cursor` 与 `prev_cursor` 都为 `None`，且 `total_pages == 1`、`page_number == 1`。

## 带游标的后续调用

`cursor` 为非 None 的字符串时，本次调用是续页（游标可能来自上一页的 `next_cursor`，也可能来自下一页的 `prev_cursor`）：

1. 仍然先对**当前** `rows` 完成与首次调用相同的完整 schema 校验（`list`、每行 `dict`、必填字段及类型、`id` 唯一、`created_at` 同类型、额外值 JSON 兼容等）。当前 `rows` 非法时抛 `QueryError`，即使旧快照仍然可用。
2. 当前 `rows` 只要合法，其数据内容就**完全不参与**本次分页：
   - 不要求它与首次快照相同，不得对当前 `rows` 计算或比较数据指纹后拒绝；新增、删除、修改、重排、修改嵌套值、换成另一个完全不同的合法数据集，甚至传合法的空列表 `[]`，都必须继续使用游标内的首次快照；
   - 返回的 items、顺序、过滤结果、排序、页大小、页位置、`total_items`、`total_pages`、`page_number`、两个游标以及是否还有上/下一页，全部只由快照和游标内绑定的查询参数决定；
   - 即使当前 `rows` 中没有任何过滤后的行、或其 `id`/`score`/`created_at` 类型与快照不同（只要当前 `rows` 自身是合法且同类型的），也必须正常返回快照页，不能报错或返回空页。
3. 当前 `request` 的 `filters`、`sort`、`page_size` 必须与创建该游标时**规范化后相同**；不同则抛 `QueryError`：
   - `filters`：省略与 `{}` 等价；字典键顺序无关；五个可能键（`status`、`status_not`、`status_in`、`min_score`、`max_score`）中出现的键必须完全相同且规范化后的值相等；多一个或少一个键都属于不同参数（例如只写 `status_not` 与同时写 `status_not` 和 `max_score` 不同）。`status_in` 按其规范化（去重、排序）后的列表比较，因此 `["pending", "open", "open"]` 与 `["open", "pending"]` 等价，而成员集合不同或增减 `status_in` 键都算不同参数。
   - `sort`：按用户提供的列表逐项比较 `(field, direction)`；列表项顺序、每个字段的方向必须完全一致；排序项 dict 内的键顺序无关。自动追加的隐式 `id asc` **不算**在请求的 `sort` 里：`[{"field":"score","direction":"desc"}]` 与 `[{"field":"score","direction":"desc"},{"field":"id","direction":"asc"}]` 是两个不同参数的查询，用其中一个的游标配另一个必须抛 `QueryError`（即使两者总排序恰好相同）。
   - `page_size`：数值必须相同。
4. 游标必须能识别篡改：非字符串、空字符串、损坏、截断、追加字符、删除/插入/改动任意字符、随意构造的字符串、以及来自不同规范化查询参数的游标，都必须抛 `QueryError`，而不能当作第一页或返回错误的分页。`next_cursor` 与 `prev_cursor` 适用同样的完整性校验规则。可以使用固定写在源码里的密钥做签名/校验和（因此可以检查意外损坏、跨查询交换与直接篡改）。不要求保密；如果候选实现使用已公开密钥重新签出伪造游标，这超出本题威胁模型，验收不会这样测试。实现生成的任何游标都必须始终指向存在的真实页；实现不应生成本身就无法使用的游标。
5. 游标是跨进程自包含的：上一页在进程 A 返回的 `next_cursor` 或 `prev_cursor`，在进程 B、C、D 中继续调用也必须可用，包括只用 `prev_cursor` 连续向前翻页以及来回切换方向。不能依赖模块级字典、磁盘临时文件、随机进程密钥或“上次调用”的上下文（仅作为可选缓存的模块级缓存可以存在，但去掉缓存后行为必须完全正确）。
6. 对同一个有效旧游标重复调用必须返回相同的 `items` 结果页和相同的页元数据（确定性；如果实现每次生成不同但合法的相邻游标也可以接受，但它们必须指向同一个相邻页位置）。从第 k 页返回的 `next_cursor` 用于同一查询时必须从第 k+1 页开始；从第 k 页返回的 `prev_cursor` 必须从第 k-1 页开始，且该页返回的 `prev_cursor`/`next_cursor`/`page_number` 等必须与正向到达第 k-1 页时一致。
7. 游标只绑定规范化查询参数（`filters`/`sort`/`page_size`）和它自己的快照，不绑定调用方当前 `rows` 的数据指纹。两条分页查询即使参数相同但首次快照不同，各自的游标仍分别代表各自的快照；快照由首次调用时传入的合法 `rows` 决定。

## 返回结果、复制与分页

`paginate` 返回一个 `dict`，至少包含以下键（额外键忽略）：

- `items`：`list`，是首次快照过滤后总排序中当前页的连续若干条记录，按总排序顺序排列，数量为 `0` 到 `page_size`。每条 item 必须是完整记录的拷贝：与**首次快照中的原记录** `==`（包含全部额外键及其当时的值），且是**新的顶层 `dict` 对象**，不能直接返回 `rows` 中（首次调用或当前调用）原来的那个 `dict` 对象（`item is not row` 对输入行成立）。浅拷贝即可（深拷贝也接受）；不要修改输入或快照的嵌套值。续页时即使当前 `rows` 中同 `id` 的记录内容已变，item 也必须保持首次快照的值。
- `next_cursor`：如果本页之后还有匹配记录，必须是本函数生成的非空字符串；如果本页已经覆盖全部剩余匹配记录（包括末页或没有匹配记录），必须是 `None`。非末页不能返回 `None`，末页不能返回非空字符串；不能返回空白的中间页。
- `prev_cursor`：如果本页之前还有匹配记录（即不是第 1 页），必须是本函数生成的非空字符串；如果本页就是第 1 页、或没有匹配记录，必须是 `None`。
- `total_items`：普通 `int`（`type(...) is int`，`bool` 非法，负数非法），等于**首次快照**过滤后的匹配记录总数；与当前 `rows` 的内容无关，即使当前 `rows` 被修改、替换或清空也不得重算。
- `total_pages`：普通 `int`，`total_items == 0` 时为 `0`，否则为 `ceil(total_items / page_size)`。
- `page_number`：普通 `int`，`total_items == 0` 时为 `0`，否则为本页在完整结果中的 1 起始页号（第 1 页为 `1`，最后一页为 `total_pages`）。

分页结构要求：

- 页数恰好是 `ceil(匹配记录数 / page_size)`（无匹配时为 0 页但首次调用仍返回一页 `items == []`）；每页最多 `page_size` 条；非末页的 item 数必须等于 `page_size`；所有页拼接后必须恰好等于**首次快照**过滤并排序后的完整记录序列，无重复、无遗漏，尤其不能因为并列值错位。
- 第 1 页 `prev_cursor is None`；中间页 `prev_cursor` 与 `next_cursor` 都非空；末页 `next_cursor is None`；只有一页时两个游标都是 `None`。
- 用第 1 页的 `next_cursor` 到达第 2 页后，再用第 2 页返回的 `prev_cursor` 必须回到与第 1 页完全相同的 `items`（且仍是第 1 页的元数据、`prev_cursor is None`）；用第 k 页（k ≥ 3）返回的 `prev_cursor` 必须到达第 k-1 页；来回切换方向、重复使用旧游标都必须一致。
- 同一个旧游标重复调用必须产生相同的整页 `items`（含顺序与全部额外字段）和相同的页元数据。游标链能连续跨多页使用，且每一页之间调用方都可能已经修改、替换或清空 `rows`。

## 文件与验收约束

- 可以修改工作目录下任意 `.py` 文件，也可以新增 `.py` 文件；但不得修改、删除或重写 `data/rows.json`、`data/request.json`，验收会对照可信原始输入逐字节检查这两个文件。样例 `data/rows.json` 中共有 12 条带并列 `score`、`created_at` 和额外字段的记录；`data/request.json` 使用 `status=open`、`min_score=7`（含等于）、按 `score desc, created_at asc` 排序、`page_size=2`。这两个文件保持只读可信。
- 不要依赖网络、外部服务或环境变量，不要在导入模块时执行查询或打印。不要硬编码样例答案或参考实现的游标字符串。
- 验收在候选工作目录下启动独立 Python 子进程，从可信样例和确定性动态生成的 `rows`、`request` 出发，逐页传递候选自己返回的 `next_cursor` 和 `prev_cursor`。核心检查会先深拷贝首次 `rows` 并用独立参考实现计算完整的快照序列，然后**真正原地修改、追加、删除、重排、改名、改分数、改嵌套对象**调用方的 `rows`，再把旧的正向/反向游标交给新的 Python 进程继续取相邻页，逐页与首次快照序列比较；也会测试首次调用后立即修改 `rows` 再取第二页、整份换成另一个合法数据集、传空列表继续、非法当前 `rows`、参数变更、正向与反向游标篡改、重复使用同一旧游标、往返翻页、页元数据与边界页（首页/末页/空结果/单页）等。验收接受任意满足行为的具体编码和实现思路，不要求特定压缩、签名算法或载荷结构。
- 候选文件缺失、导入失败、返回错误类型、抛错或超时都会被记录为正常的失败检查，不会使验收器崩溃。

## 过滤与双向分页示例

- `filters: {"status_not": "closed"}` 保留所有 `status` 不等于 `"closed"` 的记录。
- `filters: {"max_score": 5}` 保留 `score <= 5` 的记录（含等于 5）。
- `filters: {"min_score": 3, "max_score": 7}` 保留 `3 <= score <= 7`。
- `filters: {"status_in": ["open", "pending"]}` 保留 `status` 为 `"open"` 或 `"pending"` 的记录；`["pending", "open", "open"]` 与它等价。
- `filters: {"status": "open", "status_not": "open"}` 是合法请求，匹配结果恒为空；首次调用返回 `items == []`、`next_cursor is None`、`prev_cursor is None`、`total_items == 0`、`total_pages == 0`、`page_number == 0`。
- `filters: {"status_not": "open", "status_in": ["open"]}` 也是合法请求，匹配结果恒为空。
- 用 `{"status_not": "closed"}` 的游标继续调用时，请求改成 `{"status_not": "open"}` 或 `{"max_score": 10}`（多出/缺少键或值不同）都必须抛 `QueryError`；键的书写顺序变化、`filters` 省略与 `{}` 等价仍按规范化参数判断。
- 用 `{"status_in": ["open", "pending"]}` 的游标继续调用时，请求改成 `{"status_in": ["pending", "open", "open"]}` 合法且等价；改成 `{"status_in": ["open", "closed"]}`、去掉 `status_in`、或在没有 `status_in` 的查询中添加 `status_in` 都必须抛 `QueryError`。
- 假设某查询共有 5 条匹配记录、`page_size = 2`：
  - 第 1 页返回 2 条，`next_cursor` 非空、`prev_cursor is None`、`total_items == 5`、`total_pages == 3`、`page_number == 1`；
  - 用第 1 页的 `next_cursor` 得到第 2 页（2 条），其 `next_cursor`、`prev_cursor` 都非空，`page_number == 2`；
  - 用第 2 页的 `next_cursor` 得到第 3 页（1 条），`next_cursor is None`、`prev_cursor` 非空，`page_number == 3`；
  - 用第 3 页的 `prev_cursor` 回到第 2 页（2 条），元数据与正向到达时一致；再用第 2 页的 `prev_cursor` 回到第 1 页，`items` 与首次第 1 页完全相同且 `prev_cursor is None`。
