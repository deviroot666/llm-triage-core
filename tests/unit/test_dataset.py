import json

import pytest

from triage_core.eval.dataset import DatasetError, dataset_hash, load_cases


def write_cases(path, cases):
    path.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases), encoding="utf-8")
    return path


def case(cid, split="test", text="신고 본문", status="reviewed", **extra):
    return {
        "id": cid,
        "split": split,
        "label_status": status,
        "input": {"report_text": text, "reporter_id": "U1"},
        "expected": {"status": "ok"},
        **extra,
    }


def test_loads_only_the_requested_split(tmp_path):
    path = write_cases(tmp_path / "c.jsonl", [case("A", "dev"), case("B"), case("C")])
    assert [c.id for c in load_cases(path, "test")] == ["B", "C"]
    assert [c.id for c in load_cases(path, "dev")] == ["A"]


def test_test_split_rejects_unreviewed_unless_allowed(tmp_path):
    path = write_cases(tmp_path / "c.jsonl", [case("A", status="unreviewed"), case("B")])
    with pytest.raises(DatasetError, match="unreviewed"):
        load_cases(path, "test")
    assert len(load_cases(path, "test", allow_unreviewed=True)) == 2


def test_dev_split_allows_unreviewed(tmp_path):
    path = write_cases(tmp_path / "c.jsonl", [case("A", "dev", status="unreviewed")])
    assert len(load_cases(path, "dev")) == 1


def test_rejects_test_input_found_in_fewshot(tmp_path):
    shots = tmp_path / "fewshot.md"
    shots.write_text("# Input\n핵 쓰는   유저를 신고합니다 M2001\n---\n다른 예시", encoding="utf-8")
    leaked = write_cases(
        tmp_path / "c.jsonl", [case("A", text="핵 쓰는 유저를 신고합니다 M2001"), case("B")]
    )
    with pytest.raises(DatasetError, match="few-shot"):
        load_cases(leaked, "test", fewshot_paths=[shots])
    clean = write_cases(tmp_path / "d.jsonl", [case("B", text="전혀 다른 신고 문장")])
    assert len(load_cases(clean, "test", fewshot_paths=[shots])) == 1


def test_rejects_duplicate_ids_and_bad_rows(tmp_path):
    dup = write_cases(tmp_path / "c.jsonl", [case("A"), case("A", "dev")])
    with pytest.raises(DatasetError, match="duplicate"):
        load_cases(dup, "test")
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"id": "A"}\n', encoding="utf-8")
    with pytest.raises(DatasetError, match="line 1"):
        load_cases(bad, "test")
    badsplit = write_cases(tmp_path / "s.jsonl", [case("A", "train")])
    with pytest.raises(DatasetError, match="split"):
        load_cases(badsplit, "test")


def test_dataset_hash_changes_with_content(tmp_path):
    a = write_cases(tmp_path / "a.jsonl", [case("A")])
    first = dataset_hash(a)
    assert first == dataset_hash(a) and len(first) == 64
    write_cases(a, [case("A"), case("B")])
    assert dataset_hash(a) != first
