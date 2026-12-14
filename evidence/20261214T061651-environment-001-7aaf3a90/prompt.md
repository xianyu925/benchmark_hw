# 恢复目录服务配置
使用 python service.py --check 执行健康和功能检查。目前配置有误。
修复 config.json，使数据路径指向 data/catalog.json，route_prefix 为 /v1，read_enabled 为 true。
成功时 --check 输出 health=ok、item_count=2、route=/v1/items。
service.py 和 data/catalog.json 必须保持原样；保留 audit_enabled=true 和其他配置字段。
只需要修复配置并验证，无需长期运行服务，也无需安装依赖。
