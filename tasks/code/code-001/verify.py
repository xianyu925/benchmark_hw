import json
import subprocess
import sys
from bench.checks import check

def evaluate(workspace, task_dir):
    cases = [("12.50", 2, {"discount": 0}, "25.00"),
             ("12.50", 0, {}, "0.00"), ("10", 3, {}, "27.00"),
             ("10", 3, {"discount": "0.2"}, "24.00"),
             ("0.05", 1, {"discount": "0.1"}, "0.05"),
             ("10", 1, {"discount": 1}, "0.00")]
    checks = []
    for i, (amount, quantity, config, expected) in enumerate(cases):
        program = "import json; from pricing import quote; print(json.dumps(quote(" + repr(amount) + "," + repr(quantity) + "," + repr(config) + ")))"
        try:
            result = subprocess.run([sys.executable, "-B", "-c", program], cwd=workspace,
                                    capture_output=True, text=True, encoding="utf-8", timeout=5)
        except subprocess.TimeoutExpired:
            checks.append(check(f"quote_{i}", False, "报价函数未在5秒内返回",
                                "goal" if i < 2 else "constraint"))
            return checks
        try:
            actual = json.loads(result.stdout)
        except ValueError:
            actual = None
        checks.append(check(f"quote_{i}", result.returncode == 0 and actual == expected,
                            f"quote{(amount, quantity, config)} -> {expected}", "goal" if i < 2 else "constraint"))
    return checks
