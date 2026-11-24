"""Pure grading functions. Per-case graders return a dict; `aggregate` folds a list of them."""

from pathlib import Path
from typing import Any

import yaml

POSITIVE_STATUSES = ("need_info", "unsupported")
STATUS_LABELS = ("ok", "need_info", "unsupported", "error")


def exact(expected, predicted) -> dict:
    return {"correct": expected == predicted}


def exact_nullable(expected, predicted) -> dict:
    """Like exact; a value generated where null was expected is a hallucination."""
    return {
        "correct": expected == predicted,
        "expected_null": expected is None,
        "hallucination": expected is None and predicted is not None,
    }


def set_grader(expected, predicted) -> dict:
    e, p = set(expected or []), set(predicted or [])
    return {"exact": e == p, "tp": len(e & p), "fp": len(p - e), "fn": len(e - p)}


def keywords(expected, predicted) -> dict:
    """Share of expected keywords contained (case-insensitive) in the predicted text."""
    kws = list(expected or [])
    text = (predicted or "").lower()
    hit = sum(1 for k in kws if str(k).lower() in text)
    return {"hit": hit, "total": len(kws), "score": hit / len(kws) if kws else 1.0}


def ordinal(expected, predicted, order: list, tolerance: int = 0) -> dict:
    """Exact / within-tolerance / absolute error on an ordered label scale."""
    if expected not in order:
        raise ValueError(f"expected {expected!r} is not in order {order}")
    base = {"tolerance": tolerance}
    if predicted not in order:
        return {**base, "exact": False, "within": False, "abs_error": None}
    err = abs(order.index(expected) - order.index(predicted))
    return {**base, "exact": err == 0, "within": err <= tolerance, "abs_error": err}


def answer_status(expected: str, predicted: str) -> dict:
    """Binary view (need_info/unsupported = positive) plus the labels for a confusion matrix."""
    ep, pp = expected in POSITIVE_STATUSES, predicted in POSITIVE_STATUSES
    return {
        "expected": expected,
        "predicted": predicted,
        "tp": int(ep and pp),
        "fp": int(pp and not ep),
        "fn": int(ep and not pp),
        "tn": int(not ep and not pp),
    }


def tool_calls(expected, calls) -> dict:
    """Compare the set of called tool names with the expected set."""
    e = set(expected or [])
    p = {c["tool"] for c in (calls or [])}
    return {
        "tp": len(e & p),
        "fp": len(p - e),
        "fn": len(e - p),
        "exact": e == p,
        "n_calls": len(calls or []),
        "missing": sorted(e - p),
        "extra": sorted(p - e),
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _ratio(num: float, den: float) -> float | None:
    return num / den if den else None


def _prf(tp: int, fp: int, fn: int) -> dict:
    return {
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
    }


def aggregate(grader: str, results: list[dict]) -> dict[str, Any]:
    """Fold per-case results of one grader into metrics. Undefined metrics are None."""
    n = len(results)
    if grader == "exact":
        return {"accuracy": _ratio(sum(r["correct"] for r in results), n)}
    if grader == "exact_nullable":
        nulls = [r for r in results if r["expected_null"]]
        return {
            "accuracy": _ratio(sum(r["correct"] for r in results), n),
            "hallucination_rate": _ratio(sum(r["hallucination"] for r in results), len(nulls)),
        }
    if grader == "set":
        tp, fp, fn = (sum(r[k] for r in results) for k in ("tp", "fp", "fn"))
        return {"exact_rate": _ratio(sum(r["exact"] for r in results), n), **_prf(tp, fp, fn)}
    if grader == "keywords":
        return {"mean_score": _mean([r["score"] for r in results])}
    if grader == "ordinal":
        out: dict[str, Any] = {"exact_rate": _ratio(sum(r["exact"] for r in results), n)}
        if results:
            out[f"within_{results[0]['tolerance']}"] = _ratio(sum(r["within"] for r in results), n)
        out["mae"] = _mean([r["abs_error"] for r in results if r["abs_error"] is not None])
        return out
    if grader == "answer_status":
        tp, fp, fn = (sum(r[k] for r in results) for k in ("tp", "fp", "fn"))
        confusion = {e: {p: 0 for p in STATUS_LABELS} for e in STATUS_LABELS}
        for r in results:
            confusion[r["expected"]][r["predicted"]] += 1
        return {**_prf(tp, fp, fn), "confusion": confusion}
    if grader == "tool_calls":
        tp, fp, fn = (sum(r[k] for r in results) for k in ("tp", "fp", "fn"))
        prf = _prf(tp, fp, fn)
        return {
            "precision": prf["precision"],
            "recall": prf["recall"],
            "exact_match_rate": _ratio(sum(r["exact"] for r in results), n),
            "avg_tool_calls": _mean([r["n_calls"] for r in results]),
        }
    raise ValueError(f"unknown grader {grader!r}")


GRADERS = ("exact", "exact_nullable", "set", "keywords", "ordinal", "answer_status", "tool_calls")


def load_eval_spec(path: str | Path) -> dict:
    """Load eval_spec.yaml and check every field names a known grader with its required keys."""
    with Path(path).open(encoding="utf-8") as f:
        spec = yaml.safe_load(f) or {}
    for task, task_spec in (spec.get("tasks") or {}).items():
        for name, field_spec in task_spec.get("fields", {}).items():
            where = f"{task}.{name}"
            grader = field_spec.get("grader")
            if grader not in GRADERS:
                raise ValueError(f"{where}: unknown grader {grader!r}")
            if grader == "ordinal" and "order" not in field_spec:
                raise ValueError(f"{where}: ordinal needs `order`")
            if grader == "tool_calls" and "step" not in field_spec:
                raise ValueError(f"{where}: tool_calls needs `step`")
            if grader not in ("answer_status", "tool_calls") and "path" not in field_spec:
                raise ValueError(f"{where}: {grader} needs `path`")
    if "tasks" not in spec:
        raise ValueError("eval spec has no `tasks`")
    return spec


def resolve(ctx: dict, path: str):
    """Value at a dotted path (e.g. extract.category) in a chain ctx, or None if absent."""
    cur: Any = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def expected_key(field_spec: dict) -> str | None:
    """Key of `expected` for a field: its `path`, or `<step>.tools` for tool_calls."""
    if field_spec["grader"] == "tool_calls":
        return f"{field_spec['step']}.tools"
    return field_spec.get("path")


def grade_case(spec: dict, expected: dict, predicted: dict) -> dict:
    """Grade one case: {task: {field: result}}.

    predicted = {"status", "stop_reason", "ctx"}. Fields whose key is absent from `expected` are
    skipped. When expected.status is not "ok", only answer_status fields are graded.
    """
    exp_status = expected.get("status", "ok")
    ctx = predicted.get("ctx") or {}
    grades: dict[str, dict] = {}
    for task, task_spec in spec["tasks"].items():
        for name, fs in task_spec.get("fields", {}).items():
            grader = fs["grader"]
            if grader == "answer_status":
                result = answer_status(exp_status, predicted["status"])
            elif exp_status != "ok":
                continue
            else:
                key = expected_key(fs)
                if key not in expected:
                    continue
                exp = expected[key]
                if grader == "tool_calls":
                    result = tool_calls(exp, (ctx.get(fs["step"]) or {}).get("calls"))
                else:
                    pred = resolve(ctx, fs["path"])
                    if grader == "ordinal":
                        result = ordinal(exp, pred, fs["order"], fs.get("tolerance", 0))
                    else:
                        result = {
                            "exact": exact,
                            "exact_nullable": exact_nullable,
                            "set": set_grader,
                            "keywords": keywords,
                        }[grader](exp, pred)
            grades.setdefault(task, {})[name] = result
    return grades
