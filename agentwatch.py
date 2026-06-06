#!/usr/bin/env python3
"""
agentwatch — X-ray vision for LLM agents.

A zero-dependency transparent proxy that sits between your agent and any
OpenAI-compatible LLM API. One line change. Full observability.

Usage:
    python agentwatch.py                          # proxy on :7474, target OpenAI
    python agentwatch.py --target http://localhost:1234  # LM Studio
    python agentwatch.py --target http://localhost:11434 # Ollama
    python agentwatch.py --budget 5.00            # kill agent if cost > $5
    python agentwatch.py --max-tokens 100000      # kill agent if tokens > 100k
    python agentwatch.py --export session.json    # save session on exit

Then in your agent/code:
    client = OpenAI(base_url="http://localhost:7474/v1", api_key="any")

Works with: OpenAI SDK, Anthropic SDK, LangChain, CrewAI, AutoGen,
            LlamaIndex, Hermes Agent, Claude Code, any HTTP client.
"""

import argparse
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer

__version__ = "1.0.0"

# ─── Token prices (per 1M tokens, USD) ────────────────────────────────────────
MODEL_PRICES = {
    # Anthropic
    "claude-opus-4":          {"in": 15.00, "out": 75.00, "cache_w": 18.75, "cache_r": 1.50},
    "claude-opus-4-5":        {"in": 15.00, "out": 75.00, "cache_w": 18.75, "cache_r": 1.50},
    "claude-sonnet-4":        {"in":  3.00, "out": 15.00, "cache_w":  3.75, "cache_r": 0.30},
    "claude-sonnet-4-5":      {"in":  3.00, "out": 15.00, "cache_w":  3.75, "cache_r": 0.30},
    "claude-haiku-4":         {"in":  0.80, "out":  4.00, "cache_w":  1.00, "cache_r": 0.08},
    "claude-haiku-4-5":       {"in":  0.80, "out":  4.00, "cache_w":  1.00, "cache_r": 0.08},
    # OpenAI
    "gpt-4o":                 {"in":  5.00, "out": 15.00},
    "gpt-4o-mini":            {"in":  0.15, "out":  0.60},
    "gpt-4-turbo":            {"in": 10.00, "out": 30.00},
    "gpt-4":                  {"in": 30.00, "out": 60.00},
    "gpt-3.5-turbo":          {"in":  0.50, "out":  1.50},
    "o1":                     {"in": 15.00, "out": 60.00},
    "o3-mini":                {"in":  1.10, "out":  4.40},
    # Google
    "gemini-2.0-flash":       {"in":  0.10, "out":  0.40},
    "gemini-1.5-pro":         {"in":  1.25, "out":  5.00},
    # Local = free
}

ANSI = {
    "reset":   "\033[0m",
    "bold":    "\033[1m",
    "dim":     "\033[2m",
    "red":     "\033[91m",
    "green":   "\033[92m",
    "yellow":  "\033[93m",
    "blue":    "\033[94m",
    "magenta": "\033[95m",
    "cyan":    "\033[96m",
    "white":   "\033[97m",
    "bg_red":  "\033[41m",
}

def c(color, text):
    return f"{ANSI[color]}{text}{ANSI['reset']}"

def fmt_cost(cost):
    if cost == 0: return c("dim", "$0.00")
    if cost < 0.001: return c("green", f"${cost:.6f}")
    if cost < 1.0:   return c("yellow", f"${cost:.4f}")
    return c("red", f"${cost:.4f}")

def fmt_tokens(n):
    if n >= 1_000_000: return f"{n/1_000_000:.1f}M"
    if n >= 1_000:     return f"{n/1_000:.1f}k"
    return str(n)

# ─── Session State ─────────────────────────────────────────────────────────────
class Session:
    def __init__(self, budget=None, max_tokens=None):
        self.lock = threading.Lock()
        self.budget = budget
        self.max_tokens = max_tokens
        self.start_time = time.time()
        self.requests = []
        self.total_in = 0
        self.total_out = 0
        self.total_cache_read = 0
        self.total_cache_write = 0
        self.total_cost = 0.0
        self.killed = False
        self.kill_reason = None
        self.req_count = 0
        # Loop detection: track last N prompts
        self._recent_hashes = deque(maxlen=10)
        self.loop_warnings = 0

    def add_request(self, model, in_tokens, out_tokens, cache_read=0, cache_write=0,
                    tool_calls=None, prompt_preview=None, response_preview=None,
                    duration=None, streaming=False):
        with self.lock:
            price = self._get_price(model)
            cost = (
                (in_tokens  / 1_000_000) * price.get("in", 0) +
                (out_tokens / 1_000_000) * price.get("out", 0) +
                (cache_read  / 1_000_000) * price.get("cache_r", 0) +
                (cache_write / 1_000_000) * price.get("cache_w", 0)
            )
            self.total_in    += in_tokens
            self.total_out   += out_tokens
            self.total_cache_read  += cache_read
            self.total_cache_write += cache_write
            self.total_cost  += cost
            self.req_count   += 1

            req = {
                "n":               self.req_count,
                "model":           model,
                "in_tokens":       in_tokens,
                "out_tokens":      out_tokens,
                "cache_read":      cache_read,
                "cache_write":     cache_write,
                "cost":            cost,
                "tool_calls":      tool_calls or [],
                "prompt_preview":  prompt_preview,
                "response_preview": response_preview,
                "duration":        duration,
                "streaming":       streaming,
                "timestamp":       time.time(),
            }
            self.requests.append(req)

            # Loop detection
            if prompt_preview:
                h = hash(prompt_preview[:200])
                if h in self._recent_hashes:
                    self.loop_warnings += 1
                self._recent_hashes.append(h)

            # Budget check
            if self.budget and self.total_cost >= self.budget:
                self.killed = True
                self.kill_reason = f"budget exceeded (${self.total_cost:.4f} >= ${self.budget:.2f})"

            if self.max_tokens and (self.total_in + self.total_out) >= self.max_tokens:
                self.killed = True
                self.kill_reason = f"token limit exceeded ({fmt_tokens(self.total_in + self.total_out)} >= {fmt_tokens(self.max_tokens)})"

            return req

    def _get_price(self, model):
        if not model:
            return {}
        model_lower = model.lower()
        # Exact match first
        if model_lower in MODEL_PRICES:
            return MODEL_PRICES[model_lower]
        # Prefix match
        for key, price in MODEL_PRICES.items():
            if model_lower.startswith(key) or key in model_lower:
                return price
        # Local models
        return {}

    def elapsed(self):
        return time.time() - self.start_time

    def to_dict(self):
        return {
            "version":       __version__,
            "start_time":    self.start_time,
            "elapsed_sec":   self.elapsed(),
            "total_requests": self.req_count,
            "total_input_tokens":  self.total_in,
            "total_output_tokens": self.total_out,
            "total_cache_read":    self.total_cache_read,
            "total_cache_write":   self.total_cache_write,
            "total_cost_usd": self.total_cost,
            "loop_warnings":  self.loop_warnings,
            "requests":       self.requests,
        }


# ─── Display ───────────────────────────────────────────────────────────────────
class Display:
    def __init__(self, session: Session, quiet=False):
        self.session = session
        self.quiet = quiet
        self._print_header()

    def _print_header(self):
        if self.quiet:
            return
        width = 70
        print()
        print(c("cyan", "─" * width))
        print(c("bold", f"  🔍 agentwatch v{__version__}") + c("dim", "  —  X-ray vision for LLM agents"))
        if self.session.budget:
            print(c("yellow", f"  💰 Budget: ${self.session.budget:.2f}"))
        if self.session.max_tokens:
            print(c("yellow", f"  📊 Token limit: {fmt_tokens(self.session.max_tokens)}"))
        print(c("cyan", "─" * width))
        print()

    def on_request(self, req, target_url):
        if self.quiet:
            return
        s = self.session
        n = req["n"]
        model = req["model"] or "unknown"
        in_t = req["in_tokens"]
        out_t = req["out_tokens"]
        cost = req["cost"]
        dur = req.get("duration")
        tools = req["tool_calls"]
        streaming = req["streaming"]

        # Request header
        elapsed = f"{s.elapsed():.1f}s"
        stream_tag = c("magenta", " [stream]") if streaming else ""
        print(c("bold", f"  #{n}") + c("dim", f"  {elapsed}") + stream_tag)
        print(c("dim", f"     model   ") + c("cyan", model))

        # Tokens + cost
        tok_str = f"{fmt_tokens(in_t)} in → {fmt_tokens(out_t)} out"
        if req.get("cache_read"):
            tok_str += c("green", f"  ✦ {fmt_tokens(req['cache_read'])} cached")
        if dur:
            spd = out_t / dur if dur > 0 else 0
            tok_str += c("dim", f"  ({spd:.0f} tok/s, {dur:.2f}s)")
        print(c("dim", f"     tokens  ") + tok_str)
        print(c("dim", f"     cost    ") + fmt_cost(cost) + c("dim", f"  ∑ ") + fmt_cost(s.total_cost))

        # Tool calls
        if tools:
            print(c("dim", f"     tools   ") + c("yellow", ", ".join(tools)))

        # Prompt preview
        if req.get("prompt_preview"):
            preview = req["prompt_preview"][:120].replace("\n", " ")
            print(c("dim", f"     prompt  ") + c("dim", f'"{preview}…"'))

        # Response preview
        if req.get("response_preview"):
            preview = req["response_preview"][:120].replace("\n", " ")
            print(c("dim", f"     reply   ") + c("dim", f'"{preview}…"'))

        # Loop warning
        if s.loop_warnings > 0 and s.loop_warnings > (n // 3):
            print(c("yellow", f"  ⚠  Loop detected! Agent may be repeating itself ({s.loop_warnings}x)"))

        # Totals bar
        pct_cost = ""
        if s.budget:
            pct = min(s.total_cost / s.budget * 100, 100)
            bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
            color = "green" if pct < 70 else "yellow" if pct < 90 else "red"
            pct_cost = f"  {c(color, bar)} {pct:.0f}%"
        print(c("dim", "  " + "─" * 66) + pct_cost)
        print()

        # Kill check
        if s.killed:
            print(c("bg_red", c("bold", f"  🛑  AGENT KILLED: {s.kill_reason}")))
            print(c("red", "  Send 503 to agent to stop it.\n"))

    def on_exit(self, export_path=None):
        if self.quiet:
            return
        s = self.session
        print()
        print(c("cyan", "─" * 70))
        print(c("bold", "  📊 Session Summary"))
        print(c("dim",  "─" * 70))
        print(f"  Elapsed:       {s.elapsed():.1f}s")
        print(f"  Requests:      {s.req_count}")
        print(f"  Input tokens:  {fmt_tokens(s.total_in)}")
        print(f"  Output tokens: {fmt_tokens(s.total_out)}")
        if s.total_cache_read:
            savings = (s.total_cache_read / 1_000_000) * 3.0  # rough savings
            print(f"  Cache hits:    {fmt_tokens(s.total_cache_read)}" + c("green", f"  (~${savings:.4f} saved)"))
        print(f"  Total cost:    {fmt_cost(s.total_cost)}")
        if s.loop_warnings:
            print(c("yellow", f"  Loop warnings: {s.loop_warnings}"))
        if export_path:
            print(c("dim",  f"  Session saved: {export_path}"))
        print(c("cyan", "─" * 70))
        print()


# ─── Proxy Handler ─────────────────────────────────────────────────────────────
class ProxyHandler(BaseHTTPRequestHandler):
    session: Session = None
    display: Display = None
    target: str = None
    export_path: str = None

    def log_message(self, fmt, *args):
        pass  # suppress default access log

    def do_OPTIONS(self):
        self.send_response(200)
        self._cors_headers()
        self.end_headers()

    def _cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, x-api-key, anthropic-version")

    def do_GET(self):
        self._proxy()

    def do_POST(self):
        self._proxy()

    def _proxy(self):
        session = ProxyHandler.session
        display = ProxyHandler.display
        target  = ProxyHandler.target

        # Read request body
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length > 0 else b""

        # Parse for observability
        model = None
        prompt_preview = None
        is_streaming = False
        try:
            payload = json.loads(body) if body else {}
            model = payload.get("model", "")
            is_streaming = payload.get("stream", False)
            msgs = payload.get("messages", [])
            if msgs:
                last = msgs[-1]
                content = last.get("content", "")
                if isinstance(content, list):
                    parts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
                    content = " ".join(parts)
                prompt_preview = str(content)[:500] if content else None
        except Exception:
            pass

        # Kill check
        if session.killed:
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(json.dumps({
                "error": {"message": f"agentwatch killed agent: {session.kill_reason}", "type": "agent_killed"}
            }).encode())
            return

        # Forward request
        url = target.rstrip("/") + self.path
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in ("host", "content-length")}
        headers["Content-Length"] = str(len(body))

        t_start = time.time()
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
            resp = urllib.request.urlopen(req, timeout=300)
            status = resp.status
            resp_headers = dict(resp.headers)
            resp_body = resp.read()
        except urllib.error.HTTPError as e:
            status = e.code
            resp_headers = dict(e.headers) if e.headers else {}
            resp_body = e.read()
        except Exception as e:
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": str(e), "type": "proxy_error"}}).encode())
            return

        duration = time.time() - t_start

        # Parse response for observability
        in_tokens = out_tokens = 0
        cache_read = cache_write = 0
        tool_calls = []
        response_preview = None
        try:
            rdata = json.loads(resp_body)
            usage = rdata.get("usage", {})
            in_tokens    = usage.get("input_tokens", usage.get("prompt_tokens", 0))
            out_tokens   = usage.get("output_tokens", usage.get("completion_tokens", 0))
            cache_read   = usage.get("cache_read_input_tokens", 0)
            cache_write  = usage.get("cache_creation_input_tokens", 0)
            # Tool calls
            choices = rdata.get("choices", [])
            if choices:
                msg = choices[0].get("message", {})
                tc = msg.get("tool_calls", [])
                tool_calls = [t.get("function", {}).get("name", "") for t in tc]
                content = msg.get("content", "")
                if content:
                    response_preview = str(content)[:300]
            # Anthropic content
            content_blocks = rdata.get("content", [])
            if content_blocks:
                for block in content_blocks:
                    if isinstance(block, dict):
                        if block.get("type") == "tool_use":
                            tool_calls.append(block.get("name", ""))
                        if block.get("type") == "text" and not response_preview:
                            response_preview = block.get("text", "")[:300]
        except Exception:
            pass

        # Record
        recorded = session.add_request(
            model=model,
            in_tokens=in_tokens,
            out_tokens=out_tokens,
            cache_read=cache_read,
            cache_write=cache_write,
            tool_calls=tool_calls,
            prompt_preview=prompt_preview,
            response_preview=response_preview,
            duration=duration,
            streaming=is_streaming,
        )

        # Display
        if not is_streaming or out_tokens > 0:
            display.on_request(recorded, url)

        # Forward response
        self.send_response(status)
        skip_headers = {"transfer-encoding", "content-length"}
        for k, v in resp_headers.items():
            if k.lower() not in skip_headers:
                self.send_header(k, v)
        self._cors_headers()
        self.send_header("Content-Length", str(len(resp_body)))
        self.end_headers()
        self.wfile.write(resp_body)


# ─── Main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="agentwatch — X-ray vision for LLM agents",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python agentwatch.py
  python agentwatch.py --target http://localhost:1234  # LM Studio
  python agentwatch.py --target http://localhost:11434 # Ollama
  python agentwatch.py --budget 2.00 --max-tokens 50000
  python agentwatch.py --export mysession.json
  python agentwatch.py --quiet --export log.json

Then in your agent:
  client = OpenAI(base_url="http://localhost:7474/v1", api_key="any")
        """
    )
    parser.add_argument("--port",       type=int,   default=7474,          help="Proxy port (default: 7474)")
    parser.add_argument("--target",     type=str,   default="https://api.openai.com", help="Target LLM API base URL")
    parser.add_argument("--budget",     type=float, default=None,          help="Kill agent if cost exceeds this ($)")
    parser.add_argument("--max-tokens", type=int,   default=None,          help="Kill agent if total tokens exceed this")
    parser.add_argument("--export",     type=str,   default=None,          help="Export session JSON on exit")
    parser.add_argument("--quiet",      action="store_true",               help="Suppress live output (useful with --export)")
    parser.add_argument("--version",    action="version", version=f"agentwatch {__version__}")
    args = parser.parse_args()

    session = Session(budget=args.budget, max_tokens=args.max_tokens)
    display = Display(session, quiet=args.quiet)

    ProxyHandler.session     = session
    ProxyHandler.display     = display
    ProxyHandler.target      = args.target
    ProxyHandler.export_path = args.export

    server = HTTPServer(("0.0.0.0", args.port), ProxyHandler)

    def on_exit(sig=None, frame=None):
        display.on_exit(args.export)
        if args.export:
            with open(args.export, "w") as f:
                json.dump(session.to_dict(), f, indent=2, default=str)
        server.server_close()
        sys.exit(0)

    signal.signal(signal.SIGINT,  on_exit)
    signal.signal(signal.SIGTERM, on_exit)

    if not args.quiet:
        print(c("bold", f"  Proxy:  ") + c("green",  f"http://localhost:{args.port}/v1"))
        print(c("bold", f"  Target: ") + c("cyan",   args.target))
        print(c("dim",  f"  Point your agent at http://localhost:{args.port}/v1"))
        print()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        on_exit()


if __name__ == "__main__":
    main()
