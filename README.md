<div align="center">

# RecallForge

### 忆码工坊 · 让项目经验留在下一次编码里

**一个拥有项目长期记忆的终端编程 Agent。**<br>
阅读代码、执行任务，记住约定，并在需要时检索复用。

*Code · Remember · Retrieve · Reuse*

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#quick-start)
[![Version](https://img.shields.io/badge/version-0.1.0-14B8A6?style=flat-square)](pyproject.toml)
[![Memory](https://img.shields.io/badge/Memory-SQLite%20%2B%20Qdrant-8B5CF6?style=flat-square)](#memory)
[![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)](#testing)
[![License: MIT](https://img.shields.io/badge/License-MIT-64748B?style=flat-square)](LICENSE)

[快速开始](#quick-start) · [体验记忆](#try-memory) · [运行原理](#memory) · [常用命令](#commands) · [源码地图](#source-map) · [测试验证](#testing)

</div>

<p align="center">
  <img src="assets/recallforge-workflow.svg" width="100%" alt="RecallForge 项目记忆流程：执行任务、保存有来源的记忆、混合检索、跨会话复用">
</p>
<p align="center"><sub>模型选择工具 · SQLite 管理事实 · Qdrant 提供向量检索 · 程序校验每一次提交</sub></p>

---

## 不止完成一次任务，也留下可复用的经验

| 🛠️ 编码协作 | 🧠 项目记忆 | 🔎 检索复用 |
| :--- | :--- | :--- |
| 阅读与编辑文件、运行命令、验证修改 | 新增、补充、更正、撤销与跨轮澄清 | 关键词 + 向量候选、RRF 融合、Top-K |
| 待办管理、子 Agent、MCP 与 hooks | 证据、主体、作用域与修订号校验 | 回查有效状态、预算限制、故障降级 |
| 计划模式、工具权限、文件检查点 | 会话恢复、事务提交、幂等与重试 | Tavily / SerpAPI 搜索与网页读取 |

**你描述目标，模型选择工具。** 记忆查询通过 `memory_search`，维护通过 `memory_update`；不需要手写函数调用，也不依赖某个固定口令。

> **当前版本**：记忆功能已形成写入、维护、索引、召回与恢复的基本闭环。当前以验证和使用为主；工程测试结果与真实模型效果分别说明。

<a id="quick-start"></a>

## ⚡ 快速开始

### 🐳 Docker Compose 一键启动

安装 Docker Desktop 或 Docker Engine 和 Compose **2.24+**，切换到 Linux 容器。在克隆的仓库根目录运行以下命令，无需本机 Python、Conda 或单独安装 Qdrant。

```bash
docker compose run --rm --build recallforge --demo
```

首次构建需要联网下载镜像和依赖。Compose 会启动 Qdrant，等待健康检查通过，再运行 RecallForge。演示使用脚本模型在容器临时目录写入代码并运行 pytest，无需 API Key。演示结束后临时容器自动删除。

**开始真实对话**

1. 首次使用时将 `.env.example` 复制为 `.env`，已有配置请保留。填写下方的聊天 API 地址、密钥和模型名。需要向量检索时再填写三项 `EMBED_*` 配置，未使用的占位值请清空。
2. 默认工作区为仓库的 `examples/`。要处理自己的项目，请在 `.env` 中同时设置独立的 Compose 项目名和已有目录。例如在 Windows 上可使用以下两行。

```dotenv
COMPOSE_PROJECT_NAME=rf-hello-agents
RECALLFORGE_WORKSPACE=E:/hello-agents
```

3. 启动交互终端，看到 `You >>>` 后即可输入任务。使用 `quit` 退出。

```bash
docker compose run --rm --build recallforge
```

工作区以**可读写**方式挂载，修改会同步到宿主机。请只挂载可信项目，并为每个目录固定使用不同的 `COMPOSE_PROJECT_NAME`。项目名决定容器内路径和数据卷，切换目录时复用同一个名字会混用记忆。Linux 上运行用户为 UID 1000，需要有目标目录的写入权限。

| 常用操作 | 命令 |
|---|---|
| 再次启动，复用已构建镜像 | `docker compose run --rm recallforge` |
| 查看会话 | `docker compose run --rm recallforge --list-sessions` |
| 恢复会话 | `docker compose run --rm recallforge -r 会话ID` |
| 查看 Qdrant 健康状态 | `docker compose ps` |
| 停止当前项目并保留数据卷 | `docker compose down` |

Compose 使用内部地址 `http://qdrant:6333`，覆盖宿主机的 Qdrant 地址、密钥和数据目录，不发布数据库端口。SQLite 会话和向量分别保存在 `agent-data`、`qdrant-data` 命名卷。退出终端后 Qdrant 继续运行，切换项目名前可先执行 `docker compose down`。**加上 `-v` 会删除这些数据卷**。原生运行的记忆不会自动迁入容器。

模型服务仍需自行提供。Docker Desktop 访问宿主机 Ollama 时可将聊天地址设置为 `http://host.docker.internal:11434/v1`，并确保服务允许该连接。

### 本机 Python 安装

#### 01 · 安装

在项目根目录执行：

```powershell
conda create -n recallforge python=3.11 -y
conda activate recallforge
python -m pip install -e ".[dev]"
```

需要 **Python 3.10+**。已有虚拟环境可以直接安装；环境名称不必与项目同名。Windows 建议安装 **Git for Windows**，供 Shell 工具使用 Git Bash。

#### 02 · 配置服务

首次配置时复制模板；已有 `.env` 请直接编辑：

```powershell
Copy-Item .env.example .env
```

```dotenv
# 聊天与记忆提取：模型需支持工具调用和结构化 JSON 输出
RECALLFORGE_API_KEY=你的聊天服务密钥
RECALLFORGE_BASE_URL=你的OpenAI兼容服务地址
RECALLFORGE_MODEL=你的模型名称
RECALLFORGE_MEMORY_TIMEOUT=60

# 向量化：独立的 OpenAI 兼容 Embedding 配置
EMBED_MODEL_NAME=你的嵌入模型名称
EMBED_API_KEY=你的Embedding服务密钥
EMBED_BASE_URL=你的OpenAI兼容Embedding服务地址

# 使用已启动的本地或远程 Qdrant
QDRANT_URL=http://localhost:6333
QDRANT_API_KEY=
QDRANT_COLLECTION=recallforge_memory
```

| 使用方式 | 需要配置 |
| :--- | :--- |
| 编码助手 + 本地记忆存储与关键词查询 | 聊天模型 API |
| 完整的混合记忆检索 | 再配置 Embedding 与已启动的 Qdrant |
| 联网搜索 | 再配置 `TAVILY_API_KEY` 或 `SERPAPI_API_KEY` |

记忆服务始终接入 Agent。缺少向量服务时，本地记忆仍可保存，检索可使用关键词降级；这不代表模型提取或本地存储故障也能自动成功。

<details>
<summary><strong>展开：Ollama、模型参数与配置加载</strong></summary>

本地 Ollama 使用已部署且支持工具调用、结构化输出的模型：

```dotenv
RECALLFORGE_API_KEY=ollama
RECALLFORGE_BASE_URL=http://localhost:11434/v1
RECALLFORGE_MODEL=你的本地模型名称
```

也支持 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`DEEPSEEK_API_KEY` 等配置。需要 LiteLLM 时，安装 `python -m pip install -e ".[litellm]"`，设置 `RECALLFORGE_PROVIDER=litellm`。

| 配置项 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `RECALLFORGE_MAX_TOKENS` | `4096` | 聊天输出 token 上限 |
| `RECALLFORGE_MAX_CONTEXT` | `128000` | 上下文预算，按实际模型窗口设置 |
| `RECALLFORGE_TEMPERATURE` | `0` | 聊天采样温度 |
| `RECALLFORGE_MEMORY_TIMEOUT` | `60` | 单次记忆提取请求超时秒数，允许 1–120 |
| `QDRANT_COLLECTION` | `recallforge_memory` | 集合前缀，实际名称附加嵌入版本与维度 |

记忆提取使用聊天模型的连接配置，但发起独立的结构化请求；Embedding 配置独立，不需要 `embed_type`。一次维护可能包含提取、复核与有限重试，因此请求超时并非整轮总耗时上限。

`.env` 从启动目录向父目录查找，不覆盖已有进程环境变量。进入其他项目后，使用该项目可发现的 `.env` 或预先设置的环境变量。本机直接运行 Python 时需自行启动 Qdrant。

联网搜索默认先尝试 Tavily，失败或没有结果时回退 SerpAPI；搜索摘要与网页抓取是不同工具。

</details>

#### 03 · 开始一个任务

```powershell
python -m recallforge
# 安装后也可以使用 recallforge
```

```text
You > 请阅读 pyproject.toml，说明依赖和测试方式，不要修改文件。
You > 请检查这个项目的错误处理，先提出修改方案。
You > 查找 Python asyncio 官方文档，结合来源解释 TaskGroup 的用法。
```

也可以进入另一个项目目录后运行 `recallforge`。工具以启动目录为工作起点，其他位置的文件请提供明确路径。

<details>
<summary><strong>展开：单次任务、恢复会话与权限</strong></summary>

```powershell
recallforge -p "阅读 pyproject.toml 并说明依赖用途"
recallforge --list-sessions
recallforge -r 实际会话ID
```

直接启动创建新会话，`-r` 恢复已有工作快照；跨会话查询项目长期记忆不要求恢复旧聊天。

`memory_search` 属于只读工具；`memory_update` 遵循写入权限。单次模式没有交互式授权，未授权的写入会被拒绝；`--yes` 跳过工具确认。计划模式仍禁止写入。权限和内部文件访问保护不构成操作系统级沙箱。

</details>

<a id="try-memory"></a>

## 🧠 体验一次完整的记忆生命周期

以下是**输入示例，不是固定模型输出**。以工具提交状态和记忆记录为准。

| 阶段 | 输入示例 | 观察重点 |
| :--- | :--- | :--- |
| **新增** | 请记住：我的业余爱好是摄影。 | `memory_update` 返回实际提交结果 |
| **补充** | 再补充一个爱好：骑行，摄影仍然保留。 | 两个独立取值可以共存 |
| **更正** | 把骑行更正为游泳，摄影保留。 | 仅更正目标取值，保留其他有效记忆 |
| **撤销** | 撤销游泳这条爱好，摄影仍然保留。 | 目标记忆失效，不影响摄影 |
| **重启召回** | `quit` 后重新启动，问“我的业余爱好是什么？” | 模型调用 `memory_search` 核对有效记录 |

有歧义时，服务返回 `needs_clarification`，**整批修改暂不生效**。回答澄清问题后，模型携带对应 `pending_id` 继续处理；取消待确认请求不会删除已存在的记忆。

```text
You > /memory list
You > /memory pending
You > /memory history
You > /memory recall-status
```

项目约定也可以同样维护，例如“本项目使用 conda，环境名为 corecoder”。记忆表示用户约定，源码表示当前实现；两者冲突时应说明差异，而不是用文件内容默默覆盖约定。

> **跨会话保存 ≠ 每轮自动检索。** 主模型按语义决定是否查询；系统只提供本地记忆的存在性状态，不在每次请求前强制调用远程服务。`recall-status` 为 `not_requested` 表示尚未查询，不表示记忆库为空。

<a id="memory"></a>

## 记忆是怎样运转的

### 一条工具链，两种存储职责

```mermaid
flowchart LR
    U[用户任务] --> A[主 Agent]
    A --> W["memory_update<br/>提取 · 复核 · 事务"]
    W --> S[(SQLite)]
    S --> I["持久化任务<br/>Embedding / 索引同步"]
    I --> Q[(Qdrant)]
    A --> R["memory_search<br/>混合召回 · Top-K"]
    S -->|关键词 / 有效性回查| R
    Q -->|向量候选| R
    R -->|工具结果| A
```

**SQLite 是事实依据，Qdrant 是可重建的检索索引。** 记忆正文、状态、来源和审计保存在 SQLite；Qdrant 保存向量与定位元数据，不保存正文 `text`。生成向量仍需向 Embedding 服务发送文本。

### 写入：模型提出建议，程序决定能否提交

`memory_update` 由程序绑定本轮已保存的用户消息，模型不能任意指定其他项目、会话或伪造来源正文。提取与复核采用独立提示词，不影响主 Agent 的普通工具权限。

| 维护结果 | 含义 |
| :--- | :--- |
| `ADD` | 保存新的独立事实或可共存取值 |
| `REPLACE` | 用明确的新值替代旧值 |
| `INVALIDATE` | 撤销指定事实 |
| `NOOP` | 信息已存在，不重复保存 |
| `DISCARD` | 丢弃不应保存的内容，例如纯询问 |
| `CLARIFY` | 主体、取值关系或范围不明确，等待确认 |

主体 `subject`、属性 `attribute` 和取值数量 `cardinality` 将“谁的信息”“什么属性”“是否可共存”分开。模型比较语义上的相同与不同，程序不维护针对“摄影”“吃鱼”等个别话题的关键词词典。

记忆变化、审计、提取标记与待确认状态通过事务关联。重复调用返回历史回执；历史回执不保证旧值当前仍有效，当前事实应重新查询。并发修订冲突会拒绝提交，不覆盖较新的变化。

<details>
<summary><strong>展开：自动整理、澄清与重试边界</strong></summary>

- **实时维护**：主模型选择 `memory_update`，没有固定自然语言关键词触发器。
- **自动整理**：主 Agent 的正常回合结束后检查进度；通常累计四轮满足触发条件，一次最多处理一条用户来源及其后续消息。退出、重置或恢复等节点可补处理有界批次，不保证一次清空所有积压。
- **待确认请求**：有未解决请求时暂缓自动提取，避免把“同一件事”等短回复当成孤立事实；索引同步仍可进行。
- **确认恢复**：请求属于原会话，恢复该会话后可以继续；新会话不会自动接管旧请求。请求有效期 7 天，每会话最多 8 个有效待确认请求，每个请求最多保留 8 个来源引用。
- **权限边界**：被拒绝的记忆写入会登记处理标记，自动整理不会绕过本次拒绝。子 Agent 只接入记忆搜索工具，不自动提取或写入。
- **失败恢复**：记录失败阶段和退避时间，下一次允许时再处理；`deferred` 且 `attempted=false` 表示没有再次尝试，不表示服务又失败了一次。
- **索引同步**：持久化上传、删除及代次信息，在有限批次中重试；不是独立常驻后台线程。

</details>

### 查询：按需搜索，返回经过校验的参考

`memory_search` 复用关键词与向量两路候选，去重后通过 **RRF 排名融合**选择 **Top-K**，并回查 SQLite 的有效状态、作用域和版本。默认 `top_k=5`，允许 1–20；返回内容受约 **1500 个估算 token** 的预算约束，可以返回空结果。

查询结果以 **tool 消息**进入工作上下文，不再每轮自动追加重复参考块。它与普通工具结果一样受会话压缩和存储预算管理；记忆工具的结果会从后续自动提取来源中排除，避免反复保存自身输出。

| 层次 | 负责什么 | 主要代码 |
| :--- | :--- | :--- |
| 交互记录 | 真实消息、轮次、顺序与证据状态 | [`messages.py`](recallforge/messages.py) |
| 会话快照 | 恢复工作上下文、待办与计划状态 | [`session.py`](recallforge/session.py) |
| 长期记忆 | 类别、主体、范围、有效状态与来源 | [`memory/models.py`](recallforge/memory/models.py) |
| 检索索引 | 向量同步、候选召回与失败恢复 | [`memory/indexing.py`](recallforge/memory/indexing.py) · [`memory/retrieval.py`](recallforge/memory/retrieval.py) |

记忆分为 `semantic`、`episodic`、`procedural` 三类，支持 `project`、`path`、`session` 三种作用域。只有有效且适用的记忆参与召回；`speaker` 表示当前本地项目的操作者，不等同于其姓名，也不是跨项目的全局身份。

<a id="commands"></a>

## ⌨️ 常用命令

| 想做什么 | 命令 |
| :--- | :--- |
| 查看与控制执行 | `/help` · `/plan` · `/diff` · `/undo` |
| 管理上下文与会话 | `/tokens` · `/compact` · `/reset` · `/save` · `/sessions` |
| 查看记忆与证据 | `/memory list` · `/memory show ID` · `/memory history` |
| 查看待确认请求 | `/memory pending` |
| 手动审核或撤销 | `/memory confirm ID` · `/memory reject ID` · `/memory invalidate ID` |
| 查看提取进度、重试 | `/memory status` · `/memory retry` |
| 查看最近召回 | `/memory recall-status` |
| 查看与维护索引 | `/memory index-status` · `/memory index-sync` · `/memory reindex` |
| 查看存储与扩展 | `/storage` · `/storage clean` · `/mcp` |
| 正常退出 | `quit` |

`/reset` 创建新会话，不清空项目长期记忆。`index-sync` 遵守退避时间，不保证一次完成全部积压；`list` 返回有限记录，已知 ID 可用 `show` 查看。

<details>
<summary><strong>展开：遇到问题先看哪里？</strong></summary>

| 现象 | 先检查 | 如何理解 |
| :--- | :--- | :--- |
| 保存后未能召回 | `list`、`show`、`recall-status` | 区分未保存、未调用搜索和没有相关结果 |
| 返回待确认 | `pending` | 继续回答问题或取消请求，不能宣称已保存 |
| 保存请求失败 | `status` | `model_api`、`local_storage`、`validation` 对应不同阶段 |
| 提示等待重试 | 返回的 `retry_after_seconds` | 不要立即反复调用；需要时用 `retry` 手动处理 |
| 本地保存但索引未同步 | `index-status`、`index-sync` | SQLite 提交成功不因远程同步失败而撤销 |

模型回复不能代替工具提交结果，也不能凭一次模型 API 失败判断 Qdrant 宕机。

</details>

<details>
<summary><strong>展开：存储位置与磁盘预算</strong></summary>

默认使用 `<项目根目录>/.recallforge-data/`：

- `state.sqlite3`：消息、快照、记忆、审计、待确认请求与索引管理记录。
- 同目录还可能包含输入历史、权限记录、检查点和同步锁。

可以显式指定目录：

```dotenv
RECALLFORGE_DATA_DIR=E:/RecallForgeData/my-project
```

更改目录不会自动迁移已有数据。项目根目录取启动位置向上最近的 `.git` 所在目录，非 Git 项目使用启动目录；项目身份基于根目录路径，移动项目会改变身份。

| 容量策略 | 默认值 | 配置项 |
| :--- | :--- | :--- |
| 单消息 | 32 KiB | `RECALLFORGE_MESSAGE_BYTES` |
| 会话快照 | 512 KiB | `RECALLFORGE_SNAPSHOT_BYTES` |
| 单会话 | 8 MiB | `RECALLFORGE_SESSION_BYTES` |
| 总预算 | 200 MiB | `RECALLFORGE_TOTAL_BYTES` |
| 历史保留 | 14 天 | `RECALLFORGE_HISTORY_DAYS` |

这些是应用管理预算，不是整个目录的物理大小硬限制，也不包含 Qdrant 服务自身的数据空间。容量以字节填写，历史保留以天填写。

恢复会话加载已保存的工作快照，可能包含摘要或截断标记；不会展开全部原始历史，也不会自动重放执行结果未知的工具。

</details>

<a id="source-map"></a>

## 🧩 源码地图

```text
recallforge/
├── cli.py / __main__.py       命令行入口与交互
├── agent.py / prompt.py      主 Agent 循环与工具使用规则
├── llm.py / context.py       模型接口、用量与上下文压缩
├── messages.py / session.py  消息记录与恢复快照
├── storage.py / retention.py 项目身份、数据目录与容量策略
├── state_store.py            SQLite 事务、事实维护与审计
├── memory/
│   ├── service.py            记忆工具服务与自动整理调度
│   ├── models.py             记忆与证据模型
│   ├── extraction.py         提取、复核与计划校验
│   ├── prompts.py            内部结构化提取与审核提示词
│   ├── pending_store.py      跨轮澄清、容量与过期管理
│   ├── embeddings.py         OpenAI 兼容文本嵌入
│   ├── vector_store.py       Qdrant 接口
│   ├── index_store.py        索引任务与同步状态
│   ├── indexing.py           上传、删除与失败重试
│   ├── retrieval.py          混合检索与 Top-K
│   ├── commands.py           /memory 管理命令
│   └── access.py / errors.py / result.py
│                             工具访问边界、错误与结果协议
├── tools/memory.py           memory_search / memory_update
├── tools/                   文件、Shell、搜索、待办与子 Agent
└── mcp.py / mcp_http.py      MCP 服务接入
examples/                    可运行示例
tests/                       自动化与可选真实服务测试
evaluation/                  独立记忆问答评估
```

从 [`Agent.chat()`](recallforge/agent.py) 出发，沿两条主线阅读：

- **保存**：`MemoryUpdateTool.execute()` → `MemoryService.update()` → `process()` → `extract()` → `StateStore.commit_extraction()`；索引随后由 `IndexSynchronizer.sync()` 有界同步。
- **查询**：`MemorySearchTool.execute()` → `MemoryService.search()` → `MemoryRetriever.recall()` → `_prepare_recall()` → 工具结果 → 主模型回答。

<a id="testing"></a>

## 🧪 测试与验证

**2026-12-06 本地完整测试：612 passed · 5 skipped · 13 subtests passed。** 这是本地运行快照，不代表实时 CI 状态。

```powershell
python -B -m pytest tests/ -q
```

普通测试使用模拟模型、隔离数据库及本地协议服务器。5 个跳过项为需显式开启的真实服务测试；测试结果证明程序行为，不代表真实模型的语义准确率或检索评测成绩。

| 验证重点 | 对应测试 |
| :--- | :--- |
| 提取协议、证据与事务 | [`test_memory_extraction.py`](tests/test_memory_extraction.py) |
| 工具调用、权限与重启召回 | [`test_memory_restart_fix.py`](tests/test_memory_restart_fix.py) · [`test_memory_tools.py`](tests/test_memory_tools.py) |
| 澄清、取消、过期与并发回滚 | [`test_memory_pending.py`](tests/test_memory_pending.py) |
| 索引恢复、混合召回与预算 | [`test_memory_indexing.py`](tests/test_memory_indexing.py) · [`test_memory_retrieval.py`](tests/test_memory_retrieval.py) · [`test_memory_injection.py`](tests/test_memory_injection.py) |

<details>
<summary><strong>展开：演示与真实服务验证</strong></summary>

**脚本化编码演示**

```powershell
python -m recallforge --demo
python -m examples.multi_agent_demo
python -m examples.plan_hooks_demo
```

演示使用固定模型响应并创建临时工作文件。自动索引仍可能读取运行环境中的配置；建议使用独立实验目录。

**真实 Embedding / Qdrant 接口**

```powershell
python -m examples.memory_demo
```

使用合成文本和独立项目 ID 验证向量写入、搜索、删除，并尝试清理本次向量点，保留集合。需事先配置服务，不等同于完整交互生命周期验证。

**本地 Ollama 记忆维护验收**

```powershell
$env:RECALLFORGE_MEMORY_LIVE="1"
$env:RECALLFORGE_MEMORY_LIVE_MODEL="你的本地模型名称"
python -B -m pytest tests/test_memory_live.py -q
Remove-Item Env:RECALLFORGE_MEMORY_LIVE
```

连接 `http://127.0.0.1:11434/v1`，使用合成输入与临时数据库；测试模型的实际提取和维护行为，不替代向量服务验证。

</details>

<details>
<summary><strong>展开：独立评估</strong></summary>

[`evaluation/`](evaluation/README.md) 提供 LongMemEval 清洗版 S 数据子集、历史回放、对照组与评分脚本。它评估跨会话记忆问答，与 `tests/` 的工程回归测试分开。评估适配器直接调用记忆子系统，不等同于验证主模型能否选对记忆工具。

评估结果应注明模型、数据子集、代码版本和运行配置；当前 README 不声明相对原项目的效果提升，也不将单元测试通过率当作记忆准确率。数据准备和运行方式见该目录说明。

</details>

## 当前边界

- 面向单机、单操作者的项目协作，不是多用户身份与权限平台。
- 工具选择、事实提取及同义判断仍依赖模型，可能遗漏查询或需要澄清。
- 同步与重试按有限批次执行；远程服务延迟会影响交互，尚未改为独立后台调度。
- 候选检索与上下文均有预算上限，没有独立重排模型或图数据库链路。
- 记忆不能改变系统规则、计划模式或权限，也不能代替检查当前代码。

---

## 致谢与许可

本项目基于 [CoreCoder](https://github.com/he-yufeng/CoreCoder) 二次开发，沿用基础 Agent 循环、模型与工具接口、权限、子 Agent 和 MCP 等能力。

二次开发重点是 **SQLite 会话治理、工具驱动的长期记忆、证据与生命周期维护、Qdrant 索引同步、混合检索、故障恢复与回归测试**，并扩展联网搜索能力。

采用 [MIT License](LICENSE)，保留上游版权声明。

<div align="center">

<sub>RecallForge · 把这一次的项目经验，带进下一次任务。</sub>

[返回顶部 ↑](#recallforge)

</div>
