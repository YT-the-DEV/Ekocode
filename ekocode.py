#!/usr/bin/env python3
"""
EkoCloud by Yatharth v5.0 (Self-Evolving Axolotl Edition)
A powerful, zero-dependency terminal AI coding agent featuring:
- True-Color 22x14 Pixel-Art Axolotl mascot (only the Axolotl is pink!)
- Built-in Self-Upgrade Engine (/upgrade, /reload, /rollback)
- Safe Auto-Approve mode + always-on Safety Shield blocking harmful commands
- Live token/context tracking, @file mentions, /pin, /feat, !shell mode, and 12 tools

Pre-configured for https://ekoaham.com/v1 (works with any OpenAI-compatible API).
Requires only Python 3.8+ (standard library only, no pip install needed).
"""

import base64
import ctypes
import difflib
import fnmatch
import getpass
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

if os.name == "nt":
    import msvcrt

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

APP_NAME = "EkoCloud"
APP_AUTHOR = "Yatharth"
APP_VERSION = "5.0.0"
DEFAULT_BASE_URL = "https://ekoaham.com/v1"
DEFAULT_MODEL = os.environ.get("EKO_MODEL", "") or "eko-cloud"
CONFIG_PATH = Path.home() / ".ekocode_config.json"
SESSION_PATH = Path.home() / ".ekocode_last_session.json"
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

SYSTEM_PROMPT = """You are EkoCloud (created by Yatharth), an elite self-evolving AI coding agent running directly inside the user's terminal.

You have 12 tools to inspect, search, glob, read, edit, create, delete files, run safe shell commands, inspect git state, fetch web documentation, and track multi-step task checklists.

Operating principles:
- Think carefully and inspect the codebase before making changes. Always read an existing file before editing it.
- For multi-step coding tasks, use todo_write to create a clear checklist and update items as you complete them.
- Prefer edit_file for surgical edits to existing files; use write_file for new files or complete rewrites.
- Never attempt destructive system commands; a Safety Shield blocks harmful commands automatically.
- If asked to self-upgrade or modify yourself, your own source file is located at: {self_path}
  Always validate any self-edit with `python -m py_compile "{self_path}"` and remind the user to type `/reload` to hot-restart with the upgrade live.
- Be concise, sharp, and practical. Summarize what you changed clearly.

Environment:
- Working directory: {cwd}
- OS: {os_name}
- Git branch: {git_branch}
- Mode: {mode_note}
{pinned_context}{project_instructions}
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
        f"{C.BOLD}{C.WHITE}EkoCloud{C.RESET} {C.AMBER}by {APP_AUTHOR}{C.RESET} {C.GRAY}v{APP_VERSION}{C.RESET}",
        f"{C.CYAN}{model or '(select model)'}{C.RESET}  {C.DARK_GRAY}•{C.RESET}  {mode_badge}",
        f"{C.GRAY}{cwd_short}{C.RESET}",
        f"{branch_badge}  {C.DARK_GRAY}•{C.RESET}  {C.GREEN}🛡 Safety Shield ON{C.RESET}",
        f"{C.GRAY}Endpoint: {base_url}{C.RESET}",
        f"{C.GRAY}Self-Evolve: {C.AMBER}/upgrade <idea>{C.GRAY}  •  {C.CYAN}/reload{C.GRAY}  •  {C.CYAN}/rollback{C.RESET}",
        f"{C.GRAY}Commands: {C.CYAN}/feat{C.GRAY} (all features)  •  {C.CYAN}@file{C.GRAY}  •  {C.CYAN}!cmd{C.RESET}",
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
                print(f"  {r}   {C.BOLD}{C.WHITE}EkoCloud{C.RESET} {C.AMBER}by {APP_AUTHOR}{C.RESET}")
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
    """Validates syntax and hot-restarts EkoCloud in the same terminal window."""
    proc = subprocess.run(
        [sys.executable, "-m", "py_compile", str(SELF_SCRIPT_PATH)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        show_axolotl_mood("error", f"{C.RED}Syntax error in {SELF_SCRIPT_PATH.name} — reload aborted!{C.RESET}")
        print(f"{C.RED}{proc.stderr.strip()}{C.RESET}")
        print(f"{C.YELLOW}Tip: Run /rollback to restore your previous working version.{C.RESET}\n")
        return
    print(f"{C.GREEN}✓ Syntax verified! Hot-reloading EkoCloud...{C.RESET}\n")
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
    (r"(?i):\s*\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "Fork bomb"),
]


def check_harmful_command(cmd: str) -> str:
    for pattern, reason in HARMFUL_COMMAND_RULES:
        if re.search(pattern, cmd):
            return reason
    return ""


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
            "model": model,
            "cwd": str(Path.cwd()),
            "saved_at": time.time(),
            "prompt_tokens": state["prompt_tokens"],
            "completion_tokens": state["completion_tokens"],
            "messages": sanitize_messages_for_save(messages[1:]),
        }
        SESSION_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        pass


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
    tmp = Path(tempfile.gettempdir()) / f"ekocloud_paste_{int(time.time() * 1000)}.png"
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
    for fname in ("EKOCLOUD.md", "AGENTS.md", "README.md"):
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
            "User-Agent": f"EkoCloud/{APP_VERSION}",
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
# Tool Schemas (12 Agentic Tools)
# ---------------------------------------------------------------------------

READ_ONLY_TOOLS = {
    "list_files", "glob_files", "read_file", "search_files",
    "git_status", "git_diff", "web_fetch", "todo_write",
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


def execute_tool(name: str, args: dict, state: dict) -> str:
    if state.get("plan_mode") and name not in READ_ONLY_TOOLS:
        return f"Blocked: EkoCloud is currently in Plan Mode (read-only). Explain your proposed {name} action in the plan instead."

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
            p = _resolve_path(args["path"])
            if not p.exists() or not p.is_file():
                return f"Error: file '{args['path']}' not found."
            text = p.read_text(encoding="utf-8", errors="replace")
            all_lines = text.splitlines()
            start = max(1, int(args.get("start_line") or 1))
            end = min(len(all_lines), int(args.get("end_line") or min(len(all_lines), start + 349)))
            numbered = [f"{i:4d} | {all_lines[i - 1]}" for i in range(start, end + 1)]
            header = f"File: {args['path']} (lines {start}-{end} of {len(all_lines)})"
            return header + "\n" + "\n".join(numbered)

        elif name == "write_file":
            p = _resolve_path(args["path"])
            if is_protected_path(p):
                show_axolotl_mood("error", f"{C.RED}🛡 Safety Shield blocked write: {args['path']}{C.RESET}")
                return f"BLOCKED by Safety Shield: cannot write to protected system/git path '{args['path']}'."
            # Auto-backup if EkoCloud is modifying itself!
            if p == SELF_SCRIPT_PATH:
                bak = create_self_backup()
                print(f"{C.CYAN}  🧬 Self-modification detected — backed up to {bak.name}{C.RESET}")
            new_content = args["content"]
            old_content = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
            action = "Overwrite" if p.exists() else "Create"
            badge = f" {C.GREEN}[auto]{C.RESET}" if state["auto_approve"] else ""
            print(f"\n{C.AMBER}◆ {action} file:{C.RESET} {C.BOLD}{args['path']}{C.RESET}{badge}")
            _print_diff(old_content, new_content, args["path"])
            if not state["auto_approve"]:
                choice = _confirm(f"Allow {action.lower()} {args['path']}?", allow_always=True)
                if choice == "a":
                    state["auto_approve"] = True
                elif choice != "y":
                    return "User declined this file write."
            _record_undo(state, p)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new_content, encoding="utf-8")
            return f"Successfully wrote {len(new_content)} chars to {args['path']}."

        elif name == "edit_file":
            p = _resolve_path(args["path"])
            if is_protected_path(p):
                show_axolotl_mood("error", f"{C.RED}🛡 Safety Shield blocked edit: {args['path']}{C.RESET}")
                return f"BLOCKED by Safety Shield: cannot edit protected path '{args['path']}'."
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
            print(f"\n{C.AMBER}◆ Edit file:{C.RESET} {C.BOLD}{args['path']}{C.RESET}{badge}")
            _print_diff(old_content, new_content, args["path"])
            if not state["auto_approve"]:
                choice = _confirm(f"Apply edit to {args['path']}?", allow_always=True)
                if choice == "a":
                    state["auto_approve"] = True
                elif choice != "y":
                    return "User declined this file edit."
            _record_undo(state, p)
            p.write_text(new_content, encoding="utf-8")
            return f"Successfully edited {args['path']}."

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
                return f"BLOCKED by EkoCloud Safety Shield ({block_reason}). Use a safe alternative."

            badge = f" {C.GREEN}[safe-auto]{C.RESET}" if state["auto_approve"] else ""
            print(f"\n{C.BLUE}◆ Run command:{C.RESET} {C.BOLD}{cmd}{C.RESET}{badge}")
            if not state["auto_approve"]:
                choice = _confirm("Execute this command?", allow_always=True)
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
            req = urllib.request.Request(url, headers={"User-Agent": f"EkoCloud/{APP_VERSION}"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read(250_000).decode("utf-8", errors="replace")
            cleaned = _strip_html(raw)
            return cleaned[:7000] or "(empty response)"

        elif name == "todo_write":
            tasks = args.get("tasks") or []
            state["tasks"] = tasks
            print_tasks(tasks)
            return f"Updated task list ({len(tasks)} items)."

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


def print_context_meter(messages: list, state: dict):
    sys_tok = estimate_tokens(messages[0].get("content", "")) if messages else 0
    hist_tok = estimate_messages_tokens(messages[1:])
    tools_tok = estimate_tokens(json.dumps(TOOLS_SCHEMA)) if state["tools_enabled"] else 0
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
  • Session total : ↑ {state['prompt_tokens']:,} in  •  ↓ {state['completion_tokens']:,} out  •  {state['prompt_tokens'] + state['completion_tokens']:,} total{C.RESET}
""")


def print_safety_info():
    print(f"""
{C.GREEN}{C.BOLD}  🛡 EkoCloud Safety Shield (Always Active){C.RESET}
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
    """Displays the full categorized EkoCloud Feature & Command Showcase (/feat)."""
    print(f"""
{C.BOLD}{C.WHITE}  EkoCloud {C.AMBER}by {APP_AUTHOR}{C.GRAY} v{APP_VERSION} — All Features & Commands{C.RESET}
{C.DARK_GRAY}  ──────────────────────────────────────────────────────────────────────────{C.RESET}

  {C.AMBER}{C.BOLD}🧬 Self-Evolution (Modify & Upgrade EkoCloud Itself){C.RESET}
    {C.CYAN}/upgrade <idea>{C.RESET}  Auto-backup + EkoCloud edits its own code & syntax-checks it
    {C.CYAN}/reload{C.RESET}          Hot-restart EkoCloud in-place to load your new upgrade live
    {C.CYAN}/rollback{C.RESET}        Restore the previous backup of EkoCloud & reload immediately

  {C.AMBER}{C.BOLD}🛡 Modes & Safety{C.RESET}
    {C.CYAN}/auto{C.RESET}            Toggle Safe Auto-Approve ON/OFF (ON by default)
    {C.CYAN}/plan{C.RESET}            Toggle Plan Mode (read-only analysis before touching code)
    {C.CYAN}/safety{C.RESET}          View all harmful commands blocked by the Safety Shield
    {C.CYAN}/undo{C.RESET}            Revert the last file write, edit, or delete checkpoint

  {C.AMBER}{C.BOLD}⚡ Workspace & Zero-Token Dev Tools{C.RESET}
    {C.CYAN}/tree [depth]{C.RESET}    Clean project directory tree
    {C.CYAN}/search <regex>{C.RESET}  Instant local grep across files (uses 0 LLM tokens)
    {C.CYAN}/git{C.RESET}             Instant git branch, status & recent commits dashboard
    {C.CYAN}/diff [file]{C.RESET}     Colored git diff in your terminal
    {C.CYAN}/pin <file>{C.RESET}      Pin a file so EkoCloud always keeps it in context
    {C.CYAN}/unpin [file]{C.RESET}    Unpin one file (or all pinned files)
    {C.CYAN}/cd <dir>{C.RESET}        Switch working directory   •   {C.CYAN}/ls{C.RESET}  Quick list
    {C.CYAN}/init{C.RESET}            Auto-generate an EKOCLOUD.md architecture guide for this repo

  {C.AMBER}{C.BOLD}📊 Session, Tokens & Mascot{C.RESET}
    {C.CYAN}/model [name]{C.RESET}    Fetch & switch models from your provider
    {C.CYAN}/context{C.RESET}         Visual context-window bar & token usage breakdown (/usage)
    {C.CYAN}/tasks{C.RESET}           Show active multi-step agent checklist
    {C.CYAN}/compact{C.RESET}         AI-summarize long chat history to save tokens
    {C.CYAN}/copy{C.RESET}            Copy EkoCloud's last reply straight to your clipboard
    {C.CYAN}/resume{C.RESET}          Resume your previous auto-saved session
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
    print(f"\n{C.AMBER}Running EkoCloud diagnostics on {client.base_url} ...{C.RESET}")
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
    base_url = os.environ.get("EKO_BASE_URL") or cfg.get("base_url") or DEFAULT_BASE_URL
    api_key = clean_api_key(os.environ.get("EKO_API_KEY") or cfg.get("api_key") or "")
    model = os.environ.get("EKO_MODEL") or cfg.get("model") or ""

    if not api_key:
        print(f"\n{C.AMBER}{C.BOLD}EkoCloud by {APP_AUTHOR} — First-Time Setup{C.RESET}")
        print(f"{C.GRAY}Base URL: {base_url}{C.RESET}")
        print(f"{C.GRAY}Tip: On Windows PowerShell, right-click to paste your sk-... key (input is hidden).{C.RESET}")
        while not api_key:
            api_key = clean_api_key(getpass.getpass(f"{C.CYAN}API Key: {C.RESET}"))
        save_ans = input(f"{C.GRAY}Save key locally in {CONFIG_PATH}? [Y/n]: {C.RESET}").strip().lower()
        if save_ans in ("", "y", "yes"):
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
    try:
        client, model, cfg = setup_session()
    except (KeyboardInterrupt, EOFError):
        print("\nBye!")
        return

    state = {
        "auto_approve": True,
        "plan_mode": False,
        "tools_enabled": True,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "undo_stack": [],
        "tasks": [],
        "pinned_files": {},
        "last_reply": "",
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
            project_instructions=load_project_instructions(),
        )

    def fresh_messages():
        return [{"role": "system", "content": build_system_prompt()}]

    messages = fresh_messages()
    animate_welcome(client.base_url, model, get_git_branch(), state)

    while True:
        try:
            user_input = read_user_prompt(model, state, messages)
        except (KeyboardInterrupt, EOFError):
            save_session_snapshot(messages, model, state)
            print(f"\n{C.GRAY}Session saved. See you next time! — EkoCloud by {APP_AUTHOR}{C.RESET}")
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
                print(f"{C.GRAY}Session saved. See you next time! — EkoCloud by {APP_AUTHOR}{C.RESET}")
                break
            elif cmd in ("/feat", "/features", "/help"):
                print_features()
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
                idea = arg or input(f"{C.CYAN}What feature/change should EkoCloud add to itself? {C.RESET}").strip()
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
                if not SESSION_PATH.exists():
                    print(f"{C.GRAY}No previous saved session found.{C.RESET}\n")
                else:
                    try:
                        saved = json.loads(SESSION_PATH.read_text(encoding="utf-8"))
                        messages = fresh_messages() + (saved.get("messages") or [])
                        state["prompt_tokens"] = int(saved.get("prompt_tokens") or 0)
                        state["completion_tokens"] = int(saved.get("completion_tokens") or 0)
                        print(f"{C.GREEN}✓ Resumed previous session ({len(messages) - 1} messages).{C.RESET}\n")
                    except Exception as e:
                        print(f"{C.RED}Failed to resume: {e}{C.RESET}\n")
            elif cmd == "/model":
                model = arg if arg else pick_model(client, model)
                cfg["model"] = model
                save_config(cfg)
                state["tools_enabled"] = True
                print(f"{C.GREEN}Switched model to: {model}{C.RESET}\n")
            elif cmd == "/plan":
                state["plan_mode"] = not state["plan_mode"]
                messages[0]["content"] = build_system_prompt()
                label = "ON (read-only)" if state["plan_mode"] else "OFF"
                print(f"{C.YELLOW}Plan Mode: {label}{C.RESET}\n")
            elif cmd == "/auto":
                state["auto_approve"] = not state["auto_approve"]
                messages[0]["content"] = build_system_prompt()
                status = "ON (safe edits & commands auto-run; harmful blocked)" if state["auto_approve"] else "OFF (ask before edits & commands)"
                print(f"{C.GREEN if state['auto_approve'] else C.YELLOW}Safe Auto-Approve: {status}{C.RESET}\n")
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
                state["tasks"] = []
                print(f"{C.GREEN}Conversation cleared.{C.RESET}\n")
            elif cmd in ("/usage", "/cost"):
                print_context_meter(messages, state)
            elif cmd == "/compact":
                if len(messages) <= 3:
                    print(f"{C.GRAY}Conversation is already short.{C.RESET}\n")
                else:
                    sp = LiveSpinner("Compacting memory")
                    sp.start()
                    try:
                        summary_req = messages + [{
                            "role": "user",
                            "content": "Summarize our work, files modified, and key decisions so far in concise bullet points for continuing this coding session.",
                        }]
                        res = client.chat_completion(model=model, messages=summary_req, stream=False)
                    finally:
                        sp.stop()
                    summary = res.get("content") or ""
                    messages = fresh_messages() + [{
                        "role": "assistant",
                        "content": f"[Compacted session summary]\n{summary}",
                    }]
                    print(f"{C.GREEN}✓ Conversation compacted.{C.RESET}\n")
            elif cmd == "/init":
                fallthrough_prompt = (
                    "Inspect this project directory (list files and key config/README files) "
                    "and write a concise EKOCLOUD.md file summarizing the architecture, tech stack, "
                    "key commands, and coding conventions."
                )
            elif cmd == "/save":
                out_name = arg or f"ekocloud_chat_{int(time.time())}.md"
                lines = [f"# EkoCloud by {APP_AUTHOR} — Transcript ({model})\n"]
                for m in messages[1:]:
                    role = m.get("role", "unknown").upper()
                    content = m.get("content") or ""
                    if content:
                        lines.append(f"## {role}\n\n{content}\n")
                Path(out_name).write_text("\n".join(lines), encoding="utf-8")
                print(f"{C.GREEN}Saved transcript to {out_name}{C.RESET}\n")
            else:
                print(f"{C.YELLOW}Unknown command: {cmd}. Type /feat to see all commands & features.{C.RESET}\n")

            if cmd == "/paste" and user_input == "__FROM_PASTE__":
                # Screenshot already appended to the conversation by /paste
                pass
            elif fallthrough_prompt is None:
                continue
            else:
                user_input = fallthrough_prompt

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
            est_in = estimate_messages_tokens(messages)
            spinner = LiveSpinner("Thinking", input_tokens=est_in)
            spinner.start()
            printed_header = False
            turn_t0 = time.perf_counter()

            def on_token(tok: str):
                nonlocal printed_header
                if not printed_header:
                    spinner.stop()
                    print(
                        f"\n{C.CYAN}✻{C.RESET} {C.BOLD}{C.WHITE}EkoCloud{C.RESET} {C.DARK_GRAY}›{C.RESET} ",
                        end="", flush=True,
                    )
                    printed_header = True
                print(tok, end="", flush=True)

            try:
                active_tools = None
                if state["tools_enabled"]:
                    if state["plan_mode"]:
                        active_tools = [t for t in TOOLS_SCHEMA if t["function"]["name"] in READ_ONLY_TOOLS]
                    else:
                        active_tools = TOOLS_SCHEMA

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
            in_tok = int(usage.get("prompt_tokens") or est_in)
            out_tok = int(
                usage.get("completion_tokens")
                or estimate_tokens((res.get("content") or "") + json.dumps(res.get("tool_calls") or []))
            )
            state["prompt_tokens"] += in_tok
            state["completion_tokens"] += out_tok

            if res.get("content"):
                state["last_reply"] = res["content"]

            if printed_header:
                tps = out_tok / turn_dt
                print(
                    f"\n{C.DARK_GRAY}  ⚡ ↑{fmt_tokens(in_tok)} ↓{fmt_tokens(out_tok)} tok "
                    f"• {tps:.1f} tok/s • {turn_dt:.1f}s{C.RESET}\n"
                )

            assistant_msg = {"role": "assistant", "content": res["content"] or None}
            if res["tool_calls"]:
                assistant_msg["tool_calls"] = res["tool_calls"]
            messages.append(assistant_msg)

            if not res["tool_calls"]:
                save_session_snapshot(messages, model, state)
                break

            # Execute requested tools (spinner guaranteed stopped!)
            for tc in res["tool_calls"]:
                fn_name = tc["function"]["name"]
                raw_args = tc["function"].get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args)
                except json.JSONDecodeError:
                    parsed_args = {}

                if fn_name not in ("write_file", "edit_file", "delete_file", "run_command", "todo_write"):
                    preview = ", ".join(f"{k}={v!r}" for k, v in parsed_args.items())
                    print(f"  {C.CYAN}⚡ {fn_name}{C.RESET}{C.GRAY}({preview[:75]}){C.RESET}")

                result_text = execute_tool(fn_name, parsed_args, state)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result_text,
                })


if __name__ == "__main__":
    main()