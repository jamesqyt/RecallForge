"""提取触发、作用域、证据、事务与幂等测试，不调用外部服务。"""
import json

import pytest

from recallforge.llm import LLMResponse
from recallforge.memory.models import Memory
from recallforge.memory.service import MemoryService
from recallforge.messages import MessageRecord
from recallforge.session import SessionState
from recallforge.state_store import StateStore





class Extractor:
    def __init__(self, answers):
        self.answers = iter(answers)
        self.calls = 0

    def extract_memory(self, messages):
        self.calls += 1
        answer = next(self.answers)
        data = json.loads(messages[-1]["content"])
        if callable(answer):
            answer = answer(data)
        return LLMResponse(content=json.dumps(answer, ensure_ascii=False))


def setup(tmp_path, text="以后统一使用 venv", turns=1):
    store = StateStore(tmp_path / "state.sqlite3")
    state = SessionState("s", "p", "m")
    records = []
    for i in range(turns):
        message = {"role": "user", "content": text}
        record = MessageRecord.create(message, "s", str(i), i + 1, 32768)
        records.append(record)
        state.working_messages.append(message)
    state.snapshot_sequence = turns
    store.save_session(state, records)
    return store, records


def proposal(record, **changes):
    return {"kind": "semantic", "content": record.message["content"], "scope": "project",
            "scope_value": None, "subject": "project", "attribute": "environment_manager",
            "cardinality": "single", "assertion": "asserted", "topic": "环境",
            "sources": [{"message_id": record.id, "excerpt": record.message["content"]}], **changes}


def test_not_every_round_extracts(tmp_path):
    store, _ = setup(tmp_path, text="找文档", turns=3)
    llm = Extractor([])
    MemoryService(store, llm).process("p", "s")
    assert llm.calls == 0


@pytest.mark.parametrize("change", [
    {"status": "active"},
    {"sources": [{"message_id": "fake", "excerpt": "假的"}]},
])
def test_bad_candidate_does_not_advance(tmp_path, change):
    store, records = setup(tmp_path)
    service = MemoryService(store, Extractor([{"intent": "memory", "items": [proposal(records[0], **change)]}] * 2))
    service.process("p", "s", force=True)
    assert service.last_error
    assert store.extraction_progress("p", "s")[0] == 0
    assert store.list_memories("p") == []


def test_candidate_replacement_does_not_expire_old(tmp_path):
    store, _ = setup(tmp_path)
    old = Memory("p", "semantic", "旧约定", status="active", key="policy")
    store.save_memory(old)
    store.save_memory(Memory("p", "semantic", "待确认", supersedes=old.id, key="policy"))
    assert store.load_memory("p", old.id).status == "active"


def test_late_conflict_rolls_back_whole_batch(tmp_path):
    store, records = setup(tmp_path)
    old = Memory("p", "semantic", "旧约定", status="active", key="policy")
    store.save_memory(old)
    fresh = Memory("p", "semantic", "新信息")
    stale = Memory.from_dict(old.to_dict())
    old.revision += 1
    store.save_memory(old)
    with pytest.raises(ValueError):
        store.commit_extraction("p", "s", "cursor", 1, 0,
                                [("ADD", fresh, None), ("INVALIDATE", fresh, stale)])
    assert store.load_memory("p", fresh.id) is None
    assert store.extraction_progress("p", "s")[0] == 0


def test_extraction_request_is_bounded_and_accounted():
    from unittest.mock import Mock
    from recallforge.llm import LLM
    llm = LLM("test", "unused")
    client = Mock()
    llm.client = client
    response = client.with_options.return_value.chat.completions.create.return_value
    response.usage.prompt_tokens = 10
    response.usage.completion_tokens = 3
    response.choices = [Mock()]
    response.choices[0].message.content = "[]"
    assert llm.extract_memory([]).content == "[]"
    assert llm.total_prompt_tokens == 10 and llm.total_completion_tokens == 3
    params = client.with_options.return_value.chat.completions.create.call_args.kwargs
    assert params["timeout"] == 60 and not params["stream"] and "tools" not in params


def test_large_record_progress_survives_restart(tmp_path):
    store, _ = setup(tmp_path, text="汉" * 10000)
    for _ in range(3):
        service = MemoryService(store, Extractor([{"intent": "conversation", "items": []}] * 2))
        service.process("p", "s", force=True)
        assert service.last_error is None
    assert store.extraction_progress("p", "s")[0] == 1
    events = store.memory_events("p")
    assert any(e.get("note") == "长记录全部分片处理完成" for e in events)
    assert len(events) >= 6


def test_failure_backoff_survives_restart_and_manual_retry(tmp_path):
    store, _ = setup(tmp_path)
    failed = MemoryService(store, Extractor([]))
    failed.process("p", "s", force=True)
    assert store.extraction_failure("p", "s")["attempts"] == 1
    model = Extractor([{"intent": "conversation", "items": []}])
    service = MemoryService(store, model)
    service.process("p", "s", force=True)
    assert model.calls == 0
    service.process("p", "s", force=True, retry=True)
    assert model.calls == 1 and store.extraction_failure("p", "s") is None


def test_manual_review_is_project_scoped_and_audited(tmp_path):
    store, _ = setup(tmp_path)
    candidate = Memory("p", "semantic", "使用 venv", key="python.environment_manager")
    store.save_memory(candidate)
    with pytest.raises(ValueError):
        store.review_memory("foreign", candidate.id, "confirm")
    store.review_memory("p", candidate.id, "confirm")
    assert store.load_memory("p", candidate.id).verification == "user_confirmed"
    store.review_memory("p", candidate.id, "invalidate")
    assert len(store.memory_events("p")) == 2
    assert store.memory_events("p")[0]["before"]["status"] == "active"


def test_manual_confirm_rejects_existing_same_key(tmp_path):
    store, _ = setup(tmp_path)
    store.save_memory(Memory("p", "semantic", "conda", key="python.environment_manager", status="active"))
    candidate = Memory("p", "semantic", "venv", key="python.environment_manager")
    store.save_memory(candidate)
    with pytest.raises(ValueError, match="有效约定"):
        store.review_memory("p", candidate.id, "confirm")
    assert store.load_memory("p", candidate.id).status == "candidate"


def test_commit_rechecks_concurrent_add(tmp_path):
    store, records = setup(tmp_path)
    existing = Memory("p", "semantic", "conda", key="python.environment_manager", status="active")
    incoming = Memory("p", "semantic", "venv", key="python.environment_manager", status="active")
    store.save_memory(existing)
    store.commit_extraction("p", "s", "cursor", 1, 0, [("ADD", incoming, None)])
    assert store.load_memory("p", incoming.id).status == "candidate"


def test_missing_tail_is_audited_not_retried_forever(tmp_path):
    store, _ = setup(tmp_path)
    state = store.load_session("p", "s")
    state.snapshot_sequence = 2
    state.history_incomplete = True
    store.save_session(state)
    service = MemoryService(store, Extractor([{"intent": "conversation", "items": []}]))
    service.process("p", "s", force=True)
    service.process("p", "s", force=True)
    assert store.extraction_progress("p", "s")[0] == 2
    assert "缺失" in store.memory_events("p")[0]["note"]


@pytest.mark.parametrize("wrong", [{"key": "testing.command"}, {"scope": "path", "scope_value": "legacy"}])
def test_public_write_and_review_reject_bad_replacement(tmp_path, wrong):
    store, _ = setup(tmp_path)
    old = Memory("p", "semantic", "conda", status="active", key="python.environment_manager")
    store.save_memory(old)
    candidate = Memory("p", "semantic", "venv", key="python.environment_manager", supersedes=old.id)
    store.save_memory(candidate)
    invalid = {**candidate.to_dict(), **wrong}
    invalid["revision"] += 1
    with pytest.raises(ValueError, match="同一作用域"):
        store.save_memory(Memory.from_dict(invalid))
    # 模拟旧版本遗留的不合法替代指针，确认入口也必须拒绝。
    with store._connection() as c, c:
        c.execute("UPDATE memories SET data=? WHERE id=?", (json.dumps(invalid), candidate.id))
    with pytest.raises(ValueError, match="同一作用域"):
        store.review_memory("p", candidate.id, "confirm")
    assert store.load_memory("p", old.id).status == "active"
    assert store.load_memory("p", candidate.id).status == "candidate"


@pytest.mark.parametrize("action", ["REPLACE", "INVALIDATE"])
def test_older_evidence_cannot_override_newer_immediate_memory(tmp_path, action):
    from recallforge.memory.models import MemorySource
    store, records = setup(tmp_path, text="以后统一使用 conda", turns=2)
    newer = Memory("p", "semantic", "以后统一使用 venv", status="active", key="python.environment_manager",
                   sources=[MemorySource("s", records[1].id, records[1].message["content"])])
    store.save_memory(newer)
    incoming = Memory("p", "semantic", records[0].message["content"], status="active", key=newer.key,
                      sources=[MemorySource("s", records[0].id, records[0].message["content"])])
    if action == "REPLACE":
        incoming.supersedes = newer.id
    store.commit_extraction("p", "s", "cursor", 1, 0, [(action, incoming, newer)])
    assert store.load_memory("p", newer.id).status == "active"
    assert store.load_memory("p", incoming.id).status == "candidate"
    assert store.extraction_progress("p", "s")[0] == 1


def test_evidence_time_survives_source_cleanup(tmp_path):
    from recallforge.memory.models import MemorySource
    store, records = setup(tmp_path)
    memory = Memory("p", "semantic", "约定", key="policy", status="active",
                    sources=[MemorySource("s", records[0].id, records[0].message["content"])])
    store.save_memory(memory)
    timestamp = store.load_memory("p", memory.id).evidence_at
    assert timestamp == records[0].created_at
    with store._connection() as c, c:
        store._expire_session(c, "p", "s")
    loaded = store.load_memory("p", memory.id)
    assert loaded.evidence_at == timestamp and loaded.sources[0].availability == "expired"


def response(items, intent="memory"):
    return {"intent": intent, "items": items}


def decision(action="ADD", target_id=None, **changes):
    return {"index": 0, "action": action, "supported": True,
            "same_attribute": target_id is not None, "value_relation": "different",
            "scope": "project", "scope_value": None, "target_id": target_id, **changes}


def test_immediate_then_batch_is_idempotent(tmp_path):
    store, records = setup(tmp_path)
    model = Extractor([response([proposal(records[0])]), {"items": [decision()]}])
    service = MemoryService(store, model)
    first = service.update("p", "s", 1)
    assert first["status"] == "committed"
    assert store.list_memories("p")[0].status == "active"
    assert service.update("p", "s", 1)["historical"]
    service.process("p", "s", force=True)
    assert model.calls == 2
    assert store.extraction_progress("p", "s")[0] == 1


def test_four_rounds_empty_results_advance(tmp_path):
    store, _ = setup(tmp_path, text="找文档", turns=4)
    model = Extractor([response([], "recall")] * 4)
    service = MemoryService(store, model)
    service.process("p", "s")
    assert service.last_error is None
    assert store.extraction_progress("p", "s")[0] == 1
    # 每次处理一条用户来源，剩余不足四轮时由显式收尾继续推进。
    for _ in range(3):
        service.process("p", "s", force=True)
    assert store.extraction_progress("p", "s")[0] == 4
    assert not store.list_memories("p")


@pytest.mark.parametrize("action", ["REPLACE", "INVALIDATE", "NOOP"])
def test_explicit_change_uses_snapshot_revision(tmp_path, action):
    text = {"REPLACE": "改用 venv", "INVALIDATE": "撤销使用 conda 的约定", "NOOP": "使用 conda"}[action]
    store, records = setup(tmp_path, text=text)
    old = Memory("p", "semantic", "使用 conda", subject="project", attribute="environment_manager",
                 key='["project","environment_manager"]', status="active",
                 updated_at="2020-01-01T00:00:00+00:00")
    store.save_memory(old)
    def review(data):
        return {"items": [decision(action, data["existing"][0]["id"],
                         value_relation="different" if action == "REPLACE" else "equivalent")]}
    model = Extractor([response([proposal(records[0])]), review])
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == ("unchanged" if action == "NOOP" else "committed"), result
    assert store.load_memory("p", old.id).status == {
        "REPLACE": "superseded", "INVALIDATE": "invalid", "NOOP": "active"}[action]


@pytest.mark.parametrize("scope,value", [("session", "invented-session"), ("path", "legacy/")])
def test_final_scope_is_reviewed_and_session_bound(tmp_path, scope, value):
    store, records = setup(tmp_path)
    model = Extractor([response([proposal(records[0])]),
                       {"items": [decision(scope=scope, scope_value=value)]}])
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == "committed", result
    memory = store.list_memories("p")[0]
    assert (memory.scope, memory.scope_value) == (scope, "s" if scope == "session" else "legacy")


@pytest.mark.parametrize("text", ["是否统一使用 conda？", "假设使用 conda", "不要保存这个信息"])
def test_review_discard_does_not_save_queries_or_hypotheses(tmp_path, text):
    # 模型判定由固定响应提供；这里验证 DISCARD 的执行，不宣称测得模型语义准确率。
    store, records = setup(tmp_path, text=text)
    model = Extractor([response([proposal(records[0])]),
                       {"items": [decision("DISCARD", supported=False)]}])
    service = MemoryService(store, model)
    result = service.update("p", "s", 1)
    assert result["status"] == "unchanged", result
    assert not store.list_memories("p")
    assert service.update("p", "s", 1)["replayed"]


def test_unknown_subject_creates_pending_not_candidate(tmp_path):
    store, records = setup(tmp_path)
    model = Extractor([response([proposal(records[0], subject="unknown")]),
                       {"items": [decision("CLARIFY", supported=False, question="这是谁的约定？")]}])
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == "needs_clarification", result
    assert not store.list_memories("p")
    assert store.pending_requests("p", "s")[0]["questions"] == ["这是谁的约定？"]


def test_bad_review_retries_without_extracting_again(tmp_path):
    store, records = setup(tmp_path)
    invalid = decision()
    invalid["relation"] = invalid.pop("value_relation")
    model = Extractor([response([proposal(records[0])]), {"items": [invalid]}, {"items": [decision()]}])
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == "committed", result
    assert model.calls == 3


def test_conflicting_single_values_require_clarification(tmp_path):
    store, records = setup(tmp_path, text="使用 conda，同时使用 venv")
    model = Extractor([response([proposal(records[0], content="conda"), proposal(records[0], content="venv")]),
                       {"items": [decision(), decision(index=1)]}])
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == "needs_clarification", result
    assert not store.list_memories("p")


def test_short_evidence_is_bound_to_full_user_message(tmp_path):
    store, records = setup(tmp_path, text="不要使用 conda，改用 venv")
    model = Extractor([response([proposal(records[0], content="使用 venv",
                       sources=[{"message_id": "m0", "excerpt": "错误复述"}])]),
                       {"items": [decision()]}])
    result = MemoryService(store, model).update("p", "s", 1)
    assert result["status"] == "committed", result
    assert store.list_memories("p")[0].sources[0].excerpt == records[0].message["content"]
