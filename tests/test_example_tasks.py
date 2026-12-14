"""The example task inputs in examples/tasks stay valid: each parses and every company or URL in it resolves to a board."""

import json
from pathlib import Path

import pytest

from src.config import parse_input
from src.detect import detect_target, target_from_company

TASKS = sorted((Path(__file__).resolve().parent.parent / "examples" / "tasks").glob("*.json"))


def test_there_are_example_tasks() -> None:
    assert 1 <= len(TASKS) <= 10  # Apify shows up to 10 example tasks per Actor


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.stem)
def test_example_task_is_a_valid_input(path: Path) -> None:
    task = json.loads(path.read_text(encoding="utf-8"))
    assert set(task) == {"title", "description", "input"}
    assert 3 <= len(task["title"]) <= 63 and 40 <= len(task["description"]) <= 300
    cfg = parse_input(task["input"])
    assert cfg.warnings == []
    for entry in cfg.companies:
        assert target_from_company(entry) is not None, entry
    for url in cfg.start_urls:
        assert detect_target(url) is not None, url  # examples use board URLs, so they never depend on page discovery


@pytest.mark.parametrize("path", TASKS, ids=lambda p: p.stem)
def test_example_task_sets_every_prefilled_field(path: Path) -> None:
    # The Store example page fills a field the example leaves out with the schema's prefill,
    # so an example without "startUrls" showed the Actor's three demo boards next to its own companies.
    schema = json.loads((path.parents[2] / ".actor" / "input_schema.json").read_text(encoding="utf-8"))
    task = json.loads(path.read_text(encoding="utf-8"))
    prefilled = {key for key, field in schema["properties"].items() if "prefill" in field}
    assert prefilled <= set(task["input"]), sorted(prefilled - set(task["input"]))
