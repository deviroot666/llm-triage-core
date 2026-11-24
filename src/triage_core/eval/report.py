"""Reports from run directories: history.csv and eval_results.xlsx (SPEC §7.10)."""

import csv
import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from triage_core.eval.graders import resolve
from triage_core.eval.metrics import within_noise
from triage_core.eval.runlog import load_results, load_run_record

PERCENT = "0.0%"
SECONDS = "0.00"
USD = "0.0000"
SHEET_NAME_LIMIT = 31


def _load_runs(runs_dir: Path, run_ids: list[str] | None) -> tuple[list[dict], list[str]]:
    """Return ([{id, record, summary, results}], skipped run ids without a summary)."""
    ids = run_ids
    if ids is None:
        ids = sorted(p.name for p in runs_dir.iterdir() if (p / "config.yaml").is_file())
    runs, skipped = [], []
    for run_id in ids:
        summary_path = runs_dir / run_id / "summary.json"
        if not summary_path.is_file():
            skipped.append(run_id)
            continue
        runs.append(
            {
                "id": run_id,
                "record": load_run_record(runs_dir, run_id),
                "summary": json.loads(summary_path.read_text(encoding="utf-8")),
                "results": load_results(runs_dir, run_id),
            }
        )
    runs.sort(key=lambda r: (str(r["record"].get("date")), r["id"]))
    return runs, skipped


def _metric(run: dict, key: str) -> float | None:
    return (run["summary"]["metrics"].get(key) or {}).get("mean")


def _primary(run: dict, task: str) -> dict:
    return run["summary"]["primary"].get(task) or {}


def _models_text(record: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in (record.get("models") or {}).items())


def _tasks(runs: list[dict]) -> list[str]:
    tasks: list[str] = []
    for run in runs:
        for task in run["summary"]["primary"]:
            if task not in tasks:
                tasks.append(task)
    return tasks


def _noise_text(run: dict, parent: dict | None, tasks: list[str]) -> str:
    """Per task: is the change vs the parent within the parent's standard deviation?"""
    if parent is None:
        return ""
    parts = []
    for task in tasks:
        cur, old = _primary(run, task), _primary(parent, task)
        verdict = within_noise(cur.get("mean"), old.get("mean"), old.get("std"))
        if verdict is None:
            label = "판정 불가"
        else:
            label = "노이즈 범위 이내" if verdict else "범위 밖"
        parts.append(f"{task}: {label}")
    return "; ".join(parts)


def history_table(runs: list[dict]) -> tuple[list[str], list[list[Any]], dict[str, str]]:
    """History rows: header, rows, and a number format per header name."""
    tasks = _tasks(runs)
    by_id = {r["id"]: r for r in runs}
    header = ["Run ID", "날짜", "모델", "Prompt 버전", "백엔드"]
    header += [f"{t}.{_primary_name(runs, t)}" for t in tasks]
    custom = _custom_keys(runs)  # domain metrics from triage.yaml `custom_metrics`
    header += custom
    header += ["평균 응답(s)", "총비용($)", "개선사항", "Parent", "변경 변수"]
    header += [f"Δ {t}" for t in tasks] + ["노이즈 판정", "경고"]
    formats = {h: PERCENT for h in header if h.startswith("Δ ")}
    formats.update({f"{t}.{_primary_name(runs, t)}": PERCENT for t in tasks})
    formats.update({"평균 응답(s)": SECONDS, "총비용($)": USD})
    rows = []
    for run in runs:
        rec = run["record"]
        parent = by_id.get(rec.get("parent") or "")
        row: list[Any] = [
            rec["run_id"],
            rec.get("date"),
            _models_text(rec),
            rec.get("prompt_version"),
            rec.get("llm_backend"),
        ]
        row += [_primary(run, t).get("mean") for t in tasks]
        row += [_metric(run, key) for key in custom]
        row += [
            _metric(run, "latency.mean_s"),
            _metric(run, "cost.total_usd"),
            rec.get("description"),
            rec.get("parent"),
            ", ".join(rec.get("changed_actual") or []),
        ]
        for t in tasks:
            cur = _primary(run, t).get("mean")
            old = _primary(parent, t).get("mean") if parent else None
            row.append(cur - old if cur is not None and old is not None else None)
        row += [_noise_text(run, parent, tasks), "; ".join(rec.get("warnings") or [])]
        rows.append(row)
    return header, rows, formats


def _custom_keys(runs: list[dict]) -> list[str]:
    """`custom.<name>` metric keys present in any run, sorted. Missing in a run -> empty cell."""
    return sorted({k for r in runs for k in r["summary"]["metrics"] if k.startswith("custom.")})


def _primary_name(runs: list[dict], task: str) -> str:
    for run in runs:
        if task in run["summary"]["primary"]:
            return run["summary"]["primary"][task]["name"]
    return ""


def _predicted_view(record: dict) -> dict:
    """Predicted values for exactly the keys the case expects, for side-by-side reading."""
    view: dict[str, Any] = {}
    predicted = record["predicted"]
    for key in record["expected"]:
        if key == "status":
            view[key] = predicted["status"]
        elif key.endswith(".tools"):
            calls = (predicted["ctx"].get(key.split(".")[0]) or {}).get("calls") or []
            view[key] = sorted({c["tool"] for c in calls})
        else:
            view[key] = resolve(predicted["ctx"], key)
    return view


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def per_case_table(run: dict) -> tuple[list[str], list[list[Any]], dict[str, str]]:
    header = [
        "case_id",
        "repeat",
        "tags",
        "expected",
        "predicted",
        "결과",
        "실패 유형",
        "latency(s)",
        "cost($)",
    ]
    rows = []
    for r in run["results"]:
        rows.append(
            [
                r["case_id"],
                r["repeat"],
                ", ".join(r.get("tags") or []),
                _json(r["expected"]),
                _json(_predicted_view(r)),
                "fail" if r["failures"] else "pass",
                ", ".join(f["type"] for f in r["failures"]),
                r["latency_ms"] / 1000,
                r["cost_usd"],
            ]
        )
    return header, rows, {"latency(s)": SECONDS, "cost($)": USD}


def failures_table(run: dict) -> tuple[list[str], list[list[Any]], dict[str, str]]:
    """Failed cases with reasoning (columns A-F), and the failure type counts (columns H-I)."""
    header = ["case_id", "repeat", "실패 유형", "상세", "reasoning", "error", "", "유형", "건수"]
    detail_rows = []
    for r in run["results"]:
        if not r["failures"]:
            continue
        reasoning = " | ".join(
            f"{s['step']}: {s['reasoning']}" for s in r["steps"] if s["reasoning"]
        )
        detail_rows.append(
            [
                r["case_id"],
                r["repeat"],
                ", ".join(f["type"] for f in r["failures"]),
                "; ".join(
                    f"{f['type']}({f['detail']})" if f["detail"] else f["type"]
                    for f in r["failures"]
                ),
                reasoning,
                r.get("error"),
            ]
        )
    counts = list(run["summary"]["failures"].items())
    rows = []
    for i in range(max(len(detail_rows), len(counts))):
        left = detail_rows[i] if i < len(detail_rows) else [None] * 6
        right = list(counts[i]) if i < len(counts) else [None, None]
        rows.append([*left, None, *right])
    return header, rows, {}


def model_compare_table(runs: list[dict]) -> tuple[list[str], list[list[Any]], dict[str, str]]:
    """Run pairs where only `models` changed vs the parent: quality, latency, cost side by side."""
    tasks = _tasks(runs)
    by_id = {r["id"]: r for r in runs}
    header = ["Run", "Parent", "모델(parent)", "모델(run)"]
    for t in tasks:
        header += [f"{t} parent", f"{t} run", f"Δ {t}"]
    header += [
        "평균 응답(s) parent",
        "평균 응답(s) run",
        "총비용($) parent",
        "총비용($) run",
        "비용 배율",
    ]
    formats: dict[str, str] = {}
    for t in tasks:
        formats.update({f"{t} parent": PERCENT, f"{t} run": PERCENT, f"Δ {t}": PERCENT})
    formats.update(
        {
            "평균 응답(s) parent": SECONDS,
            "평균 응답(s) run": SECONDS,
            "총비용($) parent": USD,
            "총비용($) run": USD,
            "비용 배율": "0.00",
        }
    )
    rows = []
    for run in runs:
        rec = run["record"]
        parent = by_id.get(rec.get("parent") or "")
        if parent is None or rec.get("changed_actual") != ["models"]:
            continue
        row: list[Any] = [
            rec["run_id"],
            parent["id"],
            _models_text(parent["record"]),
            _models_text(rec),
        ]
        for t in tasks:
            old, cur = _primary(parent, t).get("mean"), _primary(run, t).get("mean")
            row += [old, cur, cur - old if cur is not None and old is not None else None]
        old_cost, cur_cost = _metric(parent, "cost.total_usd"), _metric(run, "cost.total_usd")
        row += [
            _metric(parent, "latency.mean_s"),
            _metric(run, "latency.mean_s"),
            old_cost,
            cur_cost,
            cur_cost / old_cost if old_cost and cur_cost is not None else None,
        ]
        rows.append(row)
    if not rows:
        rows.append(["(모델만 바뀐 Run 쌍 없음)"] + [None] * (len(header) - 1))
    return header, rows, formats


def _write_sheet(ws: Worksheet, header: list[str], rows: list[list[Any]], formats: dict[str, str]):
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
    for col, name in enumerate(header, 1):
        fmt = formats.get(name)
        if fmt:
            for cell in ws.iter_cols(min_col=col, max_col=col, min_row=2):
                for c in cell:
                    if isinstance(c.value, (int, float)):
                        c.number_format = fmt
    ws.freeze_panes = "A2"
    for col in range(1, len(header) + 1):
        longest = max(
            (len(str(c.value)) for c in ws[get_column_letter(col)] if c.value is not None),
            default=8,
        )
        ws.column_dimensions[get_column_letter(col)].width = min(max(longest + 2, 8), 60)


def _sheet_name(prefix: str, run_id: str) -> str:
    return f"{prefix}_{run_id}"[:SHEET_NAME_LIMIT]


def build_report(
    runs_dir: str | Path, report_dir: str | Path, run_ids: list[str] | None = None
) -> dict:
    """Write reports/history.csv and reports/eval_results.xlsx for the given runs (default: all).

    Sheets: History, ModelCompare, then PerCase_<run> and Failures_<run> for every run.
    Runs without a summary.json (unfinished) are skipped and listed in the result.
    """
    runs_dir, report_dir = Path(runs_dir), Path(report_dir)
    runs, skipped = _load_runs(runs_dir, run_ids)
    if not runs:
        raise ValueError(f"no finished runs in {runs_dir}")
    report_dir.mkdir(parents=True, exist_ok=True)

    header, rows, formats = history_table(runs)
    csv_path = report_dir / "history.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel reads Korean
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)

    wb = Workbook()
    ws = wb.active
    ws.title = "History"
    _write_sheet(ws, header, rows, formats)
    _write_sheet(wb.create_sheet("ModelCompare"), *model_compare_table(runs))
    for run in runs:
        _write_sheet(wb.create_sheet(_sheet_name("PerCase", run["id"])), *per_case_table(run))
        _write_sheet(wb.create_sheet(_sheet_name("Failures", run["id"])), *failures_table(run))
    xlsx_path = report_dir / "eval_results.xlsx"
    wb.save(xlsx_path)
    return {
        "history_csv": csv_path,
        "xlsx": xlsx_path,
        "runs": [r["id"] for r in runs],
        "skipped": skipped,
    }
