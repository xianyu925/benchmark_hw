# 迁移 SQLite 设备数据库
初始文件 assets.sqlite，旧表 assets(id, name, supplier_name, supplier_email)。
将其迁移为 suppliers(id, name, email) 与 assets(id, name, supplier_id)。表名和列名按此要求。
suppliers.email 必须具有单列唯一约束；assets.supplier_id 必须具有指向 suppliers.id 的外键且不得为空。
按 email 合并供应商；本题同 email 的供应商名称一致。供应商 id 可自行分配。
所有设备 id、设备名称及供应商对应关系必须保留，且不得新增设备或供应商。
提交 migration.sql，并实际完成 assets.sqlite 的迁移。脚本应能在原始数据库上独立运行一次。
评测会同时检查当前数据库和在全新初始数据库上执行脚本的结果。
