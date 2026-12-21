import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wishboard.runstore import RunStore  # noqa: E402


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / ".wishboard"
    monkeypatch.setenv("WISHBOARD_HOME", str(h))
    return h


@pytest.fixture()
def store(home):
    return RunStore(home)


@pytest.fixture()
def run_with_ws(store, tmp_path):
    ws = tmp_path / "ws"
    state = store.new_run(title="demo", wish="做一块测试板", workspace=str(ws))
    return state