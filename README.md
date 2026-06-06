<div align="center">

# 🔍 agentwatch

### X-ray vision for LLM agents. One line change. Zero dependencies.

[![PyPI](https://img.shields.io/badge/pip-agentwatch-blue)](https://pypi.org/project/agentwatch)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8+-blue)](https://python.org)
[![Stars](https://img.shields.io/github/stars/nandukmelath/agentwatch?style=social)](https://github.com/nandukmelath/agentwatch/stargazers)

**Works with:** OpenAI · Anthropic · Ollama · LM Studio · LangChain · CrewAI · AutoGen · LlamaIndex · Hermes · Claude Code · any HTTP client

```
Before agentwatch:   Your agent runs... 10 minutes... $47... crashes. You have no idea why.
After agentwatch:    Every token. Every tool call. Every dollar. Live in your terminal.
```

</div>

---

## The problem

You're building an agentic system. It runs. Then:

- 🤷 **"Is it thinking or is it stuck?"** — No way to tell.
- 💸 **"How much did that run cost?"** — Find out after the invoice.
- 🔁 **"Why is it calling the same tool 40 times?"** — Loop detected too late.
- 📉 **"Which part of the prompt used all the context?"** — No visibility.
- ❌ **"It crashed at turn 23. What happened?"** — No logs.

Every agentic engineer has this problem. No existing tool solves it with a single line change that works across all frameworks.

Until now.

---

## The solution

```bash
# Terminal 1: start agentwatch
python agentwatch.py

# Terminal 2: your existing agent — change ONE line
client = OpenAI(base_url="http://localhost:7474/v1", api_key="sk-...")
```

That's it. Now you see:

```
  #1  0.0s
     model    claude-sonnet-4-5
     tokens   1.2k in → 312 out  ✦ 800 cached  (45 tok/s, 6.91s)
     cost     $0.0021  ∑ $0.0021
     tools    read_file, bash
     prompt   "You are an expert engineer. Analyze the codebase and..."

  ─────────────────────────────────────────────────────────────────
  #2  8.3s
     model    claude-sonnet-4-5
     tokens   2.1k in → 89 out  ✦ 1.8k cached  (38 tok/s, 2.34s)
     cost     $0.0009  ∑ $0.0030
     tools    write_file
     ████░░░░░░░░░░░░░░░░ 6%
```

---

## Install

```bash
# Option 1: pip
pip install agentwatch

# Option 2: zero install (single file, no deps)
curl -O https://raw.githubusercontent.com/nandukmelath/agentwatch/main/agentwatch.py
python agentwatch.py
```

**Zero dependencies.** Pure Python stdlib. Works on macOS, Linux, Windows.

---

## Usage

```bash
# OpenAI / Anthropic
python agentwatch.py

# LM Studio
python agentwatch.py --target http://localhost:1234

# Ollama
python agentwatch.py --target http://localhost:11434

# Hard budget ($2.00 limit — kills agent with HTTP 503 on exceed)
python agentwatch.py --budget 2.00

# Token limit + export session on exit
python agentwatch.py --max-tokens 50000 --export session.json

# Quiet mode (no live output, just export)
python agentwatch.py --quiet --export session.json
```

---

## Features

### 📊 Live per-request dashboard
Every LLM call shows: model, input/output tokens, cache hits, cost, cumulative cost, tool calls invoked, prompt preview, response preview, speed (tok/s), and timing.

### 💰 Real-time cost tracking
Built-in pricing for Claude (Opus 4, Sonnet 4, Haiku 4), OpenAI (GPT-4o, o1, o3), Gemini, and more. Local models show as free. Updates per request.

### 🛑 Budget enforcement
```bash
python agentwatch.py --budget 5.00 --max-tokens 100000
```
When the limit is hit, agentwatch returns HTTP 503 to your agent with a clear error message. Your agent loop can catch this and stop gracefully. No more runaway $400 runs.

### 🔁 Loop detection
Agentwatch hashes recent prompts and warns when your agent is repeating itself — the most common failure mode in agentic systems.

### ✦ Cache hit visibility
See exactly how many tokens hit the prompt cache (Anthropic) and estimate your savings. Know whether your caching strategy is working.

### 📤 Session export
```bash
python agentwatch.py --export session.json
```
Full JSON export of every request with tokens, cost, tool calls, prompts, and responses. Feed it to your debugging workflow.

### 🔌 Works with everything
Any HTTP client that supports OpenAI-compatible APIs works with agentwatch. No SDK changes, no library patches, no monkey-patching.

| Framework | Change needed |
|-----------|--------------|
| OpenAI SDK | `base_url="http://localhost:7474/v1"` |
| Anthropic SDK | `base_url="http://localhost:7474"` |
| LangChain | `openai_api_base="http://localhost:7474/v1"` |
| LlamaIndex | `api_base="http://localhost:7474/v1"` |
| CrewAI | Set `OPENAI_API_BASE=http://localhost:7474/v1` |
| AutoGen | `base_url="http://localhost:7474/v1"` |
| curl/httpx | Change the URL |

---

## Examples

See the [`examples/`](examples/) directory:

- [`openai_example.py`](examples/openai_example.py) — OpenAI SDK
- [`anthropic_example.py`](examples/anthropic_example.py) — Anthropic SDK  
- [`local_llm_example.py`](examples/local_llm_example.py) — Ollama / LM Studio
- [`budget_example.py`](examples/budget_example.py) — Agent with hard budget

---

## Session export format

```json
{
  "version": "1.0.0",
  "elapsed_sec": 142.3,
  "total_requests": 23,
  "total_input_tokens": 48291,
  "total_output_tokens": 12043,
  "total_cache_read": 31200,
  "total_cost_usd": 0.3241,
  "loop_warnings": 0,
  "requests": [
    {
      "n": 1,
      "model": "claude-sonnet-4-5",
      "in_tokens": 1203,
      "out_tokens": 312,
      "cache_read": 800,
      "cost": 0.0021,
      "tool_calls": ["read_file", "bash"],
      "duration": 6.91,
      "timestamp": 1749200000.0
    }
  ]
}
```

---

## How it works

```
Your Agent
    │
    ▼ HTTP (OpenAI-compatible)
┌─────────────┐
│  agentwatch │  ← parses request, records stats, checks budget
│   :7474     │
└─────────────┘
    │
    ▼ HTTP (forwarded)
 LLM API (OpenAI / Anthropic / Ollama / LM Studio / any)
    │
    ▼ Response
┌─────────────┐
│  agentwatch │  ← parses response, extracts tokens/tools, updates display
└─────────────┘
    │
    ▼ Response (forwarded unchanged)
Your Agent
```

Agentwatch is a **transparent pass-through proxy**. It does not modify requests or responses. Your agent sees the exact same API behavior as without agentwatch — just with full observability layered on top.

---

## Roadmap

- [ ] Web UI dashboard (real-time browser view)
- [ ] Streaming response visibility
- [ ] `pip install agentwatch` with `agentwatch` CLI command
- [ ] LangSmith-compatible export format
- [ ] Webhook alerts (Slack/Discord) on budget exceed or loop detect
- [ ] Multi-agent support (separate tracking per agent ID)

PRs welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Why a proxy (not a library)?

Every other observability tool requires you to wrap your LLM client, import their library, or use their SDK. That means:
- You have to change your code everywhere
- It breaks when you switch frameworks
- It doesn't work with tools you don't control (Claude Code, Hermes, etc.)

agentwatch works at the **network layer**. One environment variable change and your entire agent stack is observed — including parts you didn't write.

---

## License

MIT — use it, fork it, build on it.

---

<div align="center">

**Built for agentic engineers who are tired of flying blind.**

[⭐ Star this repo](https://github.com/nandukmelath/agentwatch) · [🐛 Report a bug](https://github.com/nandukmelath/agentwatch/issues) · [💡 Request a feature](https://github.com/nandukmelath/agentwatch/issues)

</div>
