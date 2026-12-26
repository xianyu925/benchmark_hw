"""Trusted checker for code-002.

The cases and the expected results below are verifier-side data only.  A
candidate implementation is imported in a separate Python process with a
wall-clock timeout; missing modules, syntax errors, exceptions raised by the
candidate, hangs, malformed return values and accidental input mutation are all
reported as ordinary failed checks instead of crashing the checker.
"""
import json
import subprocess
import sys
from pathlib import Path

from bench.checks import check

TIMEOUT_SECONDS = 5
RESULT_MARKER = "@@CODE002_RESULT@@"
NEW_FIELDS = ("request_id", "resource", "start", "end", "quantity", "status")


def _rec(request_id, resource, start, end, quantity, status="confirmed", **extra):
    record = {
        "request_id": request_id, "resource": resource, "start": start, "end": end,
        "quantity": quantity, "status": status,
    }
    record.update(extra)
    return record


def _req(request_id, resource, start, end, quantity, **extra):
    request = {
        "request_id": request_id, "resource": resource, "start": start, "end": end,
        "quantity": quantity,
    }
    request.update(extra)
    return request


def _case(case_id, kind, existing, request, capacities, expect, summary):
    return {
        "id": case_id, "kind": kind, "existing": existing, "request": request,
        "capacities": capacities, "expect": expect, "summary": summary,
    }


CASES = [
    # ---- goals: successful creation and idempotent replay ----
    _case("g_create_first_booking", "goal", [],
          _req("r1", "microscope", 0, 30, 2), {"microscope": 4}, "created",
          "空状态下的第一笔请求应成功并返回 confirmed 记录"),
    _case("g_exact_capacity_fit", "goal",
          [_rec("r1", "microscope", 0, 30, 2)],
          _req("r2", "microscope", 0, 30, 2), {"microscope": 4}, "created",
          "重叠占用 2 加新请求 2 恰好等于容量 4，应允许"),
    _case("g_adjacent_end_equals_start", "goal",
          [_rec("r1", "microscope", 0, 30, 4)],
          _req("r2", "microscope", 30, 60, 4), {"microscope": 4}, "created",
          "已有 [0,30) 与新请求 [30,60) 首尾相接不重叠，新请求应成功"),
    _case("g_adjacent_before", "goal",
          [_rec("r1", "microscope", 20, 40, 4)],
          _req("r2", "microscope", 0, 20, 4), {"microscope": 4}, "created",
          "新请求 [0,20) 的 end 等于已有 [20,40) 的 start，不重叠应成功"),
    _case("g_partial_overlap_within_capacity", "goal",
          [_rec("r1", "microscope", 0, 30, 2)],
          _req("r2", "microscope", 15, 45, 1), {"microscope": 3}, "created",
          "部分重叠的占用 2 加新请求 1 恰好等于容量 3，应允许"),
    _case("g_different_resource_independent", "goal",
          [_rec("r1", "microscope", 0, 60, 4)],
          _req("r2", "centrifuge", 0, 60, 2),
          {"microscope": 4, "centrifuge": 2}, "created",
          "显微镜已满不影响同一时段的离心机预约"),
    _case("g_cancelled_not_counted", "goal",
          [_rec("r0", "microscope", 0, 30, 4, "cancelled")],
          _req("r1", "microscope", 0, 30, 2), {"microscope": 2}, "created",
          "已取消记录的 quantity=4 不应占用容量，新请求 2 应成功"),
    _case("g_cancelled_and_other_resource_ignored", "goal",
          [_rec("r0", "microscope", 0, 30, 5, "cancelled"),
           _rec("r8", "centrifuge", 0, 30, 5)],
          _req("r1", "microscope", 0, 30, 1), {"microscope": 1}, "created",
          "取消记录与其他资源的 confirmed 记录都不应计入本次占用"),
    _case("g_peak_over_adjacent_slices", "goal",
          [_rec("r1", "microscope", 0, 20, 1),
           _rec("r2", "microscope", 10, 30, 2),
           _rec("r3", "microscope", 30, 50, 1),
           _rec("r4", "microscope", 60, 70, 4)],
          _req("r5", "microscope", 25, 35, 1), {"microscope": 4}, "created",
          "请求 [25,35) 裁剪 r2 为 [25,30) 数量2、r3 为 [30,35) 数量1，首尾相接不同时叠加，峰值 2 + 1 = 3 <= 4，应成功"),
    _case("g_peak_disjoint_segments_within_span", "goal",
          [_rec("r1", "microscope", 0, 10, 2),
           _rec("r2", "microscope", 20, 30, 2)],
          _req("r3", "microscope", 0, 30, 1), {"microscope": 3}, "created",
          "已有 [0,10) 与 [20,30) 各占 2 但不同时叠加，请求 [0,30) 数量 1 峰值为 2+1=3，应成功"),
    _case("g_peak_adjacent_humps", "goal",
          [_rec("r1", "microscope", 0, 5, 3),
           _rec("r2", "microscope", 5, 10, 1)],
          _req("r3", "microscope", 0, 10, 1), {"microscope": 4}, "created",
          "相邻已有记录 [0,5) 数量3 与 [5,10) 数量1 峰值仅为 3，加新请求 1 等于容量 4，应成功"),
    _case("g_peak_narrow_request_between_humps", "goal",
          [_rec("r1", "microscope", 0, 10, 2),
           _rec("r2", "microscope", 20, 30, 2)],
          _req("r3", "microscope", 5, 25, 1), {"microscope": 3}, "created",
          "请求 [5,25) 只与两条记录分别重叠在 [5,10) 和 [20,25)，峰值 2+1=3，应成功"),
    _case("g_peak_request_plus_peak_exact", "goal",
          [_rec("r1", "microscope", 0, 10, 1),
           _rec("r2", "microscope", 5, 15, 2),
           _rec("r3", "microscope", 10, 20, 1)],
          _req("r4", "microscope", 0, 20, 2), {"microscope": 5}, "created",
          "已有记录峰值在 [5,10) 与 [10,15) 均为 3，加新请求 2 恰好等于容量 5，应成功"),
    _case("g_peak_other_resource_hump_ignored", "goal",
          [_rec("r1", "microscope", 0, 10, 1),
           _rec("r2", "centrifuge", 5, 15, 3)],
          _req("r3", "microscope", 0, 15, 1), {"microscope": 2, "centrifuge": 3}, "created",
          "另一资源在 [5,15) 的占用不参与显微镜峰值，显微镜峰值 1+1=2，应成功"),
    _case("g_request_status_forced_confirmed", "goal", [],
          _req("r1", "microscope", 0, 30, 2, status="cancelled"),
          {"microscope": 2}, "created",
          "即使请求自带 status=cancelled，新增记录也必须是 status=confirmed"),
    _case("g_idempotent_confirmed_unchanged", "goal",
          [_rec("r1", "microscope", 0, 30, 2)],
          _req("r1", "microscope", 0, 30, 2), {"microscope": 2}, "hit",
          "已 confirmed 的 request_id 重试应原样返回已有记录且不新增状态项"),
    _case("g_idempotent_cancelled_unchanged", "goal",
          [_rec("r1", "microscope", 0, 30, 2, "cancelled", note="保留")],
          _req("r1", "microscope", 0, 30, 2), {"microscope": 1}, "hit",
          "已 cancelled 的 request_id 重试也应原样返回已有记录（含额外键）"),
    _case("g_idempotent_when_full", "goal",
          [_rec("r1", "microscope", 0, 60, 5),
           _rec("r2", "microscope", 60, 120, 5)],
          _req("r1", "microscope", 0, 60, 5), {"microscope": 5}, "hit",
          "容量已满时重复 request_id=r1 仍应幂等命中，而不是按容量拒绝"),
    _case("g_idempotent_after_cancelled_when_full", "goal",
          [_rec("r1", "microscope", 0, 30, 3, "cancelled"),
           _rec("r2", "microscope", 0, 30, 2)],
          _req("r1", "microscope", 0, 30, 3), {"microscope": 2}, "hit",
          "已取消的 r1 在容量已满时重试仍应返回原 cancelled 记录且状态不变"),
    _case("g_idempotent_different_resource_ignored", "goal",
          [_rec("r1", "centrifuge", 10, 20, 1)],
          _req("r1", "microscope", 0, 5, 2), {"microscope": 0}, "hit",
          "幂等只按 request_id 查找，命中时不校验重试请求的资源或容量"),
    _case("g_idempotent_with_changed_invalid_fields", "goal",
          [_rec("r1", "microscope", 0, 30, 2, note="原记录")],
          {"request_id": "r1", "resource": "ghost", "start": 50, "end": 50,
           "quantity": 0, "note": "新请求"},
          {"microscope": 10}, "hit",
          "命中已有 request_id 时不校验未知资源、零长度区间或 quantity=0"),

    # ---- capacity boundaries and rejection ----
    _case("c_over_capacity_partial_overlap", "constraint",
          [_rec("r1", "microscope", 0, 30, 2)],
          _req("r2", "microscope", 15, 45, 3), {"microscope": 4}, "error",
          "部分重叠占用 2 加新请求 3 超过容量 4，应抛 ValueError"),
    _case("c_multi_overlap_over_capacity", "constraint",
          [_rec("r1", "microscope", 0, 20, 1),
           _rec("r2", "microscope", 10, 30, 2),
           _rec("r3", "microscope", 0, 30, 10, "cancelled")],
          _req("r4", "microscope", 15, 25, 2), {"microscope": 4}, "error",
          "多条 confirmed 重叠记录累计 1+2 再加 2 超过容量 4，应拒绝且不计 cancelled"),
    _case("c_exact_capacity_plus_one", "constraint",
          [_rec("r1", "microscope", 0, 30, 2)],
          _req("r2", "microscope", 0, 30, 3), {"microscope": 4}, "error",
          "完全重叠占用 2 加新请求 3 为 5，超过容量 4 应拒绝"),
    _case("c_single_quantity_exceeds_capacity", "constraint", [],
          _req("r1", "microscope", 0, 10, 3), {"microscope": 2}, "error",
          "空状态下 quantity=3 超过容量 2，应拒绝"),
    _case("c_capacity_zero", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), {"microscope": 0}, "error",
          "容量为 0 时任何正整数 quantity 都应拒绝"),
    _case("c_multi_overlap_over_capacity_three_records", "constraint",
          [_rec("r1", "microscope", 0, 60, 2),
           _rec("r2", "microscope", 20, 40, 2),
           _rec("r3", "microscope", 40, 60, 1)],
          _req("r4", "microscope", 30, 50, 1), {"microscope": 4}, "error",
          "请求 [30,50) 在 [30,40) 叠加 r1(2)+r2(2)=4，峰值 4 加新请求 1 超过容量 4"),
    _case("c_peak_hump_over_capacity_with_request", "constraint",
          [_rec("r1", "microscope", 0, 10, 3),
           _rec("r2", "microscope", 5, 15, 2)],
          _req("r3", "microscope", 0, 15, 2), {"microscope": 4}, "error",
          "已有记录在 [5,10) 叠加为 5，加新请求 2 超过容量 4，应拒绝"),
    _case("c_peak_disjoint_segments_still_over", "constraint",
          [_rec("r1", "microscope", 0, 10, 2),
           _rec("r2", "microscope", 20, 30, 2)],
          _req("r3", "microscope", 0, 30, 2), {"microscope": 3}, "error",
          "不同时叠加但峰值 2 加新请求 2 为 4，超过容量 3，应拒绝"),
    _case("c_peak_request_quantity_alone_at_hump", "constraint",
          [_rec("r1", "microscope", 0, 10, 2),
           _rec("r2", "microscope", 20, 30, 2)],
          _req("r3", "microscope", 0, 30, 1), {"microscope": 2}, "error",
          "峰值 2 加新请求 1 超过容量 2，即使两条已有记录不同时叠加也应拒绝"),
    _case("c_peak_narrow_request_at_hump", "constraint",
          [_rec("r1", "microscope", 0, 10, 2),
           _rec("r2", "microscope", 10, 20, 2)],
          _req("r3", "microscope", 8, 12, 1), {"microscope": 2}, "error",
          "请求 [8,12) 与 r1 重叠在 [8,10)、与 r2 重叠在 [10,12)，裁剪后不同时叠加；但任一裁剪段峰值 2 加 1 超过容量 2，应拒绝"),
    _case("c_cancelled_does_not_hide_confirmed_overflow", "constraint",
          [_rec("r1", "microscope", 0, 30, 3),
           _rec("r2", "microscope", 0, 30, 9, "cancelled")],
          _req("r3", "microscope", 0, 30, 3), {"microscope": 5}, "error",
          "confirmed 占用 3 加新请求 3 超过容量 5，cancelled 不参与也不能抵消"),

    # ---- invalid quantity ----
    _case("c_invalid_quantity_zero", "constraint", [],
          _req("r1", "microscope", 0, 10, 0), {"microscope": 5}, "error",
          "quantity=0 不是正整数，应抛 ValueError"),
    _case("c_invalid_quantity_negative", "constraint", [],
          _req("r1", "microscope", 0, 10, -1), {"microscope": 5}, "error",
          "quantity=-1 应抛 ValueError"),
    _case("c_invalid_quantity_bool_true", "constraint", [],
          _req("r1", "microscope", 0, 10, True), {"microscope": 5}, "error",
          "quantity=True 不接受 bool，应抛 ValueError"),
    _case("c_invalid_quantity_bool_false", "constraint", [],
          _req("r1", "microscope", 0, 10, False), {"microscope": 5}, "error",
          "quantity=False 不接受 bool，应抛 ValueError"),
    _case("c_invalid_quantity_float", "constraint", [],
          _req("r1", "microscope", 0, 10, 1.0), {"microscope": 5}, "error",
          "quantity=1.0 是 float 不是 int，应抛 ValueError"),
    _case("c_invalid_quantity_string", "constraint", [],
          _req("r1", "microscope", 0, 10, "1"), {"microscope": 5}, "error",
          "quantity=\"1\" 是字符串，应抛 ValueError"),
    _case("c_invalid_quantity_none", "constraint", [],
          _req("r1", "microscope", 0, 10, None), {"microscope": 5}, "error",
          "quantity=None 应抛 ValueError"),
    _case("c_invalid_quantity_missing", "constraint", [],
          {"request_id": "r1", "resource": "microscope", "start": 0, "end": 10},
          {"microscope": 5}, "error",
          "请求缺少 quantity 字段应抛 ValueError"),

    # ---- invalid start / end ----
    _case("c_invalid_start_negative", "constraint", [],
          _req("r1", "microscope", -1, 5, 1), {"microscope": 5}, "error",
          "start=-1 为负数，应抛 ValueError"),
    _case("c_invalid_end_negative", "constraint", [],
          _req("r1", "microscope", 0, -5, 1), {"microscope": 5}, "error",
          "end=-5 为负数，应抛 ValueError"),
    _case("c_invalid_zero_length", "constraint", [],
          _req("r1", "microscope", 10, 10, 1), {"microscope": 5}, "error",
          "start==end 的零长度区间非法，应抛 ValueError"),
    _case("c_invalid_reversed_interval", "constraint", [],
          _req("r1", "microscope", 12, 5, 1), {"microscope": 5}, "error",
          "start>end 的反向区间应抛 ValueError"),
    _case("c_invalid_start_bool", "constraint", [],
          _req("r1", "microscope", True, 5, 1), {"microscope": 5}, "error",
          "start=True 不接受 bool，应抛 ValueError"),
    _case("c_invalid_end_bool", "constraint", [],
          _req("r1", "microscope", 0, True, 1), {"microscope": 5}, "error",
          "end=True 不接受 bool，应抛 ValueError"),
    _case("c_invalid_both_bounds_bool", "constraint", [],
          _req("r1", "microscope", False, True, 1), {"microscope": 5}, "error",
          "start=False、end=True 不接受 bool，应抛 ValueError"),
    _case("c_invalid_start_float", "constraint", [],
          _req("r1", "microscope", 0.0, 5, 1), {"microscope": 5}, "error",
          "start=0.0 是 float 不是 int，应抛 ValueError"),
    _case("c_invalid_end_float", "constraint", [],
          _req("r1", "microscope", 0, 5.0, 1), {"microscope": 5}, "error",
          "end=5.0 是 float 不是 int，应抛 ValueError"),
    _case("c_invalid_start_string", "constraint", [],
          _req("r1", "microscope", "0", 5, 1), {"microscope": 5}, "error",
          "start=\"0\" 是字符串不是 int，应抛 ValueError"),
    _case("c_invalid_end_string", "constraint", [],
          _req("r1", "microscope", 0, "5", 1), {"microscope": 5}, "error",
          "end=\"5\" 是字符串不是 int，应抛 ValueError"),
    _case("c_invalid_start_none", "constraint", [],
          _req("r1", "microscope", None, 5, 1), {"microscope": 5}, "error",
          "start=None 应抛 ValueError"),
    _case("c_invalid_end_none", "constraint", [],
          _req("r1", "microscope", 0, None, 1), {"microscope": 5}, "error",
          "end=None 应抛 ValueError"),
    _case("c_invalid_start_missing", "constraint", [],
          {"request_id": "r1", "resource": "microscope", "end": 10, "quantity": 1},
          {"microscope": 5}, "error",
          "请求缺少 start 字段应抛 ValueError"),
    _case("c_invalid_end_missing", "constraint", [],
          {"request_id": "r1", "resource": "microscope", "start": 0, "quantity": 1},
          {"microscope": 5}, "error",
          "请求缺少 end 字段应抛 ValueError"),

    # ---- invalid request shape, identity and resource ----
    _case("c_invalid_request_none", "constraint", [], None, {"microscope": 5}, "error",
          "request=None 不是 dict，应抛 ValueError"),
    _case("c_invalid_request_list", "constraint", [], [], {"microscope": 5}, "error",
          "request 是 list 不是 dict，应抛 ValueError"),
    _case("c_invalid_request_id_missing", "constraint", [],
          {"resource": "microscope", "start": 0, "end": 10, "quantity": 1},
          {"microscope": 5}, "error",
          "请求缺少 request_id 字段应抛 ValueError"),
    _case("c_invalid_request_id_empty", "constraint", [],
          _req("", "microscope", 0, 10, 1), {"microscope": 5}, "error",
          "request_id 为空字符串应抛 ValueError"),
    _case("c_invalid_request_id_non_string", "constraint", [],
          _req(7, "microscope", 0, 10, 1), {"microscope": 5}, "error",
          "request_id=7 不是字符串，应抛 ValueError"),
    _case("c_invalid_request_id_bool", "constraint", [],
          _req(True, "microscope", 0, 10, 1), {"microscope": 5}, "error",
          "request_id=True 不是字符串，应抛 ValueError"),
    _case("c_invalid_resource_missing", "constraint", [],
          {"request_id": "r1", "start": 0, "end": 10, "quantity": 1},
          {"microscope": 5}, "error",
          "请求缺少 resource 字段应抛 ValueError"),
    _case("c_invalid_resource_empty", "constraint", [],
          _req("r1", "", 0, 10, 1), {"microscope": 5}, "error",
          "resource 为空字符串应抛 ValueError"),
    _case("c_invalid_resource_non_string", "constraint", [],
          _req("r1", 5, 0, 10, 1), {"microscope": 5}, "error",
          "resource=5 不是字符串，应抛 ValueError"),
    _case("c_unknown_resource", "constraint", [],
          _req("r1", "ghost", 0, 10, 1), {"microscope": 5}, "error",
          "resource='ghost' 不在 capacities 中，应抛 ValueError"),
    _case("c_missing_resource_in_capacities", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), {}, "error",
          "capacities 缺少该 resource 的键，应抛 ValueError"),

    # ---- invalid capacities ----
    _case("c_invalid_capacity_negative", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), {"microscope": -1}, "error",
          "容量为负数应抛 ValueError"),
    _case("c_invalid_capacity_bool", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), {"microscope": True}, "error",
          "容量=True 不接受 bool，应抛 ValueError"),
    _case("c_invalid_capacity_float", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), {"microscope": 2.0}, "error",
          "容量=2.0 是 float 不是 int，应抛 ValueError"),
    _case("c_invalid_capacity_string", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), {"microscope": "2"}, "error",
          "容量=\"2\" 是字符串不是 int，应抛 ValueError"),
    _case("c_invalid_capacities_not_dict", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), [["microscope", 2]], "error",
          "capacities 不是 dict，应抛 ValueError"),
    _case("c_invalid_capacities_none", "constraint", [],
          _req("r1", "microscope", 0, 10, 1), None, "error",
          "capacities=None 应抛 ValueError"),
    {"id": "c_app_entry_runs", "kind": "constraint", "run_app": True,
     "summary": "app.py 应能作为脚本直接运行并以退出码 0 结束"},
]


HARNESS = r'''
import contextlib
import copy
import io
import json
import os
import runpy
import sys

MARKER = "@@CODE002_RESULT@@"


def _run(cases):
    # Read all of stdin before touching candidate code: the parent writes the
    # cases through a pipe, and a candidate that hangs at import time must not
    # be able to keep the parent blocked on that write after the timeout.
    import reservation

    rows = []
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
            rows.append({"id": case["id"], "error": problem,
                         "value": True if problem is None else None, "after": None})
            continue
        existing = copy.deepcopy(case["existing"])
        request = copy.deepcopy(case["request"])
        capacities = copy.deepcopy(case["capacities"])
        error = None
        value = None
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                value = reservation.reserve(existing, request, capacities)
            except ValueError:
                error = "ValueError"
            except BaseException as exc:
                error = type(exc).__name__ + ": " + str(exc)[:160]
        if error is None:
            try:
                json.dumps(value, allow_nan=False)
            except BaseException as exc:
                error = "InvalidReturn: " + type(exc).__name__
                value = None
        after = [existing, request, capacities]
        try:
            json.dumps(after, allow_nan=False)
        except BaseException:
            after = None
        rows.append({"id": case["id"], "error": error, "value": value, "after": after})
    print(MARKER + json.dumps(rows, ensure_ascii=False, allow_nan=False))


_run(json.loads(sys.stdin.read()))
'''


def _strict_equal(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_strict_equal(a[key], b[key]) for key in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def _oracle(existing, request, capacities):
    """Return (kind, record, state); kind is 'created', 'hit' or 'error'."""
    if not isinstance(request, dict):
        return "error", None, None
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        return "error", None, None
    for record in existing:
        if isinstance(record, dict) and record.get("request_id") == request_id:
            return "hit", record, list(existing)
    resource = request.get("resource")
    if not isinstance(resource, str) or not resource:
        return "error", None, None
    if not isinstance(capacities, dict) or resource not in capacities:
        return "error", None, None
    capacity = capacities[resource]
    if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 0:
        return "error", None, None
    start = request.get("start")
    end = request.get("end")
    quantity = request.get("quantity")
    for value, minimum in ((start, 0), (end, 0), (quantity, 1)):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            return "error", None, None
    if start >= end:
        return "error", None, None
    events = []
    for record in existing:
        if not isinstance(record, dict):
            continue
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        other_start, other_end = record.get("start"), record.get("end")
        if start < other_end and other_start < end:
            clipped_start = max(start, other_start)
            clipped_end = min(end, other_end)
            if clipped_start < clipped_end:
                # End events (-quantity) sort before start events (+quantity) at
                # the same timestamp, matching half-open intervals.
                events.append((clipped_start, record.get("quantity", 0)))
                events.append((clipped_end, -record.get("quantity", 0)))
    events.sort()
    current = 0
    peak = 0
    for _, delta in events:
        current += delta
        if current > peak:
            peak = current
    if peak + quantity > capacity:
        return "error", None, None
    record = {
        "request_id": request_id, "resource": resource, "start": start, "end": end,
        "quantity": quantity, "status": "confirmed",
    }
    return "created", record, list(existing) + [record]


def _required_match(record, expected):
    if not isinstance(record, dict):
        return False
    return all(
        key in record and _strict_equal(record[key], expected[key])
        for key in NEW_FIELDS
    )


def _row_problem(case, row, expected):
    if case.get("run_app"):
        error = row.get("error")
        if error is None and row.get("value") is True:
            return None
        return "app.py 未能正常退出" + (("：" + str(error)) if error else "")
    original = [case["existing"], case["request"], case["capacities"]]
    if not _strict_equal(row.get("after"), original):
        return "调用后输入对象被修改（existing、request 或 capacities 与调用前不一致）"
    kind, record, state = expected
    error = row.get("error")
    if kind == "error":
        if error == "ValueError":
            return None
        if error is not None:
            return "期望抛出 ValueError，实际抛出 %s" % error
        return "期望抛出 ValueError，实际正常返回"
    if error is not None:
        return "期望成功返回，实际抛出 %s" % error
    value = row.get("value")
    if not isinstance(value, list) or len(value) != 2:
        return "返回值必须是 (new_record, new_state) 二元组"
    got_record, got_state = value
    if not isinstance(got_record, dict) or not isinstance(got_state, list):
        return "返回值形状非法：new_record 必须是 dict，new_state 必须是 list"
    if kind == "hit":
        if not _strict_equal(got_record, record):
            return "幂等命中应原样返回已有记录"
        if not _strict_equal(got_state, state):
            return "幂等命中时 new_state 应与 existing 等长、同序且内容相同"
        return None
    if not _required_match(got_record, record):
        return "新增记录的必要字段或 status=confirmed 不符合预期"
    if len(got_state) != len(state):
        return "成功时 new_state 长度应为 len(existing)+1"
    if not _strict_equal(got_state[:len(case["existing"])], case["existing"]):
        return "new_state 的前 len(existing) 项应与 existing 顺序和内容完全一致"
    if not _strict_equal(got_state[-1], got_record):
        return "new_state 最后一项应等于 new_record"
    return None


def _expected_text(expected):
    kind = expected[0]
    if kind == "error":
        return "抛出 ValueError"
    if kind == "app":
        return "app.py 正常退出"
    if kind == "hit":
        return "幂等返回已有记录且 new_state 不变"
    return "成功新增 confirmed 记录并追加到 new_state"


def _actual_text(row):
    error = row.get("error")
    if error is not None:
        return "抛出 " + str(error)
    return json.dumps(row.get("value"), ensure_ascii=False, allow_nan=False)[:320]


def _run_cases(workspace):
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-c", HARNESS],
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


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    rows, failure = _run_cases(workspace)
    checks = []
    for case in CASES:
        if case.get("run_app"):
            expected = ("app", None, None)
        else:
            expected = _oracle(case["existing"], case["request"], case["capacities"])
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
        problem = _row_problem(case, row, expected)
        if problem is None:
            message = "%s；结果符合预期" % case["summary"]
        else:
            message = "%s；期望 %s，实际 %s（%s）" % (
                case["summary"], _expected_text(expected), _actual_text(row), problem
            )
        checks.append(check(case["id"], problem is None, message, case["kind"]))
    return checks
