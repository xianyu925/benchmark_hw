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
PLAN_TIMEOUT_SECONDS = 8
RESULT_MARKER = "@@CODE002_RESULT@@"
PLAN_RESULT_MARKER = "@@CODE002_PLAN_RESULT@@"
NEW_FIELDS = ("request_id", "resource", "start", "end", "quantity", "status")
PLAN_RECORD_FIELDS = ("request_id", "resource", "start", "end", "quantity", "status")
PLAN_OPTION_FIELDS = ("resource", "start", "end", "quantity")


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


def _opt(resource, start, end, quantity):
    return {"resource": resource, "start": start, "end": end, "quantity": quantity}


def _cand(request_id, profit, *options):
    return {"request_id": request_id, "profit": profit, "options": list(options)}


def _pcase(case_id, kind, existing, candidates, capacities, summary, conflicts=None,
           call="keyword", optimum=None, expect="ok"):
    case = {
        "id": case_id, "kind": kind, "existing": existing, "candidates": candidates,
        "capacities": capacities, "conflicts": conflicts, "call": call,
        "expect": expect, "summary": summary,
    }
    if optimum is not None:
        case["optimum"] = optimum
    return case


def _sweep_ok(by_resource, capacities):
    """Independent occupancy check for (resource -> [(start, end, quantity)])."""
    for resource, records in by_resource.items():
        if resource not in capacities:
            return False
        capacity = capacities[resource]
        events = []
        for start, end, quantity in records:
            events.append((start, 1, quantity))
            events.append((end, 0, -quantity))
        events.sort(key=lambda item: (item[0], item[1]))
        current = 0
        for _, _, delta in events:
            current += delta
            if current > capacity:
                return False
    return True


class _Lcg:
    """Small deterministic generator so case data is stable across Python versions."""

    def __init__(self, seed):
        self.state = seed & 0xFFFFFFFF

    def next(self):
        self.state = (1664525 * self.state + 1013904223) & 0xFFFFFFFF
        return self.state

    def randint(self, low, high):
        return low + self.next() % (high - low + 1)

    def choice(self, items):
        return items[self.next() % len(items)]

    def sample(self, items, count):
        pool = list(items)
        picked = []
        for _ in range(count):
            picked.append(pool.pop(self.next() % len(pool)))
        return picked


def _random_plan_cases():
    rng = _Lcg(0x002C0DE)
    cases = []
    for index in range(48):
        resource_count = rng.randint(1, 3)
        resources = ["r%d" % number for number in range(resource_count)]
        capacities = {name: rng.randint(0, 4) for name in resources}
        existing = []
        next_existing = 0
        for _ in range(rng.randint(0, 3)):
            resource = rng.choice(resources)
            start = rng.randint(0, 8)
            end = start + rng.randint(1, 6)
            quantity = rng.randint(1, 3)
            status = rng.choice(["confirmed", "confirmed", "cancelled"])
            if status == "confirmed":
                records = [
                    (record["start"], record["end"], record["quantity"])
                    for record in existing
                    if record["resource"] == resource and record["status"] == "confirmed"
                ]
                records.append((start, end, quantity))
                if not _sweep_ok({resource: records}, capacities):
                    continue
            existing.append(_rec(
                "e%d" % next_existing, resource, start, end, quantity, status
            ))
            next_existing += 1
        count = rng.randint(1, 6)
        candidates = []
        for c_index in range(count):
            options = []
            for _ in range(rng.randint(1, 4)):
                resource = rng.choice(resources)
                start = rng.randint(0, 8)
                end = start + rng.randint(1, 5)
                options.append(_opt(resource, start, end, rng.randint(1, 3)))
            candidates.append(_cand(
                "c%d" % c_index, rng.randint(1, 12), *options
            ))
        ids = [candidate["request_id"] for candidate in candidates]
        conflicts = []
        for _ in range(rng.randint(0, count)):
            if count < 2:
                break
            left, right = rng.sample(ids, 2)
            conflicts.append([left, right])
            if rng.randint(0, 4) == 0:
                conflicts.append([right, left])
        call = "keyword"
        if not conflicts and rng.randint(0, 5) == 0:
            call = "omit"
        cases.append(_pcase(
            "p_random_%03d" % index, "goal", existing, candidates, capacities,
            "随机小规模用例：应由穷举 oracle 校验最优收益、可行性与规范化输出",
            conflicts=conflicts, call=call,
        ))
    return cases


def _large_knapsack_case():
    rng = _Lcg(0x002A)
    capacities = {"spectrometer": 14, "unused": 5}
    existing = [
        _rec("old0", "spectrometer", 0, 10, 3),
        _rec("old1", "spectrometer", 60, 70, 3),
        _rec("old2", "spectrometer", 20, 50, 9, "cancelled"),
        _rec("old3", "unused", 22, 48, 4),
    ]
    candidates = []
    for index in range(30):
        profit = rng.randint(5, 45)
        options = []
        for _ in range(4):
            quantity = rng.choice([2, 3, 4, 5])
            options.append(_opt(
                "spectrometer", 20 + (index % 3), 40 + (_ % 4), quantity
            ))
        candidates.append(_cand("s%02d" % index, profit, *options))
    return _pcase(
        "pl_knapsack_core_30", "goal", existing, candidates, capacities,
        "30 候选×4 选项共享瓶颈时段的多选背包大规模用例（DP 独立确认为 271）",
        conflicts=None, call="omit", optimum=271,
    )


def _large_conflict_case():
    rng = _Lcg(0xBEEF)
    groups, group_size = 10, 3
    candidates = []
    for index in range(groups * group_size):
        profit = rng.randint(5, 40)
        quantities = rng.sample([1, 2, 3, 4], 4)
        options = [_opt("optics", 0, 30, quantity) for quantity in quantities]
        candidates.append(_cand("m%02d" % index, profit, *options))
    ids = [candidate["request_id"] for candidate in candidates]
    conflicts = []
    for group in range(groups):
        base = group * group_size
        for left in range(group_size):
            for right in range(left + 1, group_size):
                conflicts.append([ids[base + left], ids[base + right]])
    for group in range(groups - 1):
        conflicts.append([
            ids[group * group_size + (group % group_size)],
            ids[(group + 1) * group_size + ((group + 1) % group_size)],
        ])
    conflicts.append([conflicts[-1][1], conflicts[-1][0]])
    return _pcase(
        "pl_conflict_cliques_30", "goal", [], candidates, {"optics": 20},
        "30 候选三角冲突链大规模用例（重复/反向冲突规范化，链上 DP 独立确认为 272）",
        conflicts=conflicts, call="positional", optimum=272,
    )


def _large_disjoint_case():
    rng = _Lcg(0xD150)
    existing = []
    capacities = {}
    candidates = []
    conflicts = []
    for group in range(6):
        resource = "lab%d" % group
        capacities[resource] = 10
        existing.append(_rec("old%d" % group, resource, 20, 30, 2))
        existing.append(_rec("can%d" % group, resource, 10, 50, 7, "cancelled"))
        ids = []
        for member in range(5):
            request_id = "g%dc%d" % (group, member)
            ids.append(request_id)
            profit = rng.randint(5, 45)
            options = []
            for _ in range(4):
                options.append(_opt(
                    resource, 18 + rng.randint(0, 3), 40 + rng.randint(0, 4),
                    rng.choice([1, 2, 3, 4]),
                ))
            candidates.append(_cand(request_id, profit, *options))
        for _ in range(2):
            left, right = rng.sample(ids, 2)
            conflicts.append([left, right])
    return _pcase(
        "pl_disjoint_groups_30", "goal", existing, candidates, capacities,
        "6 个独立资源组×5 候选的大规模用例（逐组穷举独立确认为 518）",
        conflicts=conflicts, call="keyword", optimum=518,
    )


def _large_zones_case():
    rng = _Lcg(0x7011)
    existing = []
    capacities = {}
    candidates = []
    conflicts = []
    zone_ids = []
    for zone in range(4):
        resource = "zone%d" % zone
        capacities[resource] = 8
        existing.append(_rec("old%d" % zone, resource, 0, 5, 2))
        existing.append(_rec("can%d" % zone, resource, 10, 40, 9, "cancelled"))
        ids = []
        for member in range(7):
            request_id = "z%d_%d" % (zone, member)
            ids.append(request_id)
            profit = rng.randint(4, 35)
            options = []
            for option_index in range(4):
                options.append(_opt(
                    resource, 10 + (member % 3), 30 + (option_index % 3) * 2,
                    rng.choice([2, 3, 4]),
                ))
            candidates.append(_cand(request_id, profit, *options))
        for _ in range(3):
            left, right = rng.sample(ids, 2)
            conflicts.append([left, right])
        zone_ids.append(ids)
    for zone in range(4):
        conflicts.append([
            rng.choice(zone_ids[zone]), rng.choice(zone_ids[(zone + 1) % 4]),
        ])
    return _pcase(
        "pl_zones_28", "goal", existing, candidates, capacities,
        "4 个容量紧张资源区×7 候选、跨区冲突桥接的 28 候选大规模用例（最优收益 350）",
        conflicts=conflicts, call="keyword", optimum=350,
    )


def _large_multi_resource_case():
    rng = _Lcg(0xE2)
    resources = ("A", "B", "C")
    capacities = {name: rng.randint(3, 6) for name in resources}
    existing = []
    for index in range(5):
        resource = resources[index % 3]
        start = rng.randint(0, 60)
        end = start + rng.randint(5, 20)
        quantity = rng.randint(1, 2)
        status = "confirmed" if index % 3 != 2 else "cancelled"
        existing.append(_rec(
            "old%d" % index, resource, start, end, quantity, status
        ))
    if not _sweep_ok({
        resource: [
            (record["start"], record["end"], record["quantity"])
            for record in existing
            if record["resource"] == resource and record["status"] == "confirmed"
        ]
        for resource in resources
    }, capacities):
        existing = []
    windows = [(0, 25), (10, 35), (20, 45), (35, 60), (45, 70)]
    candidates = []
    for index in range(30):
        profit = rng.randint(4, 40)
        options = []
        for _ in range(4):
            resource = rng.choice(resources)
            start, end = rng.choice(windows)
            start += rng.randint(0, 6)
            end -= rng.randint(0, 5)
            if start >= end:
                end = start + 4
            options.append(_opt(resource, start, end, rng.randint(1, 3)))
        candidates.append(_cand("c%02d" % index, profit, *options))
    ids = [candidate["request_id"] for candidate in candidates]
    conflicts = []
    seen_pairs = set()
    for _ in range(18):
        left, right = rng.sample(ids, 2)
        key = (min(left, right), max(left, right))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        conflicts.append([left, right])
    return _pcase(
        "pl_multi_resource_30", "goal", existing, candidates, capacities,
        "3 资源×5 时间窗、30 候选×4 选项、带既有记录与 18 个冲突的大规模用例（最优收益 487）",
        conflicts=conflicts, call="keyword", optimum=487,
    )


def _large_plan_cases():
    return [
        _large_knapsack_case(),
        _large_conflict_case(),
        _large_disjoint_case(),
        _large_zones_case(),
        _large_multi_resource_case(),
    ]


PLAN_CASES = [
    # ---- valid plan goals ----
    _pcase(
        "p_empty_candidates", "goal",
        [_rec("old1", "microscope", 0, 30, 2),
         _rec("old2", "microscope", 0, 30, 3, "cancelled")],
        [], {"microscope": 4},
        "空候选列表应返回空选择与利润 0", call="omit",
    ),
    _pcase(
        "p_single_basic", "goal",
        [_rec("old1", "centrifuge", 0, 10, 1)],
        [_cand("c1", 7, _opt("microscope", 0, 10, 2))],
        {"microscope": 4, "centrifuge": 2},
        "单候选单选项应被选中并返回规范化 confirmed 记录", call="omit",
    ),
    _pcase(
        "p_existing_peak_not_sum_and_adjacent", "goal",
        [_rec("e1", "microscope", 0, 10, 2),
         _rec("e2", "microscope", 20, 30, 2)],
        [_cand("a", 10,
               _opt("microscope", 0, 30, 1),
               _opt("microscope", 15, 25, 2)),
         _cand("b", 4, _opt("microscope", 30, 60, 3))],
        {"microscope": 3},
        "existing 不相交两段峰值 2 加 q1 可行但求和方法会误杀；[30,60) 与 existing 首尾相接可行",
        conflicts=[],
    ),
    _pcase(
        "p_existing_clip_option_choice", "goal",
        [_rec("e1", "microscope", 10, 20, 2),
         _rec("e2", "microscope", 15, 25, 2)],
        [_cand("a", 10,
               _opt("microscope", 0, 30, 1),
               _opt("microscope", 20, 30, 2)),
         _cand("b", 4, _opt("microscope", 0, 10, 4))],
        {"microscope": 4},
        "a 的宽选项因裁剪峰值 4+1>4 不可行，必须选 [20,30) 选项；b 与 existing 在 10 处首尾相接可行",
        conflicts=[],
    ),
    _pcase(
        "p_other_resource_and_cancelled", "goal",
        [_rec("e1", "microscope", 0, 60, 4),
         _rec("e2", "centrifuge", 0, 60, 9, "cancelled")],
        [_cand("a", 6, _opt("centrifuge", 0, 60, 2)),
         _cand("b", 5, _opt("centrifuge", 30, 60, 1)),
         _cand("c", 8, _opt("microscope", 0, 60, 1))],
        {"microscope": 4, "centrifuge": 3},
        "cancelled 不占容量、显微镜已满不挡离心机；a+b 恰好 2+1=3 可行，c 不可行",
        conflicts=[],
    ),
    _pcase(
        "p_same_range_quantity_options", "goal",
        [],
        [_cand("a", 9,
               _opt("microscope", 0, 10, 3),
               _opt("microscope", 0, 10, 1),
               _opt("microscope", 0, 10, 2)),
         _cand("b", 5, _opt("microscope", 0, 10, 1))],
        {"microscope": 2},
        "同区间不同 quantity 的选项应选择能同时容纳 b 的 q1 选项，总利润 14",
        conflicts=[],
    ),
    _pcase(
        "p_conflict_pick_higher", "goal",
        [],
        [_cand("a", 10, _opt("microscope", 0, 10, 1)),
         _cand("b", 6, _opt("microscope", 20, 30, 1)),
         _cand("c", 7, _opt("microscope", 40, 50, 1))],
        {"microscope": 5},
        "冲突链 a-b-c：应选不冲突的 a+c 利润 17，而非 b",
        conflicts=[["a", "b"], ["b", "c"]],
    ),
    _pcase(
        "p_conflict_missing_default", "goal",
        [],
        [_cand("a", 7, _opt("microscope", 0, 10, 1)),
         _cand("b", 5, _opt("microscope", 0, 10, 1))],
        {"microscope": 2},
        "省略 conflicts 参数等价于无冲突，两候选可同时选中利润 12",
        conflicts=None, call="omit",
    ),
    _pcase(
        "p_conflict_none_explicit", "goal",
        [],
        [_cand("a", 7, _opt("microscope", 0, 10, 1)),
         _cand("b", 5, _opt("microscope", 0, 10, 1))],
        {"microscope": 2},
        "显式 conflicts=None 等价于无冲突，两候选可同时选中利润 12",
        conflicts=None, call="keyword_none",
    ),
    _pcase(
        "p_conflict_unordered_duplicate", "goal",
        [],
        [_cand("a", 8, _opt("microscope", 0, 10, 1)),
         _cand("b", 5, _opt("microscope", 30, 40, 1))],
        {"microscope": 2},
        "重复且顺序相反的冲突对规范化后同一约束，只能选利润更高的 a",
        conflicts=[["b", "a"], ["a", "b"], ["b", "a"]], call="positional",
    ),
    _pcase(
        "p_conflict_option_independent", "goal",
        [],
        [_cand("a", 9, _opt("microscope", 0, 10, 1),
               _opt("centrifuge", 0, 10, 1)),
         _cand("b", 6, _opt("microscope", 50, 60, 1))],
        {"microscope": 5, "centrifuge": 5},
        "冲突与选项无关：即使 a 选另一资源选项也不能与 b 同选，选 a 利润 9",
        conflicts=[["a", "b"]],
    ),
    _pcase(
        "p_sorted_request_ids_codepoint", "goal",
        [],
        [_cand(request_id, 1, _opt("room", index * 10, index * 10 + 5, 1))
         for index, request_id in enumerate(["b", "A", "10", "2", "a", "Z"])],
        {"room": 6},
        "selected_records 必须按 request_id 字符串字典序（码点）升序排列",
        conflicts=[], call="omit",
    ),
    _pcase(
        "p_multiple_optima_conflict", "goal",
        [],
        [_cand("a", 7, _opt("microscope", 0, 10, 1)),
         _cand("b", 7, _opt("microscope", 0, 10, 1))],
        {"microscope": 1},
        "容量只允许一个且利润相同：任意一个最优选择都应被接受",
        conflicts=[["a", "b"]],
    ),
    _pcase(
        "p_multiple_optima_option", "goal",
        [],
        [_cand("a", 9, _opt("microscope", 0, 10, 1),
               _opt("microscope", 10, 20, 1))],
        {"microscope": 1},
        "同一候选两个等价可行选项均最优，应接受任一选项",
        conflicts=[],
    ),
    _pcase(
        "p_skip_infeasible_candidates", "goal",
        [],
        [_cand("x", 5, _opt("a", 0, 10, 1)),
         _cand("y", 3, _opt("b", 0, 10, 1))],
        {"a": 0, "b": 1},
        "不可行选项不是校验错误：跳过 x，选择 y 得利润 3",
        conflicts=[],
    ),
    _pcase(
        "p_existing_cancelled_plan", "goal",
        [_rec("e1", "microscope", 0, 50, 9, "cancelled")],
        [_cand("a", 8, _opt("microscope", 0, 50, 2))],
        {"microscope": 2},
        "cancelled 既有记录不占容量，候选应可选中",
        conflicts=[],
    ),
    # ---- deterministic greedy traps ----
    _pcase(
        "p_greedy_fail_capacity_total", "goal",
        [],
        [_cand("big", 10, _opt("microscope", 0, 10, 2)),
         _cand("s1", 6, _opt("microscope", 0, 10, 1)),
         _cand("s2", 6, _opt("microscope", 0, 10, 1))],
        {"microscope": 2},
        "贪心选高利润 big(10) 只占 q2 得 10；最优为 s1+s2 得 12",
        conflicts=[],
    ),
    _pcase(
        "p_greedy_fail_interval_touching", "goal",
        [],
        [_cand("A", 10, _opt("microscope", 0, 10, 1)),
         _cand("B", 6, _opt("microscope", 0, 5, 1)),
         _cand("C", 6, _opt("microscope", 5, 10, 1))],
        {"microscope": 1},
        "贪心选长区间 A 得 10；最优为相邻不重叠的 B+C 得 12",
        conflicts=[],
    ),
    _pcase(
        "p_greedy_fail_option_placement", "goal",
        [],
        [_cand("A", 11, _opt("microscope", 0, 3, 1),
               _opt("microscope", 4, 8, 1)),
         _cand("B", 9, _opt("microscope", 0, 4, 1))],
        {"microscope": 1},
        "贪心按最小占用先选 A 的 [0,3) 会挡住 B；最优选 A 的 [4,8) 与 B 相邻共存得 20",
        conflicts=[],
    ),
    _pcase(
        "p_greedy_fail_conflict_star", "goal",
        [],
        [_cand("center", 10, _opt("microscope", 0, 10, 1)),
         _cand("leaf1", 6, _opt("microscope", 20, 30, 1)),
         _cand("leaf2", 6, _opt("microscope", 40, 50, 1))],
        {"microscope": 5},
        "贪心选冲突中心 center 得 10；最优选互不冲突的 leaf1+leaf2 得 12",
        conflicts=[["center", "leaf1"], ["center", "leaf2"]],
    ),
    _pcase(
        "p_greedy_fail_multi_option_groups", "goal",
        [],
        [_cand("c1", 8, _opt("microscope", 0, 10, 1),
               _opt("microscope", 10, 20, 1)),
         _cand("c2", 8, _opt("microscope", 0, 10, 1),
               _opt("microscope", 10, 20, 1)),
         _cand("c3", 5, _opt("microscope", 0, 20, 2))],
        {"microscope": 1},
        "c1/c2 可选不同半段共存得 16，不能贪心选中占满两段的 c3",
        conflicts=[],
    ),
    # ---- plan validation errors ----
    _pcase(
        "pc_candidates_not_list", "constraint", [], None, {"r": 2},
        "candidates=None 不是 list，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidates_dict", "constraint", [], {"a": 1}, {"r": 2},
        "candidates 是 dict 不是 list，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_not_dict", "constraint", [], [5], {"r": 2},
        "候选元素不是 dict，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_missing_request_id", "constraint", [],
        [{"profit": 5, "options": [_opt("r", 0, 10, 1)]}], {"r": 2},
        "候选缺少 request_id 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_missing_profit", "constraint", [],
        [{"request_id": "a", "options": [_opt("r", 0, 10, 1)]}], {"r": 2},
        "候选缺少 profit 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_missing_options", "constraint", [],
        [{"request_id": "a", "profit": 5}], {"r": 2},
        "候选缺少 options 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_extra_key", "constraint", [],
        [{"request_id": "a", "profit": 5, "options": [_opt("r", 0, 10, 1)],
          "note": "extra"}], {"r": 2},
        "候选含未知额外键应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_request_id_empty", "constraint", [],
        [_cand("", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "候选 request_id 为空字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_request_id_int", "constraint", [],
        [_cand(7, 5, _opt("r", 0, 10, 1))], {"r": 2},
        "候选 request_id=7 非字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_request_id_bool", "constraint", [],
        [_cand(True, 5, _opt("r", 0, 10, 1))], {"r": 2},
        "候选 request_id=True 非字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_duplicate_candidate_id", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1)),
         _cand("a", 4, _opt("r", 20, 30, 1))], {"r": 2},
        "候选 request_id 重复应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_id_collides_confirmed", "constraint",
        [_rec("a", "r", 0, 10, 1)],
        [_cand("a", 5, _opt("r", 20, 30, 1))], {"r": 2},
        "候选 request_id 与 existing confirmed 记录冲突应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_candidate_id_collides_cancelled", "constraint",
        [_rec("a", "r", 0, 10, 1, "cancelled")],
        [_cand("a", 5, _opt("r", 20, 30, 1))], {"r": 2},
        "候选 request_id 与 existing cancelled 记录冲突也应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_profit_zero", "constraint", [],
        [_cand("a", 0, _opt("r", 0, 10, 1))], {"r": 2},
        "profit=0 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_profit_negative", "constraint", [],
        [_cand("a", -3, _opt("r", 0, 10, 1))], {"r": 2},
        "profit 为负数应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_profit_bool", "constraint", [],
        [_cand("a", True, _opt("r", 0, 10, 1))], {"r": 2},
        "profit=True 不接受 bool，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_profit_float", "constraint", [],
        [_cand("a", 2.0, _opt("r", 0, 10, 1))], {"r": 2},
        "profit=2.0 是 float 不是 int，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_profit_string", "constraint", [],
        [_cand("a", "2", _opt("r", 0, 10, 1))], {"r": 2},
        "profit 为字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_options_empty", "constraint", [], [_cand("a", 5)], {"r": 2},
        "options 为空列表应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_options_more_than_four", "constraint", [],
        [_cand("a", 5, *[_opt("r", index * 10, index * 10 + 5, 1)
                        for index in range(5)])], {"r": 2},
        "options 超过 4 个应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_options_not_list", "constraint", [],
        [{"request_id": "a", "profit": 5,
          "options": _opt("r", 0, 10, 1)}], {"r": 2},
        "options 不是 list 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_not_dict", "constraint", [],
        [_cand("a", 5, [_opt("r", 0, 10, 1)])], {"r": 2},
        "option 不是 dict 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_missing_quantity", "constraint", [],
        [_cand("a", 5, {"resource": "r", "start": 0, "end": 10})], {"r": 2},
        "option 缺少 quantity 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_missing_resource", "constraint", [],
        [_cand("a", 5, {"start": 0, "end": 10, "quantity": 1})], {"r": 2},
        "option 缺少 resource 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_missing_start", "constraint", [],
        [_cand("a", 5, {"resource": "r", "end": 10, "quantity": 1})], {"r": 2},
        "option 缺少 start 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_missing_end", "constraint", [],
        [_cand("a", 5, {"resource": "r", "start": 0, "quantity": 1})], {"r": 2},
        "option 缺少 end 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_extra_key", "constraint", [],
        [_cand("a", 5, {"resource": "r", "start": 0, "end": 10, "quantity": 1,
                        "note": "x"})], {"r": 2},
        "option 含未知额外键应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_resource_empty", "constraint", [],
        [_cand("a", 5, _opt("", 0, 10, 1))], {"r": 2},
        "option resource 为空字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_resource_unknown", "constraint", [],
        [_cand("a", 5, _opt("ghost", 0, 10, 1))], {"r": 2},
        "option resource 不在 capacities 中应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_resource_non_string", "constraint", [],
        [_cand("a", 5, _opt(5, 0, 10, 1))], {"r": 2},
        "option resource=5 非字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_boundary_negative", "constraint", [],
        [_cand("a", 5, _opt("r", -1, 10, 1))], {"r": 2},
        "option start 为负数应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_zero_length", "constraint", [],
        [_cand("a", 5, _opt("r", 10, 10, 1))], {"r": 2},
        "option start==end 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_reversed", "constraint", [],
        [_cand("a", 5, _opt("r", 12, 5, 1))], {"r": 2},
        "option start>end 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_bool_boundary", "constraint", [],
        [_cand("a", 5, _opt("r", True, 10, 1))], {"r": 2},
        "option start=True 不接受 bool，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_float_boundary", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10.0, 1))], {"r": 2},
        "option end=10.0 不是 int，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_none_boundary", "constraint", [],
        [_cand("a", 5, _opt("r", None, 10, 1))], {"r": 2},
        "option start=None 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_quantity_zero", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 0))], {"r": 2},
        "option quantity=0 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_quantity_bool", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, True))], {"r": 2},
        "option quantity=True 不接受 bool，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_quantity_float", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1.0))], {"r": 2},
        "option quantity=1.0 不是 int，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_option_quantity_string", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, "1"))], {"r": 2},
        "option quantity 为字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_capacity_negative", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": -1},
        "被引用资源容量为负数应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_capacity_bool", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": True},
        "容量=True 不接受 bool，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_capacity_float", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2.0},
        "容量=2.0 不是 int，应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_capacity_string", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": "2"},
        "容量为字符串应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_capacities_not_dict", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], [["r", 2]],
        "capacities 不是 dict 应抛 ValueError", expect="error",
    ),
    _pcase(
        "pc_conflicts_not_list", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "conflicts 不是 list 应抛 ValueError",
        conflicts={"a": "b"}, expect="error",
    ),
    _pcase(
        "pc_conflict_not_pair_short", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "冲突对长度不是 2 应抛 ValueError",
        conflicts=[["a"]], expect="error",
    ),
    _pcase(
        "pc_conflict_not_pair_long", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1)),
         _cand("b", 4, _opt("r", 20, 30, 1))], {"r": 2},
        "冲突对长度不是 2 应抛 ValueError",
        conflicts=[["a", "b", "a"]], expect="error",
    ),
    _pcase(
        "pc_conflict_pair_not_list", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "冲突对不是 list 应抛 ValueError",
        conflicts=["ab"], expect="error",
    ),
    _pcase(
        "pc_conflict_id_non_string", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "冲突 id 非字符串应抛 ValueError",
        conflicts=[["a", 7]], expect="error",
    ),
    _pcase(
        "pc_conflict_self", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "自冲突 [a, a] 应抛 ValueError",
        conflicts=[["a", "a"]], expect="error",
    ),
    _pcase(
        "pc_conflict_unknown_id", "constraint", [],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "冲突引用未知候选 id 应抛 ValueError",
        conflicts=[["a", "ghost"]], expect="error",
    ),
    _pcase(
        "pc_conflict_existing_id", "constraint",
        [_rec("old", "r", 100, 110, 1)],
        [_cand("a", 5, _opt("r", 0, 10, 1))], {"r": 2},
        "冲突引用 existing 记录 id 而非候选 id 应抛 ValueError",
        conflicts=[["a", "old"]], expect="error",
    ),
] + _random_plan_cases() + _large_plan_cases()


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


PLAN_HARNESS = r'''
import contextlib
import copy
import io
import json
import sys

MARKER = "@@CODE002_PLAN_RESULT@@"


def _run(cases):
    import reservation

    rows = []
    for case in cases:
        existing = copy.deepcopy(case["existing"])
        candidates = copy.deepcopy(case["candidates"])
        capacities = copy.deepcopy(case["capacities"])
        conflicts = copy.deepcopy(case.get("conflicts"))
        try:
            before = json.dumps(
                [existing, candidates, capacities, conflicts],
                sort_keys=True, allow_nan=False,
            )
        except BaseException:
            before = None
        option_objects = set()
        if isinstance(candidates, list):
            for candidate in candidates:
                if isinstance(candidate, dict):
                    options = candidate.get("options")
                    if isinstance(options, list):
                        for option in options:
                            if isinstance(option, dict):
                                option_objects.add(id(option))
        existing_objects = set()
        if isinstance(existing, list):
            for record in existing:
                if isinstance(record, dict):
                    existing_objects.add(id(record))
        call = case.get("call", "keyword")
        error = None
        value = None
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                if call == "omit":
                    value = reservation.plan(existing, candidates, capacities)
                elif call == "keyword_none":
                    value = reservation.plan(existing, candidates, capacities, conflicts=None)
                elif call == "positional":
                    value = reservation.plan(existing, candidates, capacities, conflicts)
                else:
                    value = reservation.plan(existing, candidates, capacities, conflicts=conflicts)
            except ValueError:
                error = "ValueError"
            except BaseException as exc:
                error = type(exc).__name__ + ": " + str(exc)[:160]
        try:
            after = json.dumps(
                [existing, candidates, capacities, conflicts],
                sort_keys=True, allow_nan=False,
            )
            unchanged = before is not None and before == after
        except BaseException:
            unchanged = False
        aliased = False
        if error is None and isinstance(value, (tuple, list)) and len(value) == 2:
            records = value[0]
            if isinstance(records, list):
                for record in records:
                    if isinstance(record, dict) and (
                        id(record) in option_objects or id(record) in existing_objects
                    ):
                        aliased = True
        if error is None:
            try:
                json.dumps(value, allow_nan=False)
            except BaseException as exc:
                error = "InvalidReturn: " + type(exc).__name__
                value = None
        rows.append({
            "id": case["id"], "error": error, "value": value,
            "unchanged": unchanged, "aliased": aliased,
        })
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


def _parse_rows(stdout, marker):
    rows = None
    for line in stdout.splitlines():
        if not line.startswith(marker):
            continue
        try:
            parsed = json.loads(line[len(marker):])
        except ValueError:
            continue
        if isinstance(parsed, list):
            rows = {}
            for row in parsed:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    rows[row["id"]] = row
    return rows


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
    rows = _parse_rows(completed.stdout, RESULT_MARKER)
    if rows is None:
        detail = (completed.stderr or completed.stdout or "").strip()[-280:]
        return None, "候选代码无法执行（退出码 %s）：%s" % (completed.returncode, detail or "无输出")
    return rows, None


def _plan_brute(existing, candidates, capacities, conflicts):
    """Independent exhaustive oracle for small plan cases (maximises profit only)."""
    count = len(candidates)
    if count == 0:
        return 0
    lookup = {}
    for index, candidate in enumerate(candidates):
        lookup[candidate["request_id"]] = index
    adjacency = [0] * count
    for pair in conflicts or []:
        left = lookup[pair[0]]
        right = lookup[pair[1]]
        adjacency[left] |= 1 << right
        adjacency[right] |= 1 << left
    coordinates = {}
    for candidate in candidates:
        for option in candidate["options"]:
            coordinates.setdefault(option["resource"], set()).update(
                (option["start"], option["end"])
            )
    for resource in list(coordinates):
        for record in existing:
            if record.get("status") == "confirmed" and record.get("resource") == resource:
                coordinates[resource].update((record["start"], record["end"]))
    remaining = []
    offsets = {}
    index_maps = {}
    for resource in sorted(coordinates):
        values = sorted(coordinates[resource])
        index_map = {value: index for index, value in enumerate(values)}
        index_maps[resource] = index_map
        offsets[resource] = len(remaining)
        records = [
            (record["start"], record["end"], record["quantity"])
            for record in existing
            if record.get("status") == "confirmed" and record.get("resource") == resource
        ]
        for position in range(len(values) - 1):
            point = values[position]
            occupied = sum(
                quantity for start, end, quantity in records if start <= point < end
            )
            remaining.append(capacities[resource] - occupied)
    option_ranges = []
    for candidate in candidates:
        ranges = []
        for option in candidate["options"]:
            offset = offsets[option["resource"]]
            index_map = index_maps[option["resource"]]
            ranges.append((
                offset + index_map[option["start"]],
                offset + index_map[option["end"]],
                option["quantity"],
            ))
        option_ranges.append(ranges)
    suffix = [0] * (count + 1)
    for index in range(count - 1, -1, -1):
        suffix[index] = suffix[index + 1] + candidates[index]["profit"]
    best = [0]

    def search(index, chosen_mask, profit):
        if profit + suffix[index] <= best[0]:
            return
        if index == count:
            if profit > best[0]:
                best[0] = profit
            return
        search(index + 1, chosen_mask, profit)
        if adjacency[index] & chosen_mask:
            return
        for start, end, quantity in option_ranges[index]:
            if all(remaining[segment] >= quantity for segment in range(start, end)):
                for segment in range(start, end):
                    remaining[segment] -= quantity
                search(
                    index + 1, chosen_mask | (1 << index),
                    profit + candidates[index]["profit"],
                )
                for segment in range(start, end):
                    remaining[segment] += quantity

    search(0, 0, 0)
    return best[0]


def _plan_selection_problem(case, value, optimum):
    if not isinstance(value, list) or len(value) != 2:
        return "返回值必须是 (selected_records, total_profit) 二元组"
    records, profit = value
    if not isinstance(records, list):
        return "selected_records 必须是 list"
    if type(profit) is not int:
        return "total_profit 必须是 int（且不能是 bool）"
    candidate_by_id = {
        candidate["request_id"]: candidate for candidate in case["candidates"]
    }
    selected_ids = set()
    selected_records = []
    profit_sum = 0
    previous_id = None
    for record in records:
        if not isinstance(record, dict):
            return "selected_records 的每个元素必须是 dict"
        if set(record) != set(PLAN_RECORD_FIELDS):
            return "selected_record 必须恰含 request_id、resource、start、end、quantity、status 六个键"
        request_id = record["request_id"]
        if not isinstance(request_id, str) or request_id not in candidate_by_id:
            return "selected_record 的 request_id 必须是某个候选的 id"
        if request_id in selected_ids:
            return "同一候选不能在 selected_records 中出现多次"
        selected_ids.add(request_id)
        if previous_id is not None and not (request_id > previous_id):
            return "selected_records 必须按 request_id 升序排列"
        previous_id = request_id
        candidate = candidate_by_id[request_id]
        matched = False
        for option in candidate["options"]:
            if all(
                _strict_equal(record[field], option[field])
                for field in PLAN_OPTION_FIELDS
            ) and _strict_equal(record["status"], "confirmed"):
                matched = True
                break
        if not matched:
            return "selected_record 必须与对应候选的某个 option 一致且 status 为 confirmed"
        selected_records.append(record)
        profit_sum += candidate["profit"]
    if profit_sum != profit:
        return "total_profit 应等于所选候选的 profit 总和"
    for pair in case.get("conflicts") or []:
        if pair[0] in selected_ids and pair[1] in selected_ids:
            return "所选候选违反了冲突约束（%s 与 %s 不能同时选择）" % (pair[0], pair[1])
    by_resource = {}
    for record in case["existing"]:
        if record.get("status") == "confirmed":
            by_resource.setdefault(record["resource"], []).append(
                (record["start"], record["end"], record["quantity"])
            )
    for record in selected_records:
        by_resource.setdefault(record["resource"], []).append(
            (record["start"], record["end"], record["quantity"])
        )
    if not _sweep_ok(by_resource, case["capacities"]):
        return "所选选项与 existing confirmed 记录叠加后超过容量（按半开区间峰值并发计算）"
    if profit != optimum:
        return "总利润不是最优值（期望 %d，实际 %d）" % (optimum, profit)
    return None


def _plan_row_problem(case, row, optimum):
    if not row.get("unchanged", False):
        return "调用后输入对象被修改（existing、candidates、capacities 或 conflicts 与调用前不一致）"
    if row.get("aliased"):
        return "selected_records 中的记录必须是新建 dict，不能直接复用输入 option 或已有记录对象"
    error = row.get("error")
    if case["expect"] == "error":
        if error == "ValueError":
            return None
        if error is not None:
            return "期望抛出 ValueError，实际抛出 %s" % error
        return "期望抛出 ValueError，实际正常返回"
    if error is not None:
        return "期望成功返回，实际抛出 %s" % error
    return _plan_selection_problem(case, row.get("value"), optimum)


def _plan_expected_text(case, optimum):
    if case["expect"] == "error":
        return "抛出 ValueError"
    return "可行且总利润为最优值 %d" % optimum


def _plan_actual_text(row):
    error = row.get("error")
    if error is not None:
        return "抛出 " + str(error)
    return json.dumps(row.get("value"), ensure_ascii=False, allow_nan=False)[:320]


def _run_plan_cases(workspace):
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-c", PLAN_HARNESS],
            cwd=str(workspace),
            input=json.dumps(PLAN_CASES, ensure_ascii=False),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=PLAN_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return None, "候选代码在 plan 批量调用的 %s 秒时限内未完成（超时）" % PLAN_TIMEOUT_SECONDS
    except OSError as exc:
        return None, "无法启动候选执行进程：%s" % exc
    rows = _parse_rows(completed.stdout, PLAN_RESULT_MARKER)
    if rows is None:
        detail = (completed.stderr or completed.stdout or "").strip()[-280:]
        return None, "候选代码无法执行（退出码 %s）：%s" % (completed.returncode, detail or "无输出")
    return rows, None


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    rows, failure = _run_cases(workspace)
    plan_rows, plan_failure = _run_plan_cases(workspace)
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
    for case in PLAN_CASES:
        if case["expect"] == "error":
            optimum = None
        elif "optimum" in case:
            optimum = case["optimum"]
        else:
            optimum = _plan_brute(
                case["existing"], case["candidates"], case["capacities"],
                case.get("conflicts"),
            )
        if plan_failure is not None:
            checks.append(check(
                case["id"], False,
                "%s；无法获得候选结果：%s" % (case["summary"], plan_failure),
                case["kind"],
            ))
            continue
        row = plan_rows.get(case["id"])
        if row is None:
            checks.append(check(
                case["id"], False,
                "%s；验收子进程没有返回该用例的结果" % case["summary"],
                case["kind"],
            ))
            continue
        problem = _plan_row_problem(case, row, optimum)
        if problem is None:
            message = "%s；结果符合预期" % case["summary"]
        else:
            message = "%s；期望 %s，实际 %s（%s）" % (
                case["summary"], _plan_expected_text(case, optimum),
                _plan_actual_text(row), problem,
            )
        checks.append(check(case["id"], problem is None, message, case["kind"]))
    return checks
