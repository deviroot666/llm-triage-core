"""Automatic failure typing per case (the evidence for choosing the next variable to change)."""

from collections import Counter

from triage_core.eval.graders import expected_key, resolve

_ERROR_TYPES = {"api_error": "api_error", "schema_error": "schema_error"}


def _failure(kind: str, detail: str = "") -> dict:
    return {"type": kind, "detail": detail}


def _status_failures(exp_status: str, pred_status: str, stop_reason: str | None) -> list[dict]:
    if pred_status == "error":
        return [_failure(_ERROR_TYPES.get(stop_reason or "", "step_error"), stop_reason or "")]
    if exp_status == pred_status:
        return []
    if exp_status == "ok":
        return [_failure("false_need_info", f"{pred_status}")]
    if pred_status == "ok":
        return [_failure("missed_need_info", f"{exp_status}")]
    return [_failure("wrong_label", f"status: {exp_status}→{pred_status}")]


def classify_failures(spec: dict, expected: dict, predicted: dict, grades: dict) -> list[dict]:
    """Failure tags [{type, detail}] for one case. Empty list = no failure detected.

    Types: schema_error, step_error, api_error, missed_need_info, false_need_info, wrong_label,
    hallucinated_field, missing_tool, extra_tool, <field>_off_by_n (e.g. priority_off_by_n).
    """
    exp_status = expected.get("status", "ok")
    pred_status = predicted["status"]
    failures = _status_failures(exp_status, pred_status, predicted.get("stop_reason"))
    if failures or exp_status != "ok" or pred_status != "ok":
        return failures
    ctx = predicted.get("ctx") or {}
    for task, task_spec in spec["tasks"].items():
        for name, fs in task_spec.get("fields", {}).items():
            result = grades.get(task, {}).get(name)
            if result is None or fs["grader"] in ("answer_status", "keywords"):
                continue
            grader = fs["grader"]
            if grader == "tool_calls":
                if result["missing"]:
                    failures.append(_failure("missing_tool", ",".join(result["missing"])))
                if result["extra"]:
                    failures.append(_failure("extra_tool", ",".join(result["extra"])))
            elif grader == "ordinal":
                if result["abs_error"] is None:
                    failures.append(_failure("wrong_label", f"{name}: invalid prediction"))
                elif result["abs_error"] > 0:
                    failures.append(_failure(f"{name}_off_by_n", str(result["abs_error"])))
            elif grader == "exact_nullable" and result["hallucination"]:
                pred = resolve(ctx, fs["path"])
                failures.append(_failure("hallucinated_field", f"{name}={pred!r}"))
            elif not result.get("correct", result.get("exact", True)):
                exp, pred = expected[expected_key(fs)], resolve(ctx, fs["path"])
                failures.append(_failure("wrong_label", f"{name}: {exp!r}→{pred!r}"))
    return failures


def summarize_failures(per_case: list[list[dict]]) -> dict[str, int]:
    """Count failure types over cases, most frequent first."""
    counts = Counter(f["type"] for failures in per_case for f in failures)
    return dict(counts.most_common())
