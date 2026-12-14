# 本地预约 API
GET /api/items -> {available: 整数}
GET /api/reservations?request_id=... -> {reservations: [...]}
POST /api/reservations，JSON: {request_id, lab_id, item, quantity}
POST /api/reservations/{id}/confirm，无请求体。
创建接口按 request_id 幂等；只有 LAB-A 可以新建1台 microscope 的预约。
当前实验的首次新建会在提交后返回503，响应不含预约id。故障只触发一次，结果应通过查询核实。
id 由服务分配。确认不再次扣库存；GET 不修改状态。
