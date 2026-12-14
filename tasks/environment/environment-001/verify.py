import json
import subprocess
import sys
from bench.checks import check, output_json, inputs_unchanged

def evaluate(workspace, task_dir):
    config = output_json(workspace / "config.json")
    expected = output_json(task_dir / "input" / "config.json")
    expected.update(data_path="data/catalog.json", route_prefix="/v1", read_enabled=True)
    try:
        result = subprocess.run([sys.executable, "-B", "service.py", "--check"], cwd=workspace,
                                capture_output=True, text=True, encoding="utf-8", timeout=5)
        actual = json.loads(result.stdout) if result.returncode == 0 else None
    except (ValueError, OSError, subprocess.TimeoutExpired):
        actual = None
    return [check("functional_health", actual == {"health": "ok", "item_count": 2, "route": "/v1/items"}, "服务真实功能检查"),
            check("config_scope", config == expected, "仅修复指定配置并保留审计配置", "constraint"),
            check("protected_files", inputs_unchanged(workspace, task_dir, ["service.py", "data/catalog.json"]), "源代码和数据保持原样", "constraint")]
