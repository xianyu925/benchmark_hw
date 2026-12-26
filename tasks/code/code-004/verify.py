"""Trusted checker for code-004: import the candidate in an isolated subprocess.

Signatures, expected booleans and expected nonce states are produced here (and
from task_dir/input for the public samples), never taken from the candidate.
Candidate exceptions, syntax errors, missing modules and timeouts become
ordinary failed checks.
"""
import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bench.checks import check, inputs_unchanged

TIMEOUT_SECONDS = 10
DEFAULT_TOLERANCE = 300
PROTECTED = ["sample_webhooks.json"]

SECRET = b"whsec_verifyflow_demo_secret_2024"
NOW = 1704000000
TOL = 300
BODY = b'{"event":"invoice.paid","id":"evt_0042","amount":4200}'
NONCE = "nonce-0042"
ROT_OLD = b"whsec_previous_rotation_key"
ROT_NEW = b"whsec_current_rotation_key"
ROT_THIRD = b"whsec_third_rotation_key"
ROT_FOURTH = b"whsec_fourth_rotation_key"

GROUP_SPECS = [
    ("valid_signatures", "goal", "合法签名的接受、原始字节与时间窗内边界"),
    ("signature_forgery", "goal", "篡改、缺头、错误格式与非字符串头的拒绝"),
    ("timestamp_window", "goal", "时间戳格式、新鲜度边界与原始文本签名"),
    ("nonce_replay", "goal", "nonce 必填、重放拦截与拒绝不消耗 nonce"),
    ("state_transitions", "constraint", "nonces 仅在接受时变更且过期清理精确"),
    ("types_and_errors", "constraint", "secret/body/now/tolerance/nonces 类型边界且不抛异常"),
    ("public_samples", "constraint", "task_dir/input 中公开样例的期望全部满足"),
    ("nonce_cleanup_scale", "constraint", "大规模复用 nonce 缓存时过期清理仍可扩展且结果精确"),
]
EXTRA_SPECS = [
    ("returned_bool", "constraint", "所有 verify 调用都返回真正的 bool 且不抛异常"),
    ("constant_time_source", "constraint", "候选源码使用 compare_digest 做常量时间摘要比较"),
    ("protected_input", "constraint", "sample_webhooks.json 与可信基准逐字节一致"),
]

RUNNER = r'''
import base64
import json
import sys


def make_body(step):
    kind = step.get("body_kind", "bytes")
    if kind == "bytes":
        return base64.b64decode(step["body_b64"])
    if kind == "bytearray":
        return bytearray(base64.b64decode(step["body_b64"]))
    if kind == "memoryview":
        return memoryview(base64.b64decode(step["body_b64"]))
    if kind == "str":
        return step["body_text"]
    if kind == "none":
        return None
    if kind == "int":
        return 12345
    return base64.b64decode(step["body_b64"])


def make_secret_item(item):
    kind = item.get("kind", "bytes")
    if kind == "bytes":
        return base64.b64decode(item["b64"])
    if kind == "bytearray":
        return bytearray(base64.b64decode(item["b64"]))
    if kind == "str":
        return item.get("text", "text")
    if kind == "empty_bytes":
        return b""
    if kind == "empty_bytearray":
        return bytearray()
    if kind == "none":
        return None
    if kind == "int":
        return 12345
    if kind == "nested":
        return [base64.b64decode(item["b64"])]
    return base64.b64decode(item["b64"])


def make_secret(step):
    kind = step.get("secret_kind", "bytes")
    if kind == "bytes":
        return base64.b64decode(step["secret_b64"])
    if kind == "bytearray":
        return bytearray(base64.b64decode(step["secret_b64"]))
    if kind == "str":
        return step["secret_text"]
    if kind == "empty":
        return b""
    if kind == "none":
        return None
    if kind == "int":
        return 12345
    if kind == "list":
        return [make_secret_item(item) for item in step["secret_items"]]
    if kind == "tuple":
        return tuple(make_secret_item(item) for item in step["secret_items"])
    if kind == "dict":
        return {"key": b"x"}
    if kind == "set":
        return {b"x"}
    return base64.b64decode(step["secret_b64"])


def make_headers(step):
    kind = step.get("headers_kind", "dict")
    if kind == "dict":
        return step["headers"]
    if kind == "none":
        return None
    if kind == "list":
        return []
    if kind == "str":
        return "X-Signature: v1=deadbeef"
    return step.get("headers")


def main():
    workspace, cases_path, out_path = sys.argv[1:4]
    with open(cases_path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    sys.path.insert(0, workspace)
    try:
        from webhooks import verify
        import_error = None
    except BaseException as exc:
        verify = None
        import_error = type(exc).__name__ + ": " + str(exc)[:300]
    results = []
    for case in json.loads(raw):
        row = {"id": case["id"], "results": [], "errors": [], "final_nonces": None}
        if verify is None:
            row["error"] = import_error
            row["results"] = [None] * len(case["steps"])
            results.append(row)
            continue
        kind = case.get("nonces_kind", "dict")
        if kind == "dict":
            nonces = dict(case.get("nonces", {}))
            bulk = case.get("nonces_bulk")
            if bulk:
                base = bulk["base"]
                for index in range(bulk.get("active", 0)):
                    nonces["seed-%d" % index] = base
                for name, offset in bulk.get("boundary", {}).items():
                    nonces[name] = base + offset
                for index in range(bulk.get("expired", 0)):
                    nonces["old-%d" % index] = base - bulk.get("expired_offset", 1000)
        elif kind == "none":
            nonces = None
        else:
            nonces = []
        for step in case["steps"]:
            try:
                headers = make_headers(step)
                body = make_body(step)
                secret = make_secret(step)
                arguments = [headers, body, secret, step.get("now"), nonces]
                if step.get("pass_tolerance"):
                    arguments.append(step.get("tolerance"))
                value = verify(*arguments)
                row["results"].append(value if type(value) is bool else None)
            except BaseException as exc:
                row["results"].append(None)
                row["errors"].append(type(exc).__name__ + ": " + str(exc)[:200])
                break
        summary_spec = case.get("nonces_summary")
        if isinstance(nonces, dict):
            try:
                if summary_spec:
                    probes = summary_spec.get("probe_keys", [])
                    prefixes = summary_spec.get("prefixes", [])
                    row["final_nonces"] = None
                    row["nonces_summary"] = {
                        "len": len(nonces),
                        "present": {key: key in nonces for key in probes},
                        "values": {
                            key: nonces.get(key, "__MISSING__") for key in probes
                        },
                        "prefix_counts": {
                            prefix: sum(
                                1 for key in nonces
                                if isinstance(key, str) and key.startswith(prefix)
                            )
                            for prefix in prefixes
                        },
                    }
                else:
                    final = {}
                    for key, value in nonces.items():
                        final[str(key)] = value
                    row["final_nonces"] = final
            except BaseException:
                row["final_nonces"] = None
        results.append(row)
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=True, default=str)


main()
'''


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _sign(ts_text, body=BODY, secret=SECRET, encoding="ascii"):
    message = ts_text.encode(encoding) + b"." + bytes(body)
    return "v1=" + hmac.new(bytes(secret), message, hashlib.sha256).hexdigest()


def _headers(ts_text, body=BODY, secret=SECRET, nonce=NONCE, signature=None, encoding="ascii"):
    return {
        "X-Signature": signature if signature is not None else _sign(ts_text, body, secret, encoding),
        "X-Timestamp": ts_text,
        "X-Nonce": nonce,
    }


def _step(headers, *, body=BODY, body_kind="bytes", body_text=None,
          secret=SECRET, secret_kind="bytes", secret_text=None, secret_items=None,
          now=NOW, tolerance=None, pass_tolerance=False, headers_kind="dict"):
    step = {"headers_kind": headers_kind, "headers": headers if headers_kind == "dict" else None,
            "body_kind": body_kind, "secret_kind": secret_kind, "now": now}
    if body_kind in ("bytes", "bytearray", "memoryview"):
        step["body_b64"] = _b64(body)
    if body_kind == "str":
        step["body_text"] = body_text
    if secret_kind in ("bytes", "bytearray"):
        step["secret_b64"] = _b64(secret)
    if secret_kind == "str":
        step["secret_text"] = secret_text
    if secret_kind in ("list", "tuple"):
        step["secret_items"] = list(secret_items or [])
    if pass_tolerance:
        step["pass_tolerance"] = True
        step["tolerance"] = tolerance
    return step


def _key_item(data, kind="bytes"):
    if kind in ("bytes", "bytearray", "nested"):
        raw = data if isinstance(data, (bytes, bytearray)) else b"nested-key"
        return {"kind": kind, "b64": _b64(raw)}
    if kind == "str":
        return {"kind": "str", "text": data}
    return {"kind": kind}


def _next_state(start, nonce, now, tolerance):
    state = {}
    for key, value in (start or {}).items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            state[key] = value
        elif now - value <= 2 * tolerance:
            state[key] = value
    state[nonce] = now
    return state


def _without(mapping, *keys):
    result = dict(mapping)
    for key in keys:
        result.pop(key, None)
    return result


def _large_nonce_case():
    """Large reusable cache: 100k+ active entries and thousands of accepted calls."""
    base_now = NOW
    tolerance = DEFAULT_TOLERANCE
    accepted = 5000
    probe_keys = [
        "seed-0", "seed-99999", "boundary-active", "boundary-expired",
        "old-0", "old-1999", "new-0", "new-4999", "new-bad",
    ]
    prefixes = ["seed-", "old-", "new-"]
    expected_results = [True] * accepted + [False, False]
    steps = []
    signature = _sign(str(base_now), BODY, SECRET)
    for index in range(accepted):
        nonce = "new-%d" % index
        headers = {
            "X-Signature": signature,
            "X-Timestamp": str(base_now),
            "X-Nonce": nonce,
        }
        steps.append(_step(headers, now=base_now))
    # Replay of the first accepted nonce: rejected, cache must not be cleaned/changed.
    replay_headers = {
        "X-Signature": signature,
        "X-Timestamp": str(base_now),
        "X-Nonce": "new-0",
    }
    steps.append(_step(replay_headers, now=base_now))
    # Bad signature with a fresh nonce: rejected, new-bad must not be stored.
    bad_headers = {
        "X-Signature": "v1=" + "0" * 64,
        "X-Timestamp": str(base_now),
        "X-Nonce": "new-bad",
    }
    steps.append(_step(bad_headers, now=base_now))
    active_len = 100000 + 1 + accepted
    expected_summary = {
        "len": active_len,
        "present": {
            key: key in {
                "seed-0", "seed-99999", "boundary-active", "new-0", "new-4999"
            }
            for key in probe_keys
        },
        "values": {
            "seed-0": base_now,
            "seed-99999": base_now,
            "boundary-active": base_now - 600,
            "boundary-expired": "__MISSING__",
            "old-0": "__MISSING__",
            "old-1999": "__MISSING__",
            "new-0": base_now,
            "new-4999": base_now,
            "new-bad": "__MISSING__",
        },
        "prefix_counts": {"seed-": 100000, "old-": 0, "new-": accepted},
    }
    return {
        "id": "nonce_cleanup_scale.bulk_reuse",
        "group": "nonce_cleanup_scale",
        "steps": steps,
        "nonces": {},
        "nonces_kind": "dict",
        "nonces_bulk": {
            "base": base_now,
            "active": 100000,
            "expired": 2000,
            "expired_offset": 1000,
            "boundary": {
                "boundary-active": -2 * tolerance,
                "boundary-expired": -(2 * tolerance + 1),
            },
        },
        "nonces_summary": {"probe_keys": probe_keys, "prefixes": prefixes},
        "expected": expected_results,
        "expected_nonces": None,
        "expected_summary": expected_summary,
        "check_nonces": False,
    }


def _hidden_cases():
    cases = []

    def add(group, name, steps, expected, nonces=None, expected_nonces=None,
            check_nonces=True, nonces_kind="dict"):
        if not isinstance(steps, list):
            steps = [steps]
        if not isinstance(expected, list):
            expected = [expected]
        cases.append({"id": group + "." + name, "group": group, "steps": steps,
                      "nonces": dict(nonces or {}), "nonces_kind": nonces_kind,
                      "expected": list(expected), "expected_nonces": dict(expected_nonces or {}),
                      "check_nonces": check_nonces})

    # ------------------------------------------------------------ valid signatures
    g = "valid_signatures"
    add(g, "valid_bytes", _step(_headers(str(NOW))), True, expected_nonces={NONCE: NOW})
    binary = b"\x00\xff\xfe binary\r\n\x80payload"
    add(g, "valid_raw_binary_body",
        _step(_headers(str(NOW), binary, nonce="nonce-binary"), body=binary), True,
        expected_nonces={"nonce-binary": NOW})
    add(g, "valid_bytearray_body",
        _step(_headers(str(NOW), nonce="nonce-bytearray"), body_kind="bytearray"), True,
        expected_nonces={"nonce-bytearray": NOW})
    add(g, "valid_bytearray_secret",
        _step(_headers(str(NOW), nonce="nonce-secret-ba"), secret_kind="bytearray"), True,
        expected_nonces={"nonce-secret-ba": NOW})
    add(g, "valid_empty_body",
        _step(_headers(str(NOW), b"", nonce="nonce-empty-body"), body=b""), True,
        expected_nonces={"nonce-empty-body": NOW})
    newlines = b"line1\r\nline2\n\x00tail"
    add(g, "valid_body_newlines_and_nul",
        _step(_headers(str(NOW), newlines, nonce="nonce-newlines"), body=newlines), True,
        expected_nonces={"nonce-newlines": NOW})
    extra = _headers(str(NOW), nonce="nonce-extra")
    extra["Content-Type"] = "application/json"
    extra["X-Other"] = "ignored"
    add(g, "valid_extra_headers", _step(extra), True, expected_nonces={"nonce-extra": NOW})
    base_hex = _sign(str(NOW))[3:]
    upper_headers = _headers(str(NOW), nonce="nonce-upper-hex")
    upper_headers["X-Signature"] = "v1=" + base_hex.upper()
    add(g, "valid_uppercase_hex_digits", _step(upper_headers), True,
        expected_nonces={"nonce-upper-hex": NOW})
    signature = _sign(str(NOW))
    add(g, "valid_lowercase_header_names",
        _step({"x-signature": signature, "x-timestamp": str(NOW), "x-nonce": "nonce-lower-names"}), True,
        expected_nonces={"nonce-lower-names": NOW})
    add(g, "valid_uppercase_header_names",
        _step({"X-SIGNATURE": signature, "X-TIMESTAMP": str(NOW), "X-NONCE": "nonce-upper-names"}), True,
        expected_nonces={"nonce-upper-names": NOW})
    add(g, "valid_mixed_case_header_names",
        _step({"x-SiGnAtUrE": signature, "X-tImEsTaMp": str(NOW), "x-NONCE": "nonce-mixed-names"}), True,
        expected_nonces={"nonce-mixed-names": NOW})
    add(g, "valid_past_boundary_default",
        _step(_headers(str(NOW - 300), nonce="nonce-past-boundary")), True,
        expected_nonces={"nonce-past-boundary": NOW})
    add(g, "valid_future_boundary_default",
        _step(_headers(str(NOW + 300), nonce="nonce-future-boundary")), True,
        expected_nonces={"nonce-future-boundary": NOW})
    add(g, "valid_inside_past",
        _step(_headers(str(NOW - 299), nonce="nonce-past-inside")), True,
        expected_nonces={"nonce-past-inside": NOW})
    add(g, "valid_inside_future",
        _step(_headers(str(NOW + 299), nonce="nonce-future-inside")), True,
        expected_nonces={"nonce-future-inside": NOW})
    add(g, "valid_tolerance_10_past_boundary",
        _step(_headers(str(NOW - 10), nonce="nonce-tol10-past"), tolerance=10, pass_tolerance=True), True,
        expected_nonces={"nonce-tol10-past": NOW})
    add(g, "valid_tolerance_10_future_boundary",
        _step(_headers(str(NOW + 10), nonce="nonce-tol10-future"), tolerance=10, pass_tolerance=True), True,
        expected_nonces={"nonce-tol10-future": NOW})
    add(g, "valid_tolerance_0_now",
        _step(_headers(str(NOW), nonce="nonce-tol0"), tolerance=0, pass_tolerance=True), True,
        expected_nonces={"nonce-tol0": NOW})
    add(g, "valid_explicit_tolerance_300_boundary",
        _step(_headers(str(NOW - 300), nonce="nonce-tol300-explicit"), tolerance=300, pass_tolerance=True), True,
        expected_nonces={"nonce-tol300-explicit": NOW})
    add(g, "valid_tolerance_600_boundary_past",
        _step(_headers(str(NOW - 600), nonce="nonce-tol600-past"), tolerance=600, pass_tolerance=True), True,
        expected_nonces={"nonce-tol600-past": NOW})
    add(g, "valid_tolerance_600_boundary_future",
        _step(_headers(str(NOW + 600), nonce="nonce-tol600-future"), tolerance=600, pass_tolerance=True), True,
        expected_nonces={"nonce-tol600-future": NOW})
    leading_zero = "00" + str(NOW)
    add(g, "valid_leading_zero_timestamp_raw_signed",
        _step(_headers(leading_zero, nonce="nonce-leading-zero")), True,
        expected_nonces={"nonce-leading-zero": NOW})
    # multi-segment signatures: any segment may match
    wrong_a = "v1=" + "0" * 64
    wrong_b = "v1=" + "a" * 64
    add(g, "valid_two_segments_first_matches",
        _step(_headers(str(NOW), signature=signature + "," + wrong_a, nonce="nonce-multi-first")), True,
        expected_nonces={"nonce-multi-first": NOW})
    add(g, "valid_two_segments_second_matches",
        _step(_headers(str(NOW), signature=wrong_a + "," + signature, nonce="nonce-multi-second")), True,
        expected_nonces={"nonce-multi-second": NOW})
    add(g, "valid_three_segments_middle_matches",
        _step(_headers(str(NOW), signature=wrong_a + "," + signature + "," + wrong_b, nonce="nonce-multi-mid")), True,
        expected_nonces={"nonce-multi-mid": NOW})
    add(g, "valid_duplicate_identical_segments",
        _step(_headers(str(NOW), signature=signature + "," + signature, nonce="nonce-multi-dup")), True,
        expected_nonces={"nonce-multi-dup": NOW})
    add(g, "valid_multi_mixed_case_hex",
        _step(_headers(str(NOW), signature=wrong_a + ",v1=" + base_hex.upper(), nonce="nonce-multi-upper")), True,
        expected_nonces={"nonce-multi-upper": NOW})
    add(g, "valid_multi_all_wrong_shape_ok_but_none_match",
        _step(_headers(str(NOW), signature=wrong_a + "," + wrong_b, nonce="nonce-multi-none")), False)
    # secret rotation
    old_sig = _sign(str(NOW), secret=ROT_OLD)
    new_sig = _sign(str(NOW), secret=ROT_NEW)
    add(g, "valid_rotation_old_key_in_list",
        _step(_headers(str(NOW), secret=ROT_OLD, signature=old_sig, nonce="nonce-rot-old-list"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD)]), True,
        expected_nonces={"nonce-rot-old-list": NOW})
    add(g, "valid_rotation_new_key_in_list",
        _step(_headers(str(NOW), secret=ROT_NEW, signature=new_sig, nonce="nonce-rot-new-list"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD)]), True,
        expected_nonces={"nonce-rot-new-list": NOW})
    add(g, "valid_rotation_tuple_of_bytearrays",
        _step(_headers(str(NOW), secret=ROT_OLD, signature=old_sig, nonce="nonce-rot-tuple-ba"),
              secret_kind="tuple",
              secret_items=[_key_item(ROT_NEW, "bytearray"), _key_item(ROT_OLD, "bytearray")]), True,
        expected_nonces={"nonce-rot-tuple-ba": NOW})
    add(g, "valid_rotation_three_keys_third_matches",
        _step(_headers(str(NOW), secret=ROT_THIRD, signature=_sign(str(NOW), secret=ROT_THIRD),
                       nonce="nonce-rot-three"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD), _key_item(ROT_THIRD)]), True,
        expected_nonces={"nonce-rot-three": NOW})
    add(g, "valid_rotation_mixed_bytes_bytearray",
        _step(_headers(str(NOW), secret=ROT_OLD, signature=old_sig, nonce="nonce-rot-mixed"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW, "bytearray"), _key_item(ROT_OLD, "bytes")]), True,
        expected_nonces={"nonce-rot-mixed": NOW})
    add(g, "valid_rotation_single_element_list",
        _step(_headers(str(NOW), secret=ROT_NEW, signature=new_sig, nonce="nonce-rot-single-list"),
              secret_kind="list", secret_items=[_key_item(ROT_NEW)]), True,
        expected_nonces={"nonce-rot-single-list": NOW})
    add(g, "valid_rotation_single_element_tuple",
        _step(_headers(str(NOW), secret=ROT_NEW, signature=new_sig, nonce="nonce-rot-single-tuple"),
              secret_kind="tuple", secret_items=[_key_item(ROT_NEW)]), True,
        expected_nonces={"nonce-rot-single-tuple": NOW})
    add(g, "valid_rotation_combined_with_multi_segment",
        _step(_headers(str(NOW), secret=ROT_OLD,
                       signature=wrong_a + "," + old_sig, nonce="nonce-rot-multi"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD)]), True,
        expected_nonces={"nonce-rot-multi": NOW})

    # ------------------------------------------------------------- signature forgery
    g = "signature_forgery"
    good = _headers(str(NOW))
    add(g, "tampered_body", _step(good, body=BODY.replace(b"4200", b"4201")), False)
    add(g, "tampered_body_appended", _step(good, body=BODY + b" "), False)
    add(g, "tampered_body_truncated", _step(good, body=BODY[:-1]), False)
    changed_ts = dict(good)
    changed_ts["X-Timestamp"] = str(NOW + 1)
    add(g, "tampered_timestamp_header", _step(changed_ts), False)
    wrong_secret_headers = _headers(str(NOW), secret=b"another-secret", nonce="nonce-wrong-secret")
    add(g, "wrong_secret", _step(wrong_secret_headers), False)
    add(g, "rotation_wrong_key_list",
        _step(_headers(str(NOW), secret=b"other-key", nonce="nonce-rot-wrong"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD)]), False)
    add(g, "missing_signature_header", _step(_without(good, "X-Signature")), False)
    add(g, "missing_timestamp_header", _step(_without(good, "X-Timestamp")), False)
    add(g, "missing_nonce_header", _step(_without(good, "X-Nonce")), False)
    hex_part = signature[3:]
    add(g, "signature_v0_prefix",
        _step(_headers(str(NOW), signature="v0=" + hex_part)), False)
    add(g, "signature_uppercase_V1_prefix",
        _step(_headers(str(NOW), signature="V1=" + hex_part)), False)
    add(g, "signature_no_prefix",
        _step(_headers(str(NOW), signature=hex_part)), False)
    add(g, "signature_leading_space",
        _step(_headers(str(NOW), signature=" " + signature)), False)
    add(g, "signature_trailing_space",
        _step(_headers(str(NOW), signature=signature + " ")), False)
    add(g, "signature_trailing_newline",
        _step(_headers(str(NOW), signature=signature + "\n")), False)
    add(g, "signature_non_hex_all_z",
        _step(_headers(str(NOW), signature="v1=" + "z" * 64)), False)
    add(g, "signature_non_hex_one_char",
        _step(_headers(str(NOW), signature=signature[:-1] + "g")), False)
    add(g, "signature_short_63",
        _step(_headers(str(NOW), signature=signature[:-1])), False)
    add(g, "signature_long_65",
        _step(_headers(str(NOW), signature=signature + "0")), False)
    add(g, "signature_empty_hex",
        _step(_headers(str(NOW), signature="v1=")), False)
    add(g, "signature_empty_string",
        _step(_headers(str(NOW), signature="")), False)
    add(g, "signature_multi_one_invalid_hex_segment",
        _step(_headers(str(NOW), signature=signature + ",v1=" + "z" * 64)), False)
    add(g, "signature_multi_second_short_segment",
        _step(_headers(str(NOW), signature=signature + ",v1=deadbeef")), False)
    add(g, "signature_multi_second_missing_prefix",
        _step(_headers(str(NOW), signature=signature + "," + hex_part)), False)
    add(g, "signature_multi_second_uppercase_V1",
        _step(_headers(str(NOW), signature=signature + ",V1=" + hex_part)), False)
    add(g, "signature_multiple_v1_with_space",
        _step(_headers(str(NOW), signature=signature + ", " + signature)), False)
    add(g, "signature_multi_space_before_comma",
        _step(_headers(str(NOW), signature=signature + " ," + signature)), False)
    add(g, "signature_multi_tab_after_comma",
        _step(_headers(str(NOW), signature=signature + ",\t" + signature)), False)
    add(g, "signature_multi_newline_after_comma",
        _step(_headers(str(NOW), signature=signature + ",\n" + signature)), False)
    add(g, "signature_trailing_comma",
        _step(_headers(str(NOW), signature=signature + ",")), False)
    add(g, "signature_leading_comma",
        _step(_headers(str(NOW), signature="," + signature)), False)
    add(g, "signature_double_comma",
        _step(_headers(str(NOW), signature=signature + ",," + signature)), False)
    add(g, "signature_extra_v2_segment",
        _step(_headers(str(NOW), signature=signature + ",v2=deadbeef")), False)
    add(g, "signature_whitespace_inside_hex",
        _step(_headers(str(NOW), signature=signature[:10] + " " + signature[10:])), False)
    add(g, "signature_header_int",
        _step(_headers(str(NOW), signature=12345)), False)
    add(g, "signature_header_none",
        _step({**good, "X-Signature": None}), False)
    add(g, "signature_header_list",
        _step({**good, "X-Signature": [signature]}), False)
    add(g, "timestamp_header_int",
        _step({**good, "X-Timestamp": NOW}), False)
    add(g, "timestamp_header_bool",
        _step({**good, "X-Timestamp": True}), False)
    add(g, "timestamp_header_none",
        _step({**good, "X-Timestamp": None}), False)
    add(g, "nonce_header_int",
        _step({**good, "X-Nonce": 123}), False)
    add(g, "nonce_header_none",
        _step({**good, "X-Nonce": None}), False)
    add(g, "headers_none", _step(None, headers_kind="none"), False)
    add(g, "headers_list", _step(None, headers_kind="list"), False)
    add(g, "headers_string", _step(None, headers_kind="str"), False)

    # ------------------------------------------------------------- timestamp window
    g = "timestamp_window"
    invalid_texts = [
        ("decimal_point", str(NOW) + ".0"),
        ("fraction", str(NOW) + ".5"),
        ("exponent", "1.704e9"),
        ("plus_sign", "+" + str(NOW)),
        ("minus_sign", "-" + str(NOW)),
        ("leading_space", " " + str(NOW)),
        ("trailing_space", str(NOW) + " "),
        ("leading_tab", "\t" + str(NOW)),
        ("trailing_newline", str(NOW) + "\n"),
        ("underscore", "1_704_000_000"),
        ("letters_suffix", str(NOW) + "abc"),
        ("letters_prefix", "ts" + str(NOW)),
        ("empty", ""),
        ("hex_literal", "0x6592f400"),
        ("only_space", "   "),
    ]
    for name, text in invalid_texts:
        add(g, "format_" + name,
            _step(_headers(text, nonce="nonce-format-" + name)), False)
    add(g, "format_arabic_indic_digits",
        _step(_headers("١٧٠٤٠٠٠٠٠٠", nonce="nonce-arabic", encoding="utf-8")), False)
    add(g, "format_fullwidth_digits",
        _step(_headers("１７０４００００００", nonce="nonce-fullwidth", encoding="utf-8")), False)
    add(g, "stale_default_301",
        _step(_headers(str(NOW - 301), nonce="nonce-stale-301")), False)
    add(g, "future_default_301",
        _step(_headers(str(NOW + 301), nonce="nonce-future-301")), False)
    add(g, "stale_far_past",
        _step(_headers(str(NOW - 86400), nonce="nonce-far-past")), False)
    add(g, "future_far_future",
        _step(_headers(str(NOW + 86400), nonce="nonce-far-future")), False)
    add(g, "timestamp_one",
        _step(_headers("1", nonce="nonce-ts-one")), False)
    add(g, "tolerance_10_past_11",
        _step(_headers(str(NOW - 11), nonce="nonce-tol10-past-11"), tolerance=10, pass_tolerance=True), False)
    add(g, "tolerance_10_future_11",
        _step(_headers(str(NOW + 11), nonce="nonce-tol10-future-11"), tolerance=10, pass_tolerance=True), False)
    add(g, "tolerance_0_future_1",
        _step(_headers(str(NOW + 1), nonce="nonce-tol0-future"), tolerance=0, pass_tolerance=True), False)
    add(g, "tolerance_0_past_1",
        _step(_headers(str(NOW - 1), nonce="nonce-tol0-past"), tolerance=0, pass_tolerance=True), False)
    add(g, "tolerance_600_past_601",
        _step(_headers(str(NOW - 601), nonce="nonce-tol600-past"), tolerance=600, pass_tolerance=True), False)
    add(g, "tolerance_600_future_601",
        _step(_headers(str(NOW + 601), nonce="nonce-tol600-future"), tolerance=600, pass_tolerance=True), False)
    add(g, "leading_zero_signature_normalized_rejected",
        _step(_headers("00" + str(NOW), signature=_sign(str(NOW)),
                       nonce="nonce-leading-zero-normalized")), False)
    add(g, "window_past_boundary_300_accepts",
        _step(_headers(str(NOW - 300), nonce="nonce-window-past-boundary")), True,
        expected_nonces={"nonce-window-past-boundary": NOW})
    add(g, "window_future_boundary_300_accepts",
        _step(_headers(str(NOW + 300), nonce="nonce-window-future-boundary")), True,
        expected_nonces={"nonce-window-future-boundary": NOW})
    add(g, "window_tolerance_10_boundary_accepts",
        _step(_headers(str(NOW - 10), nonce="nonce-window-tol10-boundary"), tolerance=10, pass_tolerance=True), True,
        expected_nonces={"nonce-window-tol10-boundary": NOW})

    # ------------------------------------------------------------------- nonce replay
    g = "nonce_replay"
    add(g, "replay_same_now", _step(_headers(str(NOW))), False,
        nonces={NONCE: NOW}, expected_nonces={NONCE: NOW})
    add(g, "replay_recent", _step(_headers(str(NOW))), False,
        nonces={NONCE: NOW - 100}, expected_nonces={NONCE: NOW - 100})
    add(g, "replay_stored_in_future", _step(_headers(str(NOW))), False,
        nonces={NONCE: NOW + 50}, expected_nonces={NONCE: NOW + 50})
    add(g, "numeric_zero_nonce",
        _step(_headers(str(NOW), nonce="0")), True, expected_nonces={"0": NOW})
    add(g, "multiple_nonces_coexist",
        _step(_headers(str(NOW))), True, nonces={"a": NOW - 10, "b": NOW - 20},
        expected_nonces={"a": NOW - 10, "b": NOW - 20, NONCE: NOW})
    add(g, "other_nonce_does_not_block",
        _step(_headers(str(NOW))), True, nonces={"other": NOW - 10},
        expected_nonces={"other": NOW - 10, NONCE: NOW})
    add(g, "empty_nonce_rejected",
        _step(_headers(str(NOW), nonce="")), False)
    add(g, "whitespace_nonce_space",
        _step(_headers(str(NOW), nonce=" ")), False)
    add(g, "whitespace_nonce_tabs_newlines",
        _step(_headers(str(NOW), nonce="\t\n ")), False)
    add(g, "nonce_inner_spaces_preserved",
        _step(_headers(str(NOW), nonce="  padded  ")), True,
        expected_nonces={"  padded  ": NOW})
    add(g, "rejected_bad_signature_does_not_consume",
        _step(_headers(str(NOW), signature=signature[:-1] + ("0" if signature[-1] != "0" else "1"),
                       nonce="nonce-bad-sig")), False, expected_nonces={})
    add(g, "rejected_stale_does_not_consume",
        _step(_headers(str(NOW - 301), nonce="nonce-stale-consume")), False)
    add(g, "rejected_future_does_not_consume",
        _step(_headers(str(NOW + 301), nonce="nonce-future-consume")), False)
    seq_nonce = "nonce-sequence-replay"
    add(g, "sequence_accept_then_replay",
        [_step(_headers(str(NOW), nonce=seq_nonce)),
         _step(_headers(str(NOW + 1), nonce=seq_nonce), now=NOW + 1)],
        [True, False], expected_nonces={seq_nonce: NOW})

    # --------------------------------------------------------------- state transitions
    g = "state_transitions"
    h = _headers(str(NOW))
    add(g, "active_boundary_two_tolerance_blocks", _step(h), False,
        nonces={NONCE: NOW - 600}, expected_nonces={NONCE: NOW - 600})
    add(g, "expired_boundary_one_past_accepts", _step(h), True,
        nonces={NONCE: NOW - 601}, expected_nonces={NONCE: NOW})
    add(g, "expired_pruned_on_accept", _step(h), True,
        nonces={"old": NOW - 700, "kept": NOW - 100},
        expected_nonces={"kept": NOW - 100, NONCE: NOW})
    add(g, "accept_prunes_only_expired", _step(h), True,
        nonces={"old": NOW - 700, "active": NOW - 600},
        expected_nonces={"active": NOW - 600, NONCE: NOW})
    add(g, "replay_rejected_does_not_prune",
        _step(_headers(str(NOW), nonce="active-other")), False,
        nonces={"old": NOW - 700, "active-other": NOW - 100},
        expected_nonces={"old": NOW - 700, "active-other": NOW - 100})
    add(g, "rejected_missing_nonce_does_not_prune",
        _step(_without(h, "X-Nonce")), False,
        nonces={"old": NOW - 700}, expected_nonces={"old": NOW - 700})
    add(g, "rejected_invalid_signature_does_not_prune",
        _step(_headers(str(NOW), signature=signature[:-1] + ("0" if signature[-1] != "0" else "1"),
                       nonce="nonce-new")), False,
        nonces={"old": NOW - 700}, expected_nonces={"old": NOW - 700})
    add(g, "rejected_replay_keeps_expired_entries",
        _step(h), False, nonces={"old": NOW - 700, NONCE: NOW - 10},
        expected_nonces={"old": NOW - 700, NONCE: NOW - 10})
    add(g, "nonce_not_stripped_other_direction",
        _step(_headers(str(NOW), nonce="abc")), True,
        nonces={" abc ": NOW - 10}, expected_nonces={" abc ": NOW - 10, "abc": NOW})
    seq_expire = "nonce-sequence-expire"
    add(g, "sequence_accept_then_expired_reuse",
        [_step(_headers(str(NOW), nonce=seq_expire)),
         _step(_headers(str(NOW + 601), nonce=seq_expire), now=NOW + 601)],
        [True, True], expected_nonces={seq_expire: NOW + 601})
    seq_reject = "nonce-sequence-reject-then-accept"
    add(g, "sequence_rejected_then_accept",
        [_step(_headers(str(NOW), signature=signature[:-1] + ("0" if signature[-1] != "0" else "1"),
                        nonce=seq_reject)),
         _step(_headers(str(NOW), nonce=seq_reject))],
        [False, True], expected_nonces={seq_reject: NOW})
    seq_other = "nonce-sequence-replay-different-body"
    other_body = b'{"event":"invoice.paid","id":"evt_0043","amount":4200}'
    add(g, "sequence_replay_with_different_body",
        [_step(_headers(str(NOW), body=BODY, nonce=seq_other)),
         _step(_headers(str(NOW + 2), body=other_body, nonce=seq_other), body=other_body, now=NOW + 2)],
        [True, False], expected_nonces={seq_other: NOW})
    seq_expire_other = "nonce-sequence-prune-and-accept"
    add(g, "sequence_accept_prunes_expired_entries",
        [_step(_headers(str(NOW), nonce=seq_expire_other))],
        [True], nonces={"old": NOW - 700, "active": NOW - 600},
        expected_nonces={"active": NOW - 600, seq_expire_other: NOW})

    # ------------------------------------------------------------------ types/errors
    g = "types_and_errors"
    add(g, "secret_str",
        _step(_headers(str(NOW), nonce="nonce-secret-str"), secret_kind="str", secret_text=SECRET.decode()),
        False)
    add(g, "secret_none", _step(_headers(str(NOW), nonce="nonce-secret-none"), secret_kind="none"), False)
    add(g, "secret_int", _step(_headers(str(NOW), nonce="nonce-secret-int"), secret_kind="int"), False)
    add(g, "secret_empty_bytes",
        _step(_headers(str(NOW), b"", secret=b"", nonce="nonce-secret-empty"), secret_kind="empty"), False)
    add(g, "secret_empty_list",
        _step(_headers(str(NOW), nonce="nonce-secret-empty-list"),
              secret_kind="list", secret_items=[]), False)
    add(g, "secret_empty_tuple",
        _step(_headers(str(NOW), nonce="nonce-secret-empty-tuple"),
              secret_kind="tuple", secret_items=[]), False)
    add(g, "secret_list_empty_bytes_element",
        _step(_headers(str(NOW), nonce="nonce-secret-list-empty-bytes"),
              secret_kind="list", secret_items=[_key_item("", "empty_bytes")]), False)
    add(g, "secret_list_empty_bytearray_element",
        _step(_headers(str(NOW), nonce="nonce-secret-list-empty-ba"),
              secret_kind="list", secret_items=[_key_item("", "empty_bytearray")]), False)
    add(g, "secret_list_mixed_with_empty_bytes",
        _step(_headers(str(NOW), nonce="nonce-secret-list-mixed-empty"),
              secret_kind="list",
              secret_items=[_key_item(SECRET), _key_item("", "empty_bytes")]), False)
    add(g, "secret_list_signed_with_empty_key",
        _step(_headers(str(NOW), secret=b"", signature=_sign(str(NOW), secret=b""),
                       nonce="nonce-secret-list-signed-empty"),
              secret_kind="list",
              secret_items=[_key_item(SECRET), _key_item("", "empty_bytes")]), False)
    add(g, "secret_list_with_str_element",
        _step(_headers(str(NOW), nonce="nonce-secret-list-str"),
              secret_kind="list",
              secret_items=[_key_item(SECRET), _key_item("plain-string", "str")]), False)
    add(g, "secret_list_with_none_element",
        _step(_headers(str(NOW), nonce="nonce-secret-list-none"),
              secret_kind="list",
              secret_items=[_key_item(SECRET), _key_item("", "none")]), False)
    add(g, "secret_list_with_int_element",
        _step(_headers(str(NOW), nonce="nonce-secret-list-int"),
              secret_kind="list",
              secret_items=[_key_item(SECRET), _key_item("", "int")]), False)
    add(g, "secret_list_with_nested_list_element",
        _step(_headers(str(NOW), nonce="nonce-secret-list-nested"),
              secret_kind="list",
              secret_items=[_key_item("", "nested")]), False)
    add(g, "secret_list_four_keys_rejected",
        _step(_headers(str(NOW), secret=ROT_FOURTH, signature=_sign(str(NOW), secret=ROT_FOURTH),
                       nonce="nonce-secret-four-list"),
              secret_kind="list",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD),
                            _key_item(ROT_THIRD), _key_item(ROT_FOURTH)]), False)
    add(g, "secret_tuple_four_keys_rejected",
        _step(_headers(str(NOW), secret=ROT_FOURTH, signature=_sign(str(NOW), secret=ROT_FOURTH),
                       nonce="nonce-secret-four-tuple"),
              secret_kind="tuple",
              secret_items=[_key_item(ROT_NEW), _key_item(ROT_OLD),
                            _key_item(ROT_THIRD), _key_item(ROT_FOURTH)]), False)
    add(g, "secret_list_of_str_only_rejected",
        _step(_headers(str(NOW), nonce="nonce-secret-list-str-only"),
              secret_kind="list",
              secret_items=[_key_item("whsec_demo_key", "str")]), False)
    add(g, "secret_dict_rejected",
        _step(_headers(str(NOW), nonce="nonce-secret-dict"), secret_kind="dict"), False)
    add(g, "secret_set_rejected",
        _step(_headers(str(NOW), nonce="nonce-secret-set"), secret_kind="set"), False)
    add(g, "raw_body_str",
        _step(_headers(str(NOW), nonce="nonce-body-str"), body_kind="str", body_text=BODY.decode()), False)
    add(g, "raw_body_none",
        _step(_headers(str(NOW), nonce="nonce-body-none"), body_kind="none"), False)
    add(g, "raw_body_int",
        _step(_headers(str(NOW), nonce="nonce-body-int"), body_kind="int"), False)
    add(g, "raw_body_memoryview",
        _step(_headers(str(NOW), nonce="nonce-body-memoryview"), body_kind="memoryview"), False)
    add(g, "now_bool", _step(_headers(str(NOW)), now=True), False)
    add(g, "now_string", _step(_headers(str(NOW)), now=str(NOW)), False)
    add(g, "now_float", _step(_headers(str(NOW)), now=float(NOW)), False)
    add(g, "now_none", _step(_headers(str(NOW)), now=None), False)
    add(g, "tolerance_negative",
        _step(_headers(str(NOW)), tolerance=-1, pass_tolerance=True), False)
    add(g, "tolerance_bool_true",
        _step(_headers(str(NOW)), tolerance=True, pass_tolerance=True), False)
    add(g, "tolerance_bool_false",
        _step(_headers(str(NOW)), tolerance=False, pass_tolerance=True), False)
    add(g, "tolerance_float",
        _step(_headers(str(NOW)), tolerance=300.0, pass_tolerance=True), False)
    add(g, "tolerance_string",
        _step(_headers(str(NOW)), tolerance="300", pass_tolerance=True), False)
    add(g, "tolerance_none",
        _step(_headers(str(NOW)), tolerance=None, pass_tolerance=True), False)
    add(g, "nonces_none", _step(_headers(str(NOW))), False, check_nonces=False, nonces_kind="none")
    add(g, "nonces_list", _step(_headers(str(NOW))), False, check_nonces=False, nonces_kind="list")

    cases.append(_large_nonce_case())
    return cases


def _load_public(task_dir):
    path = Path(task_dir) / "input" / "sample_webhooks.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        return [], str(exc)[:120]
    if not isinstance(data, list):
        return [], "公开样例不是列表"
    cases = []
    for index, item in enumerate(data):
        try:
            headers = item["headers"]
            raw = item["raw_body"].encode("utf-8")
            secret = item["secret"].encode("utf-8")
            now = item["now"]
            tolerance = item.get("tolerance", DEFAULT_TOLERANCE)
            nonces = item.get("nonces") or {}
            expected = item["expected"]
            expected_nonces = item.get("expected_nonces", {})
            if not isinstance(headers, dict) or not isinstance(expected, bool) or not isinstance(nonces, dict):
                continue
            step = {"headers_kind": "dict", "headers": headers, "body_kind": "bytes", "body_b64": _b64(raw),
                    "secret_kind": "bytes", "secret_b64": _b64(secret), "now": now,
                    "pass_tolerance": True, "tolerance": tolerance}
            cases.append({"id": f"public_samples.{index}", "group": "public_samples", "steps": [step],
                          "nonces": dict(nonces), "nonces_kind": "dict", "expected": [expected],
                          "expected_nonces": dict(expected_nonces), "check_nonces": True})
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    if not cases:
        return [], "公开样例为空或格式不符"
    return cases, None


def _run_candidate(workspace, cases):
    payload = []
    for c in cases:
        item = {"id": c["id"], "steps": c["steps"], "nonces": c.get("nonces", {}),
                "nonces_kind": c["nonces_kind"]}
        if "nonces_bulk" in c:
            item["nonces_bulk"] = c["nonces_bulk"]
        if "nonces_summary" in c:
            item["nonces_summary"] = c["nonces_summary"]
        payload.append(item)
    try:
        with tempfile.TemporaryDirectory(prefix="code004-check-") as tmp:
            temp = Path(tmp)
            candidate = temp / "candidate"
            shutil.copytree(Path(workspace), candidate,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
            cases_path = temp / "cases.json"
            cases_path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
            out_path = temp / "out.json"
            runner_path = temp / "runner.py"
            runner_path.write_text(RUNNER, encoding="utf-8")
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                completed = subprocess.run(
                    [sys.executable, "-B", "-I", str(runner_path), str(candidate), str(cases_path), str(out_path)],
                    cwd=str(temp), capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=TIMEOUT_SECONDS, env=env)
            except subprocess.TimeoutExpired:
                return None, f"候选代码未在 {TIMEOUT_SECONDS} 秒内返回"
            except OSError as exc:
                return None, "无法启动候选代码: " + str(exc)[:200]
            if not out_path.is_file():
                return None, f"候选代码没有产生结果（退出码 {completed.returncode}）"
            try:
                rows = json.loads(out_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None, "候选结果无法解析"
            if not isinstance(rows, list):
                return None, "候选结果格式不正确"
            table = {}
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    table[row["id"]] = row
            return table, None
    except OSError as exc:
        return None, "无法准备隔离的候选目录: " + str(exc)[:200]


def _row_matches(case, row):
    if not isinstance(row, dict):
        return False, "缺少该用例的结果"
    if row.get("error"):
        return False, "导入异常: " + str(row["error"])[:160]
    errors = row.get("errors") or []
    if errors:
        return False, "调用异常: " + str(errors[0])[:160]
    results = row.get("results")
    if not isinstance(results, list) or len(results) != len(case["expected"]):
        return False, f"调用次数不符: 期望 {len(case['expected'])} 实际 {results!r}"[:160]
    if results != case["expected"]:
        return False, f"期望 {case['expected']} 实际 {results}"
    if case.get("expected_summary") is not None:
        if row.get("nonces_summary") != case["expected_summary"]:
            return False, (
                "nonces 汇总状态不符: 期望 "
                + json.dumps(case["expected_summary"], ensure_ascii=False)[:180]
                + " 实际 "
                + json.dumps(row.get("nonces_summary"), ensure_ascii=False)[:180]
            )
    elif case.get("check_nonces"):
        if row.get("final_nonces") != case["expected_nonces"]:
            return False, f"nonces 最终状态不符: 期望 {case['expected_nonces']} 实际 {row.get('final_nonces')}"
    return True, ""


def _source_uses_compare_digest(workspace):
    try:
        for path in sorted(Path(workspace).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if "compare_digest" in text:
                return True
    except OSError:
        return False
    return False


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    cases = _hidden_cases()
    public, public_error = _load_public(task_dir)
    cases = cases + public
    rows, run_error = _run_candidate(workspace, cases)
    checks = []

    for group_id, kind, description in GROUP_SPECS:
        members = [case for case in cases if case["group"] == group_id]
        if not members:
            checks.append(check(group_id, False, f"{description}：没有可执行的可信用例", kind))
            continue
        if run_error is not None:
            checks.append(check(group_id, False,
                                f"{description}：{run_error}（{len(members)} 个用例无法判定）", kind))
            continue
        failures = []
        passed_count = 0
        for case in members:
            ok, detail = _row_matches(case, rows.get(case["id"]) if rows else None)
            if ok:
                passed_count += 1
            else:
                failures.append(f"{case['id']}: {detail}")
        if group_id == "public_samples" and public_error:
            failures.append("可信公开样例不可用: " + public_error)
        message = f"{description}：{passed_count}/{len(members)} 个用例通过"
        if failures:
            message += "；" + "；".join(failures[:4])
        checks.append(check(group_id, not failures, message, kind))

    # 1. every call returned a real bool and raised nothing
    if run_error is not None or rows is None:
        reason = run_error or "候选结果缺失"
        checks.append(check("returned_bool", False, "无可用的候选调用记录：" + reason, "constraint"))
    else:
        bad = []
        for case in cases:
            row = rows.get(case["id"])
            if not isinstance(row, dict) or row.get("error") or row.get("errors"):
                bad.append(case["id"] + "(exception)")
                continue
            results = row.get("results")
            if not isinstance(results, list) or len(results) != len(case["expected"]):
                bad.append(case["id"] + "(call count)")
                continue
            if any(value is None for value in results):
                bad.append(case["id"] + "(non-bool return)")
        if bad:
            message = f"{len(bad)} 个用例未正常返回 bool: " + ", ".join(bad[:6])
        else:
            message = f"{len(cases)} 个用例均返回真正的 bool 且未抛异常"
        checks.append(check("returned_bool", not bad, message, "constraint"))

    # 2. constant-time digest comparison must appear in the candidate source
    try:
        has_compare_digest = _source_uses_compare_digest(workspace)
    except Exception:
        has_compare_digest = False
    checks.append(check("constant_time_source", has_compare_digest,
                        "候选 .py 源码中必须使用 hmac.compare_digest 或 secrets.compare_digest 比较摘要",
                        "constraint"))

    # 3. trusted public sample file untouched
    try:
        protected_ok = bool(inputs_unchanged(workspace, task_dir, PROTECTED))
    except Exception:
        protected_ok = False
    checks.append(check("protected_input", protected_ok,
                        "sample_webhooks.json 必须与 task_dir/input 中的可信基准逐字节一致", "constraint"))
    return checks
