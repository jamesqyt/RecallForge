"""记忆工具的绑定、隔离、检索降级和输入边界。"""
import json
from unittest.mock import Mock

import pytest

from recallforge.memory.models import Memory
from recallforge.memory.service import MemoryService
from recallforge.state_store import StateStore
from recallforge.tools.memory import MemorySearchTool, MemoryUpdateTool
from tests.test_memory_extraction import Extractor, setup, response, proposal, decision


def test_update_uses_bound_source_and_cannot_accept_fabricated_text(tmp_path):
    store, records = setup(tmp_path)
    model = Extractor([response([proposal(records[0])]), {"items": [decision()]}])
    tool = MemoryUpdateTool(MemoryService(store, model), "p", "s", 1)
    with pytest.raises(TypeError):
        tool.execute(content="伪造事实", session="other")
    assert model.calls == 0
    result = json.loads(tool.execute())
    assert result["status"] == "committed"
    saved = store.list_memories("p")[0]
    assert saved.sources[0].message_id == records[0].id
    assert saved.sources[0].session_id == "s"


def test_search_forwards_explicit_query_paths_and_top_k():
    service = Mock()
    service.search.return_value = {"memories": [], "status": {}}
    tool = MemorySearchTool(service, "project", "session")
    assert json.loads(tool.execute("构建约定", ["src"], 3))["memories"] == []
    service.search.assert_called_once_with("project", "session", "构建约定", paths=["src"], top_k=3)


@pytest.mark.parametrize("query,top_k", [("", 5), (" " ,5), ("x" * 8193, 5),
                                        ("query", 0), ("query", 21), ("query", True)])
def test_search_rejects_invalid_input_before_remote_call(tmp_path, query, top_k):
    service = MemoryService(StateStore(tmp_path / "state.sqlite3"), Extractor([]))
    service.retriever.recall = Mock(side_effect=AssertionError("不应检索"))
    with pytest.raises(ValueError):
        service.search("p", "s", query, top_k=top_k)
    service.retriever.recall.assert_not_called()


def test_search_isolates_project_session_and_path(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    def seed(project="p", **kwargs):
        memory = Memory(project, "semantic", "venv", status="active", **kwargs)
        store.save_memory(memory)
        return memory
    public = seed()
    private = seed(scope="session", scope_value="s")
    scoped = seed(scope="path", scope_value="src")
    seed("foreign")
    seed(scope="session", scope_value="other")
    service = MemoryService(store, Extractor([]))
    ids = lambda result: {m["id"] for m in result["memories"]}
    assert ids(service.search("p", "s", "venv")) == {public.id, private.id}
    assert ids(service.search("p", "s", "venv", paths=["src/main.py"])) == {public.id, private.id, scoped.id}
    assert ids(service.search("p", "new", "venv")) == {public.id}


def test_search_failure_clears_previous_results_and_redacts_details(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    store.save_memory(Memory("p", "semantic", "venv", status="active"))
    service = MemoryService(store, Extractor([]))
    assert service.search("p", "s", "venv")["memories"]
    service.retriever.recall = Mock(side_effect=OSError("secret endpoint"))
    result = service.search("p", "s", "venv")
    assert result["memories"] == [] and result["status"]["degraded"]
    assert "secret" not in json.dumps(result)


def test_availability_is_local_and_failure_is_unknown(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    service = MemoryService(store, Extractor([]))
    service.retriever.recall = Mock(side_effect=AssertionError("不应检索"))
    assert service.availability("p", "s") == "empty"
    store.save_memory(Memory("p", "semantic", "secret body", status="active"))
    assert service.availability("p", "s") == "available"
    store.has_active_memories = Mock(side_effect=OSError("private path"))
    assert service.availability("p", "s") == "unknown"
    service.retriever.recall.assert_not_called()



@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
@pytest.mark.parametrize("diagnostic", [False, True])
def test_internal_database_and_sidecars_are_protected(tmp_path, suffix, diagnostic):
    from recallforge.memory.access import deny_tool
    from tests.conftest import get_tool
    state = tmp_path / "state.sqlite3"
    name = "state.diagnostics.sqlite3" if diagnostic else state.name
    tools = [get_tool("read_file")]
    assert deny_tool(tools, "read_file", {"file_path": str(tmp_path / (name + suffix))},
                     state, tmp_path / ".recallforge-data")
    assert deny_tool(tools, "read_file", {"file_path": str(tmp_path / "source.py")},
                     state, tmp_path / ".recallforge-data") is None


def test_private_directory_and_shell_access_are_protected(tmp_path):
    from recallforge.memory.access import deny_tool
    from tests.conftest import get_tool
    state, private = tmp_path / "state.sqlite3", tmp_path / ".recallforge-data"
    tools = [get_tool("read_file"), get_tool("bash"), get_tool("write_file")]
    assert deny_tool(tools, "read_file", {"file_path": str(private / "history")}, state, private)
    assert deny_tool(tools, "bash", {"command": "sqlite3 state.sqlite3"}, state, private)
    # 普通源码正文提及数据库名不代表正在访问该数据库。
    assert deny_tool(tools, "write_file", {"file_path": str(tmp_path / "example.py"),
                     "content": "state.sqlite3"}, state, private) is None
