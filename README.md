# Agent Long Memory

> 面向所有 AI Agent 的通用、本地优先长期记忆、MCP Server、多端同步与自我改进系统。
>
> Universal, local-first SQLite + FTS5 trigram long-term memory, zero-dependency MCP Server, multi-node sync, and self-improvement system for **any AI coding agent** — **Antigravity**, **Codex**, **Claude Code**, **Gemini CLI**, **Cursor**, **Windsurf**, **Hermes**, and custom bots.

*(Originated from [hermes-self-improvement](https://github.com/lysncom/hermes-self-improvement), redesigned to be completely agent-agnostic and dependency-minimal.)*

---

## 核心特性 / Highlights

- **通用跨 Agent 架构（Agent-Agnostic）**：不再绑定单一 Agent；通过 `--source` 区分不同 Agent（`antigravity` / `codex` / `claude` / `gemini` / `cursor` / `hermes` 等），共享同一份结构化长期记忆库。
- **开箱即用 MCP Server（`mcp_server.py`）**：纯 Python 标准库 stdio MCP Server，暴露 `memory_search`、`memory_remember`、`memory_stats`、`memory_recent`、`memory_archive` 5 个工具，一行配置即可接入 Claude Code、Codex、Cursor、Windsurf、Antigravity、Gemini CLI。
- **零外部依赖内核 + 中文 FTS5 Trigram**：核心记忆库基于 Python 3.10+ 标准库 `sqlite3` + **FTS5 trigram 全文检索** + 空格多词 `AND` 混合召回；可选安装 `numpy` + `fastembed` 开启 `--semantic` 向量检索。
- **三层生命周期与同步安全归档**：支持 `hot` / `warm` / `cold` 冷热分级、统一 SHA-256 内容哈希去重，以及适配多端同步的**软归档（`archived=1`）**机制（避免硬删除引发同步回弹或孤立图谱引用）。
- **保守式多节点同步（`sync/`）**：基于 SQLite 快照与 `BEGIN IMMEDIATE` 事务合并，支持桌面端 / NAS / 服务器 / 容器间跨机同步，保留各端自增 ID 与历史记录，自动校验 FTS5 与 `PRAGMA quick_check`。
- **即插即用 Agent Skills（`skills/`）**：
  - `skills/long-term-memory/`：标准 Skill 模板与无依赖轻量读写脚本。
  - `skills/agent-review/`：基于 LLM 语义理解的对话自检与技能持续改进工作流（替代正则匹配误报）。
- **隐私优先（Privacy-First）**：数据完全保存在本地 SQLite；内置常见 API Key / Bearer Token / Password 自动脱敏过滤；`.gitignore` 严格屏蔽 `.db`、`.env`、密钥与节点配置。

---

## 目录结构 / Repository Structure

```text
agent-long-memory/
├── long_memory/                  # 核心 Python 包（SQLite + FTS5 trigram + 图谱 + 场景聚合 + 生命周期）
│   ├── db.py                     # 数据库连接与 Schema（支持 AGENT_MEMORY_DB / --db）
│   ├── core.py                   # remember / search / update / archive / import
│   ├── cli.py                    # CLI 入口 (agent-memory / python -m long_memory)
│   ├── embedding.py              # 可选向量语义检索 (numpy + fastembed)
│   ├── graph.py                  # 记忆关联图谱
│   ├── scenario.py               # L2 场景聚类
│   ├── cross_link.py             # 跨场景关联
│   ├── timeline.py               # 事件时间线
│   ├── narrative.py              # 叙事整合
│   ├── maintenance.py            # 冷热衰减、软归档去重、整合
│   ├── extraction.py             # 结构化记忆提取
│   ├── persona.py                # 用户画像 Markdown 生成
│   └── DIAGNOSTIC.md             # 跨平台自检手册
├── mcp_server.py                 # 零依赖 stdio MCP Server (agent-memory-mcp)
├── sync/                         # 多端保守式 SQLite 同步模块
│   ├── memory_sync_core.py       # 快照导出、LWW 合并、图谱 ID 重映射与完整性校验
│   ├── memory_sync_agent.py      # stdin/stdout JSON 同步端点（--db / --config）
│   ├── nodes.example.json        # 多节点路径配置模板
│   └── README.md                 # 同步架构与部署说明
├── skills/                       # 可直接安装的通用 Agent Skills
│   ├── long-term-memory/         # 通用长期记忆读写 Skill + 独立轻量脚本
│   └── agent-review/             # LLM 驱动的 Agent 自检与修复 Skill
├── tests/                        # 单元测试 (unittest)
├── pyproject.toml
├── requirements.txt
└── LICENSE
```

---

## 快速开始 / Quick Start

### 1. 安装（可选，或直接免安装运行）

```bash
git clone https://github.com/lysncom/agent-long-memory.git
cd agent-long-memory

# 可选：以可编辑模式安装 CLI（agent-memory）与 MCP Server（agent-memory-mcp）
pip install -e .
```

### 2. 初始化数据库

默认路径为 `~/.agent-memory/long_memory.db`，可通过环境变量 `AGENT_MEMORY_DB` 或 `--db` 参数覆盖：

```bash
python -m long_memory init
# 或安装后使用：agent-memory init
```

### 3. 写入、检索与软归档记忆

```bash
# 写入记忆（支持指定来源 Agent、分类、重要度、标签）
python -m long_memory remember config "SSH端口配置策略" "生产节点统一使用非标端口并禁用密码登录" \
  --source codex --importance 5 --tags "ssh,security"

# 多词混合检索（支持 FTS5 trigram + 空格多词 AND，默认仅检索未归档活跃记忆）
python -m long_memory search "SSH 端口" --limit 8

# 同步安全软归档（推荐替代硬 delete）
python -m long_memory archive 1

# 查看统计与维护
python -m long_memory stats
python -m long_memory decay --dry-run
```

### 4. 一行配置接入 MCP（Claude Code / Cursor / Codex / Antigravity / Gemini CLI）

在你的 MCP 客户端配置文件中加入：

```json
{
  "mcpServers": {
    "agent-long-memory": {
      "command": "python",
      "args": ["/path/to/agent-long-memory/mcp_server.py"],
      "env": {
        "AGENT_MEMORY_DB": "/path/to/long_memory.db",
        "AGENT_SOURCE": "claude"
      }
    }
  }
}
```

### 5. 或以 Agent Skill 方式接入

将 `skills/long-term-memory` 复制到你所用 Agent 的技能目录即可（例如 `~/.codex/skills/`、`~/.gemini/config/skills/`、`~/.claude/skills/` 等）：

```bash
python skills/long-term-memory/scripts/remember_memory.py "fix_timeout_20261201" "增加连接池超时配置" --classification error --source antigravity
python skills/long-term-memory/scripts/query_memory.py "超时" -n 5
```

### 6. 开启可选语义向量检索

核心功能（含 MCP Server 与多节点同步）无需任何第三方包；如需 `--semantic` 向量搜索：

```bash
pip install -e ".[vector]"
python -m long_memory search "网络连接异常" --semantic
```

---

## 测试 / Running Tests

```bash
python -m unittest discover -s tests -v
```

---

## 多端同步 / Multi-Node Sync

如果你的多个设备（例如主力开发机 + NAS + 远程服务器）各自运行着不同的 AI Agent，可使用 [`sync/`](sync/README.md) 中的保守式快照合并工具：

- 各端保留独立自增 ID，通过 `(content_hash, topic, content)` 识别同一条记忆；
- 使用 `archived = 1` + 更新时间戳实现跨节点同步安全的归档与去重；
- 每次合并后自动校验 FTS5 与 `PRAGMA quick_check`，确保零损坏。

---

## 隐私与安全声明 / Privacy Notice

- 本仓库**不包含**任何个人记忆数据、真实 IP/域名、私钥、凭据或 `.db` 数据库文件。
- 内置正则脱敏过滤会在写入时自动替换常见的 API Key / Token / Password 模式。
- 如需同步到远程节点，请通过 `nodes.json`（已在 `.gitignore` 中忽略）或环境变量传入本地路径。

## License

MIT
