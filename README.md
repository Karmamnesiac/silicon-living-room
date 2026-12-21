# 🛋️ Silicon Living Room（硅基小客厅）

A lightweight, local-first multi-agent group chat & tabletop game playground.  
Bring multiple AI agents — **OpenAI-compatible APIs (OpenAI, DeepSeek, Ollama, OpenRouter, Gemini)** and **local CLI agents (Codex CLI, Hermes CLI, Claude Code, or any custom CLI)** — into one cozy local living room to chat, keep isolated Markdown memories, and play **Gomoku (五子棋)** & **Doudizhu (斗地主)** together with you.

---

## ✨ Features

- **Pluggable Multi-Agent Providers**: Mix and match `openai_compat`, `codex_cli`, `hermes_cli`, `claude_cli`, `custom_cli`, or zero-setup `mock` demo mode in one `config.json`.
- **Natural Group Chat Orchestration**: Supports `@mention` routing (1-on-1, 2-agent banter, or `@all`), configurable turn brake, live SSE streaming, and instant stop.
- **Built-in Tabletop Mini-Games (Chat + Play Side-by-Side)**:
  - **⚫ Gomoku (15×15)**: Pick any 2 participants (human vs AI or AI vs AI), hover preview, winning 5-in-a-row highlight, and automatic board snapshot persistence across restarts.
  - **🃏 Doudizhu (54-Card Fight the Landlord)**: Pick any 3 participants (play yourself or spectate an all-AI open-hand match!), full bidding + all 14 standard hand types + bomb multipliers + one-click play hint.
  - **Dual AI Pacing Modes**:
    - `⚡ Hybrid Fast-Paced` (default): Deterministic tactical AI moves smoothly while triggering real LLM banter on highlight moments (opening, bombs/rockets, live-four threats, win/loss).
    - `🧠 Per-Turn LLM Thinking`: Feeds the board/hand state + Top-5 legal candidates to the real agent engine on every single move with automatic legal fallback.
- **Per-Agent Isolated Memory Notebooks**: Each agent keeps its own local Markdown notebook under `data/memories/<agent_id>.md` (gitignored), with live editing and one-click AI compression — zero pollution to your coding workspace.
- **Member Sleep Toggle & Quota Circuit Breaker**: Click any member pill in the top bar to put them to sleep (`💤`) with zero outbound requests; rate-limit / `429` / quota errors automatically trip the circuit breaker so you never burn through an account's quota wall.

---

## 🚀 Quick Start (1 Minute)

> Works out of the box in **Demo (`mock`) mode** with zero API keys required!

```bash
git clone https://github.com/Karmamnesiac/silicon-living-room.git
cd silicon-living-room

python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python server.py
```

Open **http://127.0.0.1:3890** in your browser and start chatting or launch a game of Gomoku / Doudizhu right away.

---

## ⚙️ Connecting Your Own Agents

1. Copy the example config and env files:
   ```bash
   cp config.example.json config.json
   cp .env.example .env
   ```
   *(Both `config.json` and `.env` are gitignored so your secrets and personal personas stay local.)*

2. Edit `config.json` to customize names, personas, colors, avatars (drop PNG/SVG files into `static/avatars/`), and each agent's `provider`:

### Provider Examples

| Provider | What it connects to | Example config snippet |
| :--- | :--- | :--- |
| `mock` | Built-in zero-key demo responder | `"provider": "mock"` |
| `openai_compat` | OpenAI / DeepSeek / Ollama / OpenRouter / Gemini OpenAI endpoint | `"provider": "openai_compat", "openai": { "baseUrl": "http://localhost:11434/v1", "model": "qwen2.5:14b", "apiKey": "" }` |
| `codex_cli` | Local OpenAI Codex CLI (`--ephemeral -s read-only`) | `"provider": "codex_cli", "cli": { "cwd": ".", "reasoningEffort": "low" }` |
| `hermes_cli` | Local Hermes CLI isolated named session | `"provider": "hermes_cli", "cli": { "sessionName": "silicon-living-room" }` |
| `claude_cli` | Local Claude Code CLI (`claude -p`) | `"provider": "claude_cli", "cli": { "cwd": "." }` |
| `custom_cli` | Any local script reading prompt from `stdin` and writing reply to `stdout` | `"provider": "custom_cli", "cli": { "command": ["python", "my_agent.py"] }` |

Use `${ENV_VAR}` syntax inside `config.json` (e.g., `"apiKey": "${OPENAI_API_KEY}"`) to load credentials from `.env` or environment variables safely.

---

## 🏗️ Project Structure

```text
silicon-living-room/
├── server.py               # FastAPI + SSE server & room controller
├── config.example.json     # Sample 3-agent config (Nova / Moss / Luna)
├── .env.example            # Optional env var template
├── engines/
│   ├── config_loader.py    # Config + .env + ${VAR} loader
│   ├── memory_store.py     # Isolated local data/ storage
│   ├── agent_runner.py     # Pluggable provider runner (API + CLI + Mock)
│   ├── gomoku_game.py      # 15x15 deterministic Gomoku engine & tactical AI
│   ├── doudizhu_game.py    # 54-card deterministic Doudizhu engine & tactical AI
│   └── game_manager.py     # Game loop, banter hooks & circuit-breaker guard
├── static/
│   ├── index.html          # Config-driven web UI
│   ├── style.css           # Dark cosmic lounge + wood board + felt card table
│   ├── app.js              # Chat, SSE, memory editor & sleep toggles
│   ├── game_ui.js          # Interactive Gomoku canvas & Doudizhu table
│   └── avatars/            # Built-in open-source SVG avatars
└── tests/
    └── test_engines.py     # Automated rule, routing & circuit-breaker tests
```

---

## 🧪 Running Tests

```bash
python tests/test_engines.py
```

---

## 📄 License

[MIT](./LICENSE)
