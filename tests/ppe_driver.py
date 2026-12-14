"""Run the real Actor entry point (src.main.main) with the real Apify SDK and mocked job-board HTTP.

Used by test_ppe_integration.py in a separate process, because the SDK's Actor is a process-wide singleton.
Storage, pricing info and the max-charge limit come from environment variables set by the test.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import src.main as main_module  # noqa: E402
from src.http_client import HttpClient  # noqa: E402
from tests.support import Router, add_ats_routes  # noqa: E402

ROUTER = add_ats_routes(Router())


class MockedHttpClient(HttpClient):
    def __init__(self, **kwargs) -> None:
        super().__init__(transport=ROUTER.transport(), **kwargs)


main_module.HttpClient = MockedHttpClient  # type: ignore[misc]

if __name__ == "__main__":
    code = 0
    try:
        asyncio.run(main_module.main())
    except SystemExit as exc:  # Actor.exit()/fail() end the process with the run's exit code
        code = exc.code if isinstance(exc.code, int) else 0
    print(f"DRIVER_EXIT_CODE={code}")
    print(f"DRIVER_UNMATCHED={len(ROUTER.unmatched)}")
    sys.exit(code)
