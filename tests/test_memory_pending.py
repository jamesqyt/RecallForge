"""待确认维护的事务、恢复与容量边界；模型使用固定协议响应。"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from recallforge.agent import Agent
from recallforge.llm import LLMResponse, ToolCall
from recallforge.memory.models import Memory, MemorySource
from recallforge.memory.service import MemoryService
from recallforge.messages import MessageRecord
from recallforge.permissions import Permission
from recallforge.session import SessionState
from recallforge.state_store import StateStore



class Model:
    def __init__(self, replies=()):
        self.replies = list(replies)
        self.calls = 0

    def extract_memory(self, messages):
        self.calls += 1
        if not self.replies:
            raise AssertionError('出现未预期的模型请求')
        reply = self.replies.pop(0)
        data = json.loads(messages[-1]['content'])
        return LLMResponse(content=json.dumps(reply(data) if callable(reply) else reply, ensure_ascii=False))


def add_user(store, state, text):
    r = MessageRecord.create({'role': 'user', 'content': text}, state.session_id, 'turn' + str(state.snapshot_sequence), state.snapshot_sequence + 1, 32768)
    state.snapshot_sequence = r.sequence
    state.working_messages.append(r.message)
    store.save_session(state, [r])
    return r


def setup(root):
    store = StateStore(Path(root) / 'state.sqlite3')
    state = SessionState('s', 'p', 'fake')
    memories = []
    for value in ['摄影', '骑行']:
        r = add_user(store, state, '我喜欢' + value)
        m = Memory('p', 'semantic', value, status='active', verification='user_confirmed', subject='speaker', attribute='hobby', cardinality='multiple', key='["speaker","hobby"]', sources=[MemorySource('s', r.id, r.message['content'])])
        store.save_memory(m)
        memories.append(m)
    return (store, state, memories)


def item(value):
    return dict(kind='semantic', content=value, subject='speaker', attribute='hobby', cardinality='multiple', assertion='asserted', scope='project', scope_value=None, topic=None, sources=[dict(message_id='m0')])


def extracted(resolution=None):
    out = dict(intent='memory', items=[item('骑行'), item('拍照')])
    if resolution:
        out['resolution'] = resolution
    return out


def review(data, clarify=False):
    targets = {m['content']: m['id'] for m in data['existing']}

    def decision(i, action, value):
        return dict(index=i, action=action, supported=True, same_attribute=True, value_relation='equivalent', scope='project', scope_value=None, target_id=targets[value])
    a = decision(0, 'INVALIDATE', '骑行')
    b = decision(1, 'CLARIFY' if clarify else 'NOOP', '摄影')
    if clarify:
        b['question'] = '拍照与已有摄影是否为同一爱好？'
    return dict(items=[a, b])


def service(store, model):
    s = MemoryService(store, model)
    s.index.sync = lambda *a: None
    return s


def pending(store, state):
    r = add_user(store, state, '撤销骑行，同时我还喜欢拍照')
    model = Model([extracted(), lambda d: review(d, True)])
    s = service(store, model)
    result = s.update('p', 's', r.sequence)
    assert result['status'] == 'needs_clarification', result
    assert all((m.status == 'active' for m in store.list_memories('p')))
    calls = model.calls
    s.process('p', 's', force=True)
    assert model.calls == calls
    assert s.update('p', 's', r.sequence)['replayed'] and model.calls == calls
    return result['pending']['id']


def test_resolution_and_replay(tmp_path):
    root = tmp_path
    (store, state, memories) = setup(root)
    pid = pending(store, state)
    r = add_user(store, state, '同一件事')
    model = Model([extracted('continue'), review])
    s = service(store, model)
    result = s.update('p', 's', r.sequence, pid)
    assert result['status'] == 'committed', result
    assert [o['action'] for o in result['operations']] == ['INVALIDATE', 'NOOP']
    assert store.load_memory('p', memories[0].id).status == 'active'
    assert store.load_memory('p', memories[1].id).status == 'invalid'
    assert len(store.list_memories('p')) == 2 and (not store.pending_requests('p', 's'))
    assert s.update('p', 's', r.sequence, pid)['replayed'] and model.calls == 2
    with store._connection() as c:
        assert c.execute('select count(*) from index_changes').fetchone()[0] >= 2


@pytest.mark.parametrize('mode', ['cancel', 'expired', 'cross_session', 'uncertain', 'stale'])

def test_pending_boundaries(tmp_path, mode):
    root = tmp_path
    (store, state, memories) = setup(root)
    pid = pending(store, state)
    if mode == 'cross_session':
        state = SessionState('other', 'p', 'fake')
    r = add_user(store, state, '取消整个请求' if mode == 'cancel' else '同一件事')
    if mode == 'expired':
        with store._connection() as c, c:
            c.execute('update memory_pending set expires=?', ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),))
    if mode in {'cancel', 'uncertain'}:
        model = Model([dict(intent='memory', resolution=mode, items=[])])
    elif mode == 'stale':

        def mutate(data):
            m = store.load_memory('p', memories[0].id)
            m.revision += 1
            store.save_memory(m)
            return review(data)
        model = Model([extracted('continue'), mutate])
    else:
        model = Model()
    s = service(store, model)
    result = s.update('p', state.session_id, r.sequence, pid)
    if mode == 'cancel':
        assert result['status'] == 'cancelled', result
        assert not store.pending_requests('p', 's')
    elif mode == 'uncertain':
        assert result['status'] == 'needs_clarification' and result['pending']['revision'] == 2, result
    else:
        assert result['status'] == 'failed', result
        assert result['error']['code'] == {'expired': 'pending_expired', 'cross_session': 'invalid_pending', 'stale': 'stale_revision'}[mode], result
    assert store.load_memory('p', memories[1].id).status == 'active', mode
    if mode in {'expired', 'cross_session'}:
        assert model.calls == 0


def test_direct_multi_operation(tmp_path):
    root = tmp_path
    (store, state, memories) = setup(root)
    r = add_user(store, state, '撤销骑行，同时我还喜欢拍照')
    model = Model([extracted(), review])
    s = service(store, model)
    result = s.update('p', 's', r.sequence)
    assert result['status'] == 'committed', result
    assert store.load_memory('p', memories[1].id).status == 'invalid'
    assert len(store.list_memories('p')) == 2


class ChatModel(Model):
    model = 'scripted'

    def __init__(self, replies, continuation=False):
        super().__init__(replies)
        self.turn = 0
        self.continuation = continuation

    def chat(self, messages, **kwargs):
        self.turn += 1
        if self.turn == 1:
            args = {}
            if self.continuation:
                reference = next((m['content'] for m in messages if m.get('content', '').startswith('[待处理记忆请求]')))
                args['pending_id'] = json.loads(reference.split('\n', 1)[1])[0]['id']
            return LLMResponse(tool_calls=[ToolCall('call' + str(self.continuation), 'memory_update', args)])
        payload = json.loads(next((m['content'] for m in reversed(messages) if m['role'] == 'tool')))
        assert payload['status'] == ('committed' if self.continuation else 'needs_clarification'), payload
        return LLMResponse(content='已执行' if self.continuation else '是否同一件事？')


def test_agent_restore(tmp_path):
    root = tmp_path
    store = StateStore(Path(root) / 'state.sqlite3')
    a = Agent(ChatModel([extracted(), lambda d: review(d, True)]), tools=[], state_store=store, permission=Permission(allow_all=True))
    a.memory.index.sync = lambda *args: None
    for value in ['摄影', '骑行']:
        a._record_message({'role': 'user', 'content': '我喜欢' + value})
        record = store.messages(a.project_id, a.session_id, after=a._sequence - 1, limit=1)[0]
        store.save_memory(Memory(a.project_id, 'semantic', value, status='active', verification='user_confirmed', subject='speaker', attribute='hobby', cardinality='multiple', key='["speaker","hobby"]', sources=[MemorySource(a.session_id, record.id, record.message['content'])]))
    assert a.chat('撤销骑行，同时喜欢拍照') == '是否同一件事？'
    state = store.load_session(a.project_id, a.session_id)
    b = Agent(ChatModel([extracted('continue'), review], True), tools=[], state_store=store, permission=Permission(allow_all=True))
    b.memory.index.sync = lambda *args: None
    b.restore(state)
    assert b.chat('同一件事') == '已执行'
    assert [(m.content, m.status) for m in store.list_memories(b.project_id) if m.status == 'active'] == [('摄影', 'active')]


def test_schema_migration(tmp_path):
    root = tmp_path
    (store, state, memories) = setup(root)
    with store._connection() as c, c:
        c.execute('DROP TABLE memory_pending')
        c.execute('PRAGMA user_version=5')
    store = StateStore(store.path)
    assert len(store.list_memories('p')) == 2
    with store._connection() as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == 6
        assert c.execute('SELECT count(*) FROM memory_pending').fetchone()[0] == 0


def test_bounded_history(tmp_path):
    root = tmp_path
    (store, state, memories) = setup(root)
    pid = pending(store, state)
    for i in range(7):
        r = add_user(store, state, '仍需确认' + str(i))
        result = service(store, Model([dict(intent='memory', resolution='uncertain', items=[])])).update('p', 's', r.sequence, pid)
        assert result['status'] == 'needs_clarification', result
    assert len(store.load_pending('p', 's', pid)['source_ids']) == 8
    r = add_user(store, state, '取消整个请求')
    result = service(store, Model([dict(intent='memory', resolution='cancel', items=[])])).update('p', 's', r.sequence, pid)
    assert result['status'] == 'cancelled', result
    assert not store.pending_requests('p', 's')
