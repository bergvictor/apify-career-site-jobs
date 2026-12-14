import logging
import sys
from pathlib import Path

import pytest

# Make `src` and `tests.support` importable without installing the package.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def log() -> logging.Logger:
    return logging.getLogger("career-site-jobs-tests")
