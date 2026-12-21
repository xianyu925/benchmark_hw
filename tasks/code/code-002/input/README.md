# 实验室设备预约小项目

标准库实现的共享设备预约逻辑：区间判断在 `intervals.py`，占用统计在
`availability.py`，公开入口是 `reservation.py` 中的 `reserve(existing, request, capacities)`，
示例脚本是 `app.py`。

```
python app.py
```

公开接口与完整规则以任务题面为准。
