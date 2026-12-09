"""真实 Agent 工具循环与跨会话恢复回归，不访问远程服务。"""
import copy
import json

import pytest

from recallforge.agent import Agent
from recallforge.demo import ScriptedLLM
from recallforge.llm import LLMResponse, ToolCall
from recallforge.memory.service import MemoryService
from recallforge.permissions import Permission
from recallforge.state_store import StateStore
from tests.test_memory_extraction import Extractor, setup, response, proposal, decision


def test_production_extraction_disables_dashscope_thinking(monkeypatch):
    from unittest.mock import Mock
    from recallforge.llm import LLM
    llm = LLM("qwen", "unused")
    client = Mock()
    client.base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1/"
    response = client.with_options.return_value.chat.completions.create.return_value
    response.usage.prompt_tokens = 1
    response.usage.completion_tokens = 1
    response.choices = [Mock()]
    response.choices[0].message.content = "[]"
    llm.client = client
    llm.extract_memory([])
    params = client.with_options.return_value.chat.completions.create.call_args.kwargs
    assert params["timeout"] == 60
    assert params["extra_body"] == {"enable_thinking": False}
    assert not llm.extra


class ToolModel(ScriptedLLM):
    def __init__(self, replies, extraction=()):
        super().__init__(replies)
        self.extractor = Extractor(extraction)
        self.requests = []

    def chat(self, messages, **kwargs):
        self.requests.append(copy.deepcopy(messages))
        return super().chat(messages, **kwargs)

    def extract_memory(self, messages):
        return self.extractor.extract_memory(messages)


def call(name, arguments=None, identity="call"):
    return LLMResponse(tool_calls=[ToolCall(identity, name, arguments or {})])


def test_tool_update_then_restart_search(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    def extract(data):
        return response([{"kind": "semantic", "content": "使用 venv", "subject": "project",
            "attribute": "environment_manager", "cardinality": "single", "assertion": "asserted",
            "scope": "project", "scope_value": None, "sources": [{"message_id": data["records"][0]["id"]}]}])
    model = ToolModel([call("memory_update"), LLMResponse(content="已保存")],
                      [extract, {"items": [decision()]}])
    first = Agent(model, tools=[], state_store=store, permission=Permission(allow_all=True))
    assert first.chat("项目使用 venv，请记住") == "已保存"
    result = json.loads(next(m["content"] for m in first.messages if m["role"] == "tool"))
    assert result["status"] == "committed"
    second = Agent(ToolModel([call("memory_search", {"query": "venv"}), LLMResponse(content="使用 venv")]),
                   tools=[], state_store=store)
    assert second.chat("项目环境是什么？") == "使用 venv"
    found = json.loads(next(m["content"] for m in second.messages if m["role"] == "tool"))
    assert found["memories"][0]["content"] == "使用 venv"
    assert "使用 venv" not in second.llm.requests[0][0]["content"]
    # 写入与重启查询不应再生成独立诊断数据库。
    assert not list(tmp_path.glob("*.diagnostics.sqlite3*"))


def test_model_failure_is_not_qdrant_failure_and_backoff_survives_restart(tmp_path):
    store, records = setup(tmp_path)
    class Broken:
        calls = 0
        def extract_memory(self, messages):
            self.calls += 1
            raise ConnectionError("secret-key private-endpoint")
    model = Broken()
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == "failed"
    assert result["error"] == {"stage": "model_api", "code": "ConnectionError", "attempted": True}
    fresh = MemoryService(store, model)
    deferred = fresh.update("p", "s", 1)
    assert deferred["error"]["stage"] == "backoff" and not deferred["error"]["attempted"]
    assert deferred["retry_after_seconds"] > 0 and model.calls == 1
    assert "secret-key" not in json.dumps(result) + str(store.extraction_failure("p", "s"))
    assert not store.list_memories("p")


def test_failed_memory_tool_does_not_block_normal_answer(tmp_path):
    model = ToolModel([call("memory_update"), LLMResponse(content="保存失败，继续回答")])
    agent = Agent(model, tools=[], state_store=StateStore(tmp_path / "state.sqlite3"),
                  permission=Permission(allow_all=True))
    assert agent.chat("记住约定并回答问题") == "保存失败，继续回答"
    assert len(model.requests) == 2
    assert not agent.state_store.list_memories(agent.project_id)


def test_no_keyword_trigger_or_forced_recall(tmp_path, monkeypatch):
    model = ToolModel([LLMResponse(content="收到")])
    agent = Agent(model, tools=[], state_store=StateStore(tmp_path / "state.sqlite3"))
    def unexpected(*args, **kwargs):
        pytest.fail("未调用工具的单轮对话不应强制提取或检索")
    monkeypatch.setattr(agent.memory.retriever, "recall", unexpected)
    monkeypatch.setattr(model, "extract_memory", unexpected)
    assert agent.chat("我喜欢吃鱼，也喜欢运动") == "收到"
    assert [m["role"] for m in agent.messages] == ["user", "assistant"]


def test_denied_update_is_not_replayed_by_automatic_extraction(tmp_path, monkeypatch):
    model = ToolModel([call("memory_update"), LLMResponse(content="没有保存")])
    permission = Permission()
    monkeypatch.setattr(permission, "check", lambda *args, **kwargs: "用户拒绝写入")
    agent = Agent(model, tools=[], state_store=StateStore(tmp_path / "state.sqlite3"), permission=permission)
    agent.chat("请保存这条约定")
    agent.flush_memory()
    assert model.extractor.calls == 0
    assert not agent.state_store.list_memories(agent.project_id)


def test_reset_rebinds_tools_and_subagent_cannot_write(tmp_path):
    from recallforge.tools.agent import AgentTool
    tool = AgentTool()
    agent = Agent(ToolModel([]), tools=[tool], state_store=StateStore(tmp_path / "state.sqlite3"))
    old = agent._tool_by_name["memory_update"]
    agent.reset()
    current = agent._tool_by_name["memory_update"]
    assert current is not old and current.session == agent.session_id
    assert current.session != old.session
    child = tool._new_subagent()
    assert "memory_search" in child._tool_by_name and "memory_update" not in child._tool_by_name
    assert child._tool_by_name["memory_search"].session == child.session_id



def test_memory_tools_in_one_batch_execute_sequentially(tmp_path, monkeypatch):
    import threading
    from recallforge.tools.memory import MemoryUpdateTool, MemorySearchTool
    events = []
    def update(self, pending_id=None):
        events.append(("update", threading.get_ident(), self.sequence))
        return json.dumps({"status": "unchanged", "operations": []})
    def search(self, **kwargs):
        events.append(("search", threading.get_ident(), None))
        assert events[0][0] == "update"
        return json.dumps({"memories": [], "status": {}})
    monkeypatch.setattr(MemoryUpdateTool, "execute", update)
    monkeypatch.setattr(MemorySearchTool, "execute", search)
    model = ToolModel([LLMResponse(tool_calls=[ToolCall("u", "memory_update", {}),
                       ToolCall("s", "memory_search", {"query": "约定"})]), LLMResponse(content="完成")])
    agent = Agent(model, tools=[], state_store=StateStore(tmp_path / "state.sqlite3"),
                  permission=Permission(allow_all=True))
    agent.chat("保存并检查约定")
    assert [event[0] for event in events] == ["update", "search"]
    assert all(event[1] == threading.get_ident() for event in events)
    assert events[0][2] == 1
    assert [m["tool_call_id"] for m in agent.messages if m["role"] == "tool"] == ["u", "s"]


def test_plan_mode_denies_memory_update(tmp_path):
    model = ToolModel([call("memory_update"), LLMResponse(content="只做计划")])
    agent = Agent(model, tools=[], state_store=StateStore(tmp_path / "state.sqlite3"),
                  permission=Permission(allow_all=True))
    agent.plan_mode = True
    assert agent.chat("记住新的约定") == "只做计划"
    assert model.extractor.calls == 0
    assert not agent.state_store.list_memories(agent.project_id)
    assert "Plan mode" in next(m["content"] for m in agent.messages if m["role"] == "tool")
