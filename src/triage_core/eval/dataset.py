import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SPLITS = ("dev", "test")
LABEL_STATUSES = ("reviewed", "unreviewed")


class DatasetError(ValueError):
    """The dataset file or its use is invalid."""


@dataclass(frozen=True)
class Case:
    id: str
    split: str
    input: dict
    expected: dict
    tags: list[str] = field(default_factory=list)
    label_status: str = "reviewed"


def dataset_hash(path: str | Path) -> str:
    """sha256 of the dataset file bytes, recorded per Run."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _main_text(case: Case) -> str:
    """The longest string value of the input (the report text in practice)."""
    strings = [_normalize(v) for v in case.input.values() if isinstance(v, str)]
    return max(strings, key=len, default="")


def _parse(line: str, lineno: int) -> Case:
    try:
        raw = json.loads(line)
        case = Case(
            id=raw["id"],
            split=raw["split"],
            input=raw["input"],
            expected=raw["expected"],
            tags=list(raw.get("tags", [])),
            label_status=raw.get("label_status", "unreviewed"),
        )
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise DatasetError(f"line {lineno}: invalid case ({type(exc).__name__}: {exc})") from exc
    if case.split not in SPLITS:
        raise DatasetError(f"{case.id}: split must be one of {SPLITS}, got {case.split!r}")
    if case.label_status not in LABEL_STATUSES:
        raise DatasetError(f"{case.id}: unknown label_status {case.label_status!r}")
    return case


def load_cases(
    path: str | Path,
    split: str,
    *,
    fewshot_paths: list[Path] | tuple[Path, ...] = (),
    allow_unreviewed: bool = False,
) -> list[Case]:
    """Load the cases of one split.

    Test runs reject unreviewed labels (unless allowed) and reject a test input that appears
    verbatim in a few-shot file (heuristic: the longest string value of the input).
    """
    if split not in SPLITS:
        raise DatasetError(f"split must be one of {SPLITS}, got {split!r}")
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    cases = [_parse(line, n) for n, line in enumerate(lines, 1) if line.strip()]
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise DatasetError(f"duplicate case id {case.id}")
        seen.add(case.id)
    selected = [c for c in cases if c.split == split]
    if split == "test":
        unreviewed = [c.id for c in selected if c.label_status != "reviewed"]
        if unreviewed and not allow_unreviewed:
            raise DatasetError(
                f"{len(unreviewed)} unreviewed test case(s), e.g. {unreviewed[:3]} "
                "(use allow_unreviewed to override)"
            )
        shots = _normalize(" ".join(Path(p).read_text(encoding="utf-8") for p in fewshot_paths))
        leaked = [c.id for c in selected if (t := _main_text(c)) and t in shots]
        if leaked:
            raise DatasetError(f"test input appears in few-shot examples: {leaked[:5]}")
    return selected
