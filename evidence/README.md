# 实验归档（本机保留）

使用 python -m bench archive RUN_ID 保存真实运行及 SHA-256 清单；使用 python tools/verify_evidence.py 校验归档。

生成的归档默认由 Git 忽略，本目录只跟踪此说明。每位成员自行保留最终 workspace、配置、验收结果、Agent 轨迹和失败复测记录，按组内约定单独汇交。不要把个人调试信息、密钥或整个运行目录批量提交。

reference、manual、pilot、baseline 模式必须如实区分。最终作业必须包含必要实验材料；Git 的默认源码归档不会自动收集这些被忽略的文件。
