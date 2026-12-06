"""诊断容量、脱敏与故障隔离，不连接外部服务。"""
import json

import pytest

from recallforge.memory.diagnostics import Diagnostics, count, failure, recovered, span, error_category
from recallforge.memory.errors import MemoryModelError


def test_diagnostics_are_bounded_and_project_scoped(tmp_path):
    diagnostics = Diagnostics(tmp_path / "state.sqlite3")
    for _ in range(35):
        with diagnostics.trace("private-project-path", "private-session", "process"):
            with span("extract"):
                count("memory_requests")
                count("secret-key")
                failure(TimeoutError("secret-key private-endpoint"))
                recovered()
    result = diagnostics.read("private-project-path", 32)
    assert len(result["records"]) == 32
    assert diagnostics.path.stat().st_size <= result["retention"]["max_database_bytes"]
    record = result["records"][0]
    assert record["counters"] == {"memory_requests": 1}
    assert record["stages"]["extract"]["outcomes"] == {"degraded": 1}
    assert record["stages"]["extract"]["errors"] == {"timeout": 1}
    raw = json.dumps(result)
    assert all(secret not in raw for secret in ("private-project-path", "private-session", "secret-key", "private-endpoint"))
    assert diagnostics.read("other")["records"] == []
    diagnostics.clear("private-project-path")
    assert diagnostics.read("private-project-path")["records"] == []


def test_diagnostic_write_failure_does_not_escape(tmp_path, monkeypatch):
    diagnostics = Diagnostics(tmp_path / "state.sqlite3")
    def fail(*args):
        raise OSError("private path")
    monkeypatch.setattr(diagnostics, "_save", fail)
    with diagnostics.trace("p", "s", "process"):
        pass
    result = diagnostics.read("p")
    assert result["storage_error"] == "storage" and result["latest_unsaved"]
    assert "private path" not in json.dumps(result)
    assert diagnostics.read("other")["latest_unsaved"] is None


def test_wrapped_model_timeout_keeps_error_category():
    assert error_category(MemoryModelError(TimeoutError("secret"))) == "timeout"


@pytest.mark.parametrize("limit", [0, 33, True])
def test_diagnostic_read_limit(tmp_path, limit):
    with pytest.raises(ValueError):
        Diagnostics(tmp_path / "state.sqlite3").read("p", limit)
