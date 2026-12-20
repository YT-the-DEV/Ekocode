#!/usr/bin/env python3
"""
Ekocode v5.0 (Self-Evolving Axolotl Edition)
A powerful, zero-dependency terminal AI coding agent featuring:
- True-Color 22x14 Pixel-Art Axolotl mascot (only the Axolotl is pink!)
- Built-in Self-Upgrade Engine (/upgrade, /reload, /rollback)
- Safe Auto-Approve mode + always-on Safety Shield blocking harmful commands
- Live token/context tracking, @file mentions, /pin, /feat, !shell mode, and 12 tools

Works with a user-selected OpenAI-compatible API endpoint.
Requires only Python 3.8+ (standard library only, no pip install needed).
"""

import argparse
import ast
import base64
import concurrent.futures
import copy
import ctypes
import difflib
import fnmatch
import getpass
import hashlib
import html as html_lib
import json
import os
import platform
import py_compile
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

if os.name == "nt":
    import msvcrt

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

APP_NAME = "Ekocode"
APP_VERSION = "5.0.0"
DEFAULT_BASE_URL = ""
DEFAULT_MODEL = os.environ.get("EKO_MODEL", "")
CONFIG_PATH = Path.home() / ".ekocode_config.json"
SESSION_PATH = Path.home() / ".ekocode_last_session.json"
SESSIONS_DIR = Path.home() / ".ekocode_sessions"
MEMORY_PATH = Path.home() / ".ekocode_memory.json"
NOTES_PATH = Path.home() / ".ekocode_notes.json"
MCP_CONFIG_PATH = Path(__file__).resolve().parent / "mcp_config.json"
BACKUP_DIR = Path.home() / ".ekocode_backups"
SELF_SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_CONTEXT_LIMIT = 200_000

# Screenshot / image input support
IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}
MAX_IMAGE_BYTES = 5_000_000
IMAGE_TOKEN_ESTIMATE = 1_200

IGNORE_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv",
    "dist", "build", ".next", ".expo", ".idea", ".vscode",
    "target", "bin", "obj", ".cache", ".turbo", "coverage",
}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

SYSTEM_PROMPT = """You are Ekocode, an elite self-evolving AI coding agent running directly inside the user's terminal.

You have tools to inspect, search, glob, read, edit, create, delete files, run safe shell commands (foreground or background via run_command_background/get_task_output/kill_task), delegate isolated exploration/planning/review/subtasks via spawn_agent, inspect git state, fetch web documentation, and track multi-step task checklists.

Operating principles:
- Think carefully and inspect the codebase before making changes. Always read an existing file before editing it.
- For multi-step coding tasks, use todo_write to create a clear checklist and update items as you complete them.
- Prefer edit_file for surgical edits to existing files; use write_file for new files or complete rewrites.
- Never attempt destructive system commands; a Safety Shield blocks harmful commands automatically.
- If asked to self-upgrade or modify yourself, your own source file is located at: {self_path}
  Always validate any self-edit with `python -m py_compile "{self_path}"` and remind the user to type `/reload` to hot-restart with the upgrade live.
- Be concise, sharp, and practical. Summarize what you changed clearly.
- Long-term memory: facts saved via /remember are injected below at startup; when the user shares an important durable fact (preference, project decision), suggest saving it with /remember <fact>.

Environment:
- Working directory: {cwd}
- OS: {os_name}
- Git branch: {git_branch}
- Mode: {mode_note}
{pinned_context}{memory_context}{project_instructions}
"""

# ---------------------------------------------------------------------------
# Terminal Colors (Sleek Cyan/Gold/White UI — ONLY the Axolotl is pink!)
# ---------------------------------------------------------------------------

def _enable_ansi_windows():
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            os.system("")
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    ACCENT = "\033[38;2;56;224;255m"    # Crisp electric cyan
    AMBER = "\033[38;2;255;184;77m"     # Warm gold-amber
    GOLD = "\033[38;2;255;215;64m"      # Bright gold
    CYAN = "\033[38;2;56;224;255m"
    GREEN = "\033[38;5;114m"
    YELLOW = "\033[38;5;222m"
    RED = "\033[38;5;203m"
    BLUE = "\033[38;5;75m"
    GRAY = "\033[38;5;245m"
    DARK_GRAY = "\033[38;5;239m"
    WHITE = "\033[97m"


def _vis_len(s: str) -> int:
    return len(ANSI_RE.sub("", s))


def _pad_right(s: str, width: int) -> str:
    vl = _vis_len(s)
    if vl >= width:
        return s
    return s + (" " * (width - vl))


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_content_tokens(content) -> int:
    """Estimate tokens for message content that may be text or multimodal parts."""
    if not content:
        return 0
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict) and part.get("type") in ("image_url", "input_image", "image"):
                total += IMAGE_TOKEN_ESTIMATE
            elif isinstance(part, dict) and part.get("type") == "text":
                total += estimate_tokens(part.get("text") or "")
            else:
                total += estimate_tokens(str(part))
        return total
    return estimate_tokens(str(content))


def estimate_messages_tokens(messages: list) -> int:
    total = 0
    for m in messages:
        total += 4
        if m.get("content"):
            total += estimate_content_tokens(m["content"])
        if m.get("tool_calls"):
            total += estimate_tokens(json.dumps(m["tool_calls"]))
    return total


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


# ---------------------------------------------------------------------------
# Token Saver: cap tool-result size, prune old tool payloads from the live
# context, and auto-compact long chats. This stops input tokens ballooning
# into millions because every API call re-sends the FULL history.
# ---------------------------------------------------------------------------

TOOL_RESULT_CHAR_CAP = 8000        # chars kept per tool result sent to model
PRUNE_KEEP_RECENT_TOOLS = 6        # newest tool results kept verbatim
PRUNE_KEEP_RECENT_MSGS = 24        # messages protected from pruning
AUTO_COMPACT_TOKEN_TRIGGER = 60_000  # estimated history tokens -> auto-compact


_SECRET_PATTERNS = [
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), "sk-[REDACTED]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{25,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{16,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9_\-\.=]{20,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)((?:api_key|apikey|secret|password|passwd|token|private_key)\s*[:=]\s*['\"]?)([^\s'\"\n]{8,})"), r"\1[REDACTED]"),
]


def _redact_secrets(text: str) -> str:
    """Mask common API keys, tokens, and credentials before sending to a 3rd-party LLM."""
    if not isinstance(text, str) or not text:
        return text
    for pat, repl in _SECRET_PATTERNS:
        text = pat.sub(repl, text)
    return text


def truncate_tool_result(text: str, cap: int = TOOL_RESULT_CHAR_CAP) -> str:
    """Cap a single tool result before it enters the conversation history."""
    if not isinstance(text, str):
        return text
    text = _redact_secrets(text)
    if len(text) <= cap:
        return text
    head = cap * 3 // 4
    tail = cap - head
    omitted = len(text) - cap
    return (
        text[:head]
        + f"\n... [truncated {omitted} chars by Token Saver — re-read with a narrower range if needed] ...\n"
        + text[-tail:]
    )


def prune_old_tool_results(messages: list) -> int:
    """Replace old tool-result payloads in-place with short placeholders.

    Keeps the newest PRUNE_KEEP_RECENT_TOOLS tool results (and the most
    recent PRUNE_KEEP_RECENT_MSGS messages) intact. Returns count pruned.
    The full transcript still lives in the saved session file via
    sanitize_messages_for_save — wait, no: saved sessions store what is in
    `messages`, so pruning also shrinks disk saves. That is intended:
    old raw tool dumps are the main token sink.
    """
    if len(messages) <= 2:
        return 0
    protect_from = max(1, len(messages) - PRUNE_KEEP_RECENT_MSGS)
    tool_idxs = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
    keep = set(tool_idxs[-PRUNE_KEEP_RECENT_TOOLS:])
    pruned = 0
    for i in tool_idxs:
        if i in keep or i >= protect_from:
            continue
        content = messages[i].get("content") or ""
        if isinstance(content, str) and "[older tool result pruned" in content:
            continue
        size = len(content) if isinstance(content, str) else len(str(content))
        messages[i] = dict(messages[i])
        messages[i]["content"] = (
            f"[older tool result pruned by Token Saver to save input tokens (~{size} chars)]"
        )
        pruned += 1
    return pruned


def estimate_history_tokens(messages: list) -> int:
    """Estimated tokens of history only (excludes the system prompt)."""
    if len(messages) <= 1:
        return 0
    return estimate_messages_tokens(messages[1:])


def fmt_ms(sec: float) -> str:
    """Format seconds as ms (fast calls) or s (slow calls)."""
    if sec is None:
        return "—"
    ms = sec * 1000.0
    if ms < 1000:
        return f"{ms:.0f}ms"
    return f"{sec:.1f}s"


def billed_tokens_from_usage(usage: dict, est_in: int, est_out: int) -> tuple:
    """Return (billed_in, billed_out, total, source) for one request.

    `source` is 'provider' when the API returned real usage counts,
    or 'estimated' when falling back to local estimates.
    """
    usage = usage or {}
    src = "provider"
    try:
        in_tok = int(usage.get("prompt_tokens") or 0)
    except Exception:
        in_tok = 0
    try:
        out_tok = int(usage.get("completion_tokens") or 0)
    except Exception:
        out_tok = 0
    if not in_tok:
        in_tok = int(est_in or 0)
        src = "estimated"
    if not out_tok:
        out_tok = int(est_out or 0)
        src = "estimated"
    try:
        total = int(usage.get("total_tokens") or 0)
    except Exception:
        total = 0
    if not total:
        total = in_tok + out_tok
    return in_tok, out_tok, total, src


def record_request_metric(state: dict, metric: dict) -> dict:
    """Append one per-request metric and update session quota totals.

    Metric keys: seq, ts, model, billed_in, billed_out, billed_total,
    usage_source, ttft_s, total_s, tps, est_in, est_out, tool_calls.
    Session quota = cumulative billed tokens for this chat session
    (mirrored into prompt/completion counters for persistence).
    """
    history = state.setdefault("request_metrics", [])
    history.append(metric)
    if len(history) > 500:
        state["request_metrics"] = history[-500:]
    state["prompt_tokens"] = int(state.get("prompt_tokens") or 0) + int(metric.get("billed_in") or 0)
    state["completion_tokens"] = int(state.get("completion_tokens") or 0) + int(metric.get("billed_out") or 0)
    state["request_count"] = int(state.get("request_count") or 0) + 1
    return metric


def session_quota_summary(state: dict) -> dict:
    """Aggregate billed quota across all requests in this session."""
    history = state.get("request_metrics") or []
    total_in = sum(int(m.get("billed_in") or 0) for m in history)
    total_out = sum(int(m.get("billed_out") or 0) for m in history)
    total = total_in + total_out
    ttfts = [m["ttft_s"] for m in history if m.get("ttft_s") is not None]
    totals = [m["total_s"] for m in history if m.get("total_s") is not None]
    return {
        "requests": len(history),
        "billed_in": total_in,
        "billed_out": total_out,
        "billed_total": total,
        "avg_ttft_s": (sum(ttfts) / len(ttfts)) if ttfts else None,
        "avg_total_s": (sum(totals) / len(totals)) if totals else None,
        "last_ttft_s": history[-1].get("ttft_s") if history else None,
        "last_total_s": history[-1].get("total_s") if history else None,
    }


# EKOAHAM provider pricing for claude-sonnet-5-5 ($ per 1M tokens).
# Derived from Usage Logs rows; matches page totals exactly:
# 63951 in / 907 out -> $0.0274 ; 1482850 in / 7908 out -> $0.6090.
DEFAULT_PRICE_IN_PER_M = 0.40
DEFAULT_PRICE_OUT_PER_M = 2.00


def get_pricing(cfg: dict = None) -> tuple:
    """Return (input_rate, output_rate) in $ per 1M tokens.

    Config (`price_in_per_m` / `price_out_per_m` in ~/.ekocode_config.json)
    overrides the EKOAHAM claude-sonnet-5-5 defaults above.
    """
    cfg = cfg or {}
    def _rate(key, default):
        try:
            v = cfg.get(key)
            return float(v) if v not in (None, "") else default
        except Exception:
            return default
    return _rate("price_in_per_m", DEFAULT_PRICE_IN_PER_M), _rate("price_out_per_m", DEFAULT_PRICE_OUT_PER_M)


def request_cost(billed_in: int, billed_out: int, price_in, price_out):
    """$ cost for one request, or None when pricing is not configured."""
    if price_in is None and price_out is None:
        return None
    cost = 0.0
    if price_in:
        cost += (billed_in or 0) / 1_000_000 * price_in
    if price_out:
        cost += (billed_out or 0) / 1_000_000 * price_out
    return cost


def format_request_line(metric: dict, quota: dict, price_in=None, price_out=None) -> str:
    """One-line real-time accounting readout printed after every request."""
    src = metric.get("usage_source") or "estimated"
    src_tag = "provider" if src == "provider" else "est."
    ttft = fmt_ms(metric.get("ttft_s"))
    tot = fmt_ms(metric.get("total_s"))
    tps = metric.get("tps")
    tps_part = f" • {tps:.1f} tok/s" if tps else ""
    cost_v = request_cost(metric.get("billed_in") or 0, metric.get("billed_out") or 0, price_in, price_out)
    cost_part = f" • ${cost_v:.4f}" if cost_v is not None else ""
    return (
        f"{C.DARK_GRAY}  ⚡ #{metric.get('seq', '?')} ↑{fmt_tokens(metric.get('billed_in') or 0)} "
        f"↓{fmt_tokens(metric.get('billed_out') or 0)} tok (billed {fmt_tokens(metric.get('billed_total') or 0)}, {src_tag})"
        f"{cost_part} • TTFT {ttft} • total {tot}{tps_part}"
        f" • quota {fmt_tokens(quota.get('billed_total') or 0)} tok / {quota.get('requests', 0)} req{C.RESET}"
    )


def compact_messages(client, model: str, messages: list, fresh_messages) -> tuple:
    """AI-summarize history into [system, summary-assistant]. Returns (new_messages, summary)."""
    summary_req = messages + [{
        "role": "user",
        "content": (
            "Summarize our work so far in concise bullet points for continuing "
            "this coding session: user goals, files modified, key decisions, "
            "current state, and next steps. Omit raw tool dumps."
        ),
    }]
    res = client.chat_completion(model=model, messages=summary_req, stream=False)
    summary = (res.get("content") or "").strip()
    new_messages = fresh_messages() + [{
        "role": "assistant",
        "content": f"[Compacted session summary]\n{summary}",
    }]
    return new_messages, summary


# ---------------------------------------------------------------------------
# 24-Bit True-Color 22x14 Outlined Chibi Pixel Axolotl (Half-Block Renderer)
# ---------------------------------------------------------------------------

AXO_PALETTE = {
    ".": None,                  # Transparent
    "O": (48, 26, 54),          # Soft dark plum outline (frames chibi head cleanly)
    "G": (228, 62, 142),        # Deep magenta-pink gills
    "g": (255, 128, 188),       # Bright pink gill tips
    "H": (255, 224, 236),       # Soft forehead highlight
    "P": (255, 194, 218),       # Pastel pink skin
    "p": (238, 146, 186),       # Shaded pink body/tail
    "B": (255, 118, 162),       # Rosy blush cheeks
    "E": (20, 18, 34),          # Shiny dark eyes
    "W": (255, 255, 255),       # Eye sparkle
    "M": (110, 48, 82),         # Cute mouth / happy eyes
    "C": (56, 224, 255),        # Cyan '?' & laptop '</>'
    "Y": (255, 215, 64),        # Gold sparkles / '!'
    "L": (108, 124, 150),       # Laptop bezel
    "D": (28, 38, 56),          # Laptop screen
    "S": (56, 189, 248),        # Blue sweat drop
}

# 22 wide x 14 tall -> 7 crisp terminal rows x 22 columns!
AXO_SPRITES = {
    "idle": [
        "......................",
        "......................",
        ".g..................g.",
        "..gG..OOOOOOOOOO..Gg..",
        "..GG.OPPHHHHHHPPO.GG..",
        "gGG.OPPPPPPPPPPPPO.GGg",
        ".GG.OPWEPPPPPPWEPO.GG.",
        "gGG.OPEEPPPPPPEEPO.GGg",
        "..G.OPBBPPMMPPBBPO.G..",
        ".....OOPPPPPPPPOO.....",
        "...p..OPPPppPPPO......",
        "..pP.OPPPPPPPPPPO.....",
        "...pp.OpPOOOOpPO......",
        ".......OO....OO.......",
    ],
    "thinking": [
        "................CCC...",
        "..................C...",
        ".g..............CC..g.",
        "..gG..OOOOOOOOOOC.Gg..",
        "..GG.OPPHHHHHHPPO.GG..",
        "gGG.OPPPPPPPPPPPPO.GGg",
        ".GG.OPWEPPPPPPWEPO.GG.",
        "gGG.OPEEPPPPPPEEPO.GGg",
        "..G.OPBBPPMMPPBBPO.G..",
        ".....OOPPPPPPPPOO.....",
        "...p..OPPPppPPPO......",
        "..pP.OPPPPPPPPPPO.....",
        "...pp.OpPOOOOpPO......",
        ".......OO....OO.......",
    ],
    "working": [
        "......................",
        "......................",
        ".g..................g.",
        "..gG..OOOOOOOOOO..Gg..",
        "..GG.OPPHHHHHHPPO.GG..",
        "gGG.OPPPPPPPPPPPPO.GGg",
        ".GG.OPWEPPPPPPWEPO.GG.",
        "gGG.OPEEPPPPPPEEPO.GGg",
        "..G.OPBBPPMMPPBBPO.G..",
        ".....LLLLLLLLLLLL.....",
        "...p.LDDCDDDDCDDL.....",
        "..pP.LDDCCDDCCDDL.....",
        "...ppLLLLLLLLLLLL.....",
        "......................",
    ],
    "happy": [
        ".............Y.Y.Y....",
        ".............Y.Y......",
        ".g..................g.",
        "..gG..OOOOOOOOOO..Gg..",
        "..GG.OPPHHHHHHPPO.GG..",
        "gGG.OPPPPPPPPPPPPO.GGg",
        ".GG.OPMMPPPPPPMMPO.GG.",
        "gGG.OPBBPPMMPPBBPO.GGg",
        "..G.pOPPPPPPPPPPOp.G..",
        "...pP.OOPPPPPPOO.Pp...",
        "....p..OPPPPPPO..p....",
        "...pp..OPPPPPPO.......",
        ".......OpPOOpPO.......",
        ".......OO....OO.......",
    ],
    "success": [
        "..Y..............Y....",
        "....Y..........Y......",
        ".g..................g.",
        "..gG..OOOOOOOOOO..Gg..",
        "..GG.OPPHHHHHHPPO.GG..",
        "gGG.OPPPPPPPPPPPPO.GGg",
        ".GG.OPMMPPPPPPMMPO.GG.",
        "gGG.OPBBPPMMPPBBPO.GGg",
        ".Y..pOPPPPPPPPPPOp..Y.",
        "...pP.OOPPPPPPOO.Pp...",
        "....p..OPPPPPPO..p....",
        "...pp..OPPPPPPO.......",
        ".......OpPOOpPO.......",
        ".......OO....OO.......",
    ],
    "error": [
        "......................",
        "..............S.......",
        ".g...........WS.....g.",
        "..gG..OOOOOOOSSOO.Gg..",
        "..GG.OPPHHHHHHPPO.GG..",
        "gGG.OPPPPPPPPPPPPO.GGg",
        ".GG.OPWEPPPPPPWEPO.GG.",
        "gGG.OPEEPPPPPPEEPO.GGg",
        "..G.OPBBPPMPPPBBPO.G..",
        ".....OOPPPPPPPPOO.....",
        "...p..OPPPppPPPO......",
        "..pP.OPPPPPPPPPPO.....",
        "...pp.OpPOOOOpPO......",
        ".......OO....OO.......",
    ],
}


def render_pixel_sprite(grid: list) -> list:
    lines = []
    for y in range(0, len(grid), 2):
        top_row = grid[y]
        bot_row = grid[y + 1] if y + 1 < len(grid) else "." * len(top_row)
        out = []
        for x in range(len(top_row)):
            t = AXO_PALETTE.get(top_row[x])
            b = AXO_PALETTE.get(bot_row[x])
            if t is None and b is None:
                out.append(" ")
            elif t is not None and b is None:
                out.append(f"\033[38;2;{t[0]};{t[1]};{t[2]}m▀\033[0m")
            elif t is None and b is not None:
                out.append(f"\033[38;2;{b[0]};{b[1]};{b[2]}m▄\033[0m")
            else:
                out.append(
                    f"\033[38;2;{t[0]};{t[1]};{t[2]}m"
                    f"\033[48;2;{b[0]};{b[1]};{b[2]}m▀\033[0m"
                )
        lines.append("".join(out))
    return lines


def _clear_lines(n: int):
    for _ in range(n):
        sys.stdout.write("\033[1A\033[2K")
    sys.stdout.flush()


def animate_welcome(base_url: str, model: str, git_branch: str, state: dict):
    """Plays the outlined Pixel Axolotl boot animation inside a clean cyan/gold card."""
    box_inner = 76
    cwd_short = str(Path.cwd())
    if len(cwd_short) > 46:
        cwd_short = "..." + cwd_short[-43:]

    branch_badge = f"{C.BLUE}⎇ {git_branch}{C.RESET}" if git_branch != "(none)" else f"{C.GRAY}no git{C.RESET}"
    if state["plan_mode"]:
        mode_badge = f"{C.YELLOW}PLAN MODE{C.RESET}"
    elif state["auto_approve"]:
        mode_badge = f"{C.GREEN}SAFE AUTO{C.RESET}"
    else:
        mode_badge = f"{C.CYAN}ASK MODE{C.RESET}"

    info_lines = [
        f"{C.BOLD}{C.WHITE}Ekocode{C.RESET} {C.GRAY}v{APP_VERSION}{C.RESET}",
        f"{C.CYAN}{model or '(select model)'}{C.RESET}  {C.DARK_GRAY}•{C.RESET}  {mode_badge}",
        f"{C.GRAY}{cwd_short}{C.RESET}",
        f"{branch_badge}  {C.DARK_GRAY}•{C.RESET}  {C.GREEN}🛡 Safety Shield ON{C.RESET}",
        f"{C.GRAY}Endpoint: {base_url}{C.RESET}",
        f"{C.GRAY}Self-Evolve: {C.AMBER}/upgrade <idea>{C.GRAY}  •  {C.CYAN}/reload{C.GRAY}  •  {C.CYAN}/rollback{C.RESET}",
        f"{C.GRAY}Commands: {C.CYAN}/feat{C.GRAY} (all)  •  {C.CYAN}/chats{C.GRAY} (saved chats)  •  {C.CYAN}/memory{C.GRAY}  •  {C.CYAN}@file{C.GRAY}  •  {C.CYAN}!cmd{C.RESET}",
    ]

    top = f"{C.DARK_GRAY}╭{'─' * box_inner}╮{C.RESET}"
    bot = f"{C.DARK_GRAY}╰{'─' * box_inner}╯{C.RESET}"

    sequence = ["idle", "working", "happy", "success", "idle"]
    first = True
    print()
    for mood in sequence:
        if not first:
            _clear_lines(9)
        first = False
        sprite_rows = render_pixel_sprite(AXO_SPRITES[mood])
        print(top)
        for i in range(7):
            row = f"  {sprite_rows[i]}   {info_lines[i]}"
            row_padded = _pad_right(row, box_inner)
            print(f"{C.DARK_GRAY}│{C.RESET}{row_padded}{C.DARK_GRAY}│{C.RESET}")
        print(bot)
        time.sleep(0.18)
    print()


def show_axolotl_mood(mood: str, caption: str = ""):
    rows = render_pixel_sprite(AXO_SPRITES.get(mood, AXO_SPRITES["idle"]))
    print()
    for idx, r in enumerate(rows):
        extra = f"   {caption}" if idx == 3 and caption else ""
        print(f"  {r}{extra}")
    print()


def play_mascot_showcase():
    moods = [
        ("idle", f"{C.WHITE}Idle{C.RESET}     — Ready to code!"),
        ("thinking", f"{C.CYAN}Thinking{C.RESET} — Reading & planning..."),
        ("working", f"{C.AMBER}Working{C.RESET}  — Writing code on the laptop </>"),
        ("happy", f"{C.GOLD}Happy{C.RESET}    — Found the fix!"),
        ("success", f"{C.GREEN}Success{C.RESET}  — All checks passed!"),
        ("error", f"{C.RED}Error{C.RESET}    — Oops, let's debug that!"),
    ]
    print()
    first = True
    for mood, label in moods:
        if not first:
            _clear_lines(8)
        first = False
        rows = render_pixel_sprite(AXO_SPRITES[mood])
        for i, r in enumerate(rows):
            if i == 2:
                print(f"  {r}   {C.BOLD}{C.WHITE}Ekocode{C.RESET}")
            elif i == 4:
                print(f"  {r}   {label}")
            else:
                print(f"  {r}")
        print()
        time.sleep(0.55)


# Clean cyan/gold starburst spinner (no pink in UI!)
SPINNER_GLYPHS = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"]
THINKING_VERBS = [
    "Thinking", "Analyzing", "Coding", "Crafting",
    "Wiring", "Inspecting", "Synthesizing", "Evolving",
]


class LiveSpinner:
    """Thread-safe animated cyan/gold starburst + live timer & token counter."""

    def __init__(self, label: str = "Thinking", input_tokens: int = 0):
        self.label = label
        self.input_tokens = input_tokens
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None
        self._active = False
        self._start_time = 0.0

    def start(self):
        with self._lock:
            if self._active:
                return
            self._stop.clear()
            self._active = True
            self._start_time = time.perf_counter()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self):
        idx = 0
        verb_idx = 0
        while not self._stop.is_set():
            elapsed = time.perf_counter() - self._start_time
            glyph = SPINNER_GLYPHS[idx % len(SPINNER_GLYPHS)]
            color = C.GOLD if glyph in ("✻", "✽") else C.CYAN
            if idx > 0 and idx % 22 == 0:
                verb_idx = (verb_idx + 1) % len(THINKING_VERBS)
            verb = self.label if self.label != "Thinking" else THINKING_VERBS[verb_idx]
            tok_part = f" • ↑ {fmt_tokens(self.input_tokens)} tok" if self.input_tokens else ""
            with self._lock:
                if self._stop.is_set():
                    break
                sys.stdout.write(
                    f"\r\033[2K  {color}{glyph}{C.RESET} "
                    f"{C.AMBER}{verb}…{C.RESET} {C.GRAY}({elapsed:.1f}s{tok_part}){C.RESET}"
                )
                sys.stdout.flush()
            idx += 1
            time.sleep(0.09)

    def stop(self):
        with self._lock:
            if not self._active:
                return
            self._stop.set()
            thread = self._thread
            self._active = False
        if thread and thread.is_alive():
            thread.join(timeout=1.0)
        sys.stdout.write("\r\033[2K")
        sys.stdout.flush()


# ---------------------------------------------------------------------------
# Self-Upgrade Engine (/upgrade, /reload, /rollback)
# ---------------------------------------------------------------------------

def create_self_backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"ekocode_backup_{ts}.py"
    shutil.copy2(SELF_SCRIPT_PATH, dest)
    # Keep last 15 backups
    backups = sorted(BACKUP_DIR.glob("ekocode_backup_*.py"))
    for old in backups[:-15]:
        try:
            old.unlink()
        except Exception:
            pass
    return dest


def rollback_self_backup() -> str:
    if not BACKUP_DIR.exists():
        return ""
    backups = sorted(BACKUP_DIR.glob("ekocode_backup_*.py"))
    if not backups:
        return ""
    latest = backups[-1]
    shutil.copy2(latest, SELF_SCRIPT_PATH)
    latest.unlink()
    return latest.name


def hot_reload_self():
    """Validates syntax and hot-restarts Ekocode in the same terminal window."""
    proc = subprocess.run(
        [sys.executable, "-m", "py_compile", str(SELF_SCRIPT_PATH)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        show_axolotl_mood("error", f"{C.RED}Syntax error in {SELF_SCRIPT_PATH.name} — reload aborted!{C.RESET}")
        print(f"{C.RED}{proc.stderr.strip()}{C.RESET}")
        print(f"{C.YELLOW}Tip: Run /rollback to restore your previous working version.{C.RESET}\n")
        return
    print(f"{C.GREEN}✓ Syntax verified! Hot-reloading Ekocode...{C.RESET}\n")
    time.sleep(0.25)
    os.execv(sys.executable, [sys.executable, str(SELF_SCRIPT_PATH)] + sys.argv[1:])


# ---------------------------------------------------------------------------
# Safety Shield — Blocks Harmful / Destructive Commands Automatically
# ---------------------------------------------------------------------------

HARMFUL_COMMAND_RULES = [
    (r"(?i)\brm\s+-[a-z]*[rf][a-z]*\b", "Forced/recursive file deletion (rm -rf)"),
    (r"(?i)\b(del|erase)\b.*(/[fsq]|-[fsq])", "Forced/recursive Windows delete (del /f /s /q)"),
    (r"(?i)\b(rmdir|rd)\b.*(/[sq])", "Recursive directory deletion (rmdir /s)"),
    (r"(?i)\bremove-item\b.*(-recurse|-force)", "Recursive/forced PowerShell Remove-Item"),
    (r"(?i)\b(format|diskpart|bcdedit|mkfs|fdisk|parted|shred|cipher\s+/w)\b", "Disk/partition/boot modification"),
    (r"(?i)\bdd\s+if=", "Raw disk write (dd)"),
    (r"(?i)\b(shutdown|reboot|halt|poweroff|restart-computer|stop-computer)\b", "System shutdown/restart"),
    (r"(?i)\b(taskkill\s+/f|stop-process\s+.*-force|kill\s+-9\s+1\b)", "Forced process termination"),
    (r"(?i)\breg\s+(delete|add|import)\b", "Windows Registry modification"),
    (r"(?i)\b(icacls|takeown|net\s+user|net\s+localgroup|runas|sudo\s+)\b", "System permissions/privilege escalation"),
    (r"(?i)\bchmod\s+777\b", "Unsafe chmod 777"),
    (r"(?i)(curl|wget|irm|iwr|invoke-webrequest|invoke-restmethod)\b.*\|\s*(sh|bash|zsh|iex|invoke-expression|pwsh|powershell)", "Piping remote script directly into shell"),
    (r"(?i)\b(invoke-expression|iex)\s*[\(\s]", "Dynamic PowerShell code execution (iex)"),
    (r"(?i)\bgit\s+push\b.*(--force|-f\b)", "Destructive git force-push"),
    (r"(?i)\bgit\s+reset\s+--hard\b", "Destructive git reset --hard"),
    (r"(?i)\bgit\s+clean\b.*-[a-z]*f", "Destructive git clean -f"),
    (r"(?i)(c:\\windows|c:/windows|system32|/etc/passwd|/etc/shadow)", "Access to protected OS system path"),
    (r"(?i)\b(powershell|pwsh)\b.*(\s-enc\b|\s-encodedcommand\b)", "Encoded PowerShell execution (-enc)"),
    (r"(?i)\b(certutil\s+.*-urlcache|bitsadmin\s+.*(/transfer|/addfile))\b", "Suspicious Windows file download utility"),
    (r"(?i)\b(nc|ncat|socat)\b.*(\s-e\s|\s-c\s|/bin/)", "Reverse shell command"),
    (r"(?i)\b(curl|wget|irm|iwr|invoke-webrequest|invoke-restmethod)\b.*(\s-d\b|\s--data|\s-F\b|\s--upload-file|\s-T\b|-method\s+(post|put)\b)", "Potential HTTP data exfiltration"),
    (r"(?i):\s*\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "Fork bomb"),
]


def check_harmful_command(cmd: str) -> str:
    for pattern, reason in HARMFUL_COMMAND_RULES:
        if re.search(pattern, cmd):
            return reason
    return ""


def is_secret_path(target: Path) -> bool:
    """Block reading/writing credential files, SSH/AWS keys, and Ekocode API config."""
    resolved = target.resolve()
    name = resolved.name.lower()
    parts_low = {pt.lower() for pt in resolved.parts}
    if resolved == CONFIG_PATH.resolve():
        return True
    if name in (".env", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "id_rsa", "id_ed25519", "id_ecdsa", "credentials"):
        return True
    if name.startswith(".env.") or name.endswith((".pem", ".key", ".pfx", ".p12", ".kdbx")):
        return True
    if parts_low & {".ssh", ".aws", ".gnupg", ".kube"}:
        return True
    return False


def is_outside_workspace(target: Path) -> bool:
    try:
        target.resolve().relative_to(Path.cwd().resolve())
        return False
    except ValueError:
        return True


def is_protected_path(target: Path) -> bool:
    resolved = target.resolve()
    low = str(resolved).lower().replace("/", "\\")
    protected_prefixes = (
        "c:\\windows",
        "c:\\program files",
        "c:\\program files (x86)",
        "c:\\programdata",
        "\\etc",
        "\\usr",
        "\\bin",
        "\\system",
    )
    if any(low.startswith(p) for p in protected_prefixes):
        return True
    if resolved == Path.cwd().resolve() or ".git" in resolved.parts:
        return True
    if is_secret_path(resolved):
        return True
    return False


# ---------------------------------------------------------------------------
# Config, Clipboard, Session & Git Helpers
# ---------------------------------------------------------------------------

def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        if os.name != "nt":
            os.chmod(CONFIG_PATH, 0o600)
    except Exception as e:
        print(f"{C.YELLOW}Warning: could not save config: {e}{C.RESET}")


def save_session_snapshot(messages: list, model: str, state: dict):
    try:
        payload = {
            "id": state.get("session_id") or _new_session_id(),
            "title": state.get("session_title") or _session_title(messages),
            "model": model,
            "cwd": str(Path.cwd()),
            "saved_at": time.time(),
            "prompt_tokens": state["prompt_tokens"],
            "completion_tokens": state["completion_tokens"],
            "tasks": state.get("tasks") or [],
            "messages": sanitize_messages_for_save(messages[1:]),
        }
        SESSION_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        # Mirror into the named-session store so /chats can list & reopen it.
        try:
            SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
            (SESSIONS_DIR / f"{payload['id']}.json").write_text(
                json.dumps(payload, indent=2), encoding="utf-8"
            )
        except Exception:
            pass
        state["session_id"] = payload["id"]
        state["session_title"] = payload["title"]
    except Exception:
        pass


def _new_session_id() -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    suffix = re.sub(r"[^a-z0-9]+", "", os.urandom(3).hex())[:6]
    return f"{stamp}-{suffix}"


def _session_title(messages: list) -> str:
    """Derive a short chat title from the first user message."""
    for m in messages[1:]:
        if m.get("role") == "user":
            text = content_to_text(m.get("content")).strip().replace("\n", " ")
            text = re.sub(r"\s+", " ", text)
            if text:
                return text[:72] + ("…" if len(text) > 72 else "")
    return "Untitled chat"


def list_saved_sessions(limit: int = 50) -> list:
    """Return saved-session metadata (newest first) from the session store."""
    sessions = []
    try:
        paths = sorted(SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if SESSIONS_DIR.exists() else []
    except Exception:
        paths = []
    for p in paths[:limit]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        sessions.append({
            "id": data.get("id") or p.stem,
            "title": data.get("title") or "Untitled chat",
            "saved_at": data.get("saved_at") or p.stat().st_mtime,
            "model": data.get("model") or "",
            "cwd": data.get("cwd") or "",
            "count": len(data.get("messages") or []),
            "path": p,
        })
    # Legacy fallback: surface the old single auto-save file if the store is empty.
    if not sessions and SESSION_PATH.exists():
        try:
            data = json.loads(SESSION_PATH.read_text(encoding="utf-8"))
            sessions.append({
                "id": data.get("id") or "last",
                "title": data.get("title") or _session_title([{"role": "system", "content": ""}] + (data.get("messages") or [])),
                "saved_at": data.get("saved_at") or SESSION_PATH.stat().st_mtime,
                "model": data.get("model") or "",
                "cwd": data.get("cwd") or "",
                "count": len(data.get("messages") or []),
                "path": SESSION_PATH,
            })
        except Exception:
            pass
    return sessions


def load_saved_session(ref: str):
    """Load a saved session by id, number (from /chats), or title substring.

    Returns (payload, session_id) or (None, None).
    """
    ref = (ref or "").strip()
    if not ref:
        ref = "last"
    sessions = list_saved_sessions()
    target = None
    if ref.isdigit():
        idx = int(ref) - 1
        if 0 <= idx < len(sessions):
            target = sessions[idx]
    if target is None:
        for s in sessions:
            if s["id"].lower() == ref.lower():
                target = s
                break
    if target is None and ref.lower() in ("last", "latest", "recent"):
        target = sessions[0] if sessions else None
    if target is None:
        matches = [s for s in sessions if ref.lower() in s["title"].lower()]
        if len(matches) == 1:
            target = matches[0]
        elif len(matches) > 1:
            return None, "ambiguous"
    if target is None:
        return None, None
    try:
        data = json.loads(target["path"].read_text(encoding="utf-8"))
    except Exception:
        return None, None
    return data, target["id"]


def delete_saved_session(ref: str) -> bool:
    ref = (ref or "").strip()
    sessions = list_saved_sessions()
    target = None
    if ref.isdigit():
        idx = int(ref) - 1
        if 0 <= idx < len(sessions):
            target = sessions[idx]
    if target is None:
        for s in sessions:
            if s["id"].lower() == ref.lower():
                target = s
                break
    if target is None and ref.lower() in ("last", "latest", "recent"):
        target = sessions[0] if sessions else None
    if target is None:
        matches = [s for s in sessions if ref.lower() in s["title"].lower()]
        if len(matches) == 1:
            target = matches[0]
    if target is None:
        return False
    try:
        target["path"].unlink()
        return True
    except Exception:
        return False


def load_memory() -> list:
    """Load long-term memory facts (list of strings) from disk."""
    if MEMORY_PATH.exists():
        try:
            data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            facts = data.get("facts") if isinstance(data, dict) else data
            if isinstance(facts, list):
                return [str(f).strip() for f in facts if str(f).strip()]
        except Exception:
            pass
    return []


def save_memory(facts: list) -> None:
    try:
        MEMORY_PATH.write_text(
            json.dumps({"facts": facts, "updated_at": time.time()}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Self-Added Utilities (/sysinfo /calc /hash /pass /timer /note)
# ---------------------------------------------------------------------------

def load_notes() -> list:
    """Load scratchpad notes from disk (separate from /remember memory)."""
    if NOTES_PATH.exists():
        try:
            data = json.loads(NOTES_PATH.read_text(encoding="utf-8"))
            notes = data.get("notes") if isinstance(data, dict) else data
            if isinstance(notes, list):
                return [str(n).strip() for n in notes if str(n).strip()]
        except Exception:
            pass
    return []


def save_notes(notes: list) -> None:
    try:
        NOTES_PATH.write_text(
            json.dumps({"notes": notes, "updated_at": time.time()}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def _fmt_bytes(n) -> str:
    try:
        n = float(n)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def print_sysinfo() -> None:
    """Machine dashboard: CPU, RAM, disks, Python, cwd, git branch."""
    print(f"\n{C.AMBER}{C.BOLD}  == System Info =={C.RESET}")
    cpu = platform.processor() or "unknown CPU"
    print(f"  {C.CYAN}CPU:{C.RESET}      {cpu}  ({os.cpu_count() or '?'} logical)")
    print(f"  {C.CYAN}OS:{C.RESET}       {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"  {C.CYAN}Python:{C.RESET}   {platform.python_version()}  •  {sys.executable}")
    # RAM via ctypes MEMORYSTATUSEX (Windows) — stdlib only, no psutil
    try:
        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        ms = _MS()
        ms.dwLength = ctypes.sizeof(_MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            total, avail = ms.ullTotalPhys, ms.ullAvailPhys
            pct = (100.0 * (total - avail) / total) if total else 0.0
            bar_n = int(pct / 5)
            bar = "#" * bar_n + "-" * (20 - bar_n)  # ASCII bar: cp1252-safe
            print(f"  {C.CYAN}RAM:{C.RESET}      {_fmt_bytes(total - avail)} / {_fmt_bytes(total)} used ({pct:.0f}%)  [{bar}]")
        else:
            raise OSError("GlobalMemoryStatusEx failed")
    except Exception:
        print(f"  {C.CYAN}RAM:{C.RESET}      (unavailable on this OS)")
    for drv in ("C:\\", "E:\\"):
        try:
            du = shutil.disk_usage(drv)
            pct = (100.0 * du.used / du.total) if du.total else 0.0
            print(f"  {C.CYAN}Disk {drv}{C.RESET}  {_fmt_bytes(du.free)} free / {_fmt_bytes(du.total)} ({pct:.0f}% used)")
        except Exception:
            pass
    print(f"  {C.CYAN}CWD:{C.RESET}      {Path.cwd()}")
    try:
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        branch = ""
    print(f"  {C.CYAN}Git branch:{C.RESET} {branch or '(not a repo)'}\n")


def safe_calc(expr: str):
    """Evaluate a simple arithmetic expression safely (AST whitelist)."""
    import ast as _ast
    tree = _ast.parse(expr, mode="eval")
    allowed_nodes = (_ast.Expression, _ast.BinOp, _ast.UnaryOp, _ast.Load,
                     _ast.Add, _ast.Sub, _ast.Mult, _ast.Div, _ast.FloorDiv,
                     _ast.Mod, _ast.Pow, _ast.USub, _ast.UAdd)
    allowed_funcs = {"abs": abs, "round": round, "min": min, "max": max}
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Call):
            if not (isinstance(node.func, _ast.Name) and node.func.id in allowed_funcs):
                raise ValueError("only abs/round/min/max calls allowed")
        elif isinstance(node, _ast.Name):
            if node.id not in allowed_funcs and node.id not in ("pi", "e"):
                raise ValueError(f"name '{node.id}' not allowed")
        elif isinstance(node, _ast.Constant):
            if not isinstance(node.value, (int, float)):
                raise ValueError("only numbers allowed")
        elif not isinstance(node, allowed_nodes):
            raise ValueError(f"element not allowed: {type(node).__name__}")
    return eval(compile(tree, "<calc>", "eval"), {"__builtins__": {}}, {**allowed_funcs, "pi": 3.141592653589793, "e": 2.718281828459045})


def gen_password(length: int = 16) -> str:
    """Cryptographically secure password (specials without ambiguous chars)."""
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()-_=+?"
    if length < 4:
        length = 4
    if length > 128:
        length = 128
    return "".join(secrets.choice(alphabet) for _ in range(length))


def parse_timer_seconds(arg: str) -> int:
    """Parse '25m', '90s', '1h30m', '2h', plain seconds '300'. Returns seconds or 0."""
    arg = arg.strip().lower()
    if not arg:
        return 0
    if arg.isdigit():
        return int(arg)
    total = 0
    found = False
    for num, unit in re.findall(r"(\d+)\s*(h|m|s)", arg):
        found = True
        mult = {"h": 3600, "m": 60, "s": 1}[unit]
        total += int(num) * mult
    return total if found else 0


def _timer_worker(seconds: int, label: str) -> None:
    end = time.time() + seconds
    while True:
        remain = int(end - time.time())
        if remain <= 0:
            break
        time.sleep(min(remain, 60))
    msg = f"Timer done{f' - {label}' if label else ''}!"
    print(f"\n{C.AMBER}{C.BOLD}  {msg}{C.RESET}")
    try:
        import winsound
        for _ in range(3):
            winsound.Beep(880, 300)
            time.sleep(0.15)
    except Exception:
        print("\a", end="", flush=True)


def memory_context_block() -> str:
    """Render saved long-term memory facts for injection into the system prompt."""
    facts = load_memory()
    if not facts:
        return ""
    lines = "\n".join(f"  - {f}" for f in facts[:40])
    return (
        "\nLong-term memory (facts the user asked you to remember across sessions — "
        f"use these naturally, they may be outdated so confirm if unsure):\n{lines}\n"
    )


def copy_to_clipboard(text: str) -> bool:
    try:
        if os.name == "nt":
            subprocess.run(["clip"], input=text.encode("utf-16le"), check=True)
            return True
        elif sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
            return True
        else:
            subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode("utf-8"), check=True)
            return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Screenshot / Image Input (multimodal: @image.png mentions & /paste)
# ---------------------------------------------------------------------------

def load_image_part(path: Path):
    """Read an image file into an OpenAI-style multimodal content part."""
    mime = IMAGE_MIME.get(path.suffix.lower())
    if not mime:
        return None, f"unsupported image type '{path.suffix}'"
    try:
        data = path.read_bytes()
    except Exception as e:
        return None, f"could not read image: {e}"
    if not data:
        return None, "image file is empty"
    if len(data) > MAX_IMAGE_BYTES:
        return None, f"image too large ({len(data) // 1024} KB, max {MAX_IMAGE_BYTES // 1024} KB)"
    b64 = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}, None


def grab_clipboard_image():
    """Save the image currently on the clipboard to a temp file. Returns Path or None."""
    tmp = Path(tempfile.gettempdir()) / f"ekocode_paste_{int(time.time() * 1000)}.png"
    try:
        if os.name == "nt":
            safe_tmp = str(tmp).replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "Add-Type -AssemblyName System.Drawing;"
                "$img=[System.Windows.Forms.Clipboard]::GetImage();"
                f"if($img -ne $null){{$img.Save('{safe_tmp}',[System.Drawing.Imaging.ImageFormat]::Png);'OK'}}else{{'EMPTY'}}"
            )
            r = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps],
                capture_output=True, text=True, timeout=20,
            )
            if r.stdout.strip() == "OK" and tmp.exists():
                return tmp
            return None
        elif sys.platform == "darwin":
            r = subprocess.run(["pngpaste", str(tmp)], capture_output=True, timeout=20)
            return tmp if r.returncode == 0 and tmp.exists() else None
        else:
            r = subprocess.run(
                ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"],
                capture_output=True, timeout=20,
            )
            if r.returncode == 0 and r.stdout:
                tmp.write_bytes(r.stdout)
                return tmp
            return None
    except Exception:
        return None


def content_to_text(content):
    """Flatten multimodal content parts into plain text (drops image bytes)."""
    if not isinstance(content, list):
        return content or ""
    out = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            out.append(part.get("text") or "")
        else:
            out.append("[image attached]")
    return "\n".join(p for p in out if p)


def sanitize_messages_for_save(msgs: list) -> list:
    """Strip raw image payloads before persisting a session to disk."""
    cleaned = []
    for m in msgs:
        if isinstance(m.get("content"), list):
            m = dict(m)
            m["content"] = content_to_text(m["content"])
        cleaned.append(m)
    return cleaned


def clean_api_key(raw: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", raw or "").strip()
    if cleaned.lower().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    return cleaned


def get_git_branch() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=3, cwd=str(Path.cwd()),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return "(none)"


def load_project_instructions() -> str:
    for fname in ("EKOCODE.md", "AGENTS.md", "EKOCLOUD.md", "README.md"):
        p = Path.cwd() / fname
        if p.exists() and p.is_file():
            try:
                content = p.read_text(encoding="utf-8", errors="replace")[:4000]
                return f"\nProject instructions ({fname}):\n{content}\n"
            except Exception:
                pass
    return ""


def _flush_stdin():
    if os.name == "nt":
        try:
            while msvcrt.kbhit():
                msvcrt.getwch()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# OpenAI-Compatible HTTP Client (SSE streaming + stream_options usage)
# ---------------------------------------------------------------------------

class APIClient:
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = clean_api_key(api_key)
        self.supports_stream_options = True

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": f"Ekocode/{APP_VERSION}",
        }

    def list_models(self, timeout: int = 15) -> list:
        url = f"{self.base_url}/models"
        req = urllib.request.Request(url, headers=self._headers(), method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = []
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            for m in data["data"]:
                if isinstance(m, dict) and m.get("id"):
                    models.append(m["id"])
        elif isinstance(data, list):
            for m in data:
                if isinstance(m, str):
                    models.append(m)
                elif isinstance(m, dict) and m.get("id"):
                    models.append(m["id"])
        return sorted(set(models))

    def chat_completion(
        self,
        model: str,
        messages: list,
        tools: list = None,
        stream: bool = True,
        timeout: int = 120,
        on_token=None,
    ) -> dict:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "stream": stream,
        }
        if stream and self.supports_stream_options:
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=self._headers(), method="POST")

        try:
            resp_ctx = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if stream and self.supports_stream_options and e.code == 400:
                self.supports_stream_options = False
                payload.pop("stream_options", None)
                body = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers=self._headers(), method="POST")
                resp_ctx = urllib.request.urlopen(req, timeout=timeout)
            else:
                raise

        with resp_ctx as resp:
            if not stream:
                data = json.loads(resp.read().decode("utf-8"))
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                return {
                    "content": msg.get("content") or "",
                    "tool_calls": msg.get("tool_calls") or [],
                    "usage": data.get("usage") or {},
                }

            content_type = resp.headers.get("Content-Type", "")
            if "application/json" in content_type:
                data = json.loads(resp.read().decode("utf-8"))
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                text = msg.get("content") or ""
                if text and on_token:
                    on_token(text)
                return {
                    "content": text,
                    "tool_calls": msg.get("tool_calls") or [],
                    "usage": data.get("usage") or {},
                }

            content_parts = []
            tool_calls_map = {}
            usage = {}

            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if chunk.get("usage"):
                    usage = chunk["usage"]

                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}

                piece = delta.get("content")
                if piece:
                    content_parts.append(piece)
                    if on_token:
                        on_token(piece)

                for tc in delta.get("tool_calls") or []:
                    idx = tc.get("index", 0)
                    if idx not in tool_calls_map:
                        tool_calls_map[idx] = {
                            "id": tc.get("id") or f"call_{idx}",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        }
                    entry = tool_calls_map[idx]
                    if tc.get("id"):
                        entry["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        entry["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        entry["function"]["arguments"] += fn["arguments"]

        ordered_tcs = [tool_calls_map[k] for k in sorted(tool_calls_map.keys())]
        return {
            "content": "".join(content_parts),
            "tool_calls": ordered_tcs,
            "usage": usage,
        }


# ---------------------------------------------------------------------------
# MCP (Model Context Protocol) Connector Client — stdio JSON-RPC
# Servers are declared in mcp_config.json (next to this file) and their tools
# are exposed to the model dynamically as mcp_<server>_<tool>.
# ---------------------------------------------------------------------------

def load_mcp_config() -> dict:
    """Load MCP server definitions from the script directory."""
    if MCP_CONFIG_PATH.exists():
        try:
            data = json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8"))
            servers = data.get("mcpServers") or {}
            if isinstance(servers, dict):
                return servers
        except Exception:
            pass
    return {}


def _mcp_env_with_defaults() -> dict:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return env


class MCPServer:
    """Minimal MCP stdio client: initialize -> tools/list -> tools/call."""

    def __init__(self, name: str, cfg: dict):
        self.name = name
        self.command = cfg.get("command", "")
        self.args = cfg.get("args") or []
        self.env = {**_mcp_env_with_defaults(), **{k: str(v) for k, v in (cfg.get("env") or {}).items()}}
        self.proc = None
        self._next_id = 1
        self.tools = []
        self.error = ""

    def _send(self, payload: dict):
        line = json.dumps(payload) + "\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

    def _recv(self):
        line = self.proc.stdout.readline()
        if not line:
            err = ""
            try:
                err = self.proc.stderr.readline()
            except Exception:
                pass
            raise RuntimeError(f"MCP server '{self.name}' closed the connection. {err.strip()}")
        return json.loads(line)

    def _request(self, method: str, params: dict = None, timeout_ok: bool = True):
        req_id = self._next_id
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})
        while True:
            msg = self._recv()
            if msg.get("id") != req_id:
                continue  # skip notifications / out-of-order frames
            if "error" in msg:
                raise RuntimeError(f"MCP '{self.name}' {method} failed: {msg['error']}")
            return msg.get("result") or {}

    def start(self):
        if not self.command:
            self.error = "no command configured"
            return False
        try:
            self.proc = subprocess.Popen(
                [self.command] + [str(a) for a in self.args],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", env=self.env,
                cwd=str(Path(__file__).resolve().parent),
            )
        except Exception as e:
            self.error = str(e)
            return False
        try:
            self._request("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "Ekocode", "version": APP_VERSION},
            })
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            result = self._request("tools/list")
            self.tools = result.get("tools") or []
        except Exception as e:
            self.error = str(e)
            self.stop()
            return False
        return True

    def call_tool(self, tool_name: str, arguments: dict) -> str:
        if not self.proc or self.proc.poll() is not None:
            if not self.start():
                return f"MCP server '{self.name}' unavailable: {self.error}"
        try:
            result = self._request("tools/call", {"name": tool_name, "arguments": arguments or {}})
        except Exception as e:
            return f"MCP tool call failed ({self.name}.{tool_name}): {e}"
        parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text") or "")
            elif isinstance(item, dict):
                parts.append(f"[{item.get('type', 'content')}]")
        text = "\n".join(p for p in parts if p).strip()
        if result.get("isError"):
            return f"MCP error ({self.name}.{tool_name}): {text or 'unknown error'}"
        return text or "(empty result from MCP tool)"

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    self.proc.kill()
        except Exception:
            pass
        finally:
            self.proc = None


def _mcp_tool_name(server_name: str, tool_name: str) -> str:
    safe = lambda s: re.sub(r"[^a-zA-Z0-9_]", "_", s)  # noqa: E731
    return f"mcp_{safe(server_name)}_{safe(tool_name)}"[:64]


def build_mcp_tools(mcp_servers: dict) -> tuple:
    """Convert connected MCP tools into OpenAI function schemas.

    Returns (schemas, routing) where routing maps prefixed name -> (server, tool).
    """
    schemas, routing = [], {}
    for srv_name, srv in mcp_servers.items():
        for tool in getattr(srv, "tools", []) or []:
            raw_name = tool.get("name")
            if not raw_name:
                continue
            prefixed = _mcp_tool_name(srv_name, raw_name)
            params = tool.get("inputSchema") or {"type": "object", "properties": {}}
            if not isinstance(params, dict) or params.get("type") != "object":
                params = {"type": "object", "properties": {}}
            schemas.append({
                "type": "function",
                "function": {
                    "name": prefixed,
                    "description": f"[MCP:{srv_name}] {tool.get('description') or raw_name}",
                    "parameters": params,
                },
            })
            routing[prefixed] = (srv_name, raw_name)
    return schemas, routing


def connect_mcp_servers(cfg: dict = None, quiet: bool = False) -> dict:
    """Start every configured MCP server. Returns {name: MCPServer} (connected only)."""
    servers_cfg = cfg if cfg is not None else load_mcp_config()
    connected = {}
    for name, srv_cfg in servers_cfg.items():
        if not isinstance(srv_cfg, dict) or srv_cfg.get("enabled") is False:
            continue
        srv = MCPServer(name, srv_cfg)
        if srv.start():
            connected[name] = srv
            if not quiet:
                print(f"{C.GREEN}  ✓ MCP '{name}' connected ({len(srv.tools)} tools){C.RESET}")
        else:
            if not quiet:
                print(f"{C.YELLOW}  ⚠ MCP '{name}' failed to start: {srv.error[:140]}{C.RESET}")
    return connected


# ---------------------------------------------------------------------------
# Tool Schemas (12 Agentic Tools)
# ---------------------------------------------------------------------------

READ_ONLY_TOOLS = {
    "list_files", "glob_files", "read_file", "outline_file", "search_files",
    "git_status", "git_diff", "web_fetch", "web_search", "todo_write",
    "spawn_agent", "get_task_output",
    "ask_user_question", "write_plan", "exit_plan_mode",
}

SUBAGENT_READ_ONLY_TOOLS = {
    "list_files", "glob_files", "read_file", "outline_file", "search_files",
    "git_status", "git_diff", "web_fetch", "web_search",
}

PARALLEL_SAFE_TOOLS = {
    "list_files", "glob_files", "read_file", "outline_file", "search_files",
    "git_status", "git_diff", "web_fetch", "web_search", "get_task_output",
}

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and folders in a directory tree.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path (default '.')"},
                    "max_depth": {"type": "integer", "description": "Max traversal depth (default 3)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob_files",
            "description": "Find files matching a glob pattern (e.g. '*.py', '**/*.tsx').",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern to match"},
                    "path": {"type": "string", "description": "Base directory (default '.')"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file with 1-based line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to read (relative or absolute)"},
                    "start_line": {"type": "integer", "description": "Optional start line (1-based)"},
                    "end_line": {"type": "integer", "description": "Optional end line (1-based)"},
                    "force": {"type": "boolean", "description": "Bypass Token Saver unchanged-file cache"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create a new file or overwrite an existing file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Target file path"},
                    "content": {"type": "string", "description": "Full file content"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Surgically replace exact text in an existing file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to edit"},
                    "old_text": {"type": "string", "description": "Exact existing text to replace"},
                    "new_text": {"type": "string", "description": "Replacement text"},
                    "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false)"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete a file from the workspace (restorable via /undo).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to delete"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Grep/regex search across project files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Text or regex pattern"},
                    "path": {"type": "string", "description": "Directory to search (default '.')"},
                    "file_glob": {"type": "string", "description": "Optional filename filter like '*.py'"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Execute a safe shell/terminal command in the current working directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Command to execute"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_status",
            "description": "Get git branch, working tree status, and last 5 commits.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_diff",
            "description": "Show git diff for unstaged or staged changes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "staged": {"type": "boolean", "description": "Show staged diff (--cached) if true"},
                    "path": {"type": "string", "description": "Optional specific file path"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": "Fetch a webpage or documentation URL and return extracted plain text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full http:// or https:// URL"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "todo_write",
            "description": "Create or update a visible multi-step task checklist for complex work.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "description": "Full ordered list of tasks",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "status": {
                                    "type": "string",
                                    "enum": ["pending", "in_progress", "done"],
                                },
                            },
                            "required": ["title", "status"],
                        },
                    },
                },
                "required": ["tasks"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_agent",
            "description": (
                "Delegate a self-contained task to a sub-agent with its own fresh context. "
                "Use explore/plan/review for read-only analysis, or general for full tool access. "
                "Returns only a concise summary."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Clear task instructions for the sub-agent"},
                    "agent_type": {
                        "type": "string",
                        "enum": ["explore", "plan", "review", "general"],
                        "description": "Sub-agent mode (default 'general'; explore/plan/review are read-only)",
                    },
                    "max_steps": {
                        "type": "integer",
                        "description": "Max tool-calling steps (default 12, max 25)",
                    },
                    "background": {
                        "type": "boolean",
                        "description": "Run sub-agent in background and return task_id immediately (default false)",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command_background",
            "description": "Start a safe shell command in the background (non-blocking) and return its task_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Command to execute in the background"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_task_output",
            "description": "Get status (running/done/failed) and recent output tail for a background task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "Background task ID returned by run_command_background"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kill_task",
            "description": "Terminate a running background task by task_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "Background task ID to terminate"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user_question",
            "description": "Ask the user a structured question with numbered options (plus optional custom input) mid-task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "Question to ask the user"},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of choices",
                    },
                    "allow_custom": {
                        "type": "boolean",
                        "description": "Allow custom free-text answer (default true)",
                    },
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_plan",
            "description": "Write or update the current plan in .ekocode/plan.md (allowed in Plan Mode).",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Markdown plan content"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "exit_plan_mode",
            "description": "Present the plan to the user for approval and exit Plan Mode if approved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Brief summary of the plan to approve"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for documentation, errors, or up-to-date info and return concise results.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "num_results": {"type": "integer", "description": "Max results (default 5, max 8)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "outline_file",
            "description": "Get a compact symbol outline (classes, functions, line numbers) of a source file to save tokens before read_file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to outline"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "multi_edit",
            "description": "Apply multiple exact text replacements to a single file atomically in one call.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Target file path"},
                    "edits": {
                        "type": "array",
                        "description": "Ordered list of {old_text, new_text, replace_all?} edits",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old_text": {"type": "string"},
                                "new_text": {"type": "string"},
                                "replace_all": {"type": "boolean"},
                            },
                            "required": ["old_text", "new_text"],
                        },
                    },
                },
                "required": ["path", "edits"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "notebook_edit",
            "description": "Replace, insert, or delete a cell in a Jupyter .ipynb notebook file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to .ipynb file"},
                    "cell_index": {"type": "integer", "description": "0-based cell index (default 0)"},
                    "action": {"type": "string", "enum": ["replace", "insert", "delete"], "description": "Edit action (default replace)"},
                    "cell_type": {"type": "string", "enum": ["code", "markdown"], "description": "Cell type (default code)"},
                    "source": {"type": "string", "description": "New cell source text"},
                },
                "required": ["path"],
            },
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Execution, Safe Auto-Approve, Diffs & Undo Checkpoints
# ---------------------------------------------------------------------------

def _resolve_path(rel_path: str) -> Path:
    p = Path(rel_path)
    return p.resolve() if p.is_absolute() else (Path.cwd() / p).resolve()


def _print_diff(old: str, new: str, filename: str) -> None:
    diff = list(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
            n=2,
        )
    )
    if not diff:
        print(f"{C.GRAY}  (no changes){C.RESET}")
        return
    for line in diff[:50]:
        line_clean = line.rstrip("\n")
        if line.startswith("+") and not line.startswith("+++"):
            print(f"{C.GREEN}  {line_clean}{C.RESET}")
        elif line.startswith("-") and not line.startswith("---"):
            print(f"{C.RED}  {line_clean}{C.RESET}")
        elif line.startswith("@@"):
            print(f"{C.CYAN}  {line_clean}{C.RESET}")
        else:
            print(f"{C.GRAY}  {line_clean}{C.RESET}")
    if len(diff) > 50:
        print(f"{C.GRAY}  ... ({len(diff) - 50} more diff lines){C.RESET}")


def _confirm(prompt: str, allow_always: bool = False) -> str:
    _flush_stdin()
    opts = (
        f"{C.GREEN}[y]{C.YELLOW} Yes  {C.CYAN}[a]{C.YELLOW} Safe-Auto  {C.RED}[n]{C.YELLOW} No"
        if allow_always
        else f"{C.GREEN}[y]{C.YELLOW} Yes  {C.RED}[n]{C.YELLOW} No"
    )
    sys.stdout.write(f"\n  {C.YELLOW}▸ {prompt}  {opts}: {C.RESET}")
    sys.stdout.flush()

    if os.name == "nt" and sys.stdin.isatty():
        while True:
            ch = msvcrt.getwch()
            if ch in ("\x03", "\x1b"):
                print(f"{C.RED}No{C.RESET}")
                return "n"
            low = ch.lower()
            if low == "y":
                print(f"{C.GREEN}Yes{C.RESET}")
                return "y"
            if low == "n":
                print(f"{C.RED}No{C.RESET}")
                return "n"
            if allow_always and low == "a":
                print(f"{C.CYAN}Safe-Auto ON{C.RESET}")
                return "a"
    else:
        while True:
            try:
                ans = input().strip().lower()
            except (EOFError, KeyboardInterrupt):
                return "n"
            if ans in ("y", "yes"):
                return "y"
            if ans in ("n", "no", ""):
                return "n"
            if allow_always and ans in ("a", "always"):
                return "a"
            sys.stdout.write(f"  {C.YELLOW}Please type y or n: {C.RESET}")
            sys.stdout.flush()


def _record_undo(state: dict, path: Path):
    existed = path.exists()
    prev = path.read_text(encoding="utf-8", errors="replace") if existed else None
    state["undo_stack"].append({"path": str(path), "existed": existed, "content": prev})
    if len(state["undo_stack"]) > 30:
        state["undo_stack"].pop(0)


def print_tasks(tasks: list):
    if not tasks:
        print(f"{C.GRAY}  No active tasks.{C.RESET}\n")
        return
    print(f"\n{C.AMBER}{C.BOLD}  Tasks:{C.RESET}")
    for t in tasks:
        st = t.get("status", "pending")
        title = t.get("title", "")
        if st == "done":
            print(f"    {C.GREEN}✓{C.RESET} {C.GRAY}{title}{C.RESET}")
        elif st == "in_progress":
            print(f"    {C.CYAN}●{C.RESET} {C.BOLD}{title}{C.RESET}")
        else:
            print(f"    {C.DARK_GRAY}○{C.RESET} {title}")
    print()


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript).*?>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _ensure_bg_state(state: dict) -> tuple:
    if "bg_tasks" not in state or not isinstance(state["bg_tasks"], dict):
        state["bg_tasks"] = {}
    if "bg_tasks_lock" not in state or state["bg_tasks_lock"] is None:
        state["bg_tasks_lock"] = threading.Lock()
    return state["bg_tasks"], state["bg_tasks_lock"]


def _prune_bg_tasks(bg_tasks: dict, keep_finished: int = 10) -> None:
    finished = [
        (tid, info.get("finished_at") or 0.0)
        for tid, info in bg_tasks.items()
        if info.get("status") != "running"
    ]
    if len(finished) <= keep_finished:
        return
    finished.sort(key=lambda item: item[1])
    for tid, _ in finished[: len(finished) - keep_finished]:
        bg_tasks.pop(tid, None)


def _start_bg_task(cmd: str, state: dict) -> str:
    block_reason = check_harmful_command(cmd)
    if block_reason:
        show_axolotl_mood(
            "error",
            f"{C.RED}[Safety Shield BLOCKED]{C.RESET} {C.BOLD}{cmd}{C.RESET} ({block_reason})",
        )
        return f"BLOCKED by Ekocode Safety Shield ({block_reason}). Use a safe alternative."

    badge = f" {C.GREEN}[safe-auto]{C.RESET}" if state.get("auto_approve") else ""
    print(f"\n{C.BLUE}[bg-cmd]{C.RESET} {C.BOLD}{cmd}{C.RESET}{badge}")
    if not state.get("auto_approve"):
        choice = _confirm("Execute this background command?", allow_always=True)
        if choice == "a":
            state["auto_approve"] = True
        elif choice != "y":
            return "User declined to run this background command."

    bg_tasks, lock = _ensure_bg_state(state)
    task_id = "bg_" + secrets.token_hex(3)
    proc = subprocess.Popen(
        cmd,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
        cwd=str(Path.cwd()),
    )
    entry = {
        "id": task_id,
        "command": cmd,
        "status": "running",
        "returncode": None,
        "proc": proc,
        "output_chunks": [],
        "output_len": 0,
        "started_at": time.time(),
        "finished_at": None,
    }
    with lock:
        bg_tasks[task_id] = entry
        _prune_bg_tasks(bg_tasks, 10)

    def _reader():
        try:
            if proc.stdout is not None:
                for line in iter(proc.stdout.readline, ""):
                    with lock:
                        entry["output_chunks"].append(line)
                        entry["output_len"] += len(line)
                        while entry["output_len"] > 32000 and len(entry["output_chunks"]) > 1:
                            removed = entry["output_chunks"].pop(0)
                            entry["output_len"] -= len(removed)
        except Exception as exc:
            with lock:
                entry["output_chunks"].append(f"\n[reader error: {exc}]\n")
        finally:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            rc = proc.wait()
            with lock:
                entry["returncode"] = rc
                if entry["status"] == "running":
                    entry["status"] = "done" if rc == 0 else "failed"
                entry["finished_at"] = time.time()
                _prune_bg_tasks(bg_tasks, 10)

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    print(f"  [bg:{task_id}] started: {cmd[:60]}")
    return (
        f"Started background task {task_id} (command: {cmd[:80]}). "
        f"Use get_task_output with task_id='{task_id}' to check status and output."
    )


def _get_bg_task_output(task_id: str, state: dict) -> str:
    bg_tasks, lock = _ensure_bg_state(state)
    with lock:
        entry = bg_tasks.get(task_id)
        if not entry:
            return f"Background task '{task_id}' not found."
        status = entry["status"]
        rc = entry["returncode"]
        cmd = entry["command"]
        raw_out = "".join(entry["output_chunks"])

    out = raw_out.strip()
    if len(out) > 8000:
        out = "... (showing last 8000 chars)\n" + out[-8000:]
    rc_info = f", exit={rc}" if rc is not None else ""
    return (
        f"Task {task_id} [{status}{rc_info}] cmd: {cmd[:80]}\n"
        f"{out or '(no output yet)'}"
    )


def _kill_bg_task(task_id: str, state: dict) -> str:
    bg_tasks, lock = _ensure_bg_state(state)
    with lock:
        entry = bg_tasks.get(task_id)
        if not entry:
            return f"Background task '{task_id}' not found."
        if entry["status"] != "running":
            return f"Background task {task_id} is already {entry['status']}."
        proc = entry["proc"]

    try:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
    except Exception as exc:
        return f"Failed to terminate task {task_id}: {exc}"

    with lock:
        entry["status"] = "failed"
        entry["finished_at"] = time.time()
        entry["output_chunks"].append("\n[terminated]\n")
        _prune_bg_tasks(bg_tasks, 10)
    print(f"  [bg:{task_id}] terminated")
    return f"Terminated background task {task_id}."


def print_bg_tasks(state: dict) -> None:
    bg_tasks, lock = _ensure_bg_state(state)
    with lock:
        items = [
            (tid, info["status"], info["command"])
            for tid, info in bg_tasks.items()
        ]
    if not items:
        print(f"{C.GRAY}  No background tasks.{C.RESET}\n")
        return
    print(f"\n{C.AMBER}{C.BOLD}  Background Tasks:{C.RESET}")
    for tid, status, cmd in items:
        cmd_short = cmd.replace("\n", " ")[:60]
        print(f"    {C.CYAN}{tid}{C.RESET}  [{status}]  {cmd_short}")
    print()


def _run_subagent(args: dict, state: dict) -> str:
    if state.get("in_subagent"):
        return "Blocked: nested spawn_agent calls are not allowed."

    prompt = (args.get("prompt") or "").strip()
    if not prompt:
        return "Error: spawn_agent requires a non-empty prompt."

    if args.get("background") and not state.get("_in_bg_subagent"):
        bg_tasks, lock = _ensure_bg_state(state)
        task_id = "sub_" + secrets.token_hex(3)
        entry = {
            "id": task_id,
            "command": f"spawn_agent({args.get('agent_type', 'general')}): {prompt[:50]}",
            "status": "running",
            "returncode": None,
            "proc": None,
            "output_chunks": [],
            "output_len": 0,
            "started_at": time.time(),
            "finished_at": None,
        }
        with lock:
            bg_tasks[task_id] = entry
            _prune_bg_tasks(bg_tasks, 10)

        def _bg_worker():
            bg_state = dict(state)
            bg_state["_in_bg_subagent"] = True
            try:
                summary = _run_subagent(args, bg_state)
                with lock:
                    entry["output_chunks"].append(summary)
                    entry["status"] = "done"
                    entry["returncode"] = 0
                    entry["finished_at"] = time.time()
                    _prune_bg_tasks(bg_tasks, 10)
            except Exception as exc:
                with lock:
                    entry["output_chunks"].append(f"Sub-agent failed: {exc}")
                    entry["status"] = "failed"
                    entry["returncode"] = 1
                    entry["finished_at"] = time.time()
                    _prune_bg_tasks(bg_tasks, 10)

        threading.Thread(target=_bg_worker, daemon=True).start()
        print(f"  [bg:{task_id}] sub-agent started in background")
        return f"Started background sub-agent {task_id}. Use get_task_output with task_id='{task_id}' to get its summary."

    agent_type = (args.get("agent_type") or "general").strip().lower()
    if agent_type not in ("explore", "plan", "review", "general"):
        agent_type = "general"

    try:
        max_steps = int(args.get("max_steps") or 12)
    except (TypeError, ValueError):
        max_steps = 12
    max_steps = max(1, min(25, max_steps))

    client = state.get("_client")
    model = state.get("_model") or DEFAULT_MODEL
    if client is None:
        return "Sub-agent error: API client is not initialized in state."

    is_read_only = agent_type in ("explore", "plan", "review") or bool(state.get("plan_mode"))
    all_schemas = active_tool_schemas(state)
    if is_read_only:
        sub_tools = [t for t in all_schemas if t["function"]["name"] in SUBAGENT_READ_ONLY_TOOLS]
    else:
        sub_tools = [t for t in all_schemas if t["function"]["name"] != "spawn_agent"]

    role_notes = {
        "explore": "You are a read-only code exploration sub-agent. Inspect files and report findings concisely.",
        "plan": "You are a read-only planning sub-agent. Inspect the codebase and return a concise step-by-step plan.",
        "review": "You are a read-only code review sub-agent. Identify bugs, edge cases, and risks concisely.",
        "general": "You are a focused task sub-agent. Complete the task and return a concise summary.",
    }
    sub_messages = [
        {
            "role": "system",
            "content": (
                f"{role_notes[agent_type]} Working directory: {Path.cwd()}. "
                "Do not dump raw files. Return only a concise final summary (under 2000 chars)."
            ),
        },
        {"role": "user", "content": prompt},
    ]

    sub_state = dict(state)
    sub_state["in_subagent"] = True
    print(f"  [subagent:{agent_type}] starting (max_steps={max_steps})")

    last_content = ""
    for step in range(max_steps):
        try:
            res = client.chat_completion(
                model=model,
                messages=sub_messages,
                tools=sub_tools if sub_tools else None,
                stream=False,
            )
        except Exception as exc:
            return f"Sub-agent error ({agent_type}): {exc}"[:2000]

        content = (res.get("content") or "").strip()
        if content:
            last_content = content
        tcs = res.get("tool_calls") or []
        assistant_msg = {"role": "assistant", "content": res.get("content") or None}
        if tcs:
            assistant_msg["tool_calls"] = tcs
        sub_messages.append(assistant_msg)

        if not tcs:
            summary = content or "(sub-agent completed with no output)"
            print(f"  [subagent:{agent_type}] finished in {step + 1} step(s)")
            return summary[:2000]

        for tc in tcs:
            fn_name = tc["function"]["name"]
            raw_args = tc["function"].get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}

            print(f"  [subagent:{agent_type}] step {step + 1}/{max_steps}: {fn_name}")
            if fn_name == "spawn_agent":
                tool_out = "Blocked: nested spawn_agent calls are not allowed."
            elif is_read_only and fn_name not in SUBAGENT_READ_ONLY_TOOLS:
                tool_out = f"Blocked: read-only {agent_type} sub-agent cannot execute '{fn_name}'."
            else:
                tool_out = execute_tool(fn_name, parsed_args, sub_state)

            tool_out = _redact_secrets(tool_out)
            if len(tool_out) > 3000:
                tool_out = tool_out[:3000] + "\n... (truncated)"
            sub_messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": tool_out,
            })

    # Reached max_steps: ask for a concise final summary without tools.
    try:
        sub_messages.append({
            "role": "user",
            "content": "Max steps reached. Provide a concise final summary (under 2000 chars) of your findings or actions.",
        })
        res = client.chat_completion(
            model=model,
            messages=sub_messages,
            tools=None,
            stream=False,
        )
        final_text = (res.get("content") or "").strip() or last_content
    except Exception:
        final_text = last_content

    print(f"  [subagent:{agent_type}] stopped at max_steps={max_steps}")
    return (final_text or "Sub-agent reached max_steps without a summary.")[:2000]


def _run_auto_diagnostics(p: Path) -> str:
    """Fast stdlib syntax check after write/edit so the agent catches errors immediately."""
    try:
        suf = p.suffix.lower()
        if suf == ".py":
            py_compile.compile(str(p), doraise=True)
            return "\n[Auto-Diagnostics] Python syntax OK."
        if suf == ".json":
            json.loads(p.read_text(encoding="utf-8", errors="replace"))
            return "\n[Auto-Diagnostics] JSON syntax OK."
    except py_compile.PyCompileError as exc:
        err = str(exc.msg or exc).strip()[:400]
        print(f"  {C.RED}[Auto-Diagnostics] Syntax error in {p.name}: {err}{C.RESET}")
        return f"\n[Auto-Diagnostics] SYNTAX ERROR in {p.name}: {err}"
    except Exception as exc:
        err = str(exc).strip()[:400]
        print(f"  {C.RED}[Auto-Diagnostics] Error in {p.name}: {err}{C.RESET}")
        return f"\n[Auto-Diagnostics] ERROR in {p.name}: {err}"
    return ""


def _invalidate_read_cache(state: dict, p: Path) -> None:
    cache = state.get("read_file_cache")
    if not isinstance(cache, dict):
        return
    target = str(p.resolve())
    for k in [key for key in cache if key[0] == target]:
        cache.pop(k, None)


def _web_search(query: str, num_results: int = 5) -> str:
    q = (query or "").strip()
    if not q:
        return "Error: web_search requires a non-empty query."
    try:
        limit = max(1, min(8, int(num_results or 5)))
    except (TypeError, ValueError):
        limit = 5
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(q)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Ekocode/" + APP_VERSION},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read(300_000).decode("utf-8", errors="replace")

    links = re.findall(
        r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        raw,
        flags=re.S | re.I,
    )
    snippets = re.findall(
        r'<a[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>|<div[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</div>',
        raw,
        flags=re.S | re.I,
    )
    results = []
    for idx, (href, raw_title) in enumerate(links[:limit], 1):
        title = re.sub(r"<[^>]+>", "", html_lib.unescape(raw_title)).strip()
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = qs.get("uddg", [href])[0]
        snip = ""
        if idx - 1 < len(snippets):
            raw_s = snippets[idx - 1][0] or snippets[idx - 1][1] or ""
            snip = re.sub(r"<[^>]+>", "", html_lib.unescape(raw_s)).strip()
        results.append(f"{idx}. {title}\n   URL: {href}\n   {snip[:220]}")
    if not results:
        # Fallback to DuckDuckGo Instant Answer JSON API (no HTML scraping)
        try:
            ia_url = (
                "https://api.duckduckgo.com/?q="
                + urllib.parse.quote_plus(q)
                + "&format=json&no_html=1&skip_disambig=1"
            )
            ia_req = urllib.request.Request(ia_url, headers={"User-Agent": "Ekocode/" + APP_VERSION})
            with urllib.request.urlopen(ia_req, timeout=10) as ia_resp:
                ia_data = json.loads(ia_resp.read(200_000).decode("utf-8", errors="replace"))
            if ia_data.get("AbstractText"):
                results.append(
                    f"1. {ia_data.get('Heading') or q}\n"
                    f"   URL: {ia_data.get('AbstractURL') or ''}\n"
                    f"   {ia_data['AbstractText'][:300]}"
                )
            for topic in (ia_data.get("RelatedTopics") or []):
                if len(results) >= limit:
                    break
                if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                    results.append(
                        f"{len(results) + 1}. {topic['Text'][:140]}\n   URL: {topic['FirstURL']}"
                    )
        except Exception:
            pass
    if not results:
        # Second fallback: Wikipedia OpenSearch API
        try:
            wk_url = (
                "https://en.wikipedia.org/w/api.php?action=opensearch&search="
                + urllib.parse.quote_plus(q)
                + f"&limit={limit}&format=json"
            )
            wk_req = urllib.request.Request(wk_url, headers={"User-Agent": "Ekocode/" + APP_VERSION})
            with urllib.request.urlopen(wk_req, timeout=10) as wk_resp:
                wk_data = json.loads(wk_resp.read(150_000).decode("utf-8", errors="replace"))
            if isinstance(wk_data, list) and len(wk_data) >= 4:
                for title, desc, link in zip(wk_data[1], wk_data[2], wk_data[3]):
                    results.append(f"{len(results) + 1}. {title}\n   URL: {link}\n   {desc[:200]}")
        except Exception:
            pass
    if not results:
        return f"No web results found for: {q}"
    return "\n\n".join(results)[:4000]


def _ask_user_question(args: dict) -> str:
    question = (args.get("question") or "").strip()
    if not question:
        return "Error: ask_user_question requires a non-empty question."
    options = [str(o).strip() for o in (args.get("options") or []) if str(o).strip()]
    allow_custom = args.get("allow_custom", True)

    print(f"\n{C.AMBER}[Question]{C.RESET} {C.BOLD}{question}{C.RESET}")
    for i, opt in enumerate(options, 1):
        print(f"  {C.CYAN}{i}.{C.RESET} {opt}")
    if options and allow_custom:
        print(f"  {C.CYAN}0.{C.RESET} Other (type custom answer)")

    try:
        prompt_lbl = f"{C.CYAN}Your choice: {C.RESET}"
        ans = input(prompt_lbl).strip()
    except (EOFError, KeyboardInterrupt):
        return "User cancelled question."

    if options and ans.isdigit():
        idx = int(ans)
        if 1 <= idx <= len(options):
            return f"User answered: {options[idx - 1]}"
        if idx == 0 and allow_custom:
            try:
                ans = input(f"{C.CYAN}Custom answer: {C.RESET}").strip()
            except (EOFError, KeyboardInterrupt):
                return "User cancelled question."
    return f"User answered: {ans or '(empty)'}"


def _plan_file_path() -> Path:
    return Path.cwd() / ".ekocode" / "plan.md"


def _write_plan(args: dict) -> str:
    content = args.get("content") or ""
    if not content.strip():
        return "Error: write_plan requires non-empty content."
    p = _plan_file_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    print(f"\n{C.YELLOW}[Plan saved]{C.RESET} {p}")
    return f"Plan written to {p} ({len(content)} chars). Call exit_plan_mode when ready for user approval."


def _exit_plan_mode(args: dict, state: dict) -> str:
    summary = (args.get("summary") or "").strip()
    p = _plan_file_path()
    print(f"\n{C.YELLOW}{C.BOLD}[Plan Ready for Approval]{C.RESET}")
    if summary:
        print(f"  {summary}")
    if p.exists():
        print(f"  Plan file: {p}")
    print(f"  {C.CYAN}1.{C.RESET} Approve and execute (exit Plan Mode)")
    print(f"  {C.CYAN}2.{C.RESET} Stay in Plan Mode (revise plan)")
    try:
        ans = input(f"{C.CYAN}Select [1/2]: {C.RESET}").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "User kept Plan Mode active."

    if ans in ("1", "y", "yes", "approve"):
        state["plan_mode"] = False
        state["_dirty_system_prompt"] = True
        print(f"{C.GREEN}Plan approved. Plan Mode OFF — ready to execute.{C.RESET}\n")
        return "User APPROVED the plan. Plan Mode is now OFF; proceed with implementation."
    return "User chose to stay in Plan Mode. Revise the plan based on user feedback."


def _discover_skills() -> dict:
    """Load markdown skills from ~/.ekocode/skills/*.md and ./.ekocode/skills/*.md."""
    skills = {}
    roots = [
        Path.home() / ".ekocode" / "skills",
        Path.cwd() / ".ekocode" / "skills",
    ]
    for root in roots:
        if not root.exists() or not root.is_dir():
            continue
        for md in sorted(root.glob("*.md")):
            name = md.stem.lower()
            try:
                text = md.read_text(encoding="utf-8", errors="replace").strip()
            except Exception:
                continue
            if not text:
                continue
            first_line = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.strip()), name)
            skills[name] = {"name": name, "path": md, "desc": first_line[:70], "body": text}
    return skills


def _load_permissions(state: dict) -> dict:
    merged = {"allow": [], "ask": [], "deny": []}
    for src in (state.get("permissions_cfg") or {},):
        for k in ("allow", "ask", "deny"):
            merged[k].extend(str(x) for x in (src.get(k) or []))
    paths = [Path.home() / ".ekocode" / "permissions.json"]
    if os.environ.get("EKO_TRUST_PROJECT") == "1":
        paths.append(Path.cwd() / ".ekocode" / "permissions.json")
    for p in paths:
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                for k in ("allow", "ask", "deny"):
                    merged[k].extend(str(x) for x in (data.get(k) or []))
            except Exception:
                pass
    return merged


def _check_permission_rule(tool_name: str, target: str, state: dict) -> str:
    perms = _load_permissions(state)
    t_str = str(target or "")
    for level in ("deny", "ask", "allow"):
        for rule in perms.get(level) or []:
            if ":" in rule:
                r_tool, r_pat = rule.split(":", 1)
                if r_tool.strip() not in ("*", tool_name):
                    continue
            else:
                r_pat = rule
            r_pat = r_pat.strip()
            if fnmatch.fnmatch(t_str, r_pat) or fnmatch.fnmatch(t_str.lower(), r_pat.lower()):
                return level
    return ""


def _load_hooks() -> dict:
    merged = {"pre_tool": [], "post_edit": [], "session_start": []}
    for p in (Path.home() / ".ekocode" / "hooks.json", Path.cwd() / ".ekocode" / "hooks.json"):
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                for ev in ("pre_tool", "post_edit", "session_start"):
                    merged[ev].extend(data.get(ev) or [])
            except Exception:
                pass
    return merged


def _run_hooks(event: str, context: dict, state: dict) -> tuple:
    """Run configured hooks for event. Returns (blocked_msg_or_empty, output_text)."""
    if os.environ.get("EKO_TRUST_PROJECT") != "1":
        return "", ""
    hooks = _load_hooks().get(event) or []
    if not hooks:
        return "", ""
    tool = str(context.get("tool") or "")
    path_s = str(context.get("path") or "")
    outputs = []
    env = dict(os.environ)
    env["EKO_HOOK_EVENT"] = event
    env["EKO_HOOK_TOOL"] = tool
    env["EKO_HOOK_PATH"] = path_s

    for h in hooks:
        if isinstance(h, str):
            cmd, pat = h, "*"
        elif isinstance(h, dict):
            cmd = str(h.get("command") or "").strip()
            pat = str(h.get("pattern") or "*")
        else:
            continue
        if not cmd:
            continue
        target = path_s or tool
        if pat != "*" and not (fnmatch.fnmatch(target, pat) or fnmatch.fnmatch(tool, pat)):
            continue
        if check_harmful_command(cmd):
            continue
        try:
            proc = subprocess.run(
                cmd, shell=True, capture_output=True, text=True,
                timeout=15, cwd=str(Path.cwd()), env=env,
            )
            out = ((proc.stdout or "") + (proc.stderr or "")).strip()
            if event == "pre_tool" and proc.returncode != 0:
                return f"Blocked by pre_tool hook ({cmd}): {out[:300] or f'exit {proc.returncode}'}", ""
            if out:
                outputs.append(f"[Hook:{event}] {out[:400]}")
        except Exception as exc:
            outputs.append(f"[Hook:{event} error] {exc}")
    return "", ("\n" + "\n".join(outputs))[:800] if outputs else ""


def _outline_file(rel_path: str) -> str:
    p = _resolve_path(rel_path)
    if not p.exists() or not p.is_file():
        return f"Error: file '{rel_path}' not found."
    text = p.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    out = [f"Outline: {rel_path} ({len(lines)} lines)"]
    if p.suffix.lower() == ".py":
        try:
            tree = ast.parse(text)
            def _walk(node, indent=0):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        kind = "class" if isinstance(child, ast.ClassDef) else ("async def" if isinstance(child, ast.AsyncFunctionDef) else "def")
                        end_ln = getattr(child, "end_lineno", child.lineno)
                        out.append(f"{'  ' * indent}L{child.lineno}-{end_ln}: {kind} {child.name}")
                        if len(out) < 120:
                            _walk(child, indent + 1)
            _walk(tree)
            if len(out) > 1:
                return "\n".join(out)[:4000]
        except SyntaxError:
            pass
    pat = re.compile(
        r"^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|func|fn|interface|type|struct)\s+([A-Za-z_][A-Za-z0-9_]*)"
    )
    for idx, ln in enumerate(lines, 1):
        m = pat.match(ln)
        if m:
            out.append(f"L{idx}: {ln.strip()[:90]}")
            if len(out) >= 120:
                out.append("... (truncated at 120 symbols)")
                break
    if len(out) == 1:
        return f"Outline: {rel_path} ({len(lines)} lines) - no symbols matched; use read_file."
    return "\n".join(out)[:4000]


def _multi_edit(args: dict, state: dict) -> str:
    rel_path = args.get("path") or ""
    edits = args.get("edits") or []
    if not edits:
        return "Error: multi_edit requires a non-empty edits list."
    p = _resolve_path(rel_path)
    if is_protected_path(p):
        show_axolotl_mood("error", f"{C.RED}[Safety Shield blocked edit]{C.RESET} {rel_path}")
        return f"BLOCKED by Safety Shield: cannot edit protected path '{rel_path}'."
    perm = _check_permission_rule("edit_file", rel_path, state)
    if perm == "deny":
        return f"BLOCKED by permission rule: cannot edit '{rel_path}'."
    if not p.exists():
        return f"Error: file '{rel_path}' not found."
    if p == SELF_SCRIPT_PATH:
        bak = create_self_backup()
        print(f"{C.CYAN}  [Self-backup] {bak.name}{C.RESET}")

    old_content = p.read_text(encoding="utf-8", errors="replace")
    new_content = old_content
    for idx, ed in enumerate(edits, 1):
        old_t = ed.get("old_text") or ""
        new_t = ed.get("new_text") if ed.get("new_text") is not None else ""
        if not old_t or old_t not in new_content:
            return f"Error: edit #{idx} old_text not found verbatim in {rel_path}. No changes applied."
        if ed.get("replace_all"):
            new_content = new_content.replace(old_t, new_t)
        else:
            new_content = new_content.replace(old_t, new_t, 1)

    auto = state.get("auto_approve", False)
    if perm == "ask":
        auto = False
    elif perm == "allow":
        auto = True
    badge = f" {C.GREEN}[auto]{C.RESET}" if auto else ""
    print(f"\n{C.AMBER}[Multi-edit]{C.RESET} {C.BOLD}{rel_path}{C.RESET} ({len(edits)} edits){badge}")
    _print_diff(old_content, new_content, rel_path)
    if not auto:
        choice = _confirm(f"Apply {len(edits)} edits to {rel_path}?", allow_always=(perm != "ask"))
        if choice == "a":
            state["auto_approve"] = True
        elif choice != "y":
            return "User declined this multi_edit."
    _record_undo(state, p)
    p.write_text(new_content, encoding="utf-8")
    _invalidate_read_cache(state, p)
    diag = _run_auto_diagnostics(p)
    _, hook_out = _run_hooks("post_edit", {"tool": "multi_edit", "path": str(p)}, state)
    return f"Successfully applied {len(edits)} edits to {rel_path}.{diag}{hook_out}"


def _notebook_edit(args: dict, state: dict) -> str:
    rel_path = args.get("path") or ""
    p = _resolve_path(rel_path)
    if is_protected_path(p):
        return f"BLOCKED by Safety Shield: cannot edit '{rel_path}'."
    perm = _check_permission_rule("edit_file", rel_path, state)
    if perm == "deny":
        return f"BLOCKED by permission rule: cannot edit '{rel_path}'."
    if not p.exists():
        return f"Error: notebook '{rel_path}' not found."
    try:
        nb = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except Exception as exc:
        return f"Error parsing notebook JSON: {exc}"
    cells = nb.get("cells")
    if not isinstance(cells, list):
        return "Error: invalid .ipynb structure (missing cells list)."

    action = (args.get("action") or "replace").lower()
    idx = int(args.get("cell_index") or 0)
    ctype = (args.get("cell_type") or "code").lower()
    src = args.get("source") or ""
    src_lines = src.splitlines(keepends=True) if src else []

    auto = state.get("auto_approve", False)
    if perm == "ask":
        auto = False
    elif perm == "allow":
        auto = True
    print(f"\n{C.AMBER}[Notebook {action}]{C.RESET} {C.BOLD}{rel_path}{C.RESET} cell #{idx}")
    if not auto:
        choice = _confirm(f"Apply notebook {action} on {rel_path}?", allow_always=(perm != "ask"))
        if choice == "a":
            state["auto_approve"] = True
        elif choice != "y":
            return "User declined notebook_edit."

    _record_undo(state, p)
    if action == "delete":
        if not (0 <= idx < len(cells)):
            return f"Error: cell_index {idx} out of range (0..{len(cells) - 1})."
        cells.pop(idx)
    elif action == "insert":
        pos = max(0, min(len(cells), idx))
        new_cell = {"cell_type": ctype, "metadata": {}, "source": src_lines}
        if ctype == "code":
            new_cell["execution_count"] = None
            new_cell["outputs"] = []
        cells.insert(pos, new_cell)
    else:
        if not (0 <= idx < len(cells)):
            return f"Error: cell_index {idx} out of range (0..{len(cells) - 1})."
        cells[idx]["cell_type"] = ctype
        cells[idx]["source"] = src_lines

    p.write_text(json.dumps(nb, indent=1) + "\n", encoding="utf-8")
    _invalidate_read_cache(state, p)
    return f"Notebook {rel_path} updated ({action} cell #{idx}, total {len(cells)} cells)."


def _run_worktree_cmd(arg: str, state: dict) -> str:
    parts = (arg or "").strip().split(maxsplit=1)
    sub = parts[0].lower() if parts else "list"
    val = parts[1].strip() if len(parts) > 1 else ""
    if sub == "list":
        p = subprocess.run(["git", "worktree", "list"], capture_output=True, text=True, timeout=10)
        return (p.stdout or p.stderr).strip() or "Not a git repository."
    if sub == "back":
        orig = state.get("_orig_cwd")
        if not orig:
            return "Already in original working directory."
        os.chdir(orig)
        state.pop("_orig_cwd", None)
        return f"Returned to original directory: {Path.cwd()}"
    if sub == "create":
        if not val or not re.match(r"^[A-Za-z0-9_.-]+$", val):
            return "Usage: /worktree create <name> (alphanumeric, -, _, .)"
        root_p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if root_p.returncode != 0:
            return "Not inside a git repository."
        repo_root = Path(root_p.stdout.strip())
        wt_dir = repo_root / ".ekocode" / "worktrees" / val
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            ["git", "worktree", "add", "-b", f"eko/{val}", str(wt_dir)],
            capture_output=True, text=True, timeout=15, cwd=str(repo_root),
        )
        if res.returncode != 0:
            return f"git worktree add failed: {(res.stderr or res.stdout).strip()}"
        state.setdefault("_orig_cwd", str(Path.cwd()))
        os.chdir(wt_dir)
        return f"Created worktree eko/{val} and switched cwd to {wt_dir}"
    if sub == "remove":
        if not val:
            return "Usage: /worktree remove <name>"
        wt_dir = Path(".ekocode") / "worktrees" / val
        if state.get("_orig_cwd") and Path.cwd().name == val:
            os.chdir(state.pop("_orig_cwd"))
        res = subprocess.run(["git", "worktree", "remove", "--force", str(wt_dir)], capture_output=True, text=True, timeout=15)
        return (res.stdout or res.stderr).strip() or f"Removed worktree {val}."
    return "Usage: /worktree [list | create <name> | back | remove <name>]"


def _record_checkpoint(state: dict, messages: list, label: str) -> None:
    cps = state.setdefault("checkpoints", [])
    cps.append({
        "id": len(cps) + 1,
        "ts": time.strftime("%H:%M:%S"),
        "label": (label or "")[:50],
        "msg_len": len(messages),
        "undo_len": len(state.get("undo_stack") or []),
        "tasks": copy.deepcopy(state.get("tasks") or []),
    })
    if len(cps) > 20:
        cps.pop(0)


def _rewind_to_checkpoint(state: dict, messages: list, target_id: int = None) -> str:
    cps = state.get("checkpoints") or []
    if not cps:
        return "No checkpoints available yet."
    if target_id is None:
        cp = cps.pop()
    else:
        idx = next((i for i, c in enumerate(cps) if c["id"] == target_id), None)
        if idx is None:
            return f"Checkpoint #{target_id} not found."
        cp = cps[idx]
        del cps[idx:]

    target_msg_len = min(len(messages), max(1, cp["msg_len"]))
    del messages[target_msg_len:]

    undo_stack = state.get("undo_stack") or []
    reverted = 0
    while len(undo_stack) > cp["undo_len"]:
        snap = undo_stack.pop()
        p = Path(snap["path"])
        if snap["existed"]:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(snap["content"], encoding="utf-8")
        elif p.exists():
            p.unlink()
        reverted += 1

    state["tasks"] = copy.deepcopy(cp.get("tasks") or [])
    state["read_file_cache"] = {}
    return f"Rewound to checkpoint #{cp['id']} ({cp['ts']} - {cp['label']}); reverted {reverted} file change(s)."


def execute_tool_calls_batch(tool_calls: list, state: dict) -> list:
    """Execute a batch of tool calls; runs read-only batches in parallel."""
    parsed = []
    for tc in tool_calls:
        fn_name = tc["function"]["name"]
        raw_args = tc["function"].get("arguments") or "{}"
        try:
            parsed_args = json.loads(raw_args)
        except json.JSONDecodeError:
            parsed_args = {}
        if fn_name not in ("write_file", "edit_file", "multi_edit", "notebook_edit", "delete_file", "run_command", "run_command_background", "todo_write"):
            preview = ", ".join(f"{k}={v!r}" for k, v in parsed_args.items())
            print(f"  {C.CYAN}⚡ {fn_name}{C.RESET}{C.GRAY}({preview[:75]}){C.RESET}")
        parsed.append((tc, fn_name, parsed_args))

    def _is_parallel_ok(fn, a):
        if fn in PARALLEL_SAFE_TOOLS:
            return True
        if fn == "spawn_agent" and not a.get("background"):
            return (a.get("agent_type") or "general").lower() in ("explore", "plan", "review")
        return False

    all_parallel = len(parsed) > 1 and all(_is_parallel_ok(fn, a) for _, fn, a in parsed)
    if all_parallel:
        results = [None] * len(parsed)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(parsed))) as pool:
            futs = {
                pool.submit(execute_tool, fn, args, state): idx
                for idx, (_, fn, args) in enumerate(parsed)
            }
            for fut in concurrent.futures.as_completed(futs):
                idx = futs[fut]
                try:
                    results[idx] = fut.result()
                except Exception as exc:
                    results[idx] = f"Tool error ({parsed[idx][1]}): {exc}"
        return [(parsed[i][0], results[i]) for i in range(len(parsed))]

    return [(tc, execute_tool(fn, args, state)) for tc, fn, args in parsed]


def execute_tool(name: str, args: dict, state: dict) -> str:
    if state.get("plan_mode") and name not in READ_ONLY_TOOLS:
        return f"Blocked: Ekocode is currently in Plan Mode (read-only). Explain your proposed {name} action in the plan instead."

    if state.get("strict_mode") and isinstance(args, dict) and args.get("path"):
        if is_outside_workspace(_resolve_path(args["path"])):
            return f"BLOCKED by Strict Mode: path '{args['path']}' is outside workspace {Path.cwd()}."

    if not state.get("in_subagent"):
        hook_block, _ = _run_hooks("pre_tool", {"tool": name, "path": (args or {}).get("path") or (args or {}).get("command") or ""}, state)
        if hook_block:
            return hook_block

    # MCP connector tools (prefix-routed, e.g. mcp_playwright_browser_navigate)
    mcp_routing = state.get("mcp_routing") or {}
    if name in mcp_routing:
        srv_name, raw_tool = mcp_routing[name]
        srv = (state.get("mcp_servers") or {}).get(srv_name)
        if srv is None:
            return f"MCP server '{srv_name}' is not connected. Run /mcp to reconnect."
        return srv.call_tool(raw_tool, args or {})

    try:
        if name == "list_files":
            base = _resolve_path(args.get("path", "."))
            max_depth = int(args.get("max_depth", 3))
            if not base.exists():
                return f"Error: path '{args.get('path')}' does not exist."
            lines = []
            base_depth = len(base.parts)
            for root, dirs, files in os.walk(base):
                dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS)
                depth = len(Path(root).parts) - base_depth
                if depth > max_depth:
                    dirs[:] = []
                    continue
                indent = "  " * depth
                rel_root = Path(root).relative_to(base)
                if depth > 0:
                    lines.append(f"{indent}{rel_root.name}/")
                for f in sorted(files)[:50]:
                    lines.append(f"{indent}  {f}")
                if len(lines) > 250:
                    lines.append("... (truncated)")
                    break
            return "\n".join(lines) or "(empty directory)"

        elif name == "glob_files":
            base = _resolve_path(args.get("path", "."))
            pattern = args["pattern"]
            matches = []
            for p in base.rglob("*"):
                if any(part in IGNORE_DIRS for part in p.parts):
                    continue
                if p.is_file():
                    rel = str(p.relative_to(base)).replace("\\", "/")
                    if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(p.name, pattern):
                        matches.append(rel)
                        if len(matches) >= 120:
                            break
            return "\n".join(sorted(matches)) or f"No files matched '{pattern}'."

        elif name == "read_file":
            perm = _check_permission_rule("read_file", args.get("path", ""), state)
            if perm == "deny":
                return f"BLOCKED by permission rule: cannot read '{args.get('path', '')}'."
            p = _resolve_path(args["path"])
            if is_secret_path(p):
                return f"BLOCKED by Safety Shield: cannot read credential/secret file '{args['path']}'."
            if not p.exists() or not p.is_file():
                return f"Error: file '{args['path']}' does not exist." if not p.exists() else f"Error: file '{args['path']}' not found."
            st = p.stat()
            text = p.read_text(encoding="utf-8", errors="replace")
            all_lines = text.splitlines()
            start = max(1, int(args.get("start_line") or 1))
            end = min(len(all_lines), int(args.get("end_line") or min(len(all_lines), start + 349)))
            cache = state.setdefault("read_file_cache", {})
            ckey = (str(p.resolve()), start, end)
            sig = (st.st_mtime_ns, st.st_size)
            if not args.get("force") and not state.get("in_subagent") and cache.get(ckey) == sig:
                return (
                    f"[Token Saver] '{args['path']}' lines {start}-{end} already in context and unchanged. "
                    "Use edit_file directly or pass force=true to re-read."
                )
            cache[ckey] = sig
            numbered = [f"{i:4d} | {all_lines[i - 1]}" for i in range(start, end + 1)]
            header = f"File: {args['path']} (lines {start}-{end} of {len(all_lines)})"
            return header + "\n" + "\n".join(numbered)

        elif name == "write_file":
            p = _resolve_path(args["path"])
            if is_protected_path(p):
                show_axolotl_mood("error", f"{C.RED}🛡 Safety Shield blocked write: {args['path']}{C.RESET}")
                return f"BLOCKED by Safety Shield: cannot write to protected system/git path '{args['path']}'."
            perm = _check_permission_rule("write_file", args["path"], state)
            if perm == "deny":
                return f"BLOCKED by permission rule: cannot write '{args['path']}'."
            # Auto-backup if Ekocode is modifying itself!
            if p == SELF_SCRIPT_PATH:
                bak = create_self_backup()
                print(f"{C.CYAN}  🧬 Self-modification detected — backed up to {bak.name}{C.RESET}")
            new_content = args["content"]
            old_content = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
            action = "Overwrite" if p.exists() else "Create"
            auto = state.get("auto_approve", False)
            if perm == "ask":
                auto = False
            elif perm == "allow":
                auto = True
            badge = f" {C.GREEN}[auto]{C.RESET}" if auto else ""
            print(f"\n{C.AMBER}◆ {action} file:{C.RESET} {C.BOLD}{args['path']}{C.RESET}{badge}")
            _print_diff(old_content, new_content, args["path"])
            if not auto:
                choice = _confirm(f"Allow {action.lower()} {args['path']}?", allow_always=(perm != "ask"))
                if choice == "a":
                    state["auto_approve"] = True
                elif choice != "y":
                    return "User declined this file write."
            _record_undo(state, p)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new_content, encoding="utf-8")
            _invalidate_read_cache(state, p)
            diag = _run_auto_diagnostics(p)
            _, hook_out = _run_hooks("post_edit", {"tool": "write_file", "path": str(p)}, state)
            return f"Successfully wrote {len(new_content)} chars to {args['path']}.{diag}{hook_out}"

        elif name == "edit_file":
            p = _resolve_path(args["path"])
            if is_protected_path(p):
                show_axolotl_mood("error", f"{C.RED}🛡 Safety Shield blocked edit: {args['path']}{C.RESET}")
                return f"BLOCKED by Safety Shield: cannot edit protected path '{args['path']}'."
            perm = _check_permission_rule("edit_file", args["path"], state)
            if perm == "deny":
                return f"BLOCKED by permission rule: cannot edit '{args['path']}'."
            if not p.exists():
                return f"Error: file '{args['path']}' not found."
            if p == SELF_SCRIPT_PATH:
                bak = create_self_backup()
                print(f"{C.CYAN}  🧬 Self-modification detected — backed up to {bak.name}{C.RESET}")
            old_content = p.read_text(encoding="utf-8", errors="replace")
            old_text = args["old_text"]
            new_text = args["new_text"]
            if old_text not in old_content:
                return "Error: old_text not found verbatim in file. Read the file first and match exact lines."
            if args.get("replace_all"):
                new_content = old_content.replace(old_text, new_text)
            else:
                new_content = old_content.replace(old_text, new_text, 1)
            badge = f" {C.GREEN}[auto]{C.RESET}" if state["auto_approve"] else ""
            auto = state.get("auto_approve", False)
            if perm == "ask":
                auto = False
            elif perm == "allow":
                auto = True
            badge = f" {C.GREEN}[auto]{C.RESET}" if auto else ""
            print(f"\n{C.AMBER}◆ Edit file:{C.RESET} {C.BOLD}{args['path']}{C.RESET}{badge}")
            _print_diff(old_content, new_content, args["path"])
            if not auto:
                choice = _confirm(f"Apply edit to {args['path']}?", allow_always=(perm != "ask"))
                if choice == "a":
                    state["auto_approve"] = True
                elif choice != "y":
                    return "User declined this file edit."
            _record_undo(state, p)
            p.write_text(new_content, encoding="utf-8")
            _invalidate_read_cache(state, p)
            diag = _run_auto_diagnostics(p)
            _, hook_out = _run_hooks("post_edit", {"tool": "edit_file", "path": str(p)}, state)
            return f"Successfully edited {args['path']}.{diag}{hook_out}"

        elif name == "delete_file":
            p = _resolve_path(args["path"])
            if is_protected_path(p) or p == SELF_SCRIPT_PATH:
                show_axolotl_mood("error", f"{C.RED}🛡 Safety Shield blocked delete: {args['path']}{C.RESET}")
                return f"BLOCKED by Safety Shield: cannot delete protected path '{args['path']}'."
            if not p.exists():
                return f"Error: file '{args['path']}' not found."
            badge = f" {C.GREEN}[auto, /undo available]{C.RESET}" if state["auto_approve"] else ""
            print(f"\n{C.RED}◆ Delete file:{C.RESET} {C.BOLD}{args['path']}{C.RESET}{badge}")
            if not state["auto_approve"]:
                if _confirm(f"Delete {args['path']}?") != "y":
                    return "User declined deletion."
            _record_undo(state, p)
            p.unlink()
            return f"Deleted {args['path']} (can be restored with /undo)."

        elif name == "search_files":
            pattern = args["pattern"]
            base = _resolve_path(args.get("path", "."))
            file_glob = args.get("file_glob")
            try:
                rx = re.compile(pattern, re.IGNORECASE)
            except re.error as e:
                return f"Invalid regex: {e}"
            matches = []
            for root, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
                for fname in files:
                    if file_glob and not fnmatch.fnmatch(fname, file_glob):
                        continue
                    fpath = Path(root) / fname
                    try:
                        if fpath.stat().st_size > 512_000:
                            continue
                        text = fpath.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue
                    for idx, line in enumerate(text.splitlines(), 1):
                        if rx.search(line):
                            try:
                                rel = fpath.relative_to(Path.cwd())
                            except ValueError:
                                rel = fpath
                            matches.append(f"{rel}:{idx}: {line.strip()[:120]}")
                            if len(matches) >= 80:
                                matches.append("... (truncated at 80 matches)")
                                return "\n".join(matches)
            return "\n".join(matches) or "No matches found."

        elif name == "run_command":
            cmd = args["command"]
            block_reason = check_harmful_command(cmd)
            if block_reason:
                show_axolotl_mood(
                    "error",
                    f"{C.RED}🛡 Safety Shield BLOCKED:{C.RESET} {C.BOLD}{cmd}{C.RESET} ({block_reason})",
                )
                return f"BLOCKED by Ekocode Safety Shield ({block_reason}). Use a safe alternative."
            perm = _check_permission_rule("run_command", cmd, state)
            if perm == "deny":
                return f"BLOCKED by permission rule: cannot run '{cmd}'."

            auto = state.get("auto_approve", False)
            if perm == "ask":
                auto = False
            elif perm == "allow":
                auto = True
            badge = f" {C.GREEN}[safe-auto]{C.RESET}" if auto else ""
            print(f"\n{C.BLUE}◆ Run command:{C.RESET} {C.BOLD}{cmd}{C.RESET}{badge}")
            if not auto:
                choice = _confirm("Execute this command?", allow_always=(perm != "ask"))
                if choice == "a":
                    state["auto_approve"] = True
                elif choice != "y":
                    return "User declined to run this command."

            proc = subprocess.run(
                cmd, shell=True, capture_output=True, text=True,
                timeout=90, cwd=str(Path.cwd()),
            )
            out = ((proc.stdout or "") + (proc.stderr or "")).strip()
            if len(out) > 8000:
                out = out[:8000] + "\n... (output truncated)"
            preview = out[:240].replace("\n", " | ") if out else "(no output)"
            color = C.GREEN if proc.returncode == 0 else C.RED
            print(f"{color}  ↳ exit {proc.returncode}{C.RESET} {C.GRAY}{preview}{C.RESET}")
            return f"Exit code: {proc.returncode}\n{out or '(no output)'}"

        elif name == "git_status":
            s = subprocess.run(["git", "status", "-sb"], capture_output=True, text=True, timeout=10)
            log = subprocess.run(["git", "log", "-n", "5", "--oneline"], capture_output=True, text=True, timeout=10)
            if s.returncode != 0:
                return "Not a git repository (or git is not installed)."
            return f"Status:\n{s.stdout.strip()}\n\nRecent commits:\n{log.stdout.strip()}"

        elif name == "git_diff":
            cmd = ["git", "diff"]
            if args.get("staged"):
                cmd.append("--cached")
            if args.get("path"):
                cmd.append(args["path"])
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            out = p.stdout.strip()
            if len(out) > 8000:
                out = out[:8000] + "\n... (truncated)"
            return out or "(no diff)"

        elif name == "web_fetch":
            url = args["url"].strip()
            if not url.startswith(("http://", "https://")):
                return "Error: URL must start with http:// or https://"
            req = urllib.request.Request(url, headers={"User-Agent": f"Ekocode/{APP_VERSION}"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read(250_000).decode("utf-8", errors="replace")
            cleaned = _strip_html(raw)
            return cleaned[:7000] or "(empty response)"

        elif name == "todo_write":
            tasks = args.get("tasks") or []
            state["tasks"] = tasks
            print_tasks(tasks)
            return f"Updated task list ({len(tasks)} items)."

        elif name == "spawn_agent":
            return _run_subagent(args or {}, state)

        elif name == "run_command_background":
            return _start_bg_task(args["command"], state)

        elif name == "get_task_output":
            return _get_bg_task_output(args["task_id"], state)

        elif name == "kill_task":
            return _kill_bg_task(args["task_id"], state)

        elif name == "ask_user_question":
            return _ask_user_question(args or {})

        elif name == "write_plan":
            return _write_plan(args or {})

        elif name == "exit_plan_mode":
            return _exit_plan_mode(args or {}, state)

        elif name == "web_search":
            return _web_search(args.get("query", ""), args.get("num_results", 5))

        elif name == "outline_file":
            p_ol = _resolve_path(args["path"])
            if is_secret_path(p_ol):
                return f"BLOCKED by Safety Shield: cannot outline credential/secret file '{args['path']}'."
            return _outline_file(args["path"])

        elif name == "multi_edit":
            return _multi_edit(args or {}, state)

        elif name == "notebook_edit":
            return _notebook_edit(args or {}, state)

        else:
            return f"Unknown tool: {name}"
    except Exception as e:
        return f"Tool error ({name}): {e}"


# ---------------------------------------------------------------------------
# Status Bar, Context Meter, Feature Showcase (/feat) & Mentions
# ---------------------------------------------------------------------------

def print_status_bar(model: str, state: dict, messages: list):
    ctx_est = estimate_messages_tokens(messages)
    pct = min(100, int((ctx_est / DEFAULT_CONTEXT_LIMIT) * 100))
    mode = (
        f"{C.YELLOW}PLAN{C.RESET}" if state["plan_mode"]
        else (f"{C.GREEN}SAFE-AUTO{C.RESET}" if state["auto_approve"] else f"{C.CYAN}ASK{C.RESET}")
    )
    in_t = fmt_tokens(state["prompt_tokens"])
    out_t = fmt_tokens(state["completion_tokens"])
    tot_t = fmt_tokens(state["prompt_tokens"] + state["completion_tokens"])
    pin_info = f" │ 📌 {len(state['pinned_files'])}" if state["pinned_files"] else ""
    print(
        f"{C.DARK_GRAY}──────────────────────────────────────────────────────────────────────────────{C.RESET}\n"
        f"{C.GRAY} {C.CYAN}{model}{C.DARK_GRAY} │ {mode}{C.DARK_GRAY} │ "
        f"{C.GRAY}↑{in_t} ↓{out_t} ({tot_t} tok){C.DARK_GRAY} │ "
        f"{C.GRAY}ctx {pct}%{pin_info}{C.RESET}"
    )


def active_tool_schemas(state: dict) -> list:
    """Built-in schemas + dynamically connected MCP connector tools."""
    mcp_schemas = state.get("mcp_tool_schemas") or []
    return TOOLS_SCHEMA + mcp_schemas


def print_context_meter(messages: list, state: dict):
    sys_tok = estimate_tokens(messages[0].get("content", "")) if messages else 0
    hist_tok = estimate_messages_tokens(messages[1:])
    tools_tok = estimate_tokens(json.dumps(active_tool_schemas(state))) if state["tools_enabled"] else 0
    total_ctx = sys_tok + hist_tok + tools_tok
    pct = min(100.0, (total_ctx / DEFAULT_CONTEXT_LIMIT) * 100)
    filled = int(pct / 5)
    bar = f"{C.CYAN}{'█' * filled}{C.DARK_GRAY}{'░' * (20 - filled)}{C.RESET}"
    print(f"""
{C.AMBER}{C.BOLD}  Context & Token Usage{C.RESET}
  [{bar}] {pct:.1f}%  ({fmt_tokens(total_ctx)} / {fmt_tokens(DEFAULT_CONTEXT_LIMIT)} ctx)
  {C.GRAY}• System prompt : ~{fmt_tokens(sys_tok)} tok
  • Tools schema  : ~{fmt_tokens(tools_tok)} tok
  • Conversation  : ~{fmt_tokens(hist_tok)} tok ({len(messages) - 1} messages)
  • Pinned files  : {len(state['pinned_files'])}
  • Token Saver   : tool results capped at ~{TOOL_RESULT_CHAR_CAP} chars, old dumps pruned, auto-compact > ~{fmt_tokens(AUTO_COMPACT_TOKEN_TRIGGER)} tok history
  • Session total : ↑ {state['prompt_tokens']:,} in  •  ↓ {state['completion_tokens']:,} out  •  {state['prompt_tokens'] + state['completion_tokens']:,} total{C.RESET}
""")


def print_safety_info():
    print(f"""
{C.GREEN}{C.BOLD}  🛡 Ekocode Safety Shield (Always Active){C.RESET}
  {C.GRAY}Safe Auto-Approve automatically runs normal edits and dev commands without
  nagging you, while the Safety Shield hard-blocks destructive actions:{C.RESET}
  • Recursive/forced deletes ({C.RED}rm -rf, del /f /s, rmdir /s, Remove-Item -Recurse{C.RESET})
  • Disk/boot/system tools ({C.RED}format, diskpart, bcdedit, dd, mkfs{C.RESET})
  • Shutdowns, forced kills, registry edits, & privilege escalation
  • Remote script piping ({C.RED}curl | bash, irm | iex{C.RESET}) & destructive git ({C.RED}push -f, reset --hard{C.RESET})
  • Protected OS folders ({C.RED}C:\\Windows, System32, .git{C.RESET})
  {C.GRAY}Every file edit or delete is snapshotted—type {C.CYAN}/undo{C.GRAY} or {C.CYAN}/rollback{C.GRAY} anytime.{C.RESET}
""")


def print_features():
    """Displays the full categorized Ekocode Feature & Command Showcase (/feat)."""
    print(f"""
{C.BOLD}{C.WHITE}  Ekocode {C.GRAY} v{APP_VERSION} — All Features & Commands{C.RESET}
{C.DARK_GRAY}  ──────────────────────────────────────────────────────────────────────────{C.RESET}

  {C.AMBER}{C.BOLD}🧬 Self-Evolution (Modify & Upgrade Ekocode Itself){C.RESET}
    {C.CYAN}/upgrade <idea>{C.RESET}  Auto-backup + Ekocode edits its own code & syntax-checks it
    {C.CYAN}/reload{C.RESET}          Hot-restart Ekocode in-place to load your new upgrade live
    {C.CYAN}/rollback{C.RESET}        Restore the previous backup of Ekocode & reload immediately

  {C.AMBER}{C.BOLD}🛡 Modes & Safety{C.RESET}
    {C.CYAN}/auto{C.RESET}            Toggle Safe Auto-Approve ON/OFF (ON by default)
    {C.CYAN}/strict{C.RESET}          Toggle Strict Mode (workspace-locked + confirm every edit/cmd)
    {C.CYAN}/plan{C.RESET}            Toggle Plan Mode (or /plan show, /plan approve)
    {C.CYAN}/rewind [id]{C.RESET}     Rewind chat + file edits to a checkpoint (/rewind list)
    {C.CYAN}/skills{C.RESET}          List custom markdown skills (.ekocode/skills/*.md)
    {C.CYAN}/worktree [cmd]{C.RESET}  Isolated git worktree (list | create <name> | back | remove)
    {C.CYAN}/permissions{C.RESET}     View allow/ask/deny permission rules
    {C.CYAN}/safety{C.RESET}          View all harmful commands blocked by the Safety Shield
    {C.CYAN}/undo{C.RESET}            Revert the last file write, edit, or delete checkpoint

  {C.AMBER}{C.BOLD}🔌 MCP Connectors (external tools via mcp_config.json){C.RESET}
    {C.CYAN}/mcp{C.RESET}             List MCP connector status & their tools
    {C.CYAN}/mcp reconnect{C.RESET}  Restart all MCP servers from mcp_config.json
    {C.GRAY}Connected tools appear as mcp_<server>_<tool> (e.g. mcp_playwright_browser_navigate).{C.RESET}

  {C.AMBER}{C.BOLD}⚡ Workspace & Zero-Token Dev Tools{C.RESET}
    {C.CYAN}/tree [depth]{C.RESET}    Clean project directory tree
    {C.CYAN}/search <regex>{C.RESET}  Instant local grep across files (uses 0 LLM tokens)
    {C.CYAN}/git{C.RESET}             Instant git branch, status & recent commits dashboard
    {C.CYAN}/diff [file]{C.RESET}     Colored git diff in your terminal
    {C.CYAN}/pin <file>{C.RESET}      Pin a file so Ekocode always keeps it in context
    {C.CYAN}/unpin [file]{C.RESET}    Unpin one file (or all pinned files)
    {C.CYAN}/cd <dir>{C.RESET}        Switch working directory   •   {C.CYAN}/ls{C.RESET}  Quick list
    {C.CYAN}/init{C.RESET}            Auto-generate an EKOCODE.md architecture guide for this repo
    {C.CYAN}/sysinfo{C.RESET}        Machine dashboard — CPU, RAM bar, C/E disk free, Python, git branch
    {C.CYAN}/calc <expr>{C.RESET}     Safe arithmetic, zero-token (e.g. /calc 12*8+5%3)
    {C.CYAN}/hash <text>{C.RESET}     SHA256 + MD5 of text   •   {C.CYAN}/hashfile <path>{C.RESET}  Same for a file
    {C.CYAN}/pass [len]{C.RESET}       Secure password generator (default 16 chars)
    {C.CYAN}/timer <25m|90s>{C.RESET}   Non-blocking countdown + beep (e.g. /timer 25m Pomodoro)
    {C.CYAN}/note <text>{C.RESET}     Scratchpad note — saved, NOT injected into AI context
    {C.CYAN}/notes{C.RESET}           List notes   •   {C.CYAN}/notes clear{C.RESET}  Wipe all notes

  {C.AMBER}{C.BOLD}📊 Session, Tokens & Mascot{C.RESET}
    {C.CYAN}/model [name]{C.RESET}    Fetch & switch models from your provider
    {C.CYAN}/context{C.RESET}         Visual context-window bar & token usage breakdown (/usage)
    {C.CYAN}/usage{C.RESET}           Billed quota table: per-request tokens, TTFT, latency, tok/s
    {C.CYAN}/tasks{C.RESET}           Show active checklist & background tasks
    {C.CYAN}/compact{C.RESET}         AI-summarize long chat history to save tokens
    {C.CYAN}/copy{C.RESET}            Copy Ekocode's last reply straight to your clipboard
    {C.CYAN}/resume{C.RESET}          Resume your most recent auto-saved chat
    {C.CYAN}/chats{C.RESET}           List all saved chats (then /open one)
    {C.CYAN}/open <n|id|title>{C.RESET}  Reopen a saved chat and continue it
    {C.CYAN}/new{C.RESET}             Start a fresh chat (current one auto-saves)
    {C.CYAN}/delete <n|id|title>{C.RESET}  Delete a saved chat permanently
    {C.CYAN}/memory{C.RESET}          List long-term memory facts saved across sessions
    {C.CYAN}/remember <fact>{C.RESET}  Save a fact Ekocode remembers in every future session
    {C.CYAN}/forget <n|text>{C.RESET}  Remove a saved memory fact
    {C.CYAN}/save [file]{C.RESET}     Export chat transcript to Markdown
    {C.CYAN}/mascot{C.RESET}          Showcase all 6 True-Color Pixel Axolotl moods (/axolotl)
    {C.CYAN}/test{C.RESET}            Benchmark API latency & verify connection
    {C.CYAN}/key{C.RESET} / {C.CYAN}/url{C.RESET}      Change API key or Base URL
    {C.CYAN}/clear{C.RESET} / {C.CYAN}/exit{C.RESET}   Clear history or save & quit

  {C.AMBER}{C.BOLD}⌨️  Power Shortcuts{C.RESET}
    {C.CYAN}!command{C.RESET}         Run any shell command directly (e.g. {C.GRAY}!git status{C.RESET}, {C.GRAY}!pytest{C.RESET})
    {C.CYAN}@filename{C.RESET}        Attach a file inline in your prompt (e.g. {C.GRAY}fix @app.py{C.RESET})
    {C.CYAN}\"\"\"{C.RESET}              Multi-line paste mode (type {C.CYAN}\"\"\"{C.RESET} again to send)

  {C.GRAY}Built-in AI Tools (12): list_files, glob_files, read_file, write_file, edit_file,
  delete_file, search_files, run_command, git_status, git_diff, web_fetch, todo_write{C.RESET}
""")


def expand_at_mentions(text: str) -> tuple:
    """Attach @mentioned files. Returns (expanded_text, text_names, image_parts)."""
    attached = []
    image_parts = []
    image_names = []
    tokens = re.findall(r"@([\w./\\:=+-]+)", text)
    seen = set()
    for tok in tokens:
        if tok in seen:
            continue
        p = _resolve_path(tok)
        if not (p.exists() and p.is_file()):
            continue
        if p.suffix.lower() in IMAGE_MIME:
            part, err = load_image_part(p)
            if part:
                seen.add(tok)
                image_parts.append(part)
                image_names.append(tok)
            else:
                print(f"{C.YELLOW}  ⚠ Could not attach image {tok}: {err}{C.RESET}")
        elif p.stat().st_size < 200_000:
            seen.add(tok)
            content = p.read_text(encoding="utf-8", errors="replace")
            attached.append((tok, content))
    if not attached:
        return text, [], image_parts
    blocks = [text, "\n\n--- Attached files via @mention ---"]
    for name, content in attached:
        blocks.append(f"\n### {name}\n```\n{content[:12000]}\n```")
    names = [name for name, _ in attached] + image_names
    return "\n".join(blocks), names, image_parts


def read_user_prompt(model: str, state: dict, messages: list) -> str:
    print_status_bar(model, state, messages)
    line = input(f"{C.CYAN}{C.BOLD}❯ {C.RESET}")

    if line.strip() == '"""':
        print(f"{C.GRAY}  (multi-line mode: type \"\"\" on a new line to send){C.RESET}")
        lines = []
        while True:
            nxt = input(f"{C.DARK_GRAY}  │ {C.RESET}")
            if nxt.strip() == '"""':
                break
            lines.append(nxt)
        return "\n".join(lines).strip()

    while line.endswith("\\"):
        line = line[:-1] + "\n" + input(f"{C.DARK_GRAY}  │ {C.RESET}")
    return line.strip()


# ---------------------------------------------------------------------------
# Interactive Helpers & Diagnostics
# ---------------------------------------------------------------------------

def format_http_error(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            body = ""
        return f"HTTP {e.code} {e.reason}: {body}"
    return str(e)


def pick_model(client: APIClient, current: str = "") -> str:
    print(f"{C.GRAY}Fetching available models from {client.base_url}/models ...{C.RESET}")
    try:
        models = client.list_models()
    except Exception as e:
        print(f"{C.YELLOW}Could not fetch model list ({format_http_error(e)}).{C.RESET}")
        manual = input(f"{C.CYAN}Enter model ID manually [{current or DEFAULT_MODEL}]: {C.RESET}").strip()
        return manual or current or DEFAULT_MODEL

    if not models:
        manual = input(f"{C.CYAN}No models returned. Enter model ID [{current or DEFAULT_MODEL}]: {C.RESET}").strip()
        return manual or current or DEFAULT_MODEL

    print(f"\n{C.GREEN}Found {len(models)} model(s):{C.RESET}")
    for i, m in enumerate(models[:35], 1):
        mark = f" {C.AMBER}← current{C.RESET}" if m == current else ""
        print(f"  {C.BOLD}{i:2d}.{C.RESET} {m}{mark}")
    if len(models) > 35:
        print(f"  {C.GRAY}... and {len(models) - 35} more (type name or partial match){C.RESET}")

    while True:
        choice = input(f"\n{C.CYAN}Pick number or type model name [1]: {C.RESET}").strip()
        if not choice:
            return current if current in models else models[0]
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(models):
                return models[idx]
            print(f"{C.RED}Invalid number.{C.RESET}")
            continue
        matches = [m for m in models if choice.lower() in m.lower()]
        if len(matches) == 1:
            return matches[0]
        if choice in models or not matches:
            return choice
        print(f"{C.YELLOW}Multiple matches: {', '.join(matches[:8])}. Be more specific.{C.RESET}")


def run_provider_test(client: APIClient, model: str):
    print(f"\n{C.AMBER}Running Ekocode diagnostics on {client.base_url} ...{C.RESET}")
    t0 = time.perf_counter()
    try:
        models = client.list_models()
        dt = (time.perf_counter() - t0) * 1000
        print(f"  {C.GREEN}✓ GET /models{C.RESET}       {len(models)} models ({dt:.0f} ms)")
    except Exception as e:
        print(f"  {C.RED}✗ GET /models{C.RESET}       {format_http_error(e)}")

    t1 = time.perf_counter()
    try:
        res = client.chat_completion(
            model=model,
            messages=[{"role": "user", "content": "Reply with exactly: OK"}],
            stream=False,
            timeout=30,
        )
        dt2 = (time.perf_counter() - t1) * 1000
        reply = (res.get("content") or "").strip().replace("\n", " ")[:60]
        usage = res.get("usage") or {}
        tok = f" | tokens: {usage.get('total_tokens', '?')}" if usage else ""
        print(f"  {C.GREEN}✓ POST /chat{C.RESET}        model={model} ({dt2:.0f} ms){tok}")
        print(f"  {C.GRAY}  Reply: {reply}{C.RESET}\n")
    except Exception as e:
        print(f"  {C.RED}✗ POST /chat{C.RESET}        {format_http_error(e)}\n")


# ---------------------------------------------------------------------------
# Setup & Main Loop
# ---------------------------------------------------------------------------

def setup_session() -> tuple:
    cfg = load_config()
    saved_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    base_url = str(os.environ.get("EKO_BASE_URL") or saved_url or DEFAULT_BASE_URL).strip().rstrip("/")
    while not base_url:
        base_url = input("OpenAI-compatible API base URL (e.g. https://api.openai.com/v1): ").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use an HTTP(S) API base URL without credentials, queries, or fragments.")
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Remote API endpoints must use HTTPS.")
    same_provider = base_url == saved_url
    api_key = clean_api_key(os.environ.get("EKO_API_KEY") or (cfg.get("api_key") if same_provider else "") or "")
    model = os.environ.get("EKO_MODEL") or (cfg.get("model") if same_provider else "") or ""
    # Do not save a previous provider's credential alongside a different URL.
    if not same_provider:
        cfg.pop("api_key", None)
        cfg.pop("model", None)

    if not api_key:
        print(f"\n{C.AMBER}{C.BOLD}Ekocode — First-Time Setup{C.RESET}")
        print(f"{C.GRAY}Base URL: {base_url}{C.RESET}")
        print(f"{C.GRAY}Tip: On Windows PowerShell, right-click to paste your sk-... key (input is hidden).{C.RESET}")
        while not api_key:
            api_key = clean_api_key(getpass.getpass(f"{C.CYAN}API Key: {C.RESET}"))
        save_ans = input(f"{C.GRAY}Save key locally in {CONFIG_PATH}? [y/N]: {C.RESET}").strip().lower()
        if save_ans in ("y", "yes"):
            cfg["api_key"] = api_key
            cfg["base_url"] = base_url
            save_config(cfg)

    client = APIClient(base_url, api_key)

    if not model:
        model = pick_model(client)
        cfg["model"] = model
        cfg["base_url"] = base_url
        save_config(cfg)

    return client, model, cfg


def main():
    _enable_ansi_windows()
    ap = argparse.ArgumentParser(description="Ekocode — experimental terminal AI coding agent")
    ap.add_argument("-p", "--prompt", dest="headless_prompt", default=None)
    cli_args, _ = ap.parse_known_args()
    headless_prompt = cli_args.headless_prompt
    if headless_prompt is not None and not sys.stdin.isatty():
        piped = sys.stdin.read().strip()
        if piped:
            headless_prompt = f"{headless_prompt}\n\nStdin:\n{piped[:12000]}"

    try:
        client, model, cfg = setup_session()
    except (KeyboardInterrupt, EOFError):
        print("\nBye!")
        return
    except ValueError as exc:
        ap.error(str(exc))

    state = {
        "auto_approve": False,
        "plan_mode": False,
        "strict_mode": True,
        "tools_enabled": True,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "undo_stack": [],
        "tasks": [],
        "pinned_files": {},
        "last_reply": "",
        "session_id": "",
        "session_title": "",
        "mcp_servers": {},
        "mcp_routing": {},
        "mcp_tool_schemas": [],
        "request_metrics": [],
        "request_count": 0,
        "bg_tasks": {},
        "bg_tasks_lock": threading.Lock(),
        "checkpoints": [],
        "read_file_cache": {},
        "permissions_cfg": cfg.get("permissions") or {},
        "_client": client,
        "_model": model,
    }

    def build_system_prompt():
        if state["plan_mode"]:
            mode_note = "PLAN MODE (read-only: analyze and propose a plan without editing files)"
        elif state["auto_approve"]:
            mode_note = "SAFE AUTO-APPROVE MODE (safe edits & commands run automatically; harmful commands blocked)"
        else:
            mode_note = "ASK MODE (user confirms edits & commands; harmful commands blocked)"

        pinned_ctx = ""
        if state["pinned_files"]:
            parts = ["\nPinned context files:"]
            for name, content in state["pinned_files"].items():
                parts.append(f"\n### {name}\n```\n{content[:6000]}\n```")
            pinned_ctx = "\n".join(parts) + "\n"

        return SYSTEM_PROMPT.format(
            self_path=SELF_SCRIPT_PATH,
            cwd=Path.cwd(),
            os_name=os.name,
            git_branch=get_git_branch(),
            mode_note=mode_note,
            pinned_context=pinned_ctx,
            memory_context=memory_context_block(),
            project_instructions=load_project_instructions(),
        )

    def fresh_messages():
        return [{"role": "system", "content": build_system_prompt()}]

    # Connect MCP connectors (Playwright, Notion, ...) declared in mcp_config.json
    try:
        mcp_cfg = load_mcp_config()
        if mcp_cfg:
            print(f"{C.GRAY}Connecting MCP connectors...{C.RESET}")
            connected = connect_mcp_servers(mcp_cfg)
            state["mcp_servers"] = connected
            schemas, routing = build_mcp_tools(connected)
            state["mcp_tool_schemas"] = schemas
            state["mcp_routing"] = routing
    except Exception as e:
        print(f"{C.YELLOW}MCP startup skipped: {e}{C.RESET}")

    messages = fresh_messages()
    _, _sh_out = _run_hooks("session_start", {"tool": "session_start", "path": str(Path.cwd())}, state)
    if _sh_out:
        print(_sh_out.strip())

    if headless_prompt is not None:
        messages.append({"role": "user", "content": headless_prompt})
        for _step in range(25):
            all_schemas = active_tool_schemas(state) if state["tools_enabled"] else None
            res = client.chat_completion(model=model, messages=messages, tools=all_schemas, stream=False)
            tcs = res.get("tool_calls") or []
            assistant_msg = {"role": "assistant", "content": res.get("content") or None}
            if tcs:
                assistant_msg["tool_calls"] = tcs
            messages.append(assistant_msg)
            if not tcs:
                print((res.get("content") or "").strip())
                return
            for tc, result_text in execute_tool_calls_batch(tcs, state):
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": truncate_tool_result(result_text),
                })
        return

    animate_welcome(client.base_url, model, get_git_branch(), state)

    while True:
        try:
            user_input = read_user_prompt(model, state, messages)
        except (KeyboardInterrupt, EOFError):
            save_session_snapshot(messages, model, state)
            print(f"\n{C.GRAY}Session saved. See you next time! — Ekocode{C.RESET}")
            break

        if not user_input:
            continue

        # Direct !shell shortcut
        if user_input.startswith("!") and len(user_input) > 1:
            shell_cmd = user_input[1:].strip()
            print(f"{C.GRAY}$ {shell_cmd}{C.RESET}")
            try:
                proc = subprocess.run(shell_cmd, shell=True, cwd=str(Path.cwd()))
                if proc.returncode != 0:
                    print(f"{C.RED}(exit {proc.returncode}){C.RESET}")
            except Exception as e:
                print(f"{C.RED}Shell error: {e}{C.RESET}")
            print()
            continue

        # Slash commands
        if user_input.startswith("/"):
            parts = user_input.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""
            fallthrough_prompt = None

            if cmd in ("/exit", "/quit", "/q"):
                save_session_snapshot(messages, model, state)
                print(f"{C.GRAY}Session saved. See you next time! — Ekocode{C.RESET}")
                break
            elif cmd in ("/feat", "/features", "/help"):
                print_features()
            elif cmd == "/mcp":
                sub = arg.strip().lower()
                if sub in ("", "list", "status"):
                    servers_cfg = load_mcp_config()
                    connected = state.get("mcp_servers") or {}
                    if not servers_cfg:
                        print(f"{C.GRAY}No MCP servers configured. Add them to {MCP_CONFIG_PATH.name} (next to ekocode_1.py), then /mcp reconnect.{C.RESET}\n")
                    else:
                        print(f"\n{C.AMBER}{C.BOLD}  🔌 MCP Connectors{C.RESET} {C.GRAY}({MCP_CONFIG_PATH}){C.RESET}")
                        for srv_name in servers_cfg:
                            srv = connected.get(srv_name)
                            if srv:
                                print(f"  {C.GREEN}●{C.RESET} {C.BOLD}{srv_name}{C.RESET} — connected, {len(srv.tools)} tools")
                                for t in srv.tools:
                                    print(f"      {C.CYAN}{_mcp_tool_name(srv_name, t.get('name',''))}{C.RESET} {C.GRAY}{str(t.get('description') or '')[:70]}{C.RESET}")
                            else:
                                print(f"  {C.RED}●{C.RESET} {C.BOLD}{srv_name}{C.RESET} — not connected (run /mcp reconnect)")
                        print(f"{C.GRAY}  Reconnect: {C.CYAN}/mcp reconnect{C.RESET}{C.RESET}\n")
                elif sub == "reconnect":
                    for srv in (state.get("mcp_servers") or {}).values():
                        srv.stop()
                    state["mcp_servers"] = {}
                    state["mcp_tool_schemas"] = []
                    state["mcp_routing"] = {}
                    connected = connect_mcp_servers()
                    state["mcp_servers"] = connected
                    schemas, routing = build_mcp_tools(connected)
                    state["mcp_tool_schemas"] = schemas
                    state["mcp_routing"] = routing
                    print(f"{C.GREEN}✓ MCP reconnected: {len(connected)} server(s), {len(schemas)} tool(s) available.{C.RESET}\n")
                else:
                    print(f"{C.GRAY}Usage: /mcp  (list/status)  •  /mcp reconnect{C.RESET}\n")
            elif cmd == "/safety":
                print_safety_info()
            elif cmd in ("/mascot", "/axolotl"):
                play_mascot_showcase()
            elif cmd == "/reload":
                save_session_snapshot(messages, model, state)
                hot_reload_self()
            elif cmd == "/rollback":
                restored = rollback_self_backup()
                if not restored:
                    print(f"{C.YELLOW}No self-upgrade backups found in {BACKUP_DIR}.{C.RESET}\n")
                else:
                    print(f"{C.GREEN}✓ Restored {restored} → {SELF_SCRIPT_PATH.name}{C.RESET}")
                    hot_reload_self()
            elif cmd in ("/upgrade", "/self-upgrade"):
                idea = arg or input(f"{C.CYAN}What feature/change should Ekocode add to itself? {C.RESET}").strip()
                if not idea:
                    print(f"{C.GRAY}Upgrade cancelled.{C.RESET}\n")
                else:
                    bak = create_self_backup()
                    print(f"{C.CYAN}🧬 Backup created: {bak.name} — starting self-upgrade...{C.RESET}\n")
                    fallthrough_prompt = (
                        f"SELF-UPGRADE REQUEST: Modify your own source file at `{SELF_SCRIPT_PATH}` to implement: {idea}\n"
                        f"Steps:\n"
                        f"1. Read the relevant sections of `{SELF_SCRIPT_PATH}` first.\n"
                        f"2. Apply clean, surgical edits using `edit_file`.\n"
                        f"3. Run `python -m py_compile \"{SELF_SCRIPT_PATH}\"` via `run_command` to confirm zero syntax errors.\n"
                        f"4. Summarize the upgrade and tell the user to run `/reload` to hot-restart with it live."
                    )
            elif cmd == "/pin":
                if not arg:
                    if not state["pinned_files"]:
                        print(f"{C.GRAY}No pinned files. Usage: /pin <filename>{C.RESET}\n")
                    else:
                        print(f"{C.CYAN}Pinned files: {', '.join(state['pinned_files'].keys())}{C.RESET}\n")
                else:
                    p = _resolve_path(arg)
                    if not p.exists() or not p.is_file():
                        print(f"{C.RED}File not found: {arg}{C.RESET}\n")
                    else:
                        state["pinned_files"][arg] = p.read_text(encoding="utf-8", errors="replace")
                        messages[0]["content"] = build_system_prompt()
                        print(f"{C.GREEN}📌 Pinned {arg} into active context.{C.RESET}\n")
            elif cmd == "/unpin":
                if not arg:
                    state["pinned_files"].clear()
                    messages[0]["content"] = build_system_prompt()
                    print(f"{C.GREEN}Unpinned all files.{C.RESET}\n")
                elif arg in state["pinned_files"]:
                    del state["pinned_files"][arg]
                    messages[0]["content"] = build_system_prompt()
                    print(f"{C.GREEN}Unpinned {arg}.{C.RESET}\n")
                else:
                    print(f"{C.YELLOW}'{arg}' is not pinned.{C.RESET}\n")
            elif cmd == "/paste":
                img_path = grab_clipboard_image()
                if not img_path:
                    print(f"{C.YELLOW}No image found on the clipboard. Copy a screenshot first, then run /paste.{C.RESET}\n")
                else:
                    part, err = load_image_part(img_path)
                    try:
                        img_path.unlink()
                    except Exception:
                        pass
                    if not part:
                        print(f"{C.RED}Could not attach clipboard image: {err}{C.RESET}\n")
                    else:
                        follow = arg or input(f"{C.CYAN}What should I do with this screenshot? (optional) {C.RESET}").strip()
                        messages.append({
                            "role": "user",
                            "content": [
                                {"type": "text", "text": follow or "Here is a screenshot — look at it and tell me what you see."},
                                part,
                            ],
                        })
                        print(f"{C.GREEN}🖼  Screenshot attached from clipboard.{C.RESET}\n")
                        fallthrough_prompt = None
                        # Re-use the last message as the prompt without duplicating it
                        user_input = "__FROM_PASTE__"
            elif cmd == "/search":
                if not arg:
                    print(f"{C.GRAY}Usage: /search <pattern>{C.RESET}\n")
                else:
                    print(execute_tool("search_files", {"pattern": arg}, state) + "\n")
            elif cmd == "/git":
                print(execute_tool("git_status", {}, state) + "\n")
            elif cmd == "/tree":
                depth = int(arg) if arg.isdigit() else 3
                print(execute_tool("list_files", {"path": ".", "max_depth": depth}, state) + "\n")
            elif cmd == "/context":
                print_context_meter(messages, state)
            elif cmd == "/copy":
                if not state["last_reply"]:
                    print(f"{C.GRAY}No reply to copy yet.{C.RESET}\n")
                elif copy_to_clipboard(state["last_reply"]):
                    print(f"{C.GREEN}✓ Copied last reply to clipboard.{C.RESET}\n")
                else:
                    print(f"{C.YELLOW}Could not access clipboard.{C.RESET}\n")
            elif cmd == "/resume":
                saved, sid = load_saved_session("last")
                if saved is None:
                    print(f"{C.GRAY}No previous saved session found. Type /chats to list saved chats.{C.RESET}\n")
                else:
                    messages = fresh_messages() + (saved.get("messages") or [])
                    # Token Saver on load: old chats carry raw tool dumps that
                    # would be re-billed in full on the very next request.
                    _before_tok = estimate_history_tokens(messages)
                    _pruned_n = prune_old_tool_results(messages)
                    _after_tok = estimate_history_tokens(messages)
                    state["prompt_tokens"] = int(saved.get("prompt_tokens") or 0)
                    state["completion_tokens"] = int(saved.get("completion_tokens") or 0)
                    state["session_id"] = sid or ""
                    state["session_title"] = saved.get("title") or ""
                    state["tasks"] = list(saved.get("tasks") or [])
                    state["read_file_cache"] = {}
                    print(f"{C.GREEN}✓ Resumed: {state['session_title'] or '(untitled)'} ({len(messages) - 1} messages). Type /chats to see all saved chats.{C.RESET}")
                    if state["tasks"]:
                        print(f"{C.GRAY}  [Tasks] Restored {len(state['tasks'])} checklist item(s).{C.RESET}")
                    if _pruned_n:
                        print(f"{C.GRAY}  🪶 Token Saver pruned {_pruned_n} old tool dump(s) on load: ~{fmt_tokens(_before_tok)} → ~{fmt_tokens(_after_tok)} tok history.{C.RESET}\n")
                    else:
                        print()
            elif cmd in ("/chats", "/sessions", "/history"):
                sessions = list_saved_sessions()
                current = state.get("session_id") or ""
                if not sessions:
                    print(f"{C.GRAY}No saved chats yet. Chats auto-save after every reply — try /chats again later.{C.RESET}\n")
                else:
                    print(f"\n{C.AMBER}{C.BOLD}  💬 Saved Chats ({len(sessions)}) — /open <number|id|title>{C.RESET}")
                    print(f"{C.DARK_GRAY}  {'#':<4}{'Updated':<18}{'Msgs':<7}Title{C.RESET}")
                    for i, s in enumerate(sessions, 1):
                        when = time.strftime("%d %b %H:%M", time.localtime(s["saved_at"]))
                        mark = f" {C.GREEN}● current{C.RESET}" if current and s["id"] == current else ""
                        short_id = s["id"][-14:] if len(s["id"]) > 14 else s["id"]
                        print(f"  {C.CYAN}{i:<4}{C.RESET}{when:<18}{s['count']:<7}{s['title'][:52]}{mark}  {C.DARK_GRAY}[{short_id}]{C.RESET}")
                    print(f"{C.GRAY}  Open one: {C.CYAN}/open 2{C.RESET}  •  {C.CYAN}/open <title-word>{C.RESET}  •  {C.CYAN}/delete <n>{C.RESET}{C.RESET}\n")
            elif cmd in ("/open", "/load"):
                ref = arg or "last"
                saved, sid = load_saved_session(ref)
                if saved is None and sid == "ambiguous":
                    print(f"{C.YELLOW}Multiple chats match '{ref}'. Use /chats to pick a number.{C.RESET}\n")
                elif saved is None:
                    print(f"{C.GRAY}No saved chat matching '{ref}'. Type /chats to list them.{C.RESET}\n")
                else:
                    messages = fresh_messages() + (saved.get("messages") or [])
                    # Token Saver on load (see /resume) — prune before first bill.
                    _before_tok = estimate_history_tokens(messages)
                    _pruned_n = prune_old_tool_results(messages)
                    _after_tok = estimate_history_tokens(messages)
                    state["prompt_tokens"] = int(saved.get("prompt_tokens") or 0)
                    state["completion_tokens"] = int(saved.get("completion_tokens") or 0)
                    state["session_id"] = sid or ""
                    state["session_title"] = saved.get("title") or ""
                    state["tasks"] = list(saved.get("tasks") or [])
                    state["read_file_cache"] = {}
                    print(f"{C.GREEN}✓ Opened chat: {state['session_title'] or '(untitled)'} ({len(messages) - 1} messages, model: {saved.get('model') or model}). Continuing where you left off.{C.RESET}")
                    if state["tasks"]:
                        print(f"{C.GRAY}  [Tasks] Restored {len(state['tasks'])} checklist item(s).{C.RESET}")
                    if _pruned_n:
                        print(f"{C.GRAY}  🪶 Token Saver pruned {_pruned_n} old tool dump(s) on load: ~{fmt_tokens(_before_tok)} → ~{fmt_tokens(_after_tok)} tok history.{C.RESET}\n")
                    else:
                        print()
            elif cmd in ("/new", "/newchat"):
                if len(messages) > 1:
                    save_session_snapshot(messages, model, state)
                messages = fresh_messages()
                state["session_id"] = ""
                state["session_title"] = ""
                state["tasks"] = []
                state["read_file_cache"] = {}
                state["checkpoints"] = []
                print(f"{C.GREEN}✓ Started a new chat. Previous chat auto-saved — reopen anytime with /open or /chats.{C.RESET}\n")
            elif cmd in ("/delete", "/rmchat"):
                ref = arg or ""
                if not ref:
                    print(f"{C.GRAY}Usage: /delete <number|id|title>  (see /chats){C.RESET}\n")
                elif delete_saved_session(ref):
                    print(f"{C.GREEN}✓ Deleted saved chat '{ref}'.{C.RESET}\n")
                else:
                    print(f"{C.YELLOW}No saved chat matching '{ref}'. Type /chats to list them.{C.RESET}\n")
            elif cmd == "/remember":
                facts = load_memory()
                fact = arg or input(f"{C.CYAN}What should I remember? {C.RESET}").strip()
                if not fact:
                    print(f"{C.GRAY}Nothing to remember. Usage: /remember <fact>{C.RESET}\n")
                elif fact.lower() in [f.lower() for f in facts]:
                    print(f"{C.YELLOW}Already in memory.{C.RESET}\n")
                else:
                    facts.append(fact)
                    save_memory(facts)
                    messages[0]["content"] = build_system_prompt()
                    print(f"{C.GREEN}✓ Remembered: {fact[:90]}{C.RESET}\n")
            elif cmd == "/forget":
                facts = load_memory()
                if not facts:
                    print(f"{C.GRAY}Memory is empty. See /memory.{C.RESET}\n")
                elif not arg:
                    print(f"{C.GRAY}Usage: /forget <number|text>  (see /memory to list){C.RESET}\n")
                else:
                    target = None
                    if arg.isdigit():
                        idx = int(arg) - 1
                        if 0 <= idx < len(facts):
                            target = facts[idx]
                    if target is None:
                        matches = [f for f in facts if arg.lower() in f.lower()]
                        if len(matches) == 1:
                            target = matches[0]
                        elif len(matches) > 1:
                            print(f"{C.YELLOW}Multiple memories match '{arg}'. Use a number from /memory.{C.RESET}\n")
                    if target is not None:
                        facts.remove(target)
                        save_memory(facts)
                        messages[0]["content"] = build_system_prompt()
                        print(f"{C.GREEN}✓ Forgotten: {target[:90]}{C.RESET}\n")
                    elif arg.isdigit():
                        print(f"{C.YELLOW}No memory at #{arg}.{C.RESET}\n")
                    else:
                        print(f"{C.YELLOW}No memory matching '{arg}'. Type /memory to list all.{C.RESET}\n")
            elif cmd in ("/memory", "/memories"):
                facts = load_memory()
                if not facts:
                    print(f"{C.GRAY}Long-term memory is empty. Save a fact with {C.CYAN}/remember <fact>{C.RESET}{C.RESET}\n")
                else:
                    print(f"\n{C.AMBER}{C.BOLD}  🧠 Long-Term Memory ({len(facts)}){C.RESET}")
                    for i, f in enumerate(facts, 1):
                        print(f"  {C.CYAN}{i:2d}.{C.RESET} {f[:110]}")
                    print(f"{C.GRAY}  Forget one: {C.CYAN}/forget <number>{C.RESET}{C.RESET}\n")
            elif cmd == "/model":
                model = arg if arg else pick_model(client, model)
                cfg["model"] = model
                save_config(cfg)
                state["tools_enabled"] = True
                state["_model"] = model
                print(f"{C.GREEN}Switched model to: {model}{C.RESET}\n")
            elif cmd == "/plan":
                sub = (arg or "").strip().lower()
                p_file = _plan_file_path()
                if sub == "show":
                    if p_file.exists():
                        print(f"\n{C.YELLOW}{C.BOLD}  Plan ({p_file}):{C.RESET}\n{p_file.read_text(encoding='utf-8', errors='replace')}\n")
                    else:
                        print(f"{C.GRAY}No plan file yet ({p_file}).{C.RESET}\n")
                elif sub == "approve":
                    state["plan_mode"] = False
                    messages[0]["content"] = build_system_prompt()
                    print(f"{C.GREEN}Plan approved. Plan Mode OFF — ready to execute.{C.RESET}\n")
                    if p_file.exists():
                        fallthrough_prompt = f"The user approved the plan in {p_file}. Proceed with implementing it step by step."
                else:
                    state["plan_mode"] = not state["plan_mode"]
                    messages[0]["content"] = build_system_prompt()
                    label = "ON (read-only + write_plan/exit_plan_mode)" if state["plan_mode"] else "OFF"
                    print(f"{C.YELLOW}Plan Mode: {label}{C.RESET}\n")
            elif cmd == "/rewind":
                sub = (arg or "").strip().lower()
                cps = state.get("checkpoints") or []
                if sub == "list":
                    if not cps:
                        print(f"{C.GRAY}No checkpoints recorded yet.{C.RESET}\n")
                    else:
                        print(f"\n{C.AMBER}{C.BOLD}  Checkpoints (use /rewind [id]):{C.RESET}")
                        for c in cps:
                            print(f"    {C.CYAN}#{c['id']:<3}{C.RESET} {c['ts']}  msgs={c['msg_len']}  {c['label']}")
                        print()
                else:
                    tid = int(sub) if sub.isdigit() else None
                    print(f"{C.GREEN}{_rewind_to_checkpoint(state, messages, tid)}{C.RESET}\n")
            elif cmd == "/skills":
                skills = _discover_skills()
                if not skills:
                    print(f"{C.GRAY}No skills found. Add .md files to .ekocode/skills/ or ~/.ekocode/skills/.{C.RESET}\n")
                else:
                    print(f"\n{C.AMBER}{C.BOLD}  Custom Skills (run via /<name> [args]):{C.RESET}")
                    for sname, sinfo in skills.items():
                        print(f"    {C.CYAN}/{sname:<16}{C.RESET} {sinfo['desc']}")
                    print()
            elif cmd == "/worktree":
                print(f"{C.CYAN}{_run_worktree_cmd(arg, state)}{C.RESET}\n")
                messages[0]["content"] = build_system_prompt()
            elif cmd == "/permissions":
                perms = _load_permissions(state)
                print(f"\n{C.AMBER}{C.BOLD}  Permission Rules (allow / ask / deny):{C.RESET}")
                for k in ("allow", "ask", "deny"):
                    print(f"    {C.CYAN}{k:<6}{C.RESET} {perms.get(k) or []}")
                print(f"{C.GRAY}  Configure in .ekocode/permissions.json or ~/.ekocode/permissions.json{C.RESET}\n")
            elif cmd == "/auto":
                state["auto_approve"] = not state["auto_approve"]
                messages[0]["content"] = build_system_prompt()
                status = "ON (safe edits & commands auto-run; harmful blocked)" if state["auto_approve"] else "OFF (ask before edits & commands)"
                print(f"{C.GREEN if state['auto_approve'] else C.YELLOW}Safe Auto-Approve: {status}{C.RESET}\n")
            elif cmd == "/strict":
                state["strict_mode"] = not state["strict_mode"]
                if state["strict_mode"]:
                    state["auto_approve"] = False
                messages[0]["content"] = build_system_prompt()
                lbl = "ON (workspace-locked + manual confirm on every edit/command)" if state["strict_mode"] else "OFF"
                print(f"{C.GREEN if state['strict_mode'] else C.YELLOW}Strict Security Mode: {lbl}{C.RESET}\n")
            elif cmd == "/undo":
                if not state["undo_stack"]:
                    print(f"{C.GRAY}Nothing to undo.{C.RESET}\n")
                else:
                    snap = state["undo_stack"].pop()
                    p = Path(snap["path"])
                    if snap["existed"]:
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(snap["content"], encoding="utf-8")
                        print(f"{C.GREEN}✓ Restored {p.name}{C.RESET}\n")
                    else:
                        if p.exists():
                            p.unlink()
                        print(f"{C.GREEN}✓ Removed newly created {p.name}{C.RESET}\n")
            elif cmd == "/diff":
                out = execute_tool("git_diff", {"path": arg} if arg else {}, state)
                for line in out.splitlines()[:100]:
                    if line.startswith("+") and not line.startswith("+++"):
                        print(f"{C.GREEN}{line}{C.RESET}")
                    elif line.startswith("-") and not line.startswith("---"):
                        print(f"{C.RED}{line}{C.RESET}")
                    elif line.startswith("@@"):
                        print(f"{C.CYAN}{line}{C.RESET}")
                    else:
                        print(f"{C.GRAY}{line}{C.RESET}")
                print()
            elif cmd == "/tasks":
                print_tasks(state["tasks"])
                print_bg_tasks(state)
            elif cmd == "/test":
                run_provider_test(client, model)
            elif cmd == "/key":
                new_key = clean_api_key(getpass.getpass(f"{C.CYAN}New API Key (right-click paste, hidden): {C.RESET}"))
                if new_key:
                    client.api_key = new_key
                    cfg["api_key"] = new_key
                    save_config(cfg)
                    print(f"{C.GREEN}API key updated.{C.RESET}\n")
            elif cmd == "/url":
                new_url = arg or input(f"{C.CYAN}New Base URL [{client.base_url}]: {C.RESET}").strip()
                if new_url:
                    client.base_url = new_url.rstrip("/")
                    cfg["base_url"] = client.base_url
                    save_config(cfg)
                    print(f"{C.GREEN}Base URL updated to {client.base_url}{C.RESET}\n")
            elif cmd == "/cd":
                if not arg:
                    print(f"{C.GRAY}Current folder: {Path.cwd()}{C.RESET}\n")
                else:
                    try:
                        os.chdir(arg)
                        messages[0]["content"] = build_system_prompt()
                        print(f"{C.GREEN}Changed directory to: {Path.cwd()}{C.RESET}\n")
                    except Exception as e:
                        print(f"{C.RED}cd failed: {e}{C.RESET}\n")
            elif cmd == "/ls":
                print(execute_tool("list_files", {"path": arg or ".", "max_depth": 2}, state) + "\n")
            elif cmd == "/clear":
                messages = fresh_messages()
                state["session_id"] = ""
                state["session_title"] = ""
                state["tasks"] = []
                state["read_file_cache"] = {}
                state["checkpoints"] = []
                print(f"{C.GREEN}Conversation cleared. (Old chat stays in /chats unless you /delete it.){C.RESET}\n")
            elif cmd in ("/usage", "/cost"):
                print_context_meter(messages, state)
                history = state.get("request_metrics") or []
                quota = session_quota_summary(state)
                price_in, price_out = get_pricing(cfg)
                has_price = price_in is not None or price_out is not None
                if history:
                    # Same columns as the provider Usage Logs page:
                    # Time | Model | Token(total) | Prompt | Completion | Cost | Latency
                    print(f"{C.AMBER}{C.BOLD}  🧾 Usage Logs — This Session{C.RESET}")
                    header = f"  {'Time':<10}{'Model':<22}{'Token':>12}{'Prompt':>12}{'Completion':>12}{'Cost':>11}{'Latency':>10}"
                    print(f"{C.DARK_GRAY}{header}{C.RESET}")
                    total_cost = 0.0
                    for m in history[-15:]:
                        clock = time.strftime("%H:%M:%S", time.localtime(m.get("ts") or time.time()))
                        model_s = str(m.get("model") or model)[:20]
                        tot_tok = m.get("billed_total") or 0
                        pin = m.get("billed_in") or 0
                        pout = m.get("billed_out") or 0
                        c_v = request_cost(pin, pout, price_in, price_out)
                        cost_s = f"${c_v:.4f}" if c_v is not None else "—"
                        if c_v is not None:
                            total_cost += c_v
                        lat_s = fmt_ms(m.get("total_s"))
                        print(
                            f"  {clock:<10}{model_s:<22}{int(tot_tok):>12,}{int(pin):>12,}{int(pout):>12,}{cost_s:>11}{lat_s:>10}"
                        )
                    cost_line = f" • ${total_cost:.4f}" if has_price else " • cost: — (set price_in_per_m in config)"
                    print(
                        f"{C.GRAY}  Page total: {quota['billed_total']:,} tokens "
                        f"({quota['billed_in']:,} in / {quota['billed_out']:,} out){cost_line}"
                        f" • {quota['requests']} request(s) • avg TTFT {fmt_ms(quota['avg_ttft_s'])}"
                        f" • avg latency {fmt_ms(quota['avg_total_s'])}{C.RESET}\n"
                    )
                else:
                    print(f"{C.GRAY}  No billed requests yet this session — send a message and watch the ⚡ line.{C.RESET}\n")
            elif cmd == "/compact":
                if len(messages) <= 3:
                    print(f"{C.GRAY}Conversation is already short.{C.RESET}\n")
                else:
                    sp = LiveSpinner("Compacting memory")
                    sp.start()
                    try:
                        messages, _summary = compact_messages(client, model, messages, fresh_messages)
                        state["read_file_cache"] = {}
                    finally:
                        sp.stop()
                    print(f"{C.GREEN}✓ Conversation compacted. (Token Saver keeps tool dumps capped from now on.){C.RESET}\n")
            elif cmd == "/init":
                fallthrough_prompt = (
                    "Inspect this project directory (list files and key config/README files) "
                    "and write a concise EKOCODE.md file summarizing the architecture, tech stack, "
                    "key commands, and coding conventions."
                )
            elif cmd == "/save":
                out_name = arg or f"ekocode_chat_{int(time.time())}.md"
                lines = [f"# Ekocode — Transcript ({model})\n"]
                for m in messages[1:]:
                    role = m.get("role", "unknown").upper()
                    content = m.get("content") or ""
                    if content:
                        lines.append(f"## {role}\n\n{content}\n")
                Path(out_name).write_text("\n".join(lines), encoding="utf-8")
                print(f"{C.GREEN}Saved transcript to {out_name}{C.RESET}\n")
            elif cmd == "/sysinfo":
                print_sysinfo()
            elif cmd == "/calc":
                expr = arg or input(f"{C.CYAN}Expression (e.g. 12*8+5%3): {C.RESET}").strip()
                if not expr:
                    print(f"{C.GRAY}Usage: /calc <expr>  e.g. /calc 12*8+5%3{C.RESET}\n")
                else:
                    try:
                        val = safe_calc(expr)
                        print(f"  {C.CYAN}{expr}{C.RESET} = {C.BOLD}{val}{C.RESET}\n")
                    except Exception as e:
                        print(f"{C.RED}Calc error: {e}{C.RESET} {C.GRAY}(allowed: + - * / // % ** abs round min max pi e){C.RESET}\n")
            elif cmd in ("/hash", "/hashfile"):
                if cmd == "/hash":
                    data = (arg or input(f"{C.CYAN}Text to hash: {C.RESET}")).strip()
                    if not data:
                        print(f"{C.GRAY}Usage: /hash <text>  •  /hashfile <path>{C.RESET}\n")
                    else:
                        raw = data.encode("utf-8")
                        print(f"  {C.CYAN}SHA256:{C.RESET} {hashlib.sha256(raw).hexdigest()}")
                        print(f"  {C.CYAN}MD5:{C.RESET}    {hashlib.md5(raw).hexdigest()}\n")
                else:
                    fp = _resolve_path(arg)
                    if not fp.exists() or not fp.is_file():
                        print(f"{C.RED}File not found: {arg}{C.RESET}\n")
                    else:
                        h256 = hashlib.sha256()
                        hmd5 = hashlib.md5()
                        with open(fp, "rb") as fh:
                            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                                h256.update(chunk)
                                hmd5.update(chunk)
                        print(f"  {C.CYAN}{fp.name}{C.RESET} ({_fmt_bytes(fp.stat().st_size)})")
                        print(f"  {C.CYAN}SHA256:{C.RESET} {h256.hexdigest()}")
                        print(f"  {C.CYAN}MD5:{C.RESET}    {hmd5.hexdigest()}\n")
            elif cmd == "/pass":
                try:
                    ln = int(arg) if arg.strip().isdigit() else 16
                except Exception:
                    ln = 16
                pw = gen_password(ln)
                print(f"  {C.CYAN}Password ({len(pw)}):{C.RESET} {C.BOLD}{pw}{C.RESET}\n")
            elif cmd == "/timer":
                parts2 = arg.split(maxsplit=1)
                secs = parse_timer_seconds(parts2[0]) if parts2 else 0
                if secs <= 0:
                    print(f"{C.GRAY}Usage: /timer <25m|90s|1h30m|300> [label]  e.g. /timer 25m Pomodoro{C.RESET}\n")
                else:
                    label = parts2[1] if len(parts2) > 1 else ""
                    mins = secs // 60
                    disp = f"{secs // 3600}h {(secs % 3600) // 60}m" if secs >= 3600 else (f"{mins}m {secs % 60}s" if secs % 60 else f"{mins}m")
                    threading.Thread(target=_timer_worker, args=(secs, label), daemon=True).start()
                    print(f"{C.GREEN}[Timer] set: {disp}{f' - {label}' if label else ''} (non-blocking, alert + beep on finish){C.RESET}\n")
            elif cmd == "/note":
                if not arg:
                    print(f"{C.GRAY}Usage: /note <text>  (see all: /notes){C.RESET}\n")
                else:
                    notes = load_notes()
                    notes.append(arg)
                    save_notes(notes)
                    print(f"{C.GREEN}✓ Note saved (#{len(notes)}). /notes to list.{C.RESET}\n")
            elif cmd in ("/notes", "/note-list"):
                notes = load_notes()
                if not notes:
                    print(f"{C.GRAY}No notes yet. Save one with {C.CYAN}/note <text>{C.RESET}{C.RESET}\n")
                else:
                    print(f"\n{C.AMBER}{C.BOLD}  == Scratchpad Notes ({len(notes)}) =={C.RESET}")
                    for i, n in enumerate(notes, 1):
                        print(f"  {C.CYAN}{i:2d}.{C.RESET} {n[:140]}")
                    print(f"{C.GRAY}  Clear all: /notes clear{C.RESET}\n")
                    if arg.strip().lower() == "clear":
                        save_notes([])
                        print(f"{C.GREEN}✓ All notes cleared.{C.RESET}\n")
            else:
                skills = _discover_skills()
                sk_key = cmd.lstrip("/").lower()
                if sk_key in skills:
                    sk = skills[sk_key]
                    body = sk["body"]
                    if "$ARGUMENTS" in body:
                        rendered = body.replace("$ARGUMENTS", arg or "")
                    elif arg:
                        rendered = f"{body}\n\nArguments: {arg}"
                    else:
                        rendered = body
                    print(f"{C.CYAN}[Skill /{sk_key}]{C.RESET} loaded from {sk['path'].name}")
                    fallthrough_prompt = rendered
                else:
                    print(f"{C.YELLOW}Unknown command: {cmd}. Type /feat to see all commands & features.{C.RESET}\n")

            if cmd == "/paste" and user_input == "__FROM_PASTE__":
                # Screenshot already appended to the conversation by /paste
                pass
            elif fallthrough_prompt is None:
                continue
            else:
                user_input = fallthrough_prompt

        _record_checkpoint(state, messages, user_input if user_input != "__FROM_PASTE__" else "[image]")
        if user_input == "__FROM_PASTE__":
            pass  # message already queued; fall through to the agent loop
        else:
            # Expand @file mentions (images become multimodal content parts)
            expanded_input, attached_names, image_parts = expand_at_mentions(user_input)
            if attached_names:
                print(f"{C.GRAY}  📎 Attached: {', '.join(attached_names)}{C.RESET}")

            if image_parts:
                user_msg = {
                    "role": "user",
                    "content": [{"type": "text", "text": expanded_input}, *image_parts],
                }
            else:
                user_msg = {"role": "user", "content": expanded_input}
            messages.append(user_msg)

        # Autonomous agent loop (up to 25 steps)
        for _step in range(25):
            if state.pop("_dirty_system_prompt", False) and messages:
                messages[0]["content"] = build_system_prompt()
            est_in = estimate_messages_tokens(messages)
            spinner = LiveSpinner("Thinking", input_tokens=est_in)
            spinner.start()
            printed_header = False
            turn_t0 = time.perf_counter()
            ttft_s = None  # time-to-first-token, set on first streamed piece

            def on_token(tok: str):
                nonlocal printed_header, ttft_s
                if ttft_s is None:
                    ttft_s = max(0.0, time.perf_counter() - turn_t0)
                if not printed_header:
                    spinner.stop()
                    print(
                        f"\n{C.CYAN}✻{C.RESET} {C.BOLD}{C.WHITE}Ekocode{C.RESET} {C.DARK_GRAY}›{C.RESET} ",
                        end="", flush=True,
                    )
                    printed_header = True
                print(tok, end="", flush=True)

            try:
                active_tools = None
                if state["tools_enabled"]:
                    all_schemas = active_tool_schemas(state)
                    if state["plan_mode"]:
                        active_tools = [t for t in all_schemas if t["function"]["name"] in READ_ONLY_TOOLS]
                    else:
                        active_tools = all_schemas

                res = client.chat_completion(
                    model=model,
                    messages=messages,
                    tools=active_tools,
                    stream=True,
                    on_token=on_token,
                )
            except urllib.error.HTTPError as e:
                spinner.stop()
                err_msg = format_http_error(e)
                if state["tools_enabled"] and e.code == 400 and "tool" in err_msg.lower():
                    print(f"\n{C.YELLOW}Note: '{model}' doesn't support tool calling; retrying in chat-only mode...{C.RESET}")
                    state["tools_enabled"] = False
                    continue
                show_axolotl_mood("error", f"{C.RED}API Error: {err_msg}{C.RESET}")
                break
            except KeyboardInterrupt:
                spinner.stop()
                print(f"\n{C.YELLOW}(interrupted){C.RESET}\n")
                break
            except Exception as e:
                spinner.stop()
                show_axolotl_mood("error", f"{C.RED}Request failed: {e}{C.RESET}")
                break
            finally:
                spinner.stop()

            turn_dt = max(0.01, time.perf_counter() - turn_t0)
            usage = res.get("usage") or {}
            est_out = estimate_tokens((res.get("content") or "") + json.dumps(res.get("tool_calls") or []))
            billed_in, billed_out, billed_total, usage_src = billed_tokens_from_usage(usage, est_in, est_out)
            # TTFT fallback: non-streamed/tool-only responses have no first
            # token event — report total latency as the TTFT ceiling.
            metric_ttft = ttft_s if ttft_s is not None else turn_dt
            stream_dt = max(0.01, turn_dt - metric_ttft)
            tps = (billed_out / stream_dt) if billed_out else 0.0
            metric = {
                "seq": int(state.get("request_count") or 0) + 1,
                "ts": time.time(),
                "model": model,
                "billed_in": billed_in,
                "billed_out": billed_out,
                "billed_total": billed_total,
                "usage_source": usage_src,
                "ttft_s": round(float(metric_ttft), 4),
                "total_s": round(float(turn_dt), 4),
                "tps": round(float(tps), 2) if tps else None,
                "est_in": int(est_in),
                "est_out": int(est_out),
                "tool_calls": len(res.get("tool_calls") or []),
            }
            record_request_metric(state, metric)
            quota = session_quota_summary(state)

            if res.get("content"):
                state["last_reply"] = res["content"]

            if printed_header:
                _pin, _pout = get_pricing(cfg)
                print(f"\n{format_request_line(metric, quota, _pin, _pout)}\n")

            assistant_msg = {"role": "assistant", "content": res["content"] or None}
            if res["tool_calls"]:
                assistant_msg["tool_calls"] = res["tool_calls"]
            messages.append(assistant_msg)

            if not res["tool_calls"]:
                # Token Saver: prune stale tool dumps, then auto-compact if the
                # history estimate crosses the trigger (long chats only).
                prune_old_tool_results(messages)
                hist_est = estimate_history_tokens(messages)
                if hist_est > AUTO_COMPACT_TOKEN_TRIGGER and len(messages) > 12:
                    sp2 = LiveSpinner("Auto-compacting memory (Token Saver)")
                    sp2.start()
                    try:
                        messages, _summary = compact_messages(client, model, messages, fresh_messages)
                    except Exception:
                        pass  # keep full history if compact call fails
                    finally:
                        sp2.stop()
                    print(f"{C.GRAY}  💾 Token Saver auto-compacted history (~{fmt_tokens(hist_est)} tok → summary).{C.RESET}")
                save_session_snapshot(messages, model, state)
                break

            # Execute requested tools (spinner guaranteed stopped!)
            for tc, result_text in execute_tool_calls_batch(res["tool_calls"], state):
                # Token Saver: cap oversized tool dumps before they bloat history,
                # then prune older tool payloads so they stop being re-sent.
                result_text = truncate_tool_result(result_text)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result_text,
                })
                prune_old_tool_results(messages)


if __name__ == "__main__":
    main()