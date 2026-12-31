"""Isolate the test database and pytest fixtures, even on failure or Ctrl+C."""
import atexit
from contextlib import ExitStack
import gc
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import scratch61  # no core import before AICUT_DATA_DIR is set


_scope = ExitStack()
atexit.register(_scope.close)  # fallback on collection/startup failures
_workspace = _scope.enter_context(scratch61.qa('pytest'))
_env = pytest.MonkeyPatch()
_scope.callback(_env.undo)
_scope.callback(gc.collect)
_env.setenv('AICUT_DATA_DIR', str(_workspace / 'data'))


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    # An explicit --basetemp belongs to the caller, never to our reaper.
    if config.option.basetemp is None:
        config.option.basetemp = str(_workspace / 'fixtures')
    config.add_cleanup(_scope.close)
