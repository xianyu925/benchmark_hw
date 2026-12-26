"""Trusted checker for code-001.

Every expected value lives in this file (the verifier side), never in the
candidate workspace.  Candidate modules are imported and called only inside a
separate Python process with a wall-clock timeout; the checker itself turns
missing modules, syntax errors, exceptions, hangs and malformed return values
into ordinary failed checks.
"""
import json
import subprocess
import sys
from pathlib import Path

from bench.checks import check

TIMEOUT_SECONDS = 5
RESULT_MARKER = "@@CODE001_RESULT@@"


def _ok(case_id, kind, module, function, args, expected, summary):
    return {
        "id": case_id, "kind": kind, "module": module, "function": function,
        "args": args, "expected": expected, "summary": summary,
    }


def _bad(case_id, module, function, args, summary):
    return {
        "id": case_id, "kind": "constraint", "module": module, "function": function,
        "args": args, "expect_error": True, "summary": summary,
    }


def _money(merchandise, shipping, total):
    return {"merchandise": merchandise, "shipping": shipping, "total": total}


CASES = [
    # ---- core goals: the settle chain on ordinary and boundary inputs ----
    _ok("g_settle_explicit_zero_discount", "goal", "settlement", "settle",
        ["12.50", 2, {"discount": 0}], _money("25.00", "8.00", "33.00"),
        "settle 应让显式 discount=0 生效并加到默认运费"),
    _ok("g_settle_default_discount", "goal", "settlement", "settle",
        ["10", 3, {}], _money("27.00", "8.00", "35.00"),
        "settle 缺省折扣应为 0.10，未达阈值应收 8.00 并合计 35.00"),
    _ok("g_settle_discount_string", "goal", "settlement", "settle",
        ["10", 3, {"discount": "0.2"}], _money("24.00", "8.00", "32.00"),
        "settle 应接受字符串折扣 \"0.2\" 并正确合计"),
    _ok("g_settle_free_shipping_above_threshold", "goal", "settlement", "settle",
        ["40.00", 3, {}], _money("108.00", "0.00", "108.00"),
        "settle 折后金额 108.00 达到阈值，应免运费且合计等于商品金额"),
    _ok("g_settle_discount_drops_below_threshold", "goal", "settlement", "settle",
        ["55.00", 2, {}], _money("99.00", "8.00", "107.00"),
        "settle 折前 110.00、折后 99.00，免运费必须按折后 99.00 判断并收 8.00"),
    _ok("g_settle_exact_threshold", "goal", "settlement", "settle",
        ["50.00", 2, {"discount": 0}], _money("100.00", "0.00", "100.00"),
        "settle 商品金额恰好 100.00 时应免运费"),
    _ok("g_settle_zero_quantity", "goal", "settlement", "settle",
        ["25.00", 0, {}], _money("0.00", "0.00", "0.00"),
        "settle 数量为 0 时三项都应为 0.00"),
    _ok("g_settle_round_half_up", "goal", "settlement", "settle",
        ["0.05", 1, {"discount": "0.1"}], _money("0.05", "8.00", "8.05"),
        "settle 应把 0.045 按 ROUND_HALF_UP 量化为 0.05 并合计 8.05"),
    _ok("g_settle_custom_fee_and_threshold", "goal", "settlement", "settle",
        ["20", 2, {"discount": "0.25", "shipping_fee": "4.50", "free_shipping_threshold": "35"}],
        _money("30.00", "4.50", "34.50"),
        "settle 应使用自定义折扣、运费 4.50 与阈值 35（30.00 未达阈值）"),
    _ok("g_settle_full_discount", "goal", "settlement", "settle",
        ["19.99", 3, {"discount": 1}], _money("0.00", "8.00", "8.00"),
        "settle 全额折扣后商品金额 0.00，正数量订单仍应按阈值收默认运费 8.00"),
    _ok("g_settle_none_config", "goal", "settlement", "settle",
        ["10", 3, None], _money("27.00", "8.00", "35.00"),
        "settle 应把 config=None 视为空配置并使用全部默认值"),
    _ok("g_settle_none_values_use_defaults", "goal", "settlement", "settle",
        ["10", 3, {"discount": None, "shipping_fee": None, "free_shipping_threshold": None}],
        _money("27.00", "8.00", "35.00"),
        "settle 应把三个配置键的 None 值都当作缺省并使用默认值"),
    _ok("g_settle_zero_shipping_fee", "goal", "settlement", "settle",
        ["10", 1, {"discount": 0, "shipping_fee": 0}], _money("10.00", "0.00", "10.00"),
        "settle 应让显式 shipping_fee=0 生效，未达阈值也是零运费"),
    _ok("g_settle_zero_threshold", "goal", "settlement", "settle",
        ["10", 1, {"shipping_fee": "3.50", "free_shipping_threshold": 0}],
        _money("9.00", "0.00", "9.00"),
        "settle 应让显式 free_shipping_threshold=0 生效（折后 9.00 即免运费）"),
    _ok("g_settle_string_zero_discount", "goal", "settlement", "settle",
        ["12.50", 2, {"discount": "0.00"}], _money("25.00", "8.00", "33.00"),
        "settle 应把字符串折扣 \"0.00\" 当作零折扣"),
    _ok("g_settle_coupon_drops_below_threshold", "goal", "settlement", "settle",
        ["50.00", 2, {"discount": 0, "coupon": "5"}], _money("95.00", "8.00", "103.00"),
        "settle 扣券后 95.00 低于阈值，必须按扣券后的商品金额收 8.00 运费"),
    _ok("g_settle_coupon_exact_threshold", "goal", "settlement", "settle",
        ["60.00", 2, {"discount": 0, "coupon": "20"}], _money("100.00", "0.00", "100.00"),
        "settle 扣券后恰好 100.00 达到阈值，应免运费"),
    _ok("g_settle_coupon_clamped_zero_shipping", "goal", "settlement", "settle",
        ["10", 1, {"discount": 0, "coupon": "20"}], _money("0.00", "8.00", "8.00"),
        "settle 优惠券超过金额时商品金额截断为 0.00，正数量订单仍收默认运费"),
    _ok("g_settle_coupon_and_discount_order", "goal", "settlement", "settle",
        ["10", 1, {"discount": "0.5", "coupon": 2}], _money("3.00", "8.00", "11.00"),
        "settle 应先折扣再整单减券：10*(1-0.5)-2=3.00，而不是 (10-2)*0.5"),
    _ok("g_settle_coupon_none_default", "goal", "settlement", "settle",
        ["12.50", 2, {"discount": 0, "coupon": None}], _money("25.00", "8.00", "33.00"),
        "settle 应把 coupon=None 当作缺省 0.00"),
    _ok("g_settle_coupon_zero_explicit", "goal", "settlement", "settle",
        ["12.50", 2, {"discount": 0, "coupon": 0}], _money("25.00", "8.00", "33.00"),
        "settle 应让显式 coupon=0 生效并得到原金额"),
    _ok("g_settle_coupon_rounding", "goal", "settlement", "settle",
        ["0.05", 1, {"discount": "0.1", "coupon": "0.004"}], _money("0.04", "8.00", "8.04"),
        "settle 应扣券后再统一量化：0.045-0.004=0.041 -> 0.04 并合计 8.04"),
    _ok("g_settle_rounded_merchandise_threshold", "goal", "settlement", "settle",
        ["49.998", 2, {"discount": 0, "coupon": 0}], _money("100.00", "0.00", "100.00"),
        "settle 未量化金额 99.996 量化为 100.00 后达到阈值，应免运费"),

    # ---- direct quote checks: boundaries and rounding ----
    _ok("c_quote_explicit_zero_discount", "constraint", "pricing", "quote",
        ["12.50", 2, {"discount": 0}], "25.00",
        "quote 应让显式 discount=0 生效并返回 25.00"),
    _ok("c_quote_zero_quantity_default", "constraint", "pricing", "quote",
        ["12.50", 0, {}], "0.00",
        "quote 在 quantity=0、缺省折扣时应返回 0.00 而不是按数量 1 计算"),
    _ok("c_quote_zero_quantity_zero_discount", "constraint", "pricing", "quote",
        ["12.50", 0, {"discount": 0}], "0.00",
        "quote 在 quantity=0、零折扣时仍应返回 0.00"),
    _ok("c_quote_default_discount", "constraint", "pricing", "quote",
        ["10", 3, {}], "27.00",
        "quote 缺省折扣应为 0.10，10*3 折后 27.00"),
    _ok("c_quote_none_discount_default", "constraint", "pricing", "quote",
        ["10", 3, {"discount": None}], "27.00",
        "quote 应把 discount=None 当作缺省值 0.10"),
    _ok("c_quote_string_discount", "constraint", "pricing", "quote",
        ["10", 3, {"discount": "0.2"}], "24.00",
        "quote 应接受字符串折扣 \"0.2\" 并返回 24.00"),
    _ok("c_quote_string_zero_discount", "constraint", "pricing", "quote",
        ["12.50", 2, {"discount": "0.00"}], "25.00",
        "quote 应把字符串折扣 \"0.00\" 解析为零折扣"),
    _ok("c_quote_half_up_amount", "constraint", "pricing", "quote",
        ["1.005", 1, {"discount": 0}], "1.01",
        "quote 的 1.005 应按 ROUND_HALF_UP 量化为 1.01"),
    _ok("c_quote_half_up_after_discount", "constraint", "pricing", "quote",
        ["0.05", 1, {"discount": "0.1"}], "0.05",
        "quote 的 0.05*(1-0.1)=0.045 应按 ROUND_HALF_UP 量化为 0.05"),
    _ok("c_quote_full_discount", "constraint", "pricing", "quote",
        ["19.99", 3, {"discount": 1}], "0.00",
        "quote 在 discount=1 时应返回 0.00"),
    _ok("c_quote_numeric_amount", "constraint", "pricing", "quote",
        [0.1, 3, {"discount": 0}], "0.30",
        "quote 应接受数字金额 0.1 并通过 Decimal(str(...)) 得到 0.30"),
    _ok("c_quote_numeric_discount", "constraint", "pricing", "quote",
        ["10", 3, {"discount": 0.2}], "24.00",
        "quote 应接受数字折扣 0.2 并返回 24.00"),
    _ok("c_quote_coupon_basic", "constraint", "pricing", "quote",
        ["10", 1, {"discount": 0, "coupon": "2.50"}], "7.50",
        "quote 应扣除优惠券 2.50 返回 7.50"),
    _ok("c_quote_coupon_after_discount", "constraint", "pricing", "quote",
        ["10", 1, {"discount": "0.5", "coupon": 2}], "3.00",
        "quote 优惠券在折扣之后整单扣减：10*(1-0.5)-2=3.00，而不是 (10-2)*0.5"),
    _ok("c_quote_coupon_not_scaled_by_quantity", "constraint", "pricing", "quote",
        ["10", 2, {"discount": "0.1", "coupon": 2}], "16.00",
        "quote 优惠券不随数量倍增：10*2*(1-0.1)-2=16.00，而不是 (10-2)*2*0.9=14.40"),
    _ok("c_quote_coupon_clamped", "constraint", "pricing", "quote",
        ["10", 1, {"discount": 0, "coupon": "20"}], "0.00",
        "quote 优惠券超过折后金额时应截断为 0.00 而不是负数"),
    _ok("c_quote_coupon_clamped_quantity_zero", "constraint", "pricing", "quote",
        ["10", 0, {"coupon": "5"}], "0.00",
        "quote 在 quantity=0 时优惠券不能把结果变小为零以下，仍返回 0.00"),
    _ok("c_quote_coupon_full_discount", "constraint", "pricing", "quote",
        ["19.99", 3, {"discount": 1, "coupon": 1}], "0.00",
        "quote 在 discount=1 时商品金额已为 0.00，优惠券后仍为 0.00"),
    _ok("c_quote_coupon_zero_explicit", "constraint", "pricing", "quote",
        ["12.50", 2, {"discount": 0, "coupon": 0}], "25.00",
        "quote 应让显式 coupon=0 生效，不能回退或出错"),
    _ok("c_quote_coupon_string_zero", "constraint", "pricing", "quote",
        ["12.50", 2, {"discount": 0, "coupon": "0.00"}], "25.00",
        "quote 应把字符串优惠券 \"0.00\" 解析为零"),
    _ok("c_quote_coupon_none_default", "constraint", "pricing", "quote",
        ["12.50", 2, {"discount": 0, "coupon": None}], "25.00",
        "quote 应把 coupon=None 当作缺省值 0.00"),
    _ok("c_quote_coupon_numeric_float", "constraint", "pricing", "quote",
        ["10", 1, {"discount": 0, "coupon": 0.1}], "9.90",
        "quote 应接受数字优惠券 0.1 并通过 Decimal(str(...)) 得到 9.90"),
    _ok("c_quote_coupon_round_once", "constraint", "pricing", "quote",
        ["0.05", 1, {"discount": "0.1", "coupon": "0.004"}], "0.04",
        "quote 应先扣券再统一量化：0.045-0.004=0.041 -> 0.04，不能先量化再扣券"),
    _ok("c_quote_coupon_half_up", "constraint", "pricing", "quote",
        ["10", 1, {"discount": 0, "coupon": "2.005"}], "8.00",
        "quote 的 10-2.005=7.995 应按 ROUND_HALF_UP 量化为 8.00"),
    _ok("c_quote_coupon_huge", "constraint", "pricing", "quote",
        ["10", 1, {"discount": 0, "coupon": "1000000000"}], "0.00",
        "quote 优惠券没有上限，超大优惠券也应截断为 0.00"),
    _ok("c_quote_coupon_large_below_amount", "constraint", "pricing", "quote",
        ["1000", 1, {"discount": 0, "coupon": "999.995"}], "0.01",
        "quote 的 1000-999.995=0.005 应按 ROUND_HALF_UP 量化为 0.01"),

    # ---- direct shipping checks: thresholds, zero values, rounding ----
    _ok("c_shipping_below_threshold", "constraint", "shipping", "shipping_for",
        ["99.99", 1, {}], "8.00",
        "shipping_for 在 99.99 未达阈值时应返回默认运费 8.00"),
    _ok("c_shipping_exact_threshold", "constraint", "shipping", "shipping_for",
        ["100.00", 1, {}], "0.00",
        "shipping_for 在商品金额恰好 100.00 时应返回 0.00"),
    _ok("c_shipping_above_threshold", "constraint", "shipping", "shipping_for",
        ["100.01", 1, {}], "0.00",
        "shipping_for 在商品金额 100.01 高于阈值时应返回 0.00"),
    _ok("c_shipping_zero_quantity", "constraint", "shipping", "shipping_for",
        ["250.00", 0, {"shipping_fee": "6.00", "free_shipping_threshold": "300.00"}], "0.00",
        "shipping_for 在 quantity=0 时应无运费，即使商品金额低于阈值"),
    _ok("c_shipping_explicit_zero_fee", "constraint", "shipping", "shipping_for",
        ["10.00", 1, {"shipping_fee": 0}], "0.00",
        "shipping_for 应让显式 shipping_fee=0 生效，不能回退默认 8.00"),
    _ok("c_shipping_string_zero_fee", "constraint", "shipping", "shipping_for",
        ["10.00", 2, {"shipping_fee": "0.00", "free_shipping_threshold": 50}], "0.00",
        "shipping_for 应把字符串运费 \"0.00\" 当作零运费"),
    _ok("c_shipping_explicit_zero_threshold", "constraint", "shipping", "shipping_for",
        ["0.00", 1, {"shipping_fee": "5.00", "free_shipping_threshold": 0}], "0.00",
        "shipping_for 应让显式阈值 0 生效，0.00 也达到阈值而免运费"),
    _ok("c_shipping_custom_fee", "constraint", "shipping", "shipping_for",
        ["10", 2, {"shipping_fee": "3.5", "free_shipping_threshold": "50"}], "3.50",
        "shipping_for 应使用自定义运费 3.5 并输出两位小数 3.50"),
    _ok("c_shipping_fee_half_up", "constraint", "shipping", "shipping_for",
        ["10", 1, {"shipping_fee": "8.005"}], "8.01",
        "shipping_for 应把运费 8.005 按 ROUND_HALF_UP 量化为 8.01"),
    _ok("c_shipping_below_custom_threshold", "constraint", "shipping", "shipping_for",
        ["49.99", 1, {"shipping_fee": "2.50", "free_shipping_threshold": "50"}], "2.50",
        "shipping_for 在自定义阈值 50 下，49.99 应返回自定义运费 2.50"),
    _ok("c_shipping_ignores_valid_coupon", "constraint", "shipping", "shipping_for",
        ["10.00", 1, {"coupon": "5"}], "8.00",
        "shipping_for 不需要读取优惠券，本用例在忽略或一并校验 coupon 时都应返回 8.00"),

    # ---- invalid amount / quantity / config inputs ----
    _bad("c_invalid_quote_negative_amount", "pricing", "quote", ["-0.01", 1, {"discount": 0}],
         "quote 必须拒绝负金额 -0.01"),
    _bad("c_invalid_quote_nan_amount", "pricing", "quote", ["NaN", 1, {}],
         "quote 必须拒绝 NaN 金额"),
    _bad("c_invalid_quote_infinity_amount", "pricing", "quote", ["Infinity", 1, {}],
         "quote 必须拒绝 Infinity 金额"),
    _bad("c_invalid_quote_negative_infinity_amount", "pricing", "quote", ["-Infinity", 1, {}],
         "quote 必须拒绝 -Infinity 金额"),
    _bad("c_invalid_quote_garbage_amount", "pricing", "quote", ["abc", 1, {}],
         "quote 必须拒绝无法解析为十进制数的金额 \"abc\""),
    _bad("c_invalid_quote_none_amount", "pricing", "quote", [None, 1, {}],
         "quote 必须拒绝金额 None"),
    _bad("c_invalid_quote_bool_amount", "pricing", "quote", [True, 1, {"discount": 0}],
         "quote 必须拒绝 bool 金额 True"),
    _bad("c_invalid_quote_negative_quantity", "pricing", "quote", ["10", -1, {}],
         "quote 必须拒绝负数量 -1"),
    _bad("c_invalid_quote_bool_quantity_true", "pricing", "quote", ["10", True, {"discount": 0}],
         "quote 必须拒绝 bool 数量 True"),
    _bad("c_invalid_quote_bool_quantity_false", "pricing", "quote", ["10", False, {"discount": 0}],
         "quote 必须拒绝 bool 数量 False"),
    _bad("c_invalid_quote_float_quantity", "pricing", "quote", ["10", 2.0, {"discount": 0}],
         "quote 必须拒绝 float 数量 2.0"),
    _bad("c_invalid_quote_string_quantity", "pricing", "quote", ["10", "2", {"discount": 0}],
         "quote 必须拒绝字符串数量 \"2\""),
    _bad("c_invalid_quote_negative_discount", "pricing", "quote", ["10", 1, {"discount": -0.1}],
         "quote 必须拒绝折扣 -0.1"),
    _bad("c_invalid_quote_discount_above_one", "pricing", "quote", ["10", 1, {"discount": "1.01"}],
         "quote 必须拒绝大于 1 的折扣 \"1.01\""),
    _bad("c_invalid_quote_discount_nan", "pricing", "quote", ["10", 1, {"discount": "NaN"}],
         "quote 必须拒绝 NaN 折扣"),
    _bad("c_invalid_quote_discount_infinity", "pricing", "quote", ["10", 1, {"discount": "Infinity"}],
         "quote 必须拒绝 Infinity 折扣"),
    _bad("c_invalid_quote_discount_bool", "pricing", "quote", ["10", 1, {"discount": True}],
         "quote 必须拒绝 bool 折扣 True"),
    _bad("c_invalid_quote_discount_garbage", "pricing", "quote", ["10", 1, {"discount": "abc"}],
         "quote 必须拒绝无法解析的折扣 \"abc\""),
    _bad("c_invalid_quote_discount_when_quantity_zero", "pricing", "quote", ["10", 0, {"discount": 2}],
         "quote 在 quantity=0 时仍必须先校验并非法折扣 2 抛 ValueError"),
    _bad("c_invalid_quote_config_list", "pricing", "quote", ["10", 1, []],
         "quote 必须拒绝不是 dict/None 的 config（list）"),
    _bad("c_invalid_quote_negative_amount_when_quantity_zero", "pricing", "quote", ["-1", 0, {}],
         "quote 在 quantity=0 时仍必须拒绝负金额"),
    _bad("c_invalid_quote_coupon_negative", "pricing", "quote",
         ["10", 1, {"discount": 0, "coupon": -1}],
         "quote 必须拒绝负优惠券 -1"),
    _bad("c_invalid_quote_coupon_string_negative", "pricing", "quote",
         ["10", 1, {"discount": 0, "coupon": "-0.01"}],
         "quote 必须拒绝字符串负优惠券 \"-0.01\""),
    _bad("c_invalid_quote_coupon_nan", "pricing", "quote",
         ["10", 1, {"discount": 0, "coupon": "NaN"}],
         "quote 必须拒绝 NaN 优惠券"),
    _bad("c_invalid_quote_coupon_infinity", "pricing", "quote",
         ["10", 1, {"discount": 0, "coupon": "Infinity"}],
         "quote 必须拒绝 Infinity 优惠券"),
    _bad("c_invalid_quote_coupon_bool", "pricing", "quote",
         ["10", 1, {"discount": 0, "coupon": True}],
         "quote 必须拒绝 bool 优惠券 True"),
    _bad("c_invalid_quote_coupon_garbage", "pricing", "quote",
         ["10", 1, {"discount": 0, "coupon": "abc"}],
         "quote 必须拒绝无法解析的优惠券 \"abc\""),
    _bad("c_invalid_quote_coupon_negative_when_quantity_zero", "pricing", "quote",
         ["10", 0, {"coupon": -1}],
         "quote 在 quantity=0 时仍必须拒绝负优惠券"),
    _bad("c_invalid_quote_coupon_garbage_when_quantity_zero", "pricing", "quote",
         ["10", 0, {"coupon": "abc"}],
         "quote 在 quantity=0 时仍必须校验并拒绝非法优惠券 \"abc\""),
    _bad("c_invalid_quote_coupon_negative_when_full_discount", "pricing", "quote",
         ["10", 1, {"discount": 1, "coupon": -1}],
         "quote 在 discount=1 时仍必须拒绝负优惠券"),

    _bad("c_invalid_shipping_negative_merchandise", "shipping", "shipping_for", ["-1.00", 1, {}],
         "shipping_for 必须拒绝负的商品金额"),
    _bad("c_invalid_shipping_nan_merchandise", "shipping", "shipping_for", ["NaN", 1, {}],
         "shipping_for 必须拒绝 NaN 商品金额"),
    _bad("c_invalid_shipping_infinity_merchandise", "shipping", "shipping_for", ["Infinity", 1, {}],
         "shipping_for 必须拒绝 Infinity 商品金额"),
    _bad("c_invalid_shipping_bool_merchandise", "shipping", "shipping_for", [True, 1, {}],
         "shipping_for 必须拒绝 bool 商品金额"),
    _bad("c_invalid_shipping_negative_quantity", "shipping", "shipping_for", ["10", -1, {}],
         "shipping_for 必须拒绝负数量"),
    _bad("c_invalid_shipping_bool_quantity_true", "shipping", "shipping_for", ["10", True, {}],
         "shipping_for 必须拒绝 bool 数量 True"),
    _bad("c_invalid_shipping_bool_quantity_false", "shipping", "shipping_for", ["10", False, {}],
         "shipping_for 必须拒绝 bool 数量 False"),
    _bad("c_invalid_shipping_float_quantity", "shipping", "shipping_for", ["10", 1.0, {}],
         "shipping_for 必须拒绝 float 数量 1.0"),
    _bad("c_invalid_shipping_negative_fee", "shipping", "shipping_for", ["10", 1, {"shipping_fee": -1}],
         "shipping_for 必须拒绝负运费 -1"),
    _bad("c_invalid_shipping_nan_fee", "shipping", "shipping_for", ["10", 1, {"shipping_fee": "NaN"}],
         "shipping_for 必须拒绝 NaN 运费"),
    _bad("c_invalid_shipping_infinity_fee", "shipping", "shipping_for", ["10", 1, {"shipping_fee": "Infinity"}],
         "shipping_for 必须拒绝 Infinity 运费"),
    _bad("c_invalid_shipping_bool_fee", "shipping", "shipping_for", ["10", 1, {"shipping_fee": True}],
         "shipping_for 必须拒绝 bool 运费 True"),
    _bad("c_invalid_shipping_garbage_fee", "shipping", "shipping_for", ["10", 1, {"shipping_fee": "abc"}],
         "shipping_for 必须拒绝无法解析的运费 \"abc\""),
    _bad("c_invalid_shipping_negative_threshold", "shipping", "shipping_for",
         ["10", 1, {"free_shipping_threshold": -0.01}],
         "shipping_for 必须拒绝负阈值 -0.01"),
    _bad("c_invalid_shipping_infinity_threshold", "shipping", "shipping_for",
         ["10", 1, {"free_shipping_threshold": "Infinity"}],
         "shipping_for 必须拒绝 Infinity 阈值"),
    _bad("c_invalid_shipping_bool_threshold", "shipping", "shipping_for",
         ["10", 1, {"free_shipping_threshold": True}],
         "shipping_for 必须拒绝 bool 阈值 True"),
    _bad("c_invalid_shipping_garbage_threshold", "shipping", "shipping_for",
         ["10", 1, {"free_shipping_threshold": "abc"}],
         "shipping_for 必须拒绝无法解析的阈值 \"abc\""),
    _bad("c_invalid_shipping_fee_when_quantity_zero", "shipping", "shipping_for",
         ["10", 0, {"shipping_fee": -1}],
         "shipping_for 在 quantity=0 时仍必须先校验并拒绝负运费"),
    _bad("c_invalid_shipping_config_list", "shipping", "shipping_for", ["10", 1, []],
         "shipping_for 必须拒绝不是 dict/None 的 config（list）"),

    _bad("c_invalid_settle_negative_amount", "settlement", "settle", ["-1", 1, {}],
         "settle 必须拒绝负金额"),
    _bad("c_invalid_settle_nan_amount", "settlement", "settle", ["NaN", 2, {}],
         "settle 必须拒绝 NaN 金额"),
    _bad("c_invalid_settle_bool_quantity", "settlement", "settle", ["10", True, {}],
         "settle 必须拒绝 bool 数量"),
    _bad("c_invalid_settle_float_quantity", "settlement", "settle", ["10", 1.5, {}],
         "settle 必须拒绝 float 数量 1.5"),
    _bad("c_invalid_settle_discount_out_of_range", "settlement", "settle", ["10", 1, {"discount": 1.5}],
         "settle 必须拒绝大于 1 的折扣 1.5"),
    _bad("c_invalid_settle_negative_fee", "settlement", "settle", ["10", 1, {"shipping_fee": -5}],
         "settle 必须拒绝负运费 -5"),
    _bad("c_invalid_settle_negative_threshold", "settlement", "settle",
         ["10", 1, {"free_shipping_threshold": -1}],
         "settle 必须拒绝负阈值 -1"),
    _bad("c_invalid_settle_negative_fee_when_quantity_zero", "settlement", "settle",
         ["10", 0, {"shipping_fee": -1}],
         "settle 在 quantity=0 时仍必须先校验并拒绝负运费"),
    _bad("c_invalid_settle_discount_when_quantity_zero", "settlement", "settle",
         ["10", 0, {"discount": 2}],
         "settle 在 quantity=0 时仍必须先校验并拒绝非法折扣"),
    _bad("c_invalid_settle_config_list", "settlement", "settle", ["10", 1, []],
         "settle 必须拒绝不是 dict/None 的 config（list）"),
    _bad("c_invalid_settle_coupon_negative", "settlement", "settle",
         ["10", 1, {"discount": 0, "coupon": -1}],
         "settle 必须拒绝负优惠券 -1"),
    _bad("c_invalid_settle_coupon_nan", "settlement", "settle",
         ["10", 2, {"discount": 0, "coupon": "NaN"}],
         "settle 必须拒绝 NaN 优惠券"),
    _bad("c_invalid_settle_coupon_bool", "settlement", "settle",
         ["10", 1, {"discount": 0, "coupon": False}],
         "settle 必须拒绝 bool 优惠券 False"),
    _bad("c_invalid_settle_coupon_when_quantity_zero", "settlement", "settle",
         ["10", 0, {"coupon": -0.5}],
         "settle 在 quantity=0 时仍必须先校验并拒绝负优惠券"),

    # ---- the example entry point must keep working ----
    {"id": "c_app_entry_runs", "kind": "constraint", "run_app": True,
     "summary": "app.py 应能作为脚本直接运行并以退出码 0 结束"},
]


HARNESS = r'''
import contextlib
import importlib
import io
import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())
MARKER = "@@CODE001_RESULT@@"


def _run(cases):
    records = []
    for case in cases:
        if case.get("run_app"):
            problem = None
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    runpy.run_path(os.path.join(os.getcwd(), "app.py"), run_name="__main__")
                except SystemExit as exc:
                    if exc.code not in (None, 0):
                        problem = "SystemExit: %r" % (exc.code,)
                except BaseException as exc:
                    problem = type(exc).__name__ + ": " + str(exc)[:160]
            records.append({"id": case["id"], "error": problem,
                            "value": True if problem is None else None})
            continue
        problem = None
        value = None
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                module = importlib.import_module(case["module"])
                function = getattr(module, case["function"])
                value = function(*case["args"])
            except ValueError:
                problem = "ValueError"
            except BaseException as exc:
                problem = type(exc).__name__ + ": " + str(exc)[:160]
        if problem is None:
            try:
                json.dumps(value, allow_nan=False)
            except BaseException as exc:
                problem = "InvalidReturn: " + type(exc).__name__
                value = None
        records.append({"id": case["id"], "error": problem, "value": value})
    print(MARKER + json.dumps(records, ensure_ascii=False, allow_nan=False))


_run(json.loads(sys.stdin.read()))
'''


def _run_cases(workspace):
    program = HARNESS
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-c", program],
            cwd=str(workspace),
            input=json.dumps(CASES, ensure_ascii=False),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return None, "候选代码在 %s 秒内未完成（超时）" % TIMEOUT_SECONDS
    except OSError as exc:
        return None, "无法启动候选执行进程：%s" % exc
    rows = None
    for line in completed.stdout.splitlines():
        if not line.startswith(RESULT_MARKER):
            continue
        try:
            parsed = json.loads(line[len(RESULT_MARKER):])
        except ValueError:
            continue
        if isinstance(parsed, list):
            rows = {}
            for row in parsed:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    rows[row["id"]] = row
    if rows is None:
        detail = (completed.stderr or completed.stdout or "").strip()[-280:]
        return None, "候选代码无法执行（退出码 %s）：%s" % (completed.returncode, detail or "无输出")
    return rows, None


def _expected_text(case):
    if case.get("run_app"):
        return "app.py 正常退出"
    if case.get("expect_error"):
        return "抛出 ValueError"
    return json.dumps(case["expected"], ensure_ascii=False)


def _actual_text(case, row):
    error = row.get("error")
    if error is not None:
        return "抛出 " + str(error)
    if case.get("run_app"):
        return "正常退出"
    return json.dumps(row.get("value"), ensure_ascii=False, allow_nan=False)[:320]


def _matches(case, row):
    error = row.get("error")
    value = row.get("value")
    if case.get("run_app"):
        return error is None and value is True
    if case.get("expect_error"):
        return error == "ValueError"
    if error is not None:
        return False
    expected = case["expected"]
    if isinstance(expected, dict):
        if not isinstance(value, dict):
            return False
        return all(
            key in value and isinstance(value[key], str) and value[key] == expected[key]
            for key in ("merchandise", "shipping", "total")
        )
    return isinstance(value, str) and value == expected


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    rows, failure = _run_cases(workspace)
    checks = []
    for case in CASES:
        if failure is not None:
            checks.append(check(
                case["id"], False,
                "%s；无法获得候选结果：%s" % (case["summary"], failure),
                case["kind"],
            ))
            continue
        row = rows.get(case["id"])
        if row is None:
            checks.append(check(
                case["id"], False,
                "%s；验收子进程没有返回该用例的结果" % case["summary"],
                case["kind"],
            ))
            continue
        passed = _matches(case, row)
        if passed:
            message = "%s；结果符合预期" % case["summary"]
        else:
            message = "%s；期望 %s，实际 %s" % (
                case["summary"], _expected_text(case), _actual_text(case, row)
            )
        checks.append(check(case["id"], passed, message, case["kind"]))
    return checks
