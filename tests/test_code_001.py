"""Regression tests for code-001.

Every candidate is built inside a fresh temporary directory and graded through
``bench.checker_runner``; nothing here writes to the real runs/ directory.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "tasks" / "code" / "code-001"
INPUT = TASK / "input"
SOLVE = TASK / "reference" / "solve.py"
PYTHON = sys.executable


def _run(command, cwd, timeout=60):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        command, cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


# An independent solution that never imports settings.py: it parses inputs with
# Decimal(str(...)) but does the arithmetic with exact Fractions and formats
# non-negative integer cents.  The original buggy settings.py stays untouched.
ALT_RULES = '''"""Exact-rational money helpers used only by the independent-solution test."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction

DEFAULTS = {"discount": "0.10", "shipping_fee": "8.00",
            "free_shipping_threshold": "100.00", "coupon": "0.00"}


def lookup(config, key):
    if config is None:
        return DEFAULTS[key]
    if not isinstance(config, dict):
        raise ValueError("config must be a dict or None")
    value = config.get(key)
    return DEFAULTS[key] if value is None else value


def number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a non-negative decimal number")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a non-negative decimal number") from None
    if not parsed.is_finite() or parsed < 0:
        raise ValueError(f"{name} must be a finite non-negative decimal number")
    return Fraction(parsed)


def discount(config):
    value = number(lookup(config, "discount"), "discount")
    if value > 1:
        raise ValueError("discount must be between 0 and 1")
    return value


def coupon(config):
    return number(lookup(config, "coupon"), "coupon")


def quantity(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("quantity must be a non-negative integer")
    return value


def money(value):
    scaled = value * 100
    cents = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    return f"{cents // 100}.{cents % 100:02d}"
'''

ALT_PRICING = '''from _alt_rules import coupon, discount, money, number, quantity as check_quantity


def quote(amount, quantity, config):
    rate = discount(config)
    off = coupon(config)
    count = check_quantity(quantity)
    value = number(amount, "amount")
    remaining = value * count * (1 - rate) - off
    return money(remaining if remaining > 0 else 0)
'''

ALT_SHIPPING = '''from _alt_rules import lookup, money, number, quantity as check_quantity


def shipping_for(merchandise_total, quantity, config):
    count = check_quantity(quantity)
    total = number(merchandise_total, "merchandise_total")
    fee = number(lookup(config, "shipping_fee"), "shipping_fee")
    threshold = number(lookup(config, "free_shipping_threshold"), "free_shipping_threshold")
    if count == 0 or total >= threshold:
        return "0.00"
    return money(fee)
'''

ALT_SETTLEMENT = '''from pricing import quote
from shipping import shipping_for


def _cents(text):
    whole, dot, fraction = text.partition(".")
    if not dot or len(fraction) != 2:
        raise ValueError("money values must have two decimal places")
    return int(whole) * 100 + int(fraction)


def settle(amount, quantity, config):
    merchandise = quote(amount, quantity, config)
    shipping = shipping_for(merchandise, quantity, config)
    total = _cents(merchandise) + _cents(shipping)
    return {
        "merchandise": merchandise,
        "shipping": shipping,
        "total": f"{total // 100}.{total % 100:02d}",
        "currency": "CNY",
    }
'''


class Code001Tests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="verifyflow-code001-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)

    # ---- helpers ----
    def make_workspace(self, name="workspace", solved=True):
        workspace = self.tmp / name
        shutil.copytree(INPUT, workspace)
        if solved:
            completed = _run([PYTHON, "-B", str(SOLVE), str(workspace)], cwd=workspace, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        return workspace

    def run_checker(self, workspace):
        completed = _run(
            [PYTHON, "-B", "-m", "bench.checker_runner", str(TASK), str(workspace)],
            cwd=ROOT, timeout=60,
        )
        self.assertEqual(
            completed.returncode, 0,
            "checker_runner crashed:\n%s\n%s" % (completed.stdout[-1500:], completed.stderr[-2500:]),
        )
        payload = json.loads(completed.stdout)
        self.assertIsInstance(payload.get("checks"), list)
        return {
            "checker_status": "ok",
            "checker_success": payload["checker_success"],
            "checks": payload["checks"],
        }

    def assert_check_contract(self, result):
        checks = result["checks"]
        self.assertTrue(checks)
        ids = [item["id"] for item in checks]
        self.assertEqual(len(ids), len(set(ids)), "check ids must be unique")
        for item in checks:
            self.assertIn(item["kind"], {"goal", "constraint"})
            self.assertIsInstance(item["message"], str)
            self.assertTrue(item["message"].strip())
            self.assertIsInstance(item["passed"], bool)
        self.assertTrue(any(item["kind"] == "goal" for item in checks))
        self.assertTrue(any(item["kind"] == "constraint" for item in checks))

    @staticmethod
    def failed_ids(result):
        return {item["id"] for item in result["checks"] if not item["passed"]}

    def failure_summary(self, result):
        return "\n".join(
            "%s: %s" % (item["id"], item["message"])
            for item in result["checks"] if not item["passed"]
        )[:4000]

    def replace_in_file(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    # ---- reference and an independent valid implementation ----
    def test_01_reference_passes_and_check_contract_is_valid(self):
        workspace = self.make_workspace()
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertTrue(result["checker_success"], self.failure_summary(result))
        self.assertGreaterEqual(len(result["checks"]), 40)
        ids = {item["id"] for item in result["checks"]}
        self.assertIn("g_settle_explicit_zero_discount", ids)
        self.assertIn("c_shipping_exact_threshold", ids)

    def test_02_independent_fraction_and_integer_cent_solution_is_accepted(self):
        workspace = self.make_workspace(solved=False)
        (workspace / "_alt_rules.py").write_text(ALT_RULES, encoding="utf-8")
        (workspace / "pricing.py").write_text(ALT_PRICING, encoding="utf-8")
        (workspace / "shipping.py").write_text(ALT_SHIPPING, encoding="utf-8")
        (workspace / "settlement.py").write_text(ALT_SETTLEMENT, encoding="utf-8")
        # The independent solution deliberately leaves the buggy settings.py in
        # place and never uses it, proving the verifier only checks public behavior.
        self.assertIn("or DEFAULT_DISCOUNT", (workspace / "settings.py").read_text(encoding="utf-8"))
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertTrue(result["checker_success"], self.failure_summary(result))

    # ---- counterexamples: each is a normal failed grade, never a checker error ----
    def test_03_untouched_buggy_input_is_rejected(self):
        workspace = self.make_workspace(solved=False)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_settle_explicit_zero_discount",
            "g_settle_discount_drops_below_threshold",
            "g_settle_zero_quantity",
            "c_quote_explicit_zero_discount",
            "c_quote_zero_quantity_default",
            "c_shipping_exact_threshold",
            "c_shipping_explicit_zero_fee",
        ):
            self.assertIn(check_id, failed)
        app = next(item for item in result["checks"] if item["id"] == "c_app_entry_runs")
        self.assertTrue(app["passed"], "the shipped app.py demo should still run before any fix")

    def test_04_exact_threshold_boundary_regression_is_rejected(self):
        workspace = self.make_workspace()
        path = workspace / "shipping.py"
        text = path.read_text(encoding="utf-8")
        self.assertIn("total >= threshold", text)
        path.write_text(text.replace("total >= threshold", "total > threshold"), encoding="utf-8")
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_shipping_exact_threshold", failed)
        self.assertIn("g_settle_exact_threshold", failed)
        self.assertNotIn("c_shipping_below_threshold", failed, "only the equality boundary should break")
        self.assertNotIn("g_settle_explicit_zero_discount", failed)

    def test_05_zero_swallowing_regression_is_rejected(self):
        workspace = self.make_workspace()
        path = workspace / "settings.py"
        text = path.read_text(encoding="utf-8")
        replacements = [
            ("DEFAULT_DISCOUNT if raw is None else", "DEFAULT_DISCOUNT if not raw else"),
            ("DEFAULT_SHIPPING_FEE if raw is None else", "DEFAULT_SHIPPING_FEE if not raw else"),
            ("DEFAULT_FREE_SHIPPING_THRESHOLD if raw is None else",
             "DEFAULT_FREE_SHIPPING_THRESHOLD if not raw else"),
        ]
        for old, new in replacements:
            self.assertIn(old, text)
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_settle_explicit_zero_discount",
            "g_settle_zero_shipping_fee",
            "g_settle_zero_threshold",
            "c_quote_explicit_zero_discount",
            "c_shipping_explicit_zero_fee",
            "c_shipping_explicit_zero_threshold",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_settle_default_discount", failed, "default values should still work")

    def test_06_pre_discount_shipping_regression_is_rejected(self):
        workspace = self.make_workspace()
        shutil.copyfile(INPUT / "settlement.py", workspace / "settlement.py")
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_settle_discount_drops_below_threshold", failed)
        self.assertIn("g_settle_custom_fee_and_threshold", failed)
        self.assertNotIn("g_settle_default_discount", failed)
        self.assertNotIn("g_settle_explicit_zero_discount", failed)

    def test_07_missing_syntax_error_and_raising_candidates_fail_cleanly(self):
        mutations = {}
        missing = self.make_workspace("missing")
        (missing / "pricing.py").unlink()
        mutations["missing_module"] = missing

        syntax = self.make_workspace("syntax")
        with (syntax / "pricing.py").open("a", encoding="utf-8") as stream:
            stream.write("\ndef broken(:\n    pass\n")
        mutations["syntax_error"] = syntax

        raising = self.make_workspace("raising")
        (raising / "pricing.py").write_text(
            "def quote(*args, **kwargs):\n    raise RuntimeError('boom')\n", encoding="utf-8"
        )
        mutations["raising_quote"] = raising

        for label, workspace in mutations.items():
            with self.subTest(candidate=label):
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                self.assertIn("c_quote_explicit_zero_discount", self.failed_ids(result))

    def test_08_malformed_return_values_are_rejected_without_checker_error(self):
        replacements = {
            "float_instead_of_string": (
                "return str(merchandise.quantize(CENT, rounding=ROUND_HALF_UP))",
                "return float(merchandise.quantize(CENT, rounding=ROUND_HALF_UP))",
            ),
            "decimal_object_not_json": (
                "return str(merchandise.quantize(CENT, rounding=ROUND_HALF_UP))",
                "return merchandise.quantize(CENT, rounding=ROUND_HALF_UP)",
            ),
        }
        for label, (old, new) in replacements.items():
            with self.subTest(candidate=label):
                workspace = self.make_workspace(label)
                path = workspace / "pricing.py"
                text = path.read_text(encoding="utf-8")
                self.assertIn(old, text)
                path.write_text(text.replace(old, new), encoding="utf-8")
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                self.assertIn("c_quote_explicit_zero_discount", self.failed_ids(result))

    def test_09_hanging_candidate_times_out_into_failed_checks(self):
        workspace = self.make_workspace()
        (workspace / "pricing.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        self.assertTrue(all(not item["passed"] for item in result["checks"]))
        self.assertEqual(result["checks"][0]["kind"], "goal")
        self.assertTrue(any("超时" in item["message"] for item in result["checks"]))

    def test_10_coupon_before_discount_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "pricing.py",
            "    discounted = value * count * (Decimal(1) - discount)\n"
            "    merchandise = max(Decimal(0), discounted - coupon)\n",
            "    discounted = (value - coupon) * count * (Decimal(1) - discount)\n"
            "    merchandise = max(Decimal(0), discounted)\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_quote_coupon_after_discount", failed)
        self.assertIn("g_settle_coupon_and_discount_order", failed)
        self.assertNotIn("c_quote_coupon_basic", failed, "one-unit coupon order is unchanged")

    def test_11_coupon_not_clamped_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "pricing.py",
            "    merchandise = max(Decimal(0), discounted - coupon)\n",
            "    merchandise = discounted - coupon\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_quote_coupon_clamped", failed)
        self.assertIn("c_quote_coupon_clamped_quantity_zero", failed)
        self.assertIn("g_settle_coupon_clamped_zero_shipping", failed)
        self.assertNotIn("c_quote_coupon_basic", failed)

    def test_12_coupon_not_rounded_with_merchandise_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "pricing.py",
            "    discounted = value * count * (Decimal(1) - discount)\n"
            "    merchandise = max(Decimal(0), discounted - coupon)\n",
            "    discounted = value * count * (Decimal(1) - discount)\n"
            "    rounded = discounted.quantize(CENT, rounding=ROUND_HALF_UP)\n"
            "    merchandise = max(Decimal(0), rounded - coupon)\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_quote_coupon_round_once", failed)
        self.assertIn("g_settle_coupon_rounding", failed)
        self.assertNotIn("c_quote_coupon_basic", failed)

    def test_13_coupon_ignored_for_shipping_threshold_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "settlement.py",
            "    merchandise = quote(amount, quantity, config)\n"
            "    shipping = shipping_for(Decimal(merchandise), quantity, config)\n",
            "    merchandise = quote(amount, quantity, config)\n"
            "    base = config if isinstance(config, dict) else {}\n"
            "    without_coupon = {key: value for key, value in base.items() if key != \"coupon\"}\n"
            "    shipping = shipping_for(Decimal(quote(amount, quantity, without_coupon)), quantity, config)\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_settle_coupon_drops_below_threshold", failed)
        self.assertNotIn("g_settle_default_discount", failed)
        self.assertNotIn("c_quote_coupon_after_discount", failed)

    def test_14_coupon_validation_swallowed_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "settings.py",
            '    return DEFAULT_COUPON if raw is None else as_decimal(raw, "coupon")\n',
            "    if raw is None:\n"
            "        return DEFAULT_COUPON\n"
            "    try:\n"
            '        return as_decimal(raw, "coupon")\n'
            "    except ValueError:\n"
            "        return DEFAULT_COUPON\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_invalid_quote_coupon_negative",
            "c_invalid_quote_coupon_nan",
            "c_invalid_quote_coupon_garbage",
            "c_invalid_quote_coupon_negative_when_quantity_zero",
            "c_invalid_settle_coupon_negative",
            "c_invalid_settle_coupon_when_quantity_zero",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("c_quote_coupon_basic", failed)
        self.assertNotIn("g_settle_coupon_drops_below_threshold", failed)

    def test_15_coupon_validated_late_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "pricing.py",
            "    discount = discount_for(config)\n"
            "    coupon = coupon_for(config)\n",
            "    discount = discount_for(config)\n"
            "    if count == 0:\n"
            '        return "0.00"\n'
            "    coupon = coupon_for(config)\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_invalid_quote_coupon_negative_when_quantity_zero", failed)
        self.assertIn("c_invalid_quote_coupon_garbage_when_quantity_zero", failed)
        self.assertNotIn("c_invalid_quote_coupon_negative", failed)


if __name__ == "__main__":
    unittest.main()
