# Ekocode

An experimental, dependency-free Python terminal coding agent for developers using their own OpenAI-compatible API.

Ekocode runs locally and supports repository inspection, file editing, shell commands, tool calling, context tracking, and an animated axolotl mascot. It is an independent project, not affiliated with Anthropic or OpenAI.

## Quick start

Requires Python 3.8+ and an API key for a provider you trust.

```bash
git clone https://github.com/YT-the-DEV/Ekocode.git
cd Ekocode
python ekocode_1.py --help
python ekocode_1.py
```

On Windows, double-click `start_launcher.bat` or run `py -3 ekocode_1.py`.

On first launch, enter your provider's API base URL and key. There is no implicit hosted provider. You may choose a model from the provider's model list.

Configure the client with environment variables if preferred:

| Variable | Description |
| --- | --- |
| `EKO_BASE_URL` | OpenAI-compatible API base URL (include the API version path if required). Remote endpoints require HTTPS. |
| `EKO_MODEL` | Model identifier from your provider |
| `EKO_API_KEY` | API key; never put it in a tracked file |

The app only saves a newly entered API key when you explicitly choose to save it to `~/.ekocode_config.json`. Keep this file private. Existing keys are not reused automatically when switching providers.

## Features

- Repository exploration, file edits, shell commands, task tracking and Git inspection.
- Context tracking, project instructions (`EKOCODE.md`, `AGENTS.md`, `README.md`), and optional memory.
- Optional MCP tools, configured in `mcp_config.json`; shipped examples are disabled by default.
- Experimental self-upgrade with backups via `/upgrade`, `/reload`, and `/rollback`.
- `/feat` lists commands, `/model` selects a model, and `/test` checks provider connectivity.

## Safety and privacy

This is an early beta, not a hardened security sandbox. Review proposed changes, use a disposable test project for unfamiliar workflows, and avoid running it with administrator privileges. By default, Ekocode asks before edits or commands and starts with strict path checks. `/auto` and `/strict` change those settings; enabling automatic execution increases risk.

The shell and enabled MCP servers can perform actions with your OS permissions. They can access data outside the working directory, so strict path checks are not a complete isolation boundary. Untrusted repository instructions can also influence the agent. Only enable MCP servers you trust; project permission files and hooks require explicit opt-in via `EKO_TRUST_PROJECT=1`. Hooks execute commands, so inspect them first.

Prompts, selected file content and tool results may be sent to your chosen API provider. Providers may charge per token: monitor usage and set a budget. Local session history can also contain sensitive project information. Do not submit secrets or confidential files unintentionally.

## Contributing

Bug reports and small, focused contributions are welcome. Open an issue describing the reproducible problem or proposed change before larger work. Include your OS, Python version, reproduction steps, and expected behavior. Never include API keys or private project data in an issue.

To run the public-default regression tests:

```bash
python -m unittest discover -s tests
```

## License

[MIT](LICENSE).
