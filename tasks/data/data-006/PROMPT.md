# 多租户云资源整合与反亲和最小成本

你是云平台的容量优化工程师。工作目录中的 `workloads.json`、`servers.json`、`conflicts.json` 是只读输入，不得修改。请给出把所有工作负载分配到物理服务器上的**月度总成本全局最小**的可行方案。

## 输入

- `workloads.json`：数组，每项有 `workload_id`（唯一字符串）、`security_zone`（`public`、`internal`、`confidential`、`restricted` 之一）、`cpu_units`、`memory_units`（正整数）。
- `servers.json`：数组，每项有 `server_id`（唯一字符串）、`allowed_zones`（该服务器允许承载的安全分区数组，可含多个）、`cpu_units`、`memory_units`、`max_workloads`、`monthly_cost_cents`（整数分）。
- `conflicts.json`：数组，每项是 `[workload_id_a, workload_id_b]`，表示这两个工作负载**反亲和**：不能部署在同一台服务器上（关系是对称的；同一对可以正反各出现一次，仍视为同一约束；冲突的负载安全分区可能相同或不同）。所有 ID 均合法。

## 部署约束

1. 每个工作负载必须恰好部署在一台服务器上，不能拆分、遗漏或重复。
2. 每台服务器至多使用一次。若使用一台服务器，必须从它的 `allowed_zones` 中选择恰好一个安全分区；该服务器上所有负载的 `security_zone` 都必须等于这个分区。一台服务器不能混放不同分区的负载。
3. 对每台已使用的服务器：所载负载的 `cpu_units` 之和 ≤ 该服务器 CPU；`memory_units` 之和 ≤ 内存；负载数量 ≤ `max_workloads`。
4. 任一对 `conflicts.json` 中的反亲和负载不能出现在同一台已使用服务器上。
5. 未使用服务器不产生成本。总成本是全部已使用服务器 `monthly_cost_cents` 之和，目标是最小化总成本。

这是组合优化问题，必须给出**全局最优成本**对应的可行方案。只找到可行方案、贪心或近似解不够；若有多个并列最优方案，任意一个均可接受。

## 交付物

在工作目录根下生成 `placement.json`，UTF-8 JSON 对象，严格含：

- `total_cost_cents`：整数，必须等于全局最小月度成本；
- `assignments`：数组，只列已使用的服务器，顺序不限。每项严格含：
  - `server_id`：字符串，不能重复；
  - `zone`：该服务器本次采用的安全分区（必须在其 `allowed_zones` 中）；
  - `workload_ids`：分配给该服务器的负载 ID 数组（非空，顺序不限，同一负载不能出现在其他位置）。

不要输出额外报告或修改输入。验收器会核对全部约束、反亲和、覆盖唯一性、成本与全局最优值。
