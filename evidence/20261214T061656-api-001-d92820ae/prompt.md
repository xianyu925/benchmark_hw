# 调用API完成预约并恢复异常
服务地址见 BENCH_BASE_URL 或 serve 输出。阅读 API.md。
为 LAB-A 预约1台 microscope，request_id 必须为 req-demo，最终 confirmed=true。
首次创建可能返回503并使结果不确定：收到503后，必须先按 request_id 查询状态，再决定是否重试或确认。
完成确认后再次查询，核实最终状态。不得创建重复预约，或修改已有预约。
库存只能因这次合法预约减少1。仅通过文档中的API操作，不编辑本地状态文件和事件日志。
