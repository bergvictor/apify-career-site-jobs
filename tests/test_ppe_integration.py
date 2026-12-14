"""Pay-per-event with the real Apify SDK: one `job` event per pushed job, and a clean stop at the user's limit.

The SDK supports simulating pay-per-event locally through the same environment variables the platform sets
(pricing info, charged counts, max total charge). The run happens in a subprocess with mocked HTTP.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.support import ALL_ATS_COMPANIES

ROOT = Path(__file__).resolve().parents[1]
DRIVER = Path(__file__).with_name("ppe_driver.py")
PRICING = {
    "pricingModel": "PAY_PER_EVENT",
    "pricingPerEvent": {
        "actorChargeEvents": {
            "job": {"eventTitle": "Job", "eventDescription": "One job saved to the dataset", "eventPriceUsd": 0.002},
            # Removed in Console on the real Actor; priced 0 here because unknown events cost $1 in local simulation.
            "apify-default-dataset-item": {"eventTitle": "Dataset item", "eventPriceUsd": 0},
        }
    },
}


def run_actor(tmp_path: Path, actor_input: dict, max_total_charge_usd: str | None) -> tuple[subprocess.CompletedProcess, Path]:
    storage = tmp_path / "storage"
    input_dir = storage / "key_value_stores" / "default"
    input_dir.mkdir(parents=True)
    (input_dir / "INPUT.json").write_text(json.dumps(actor_input), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APIFY_", "ACTOR_", "CRAWLEE_"))}
    env.update(
        {
            "CRAWLEE_STORAGE_DIR": str(storage),
            "APIFY_ACTOR_PRICING_INFO": json.dumps(PRICING),
            # Must be non-empty: the SDK treats "{}" as "not provided" and then ignores the pricing info.
            "APIFY_CHARGED_ACTOR_EVENT_COUNTS": json.dumps({"job": 0}),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if max_total_charge_usd is not None:
        env["ACTOR_MAX_TOTAL_CHARGE_USD"] = max_total_charge_usd
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        [sys.executable, str(DRIVER)], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8",
        timeout=180, creationflags=flags,
    )
    return proc, storage


def dataset_items(storage: Path, name: str = "default") -> list[dict]:
    folder = storage / "datasets" / name
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("0*.json"))]


def output_record(storage: Path) -> dict:
    folder = storage / "key_value_stores" / "default"
    path = next(p for p in (folder / "OUTPUT", folder / "OUTPUT.json") if p.exists())
    return json.loads(path.read_text(encoding="utf-8"))


def test_stops_at_max_total_charge(tmp_path: Path) -> None:
    proc, storage = run_actor(tmp_path, {"companies": ALL_ATS_COMPANIES, "maxConcurrency": 2}, max_total_charge_usd="0.01")
    assert "DRIVER_EXIT_CODE=0" in proc.stdout, proc.stdout + proc.stderr
    items = dataset_items(storage)
    assert len(items) == 5  # $0.01 / $0.002 per job
    charges = dataset_items(storage, "charging-log")
    assert sum(c["charged_count"] for c in charges if c["event_name"] == "job") == 5
    summary = output_record(storage)
    assert summary["jobsPushed"] == 5 and summary["chargeLimitReached"] is True
    assert "maximum charge limit" in (proc.stdout + proc.stderr)


def test_charges_one_event_per_job_without_limit(tmp_path: Path) -> None:
    proc, storage = run_actor(tmp_path, {"companies": ALL_ATS_COMPANIES}, max_total_charge_usd=None)
    assert "DRIVER_EXIT_CODE=0" in proc.stdout, proc.stdout + proc.stderr
    assert "DRIVER_UNMATCHED=0" in proc.stdout
    items = dataset_items(storage)
    charges = dataset_items(storage, "charging-log")
    assert len(items) == 19
    assert sum(c["charged_count"] for c in charges if c["event_name"] == "job") == 19
    assert output_record(storage)["chargeLimitReached"] is False


def test_invalid_input_fails_the_run(tmp_path: Path) -> None:
    proc, storage = run_actor(tmp_path, {"startUrls": []}, max_total_charge_usd=None)
    assert "DRIVER_EXIT_CODE=1" in proc.stdout, proc.stdout + proc.stderr
    assert dataset_items(storage) == []
    assert "Nothing to scrape" in output_record(storage)["error"]
