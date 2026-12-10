"""Interpret the self-test's explicit result protocol without replacing the judge."""
import json

PREFIX = "HLS_AGENT_CHECK_V1 "


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _constant(value):
    raise ValueError("non-finite constant")


def inspect_self_test(stdout, returncode):
    """Missing/malformed/conflicting records remain unknown, never inferred pass."""
    result = {"numerical_check": None,
              "numerical_scope": "model_written_testbench_samples_only",
              "check_protocol": "missing", "checks": None,
              "general_correctness_verified": False}
    lines = [line[len(PREFIX):] for line in (stdout or "").splitlines()
             if line.startswith(PREFIX)]
    if not lines:
        return result
    result["check_protocol"] = "invalid"
    if len(lines) != 1 or len(lines[0].encode("utf-8")) > 2048:
        return result
    try:
        payload = json.loads(lines[0], object_pairs_hook=_unique,
                             parse_constant=_constant)
        if not isinstance(payload, dict) or set(payload) != {"passed", "checks"}:
            return result
        passed, checks = payload["passed"], payload["checks"]
        if type(passed) is not bool or type(checks) is not int or checks < 1:
            return result
        result["checks"] = checks
        if passed and returncode != 0:
            result["check_protocol"] = "contradictory_exit_status"
            return result
        result.update(numerical_check=passed, check_protocol="recorded")
    except (ValueError, TypeError, RecursionError):
        pass
    return result


def testbench_guidance():
    return ("In the second C++ block, actually compare kernel outputs with an "
            "independent reference on the inputs you construct. Count completed "
            "comparisons. After all comparisons, print exactly one line: "
            "HLS_AGENT_CHECK_V1 {\"passed\":true,\"checks\":N} on success, or "
            "HLS_AGENT_CHECK_V1 {\"passed\":false,\"checks\":N} on mismatch "
            "(N is a positive integer). Return nonzero on mismatch. Do not print "
            "a success record without executing comparisons. This protocol only "
            "describes your self-test; never claim the official tests passed.")
