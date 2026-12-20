# EkoCloud 🦎

**A self-evolving terminal AI coding agent by [Yatharth](https://github.com/YT-the-DEV).**

EkoCloud runs right inside your terminal with a pixel-art axolotl mascot, 12 built-in
tools, a safety shield, and a self-upgrade engine. Zero dependencies — just Python 3.8+
and the standard library.

![EkoCloud in action](docs/screenshot.png)

## Features

- 🎨 **Pixel-art axolotl mascot** with true-color terminal rendering
- 🔧 **12 tools** — list, glob, read, write, edit, delete, search files, run shell
  commands, git status/diff, fetch web docs, and multi-step todo tracking
- 🛡️ **Safety Shield** — always-on blocking of destructive commands, plus a
  Safe Auto-Approve mode for trusted edits
- 🔄 **Self-Upgrade Engine** — `/upgrade`, `/reload`, `/rollback` with automatic backups
- 📊 **Live context tracking** — token usage, `@file` mentions, `/pin`, `/feat`, `!shell` mode
- 🧠 **Project instructions** — drop an `EKOCLOUD.md`, `AGENTS.md`, or `README.md` in a repo
  and EkoCloud picks it up automatically
- 🖼️ **Image input** — paste screenshots straight into the chat

## Install

No pip install needed.

```bash
git clone https://github.com/YT-the-DEV/Ekocode.git
cd Ekocode
python ekocode_1.py
```

On Windows, double-click `start_launcher.bat` (or run `py -3 ekocode_1.py`).
The current entry point is `ekocode_1.py`; the earlier `ekocode.py` is no longer shipped.

## Configuration

EkoCloud talks to any OpenAI-compatible API. On first run it asks for your base URL
and API key and saves them to `~/.ekocode_config.json` (outside the repo — never commit it).

You can also configure it with environment variables:

| Variable | Description |
| --- | --- |
| `EKO_BASE_URL` | API base URL (default `https://ekoaham.com/v1`) |
| `EKO_MODEL` | Model ID to use |
| `EKO_API_KEY` | API key (or enter it interactively) |

## Slash commands

| Command | What it does |
| --- | --- |
| `/model [name]` | Fetch and switch models from your provider |
| `/upgrade` | Self-upgrade the agent |
| `/reload` | Hot-restart with the latest code |
| `/rollback` | Restore the previous version |
| `/pin` | Pin a file to the context |
| `/feat` | Toggle a feature |
| `/test` | Run a provider connectivity test |

Type `!<command>` to drop into shell mode, or `@filename` to mention a file.

## License

[MIT](LICENSE) © Yatharth
