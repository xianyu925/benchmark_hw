# 结算小项目

标准库实现的订单结算链：配置默认值在 `settings.py`，折后商品金额在 `pricing.py`，
运费在 `shipping.py`，三者的组合入口在 `settlement.py`，示例入口是 `app.py`。

```
python app.py
```

公开接口与完整规则以任务题面为准。
