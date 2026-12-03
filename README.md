# Agent Long Memory

> 面向所有 AI Agent 的通用、本地优先长期记忆、多端同步与自我改进系统。
>
> Universal, local-first SQLite + FTS5 long-term memory, multi-node sync, and self-improvement system for **any AI coding agent** — **Antigravity**, **Codex**, **Claude Code**, **Gemini CLI**, **Hermes**, **Cursor**, **OpenClaw**, and custom bots.

*(Originated from [hermes-self-improvement](https://github.com/lysncom/hermes-self-improvement), redesigned to be completely agent-agnostic and dependency-minimal.)*

---

## 核心特性 / Highlights

- **通用跨 Agent 架构（Agent-Agnostic）**：不再绑定单一 Agent；通过 `--source` 区分不同 Agent（`antigravity` / `codex` / `claude` / `gemini` / `hermes` 等），共享同一份结构化长期记忆库。
- **零外部依赖内核**：核心记忆库基于 Python 3.10+ 标准库 `sqlite3` + **FTS5 全文检索** + `LIKE` 混合召回；可选安装 `numpy` + `fastembed` 开启向量语义检索。
- **三层生命周期与同步安全归档**：支持 `hot` / `warm` / `cold` 冷热分级、内容哈希去重（防重复写入），以及适配多端同步的**软归档（`archived=1`）**机制（避免硬删除引发同步回弹或孤立图谱引用）。
- **保守式多节点同步（`sync/`）**：基于 SQLite 快照与 `BEGIN IMMEDIATE` 事务合并，支持桌面端 / NAS / 服务器 / 容器间跨机同步，保留各端自增 ID 与历史记录，自动校验 FTS5 与 `PRAGMA quick_check`。
- **即插即用 Agent Skills（`skills/`）**：
  - `skills/long-term-memory/`：可直接放进 Antigravity / Codex / Claude Code / Gemini CLI / Hermes 的标准 Skill 与无依赖读写脚本。
  - `skills/agent-review/`：基于 LLM 语义理解的对话自检与技能持续改进工作流（替代正则匹配误报）。
- **隐私优先（Privacy-First）**：数据完全保存在本地 SQLite；内置凭据/密钥脱敏过滤；`.gitignore` 严格屏蔽 `.db`、`.env`、密钥与节点配置。

---

## 目录结构 / Repository Structure

```text
agent-long-memory/
├── long_memory/                  # 核心 Python 包（SQLite + FTS5 + 图谱 + 场景聚合 + 生命周期）
│   ├── db.py                     # 数据库连接与 Schema（支持 AGENT_MEMORY_DB / --db）
│   ├── core.py                   # remember / search / update / soft-archive / import
│   ├── cli.py                    # CLI 入口 (python -m long_memory ...)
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
├── sync/                         # 多端保守式 SQLite 同步模块
│   ├── memory_sync_core.py       # 快照导出、LWW 合并、图谱 ID 重映射与完整性校验
│   ├── memory_sync_agent.py      # stdin/stdout JSON 同步端点（--db / --config）
│   ├── nodes.example.json        # 多节点路径配置模板
│   └── README.md                 # 同步架构与部署说明
├── skills/                       # 可直接安装的通用 Agent Skills
│   ├── long-term-memory/         # 通用长期记忆读写 Skill + 独立轻量脚本
│   └── agent-review/             # LLM 驱动的 Agent 自检与修复 Skill
├── requirements.txt
└── LICENSE
```

---

## 快速开始 / Quick Start

### 1. 初始化数据库

默认路径为 `~/.agent-memory/long_memory.db`，可通过环境变量 `AGENT_MEMORY_DB` 或 `--db` 参数覆盖：

```bash
# 使用默认路径 ~/.agent-memory/long_memory.db
python -m long_memory init

# 或指定自定义路径
export AGENT_MEMORY_DB="$HOME/.agent-memory/long_memory.db"
python -m long_memory init
```

### 2. 写入与检索记忆

```bash
# 写入记忆（支持指定来源 Agent、分类、重要度、标签）
python -m long_memory remember config "SSH端口配置策略" "生产节点统一使用非标端口并禁用密码登录" \
  --source codex --importance 5 --tags "ssh,security"

# 检索记忆（默认仅检索未归档的活跃记忆）
python -m long_memory search "SSH" --limit 8

# 查看统计
python -m long_memory stats

# 定期维护（冷热降级 / 软归档去重）
python -m long_memory decay --dry-run
python -m long_memory deduplicate --dry-run
```

### 3. 在任意 AI Agent 中接入 Skill

将 `skills/long-term-memory` 复制到你所用 Agent 的技能目录即可（例如 `~/.codex/skills/`、`~/.gemini/config/skills/`、`~/.claude/skills/` 等），脚本默认读取 `$AGENT_MEMORY_DB`（缺省 `~/.agent-memory/long_memory.db`）：

```bash
python skills/long-term-memory/scripts/remember_memory.py "fix_timeout_20261201" "增加连接池超时配置" --classification error --source antigravity
python skills/long-term-memory/scripts/query_memory.py "超时" -n 5
```

### 4. 开启可选语义向量检索

核心功能无需任何第三方包；如需 `--semantic` 向量搜索：

```bash
pip install numpy fastembed
python -m long_memory search "网络连接异常" --semantic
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
