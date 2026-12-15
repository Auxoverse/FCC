# Free Claude Code (FCC) — Setup & Usage Manual

This manual covers installing FCC, configuring providers, launching your coding
agents through it, using the API and messaging integrations, managing the
installation, and fixing the most common problems.

FCC is a local proxy that routes coding agents (Claude Code, Codex, OpenCode,
and others) to models from any supported provider — free, paid, subscription,
or local.

---

## 1. Requirements

| Requirement | Notes |
| --- | --- |
| Python 3.14.10 | Installed automatically by the installer via uv |
| uv (package manager) | Installer sets this up |
| macOS, Linux, or Windows | Desktop tray is macOS/Windows only; Linux uses `fcc-server` |
| A coding agent (optional) | e.g. Claude Code — installed separately, see section 5 |
| A provider API key | e.g. NVIDIA NIM, OpenRouter, Groq — see section 4 |

Disk space: the Claude Code native binary alone is ~320 MB, and FCC stores
usage metadata locally. Keep at least a few GB free or the server may fail to
write logs and state.

---

## 2. Installation

### macOS / Linux

```bash
curl -fsSL "https://raw.githubusercontent.com/Alishahryar1/free-claude-code/main/scripts/install.sh" | sh
```

### Windows (PowerShell)

```powershell
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/Alishahryar1/free-claude-code/main/scripts/install.ps1")))
```

During install, when prompted:

1. **Choose at least one coding agent** to wire up.
2. **Optionally enable RTK + Headroom** — token optimization for supported
   agents (up to 90% lower token usage).
3. For local voice transcription on Discord/Telegram, install with
   `--voice-local` (macOS/Linux) or `-VoiceLocal` (Windows).

The installer places these commands on your PATH:

`fcc-desktop`, `fcc-server`, `fcc-doctor`, `fcc-update`, plus one launcher
per agent (`fcc-claude`, `fcc-codex`, ... — see section 5).

### Installing from this repository (development)

If you are working from a checkout, the virtual environment already contains
every FCC command:

```bash
cd /path/to/cli-backend
source .venv/bin/activate
# then any command works, e.g.:
fcc-server --version
```

Or run them directly without activating:

```bash
.venv/bin/fcc-server
.venv/bin/fcc-claude
```

---

## 3. Where FCC Keeps Its Data

| Path | Contents |
| --- | --- |
| `~/.fcc/.env` | Your managed settings (API keys, model selection, proxy auth) |
| `~/.fcc/` | Config, auth tokens, usage database, agent workspace, temp files |
| `~/.fcc/logs/server.log` | Server logs (the Admin UI URL is printed here at startup) |

Launchers (`fcc-claude`, etc.) automatically start one shared `fcc-server` if
one is not already running, and stop cleanly when the agent exits.

---

## 4. First-Time Setup

### Step 1 — Start FCC

macOS / Windows:

```bash
fcc-desktop
```

Linux (or any OS, terminal-managed):

```bash
fcc-server
```

FCC prints the **Admin UI URL** (default `http://127.0.0.1:8082`) in the
server log / terminal. On macOS/Windows the tray or menu-bar icon can open it
too.

### Step 2 — Add a provider API key (example: NVIDIA NIM)

1. Create a key at the provider's console
   (e.g. [build.nvidia.com/settings/api-keys](https://build.nvidia.com/settings/api-keys)).
2. Open the Admin UI.
3. Go to **Providers**, select the provider (e.g. NVIDIA NIM), click
   **Add key**, paste the key, click **Save**.
4. Click **Apply**.

Multiple numbered keys per provider are supported: use **Add key**, remove
rows, or drag handles to reorder. Key 1 is used first; FCC fails over
automatically if a key hits its rate limit.

For subscription access (e.g. ChatGPT), use **Providers -> OAuth providers**
instead of pasting a key.

For a custom or self-hosted endpoint: **Providers -> Custom providers -> Add
provider** — enter the base URL, optional keys, and API format. Leave
**Model IDs** empty for automatic model discovery.

### Step 3 — Choose a model

1. In the Admin UI, search the `MODEL` dropdown and pick a model.
2. If the provider cannot list models, type it manually as
   `<provider-id>/<exact-provider-model-id>`.
3. Click **Apply**.

Optional: add an ordered **Fallback Models** list under **Model Config**. It
applies to every connected client; a failed request may consume usage from
more than one provider before succeeding.

### Step 4 — (Recommended) Enable Proxy Authentication

In Admin, enable **Proxy Authentication** to protect the local proxy with a
bearer token. Any client that talks to FCC directly must then send this token
as its API key.

---

## 5. Usage Manual — Coding Agents

Run the launcher for your agent from any terminal. The launcher injects the
proxy configuration, starts the server if needed, and opens the agent as
usual:

| Agent | Command |
| --- | --- |
| Claude Code | `fcc-claude` |
| Codex | `fcc-codex` |
| Pi | `fcc-pi` |
| OpenCode | `fcc-opencode` |
| Cline | `fcc-cline` |
| Hermes | `fcc-hermes` |
| DeepSeek Harness (web) | `fcc-dsh` |
| Grok Build | `fcc-grok` |
| Muse Code | `fcc-muse` |
| Aider | `fcc-aider` |
| Antigravity CLI | `fcc-agy` |
| VS Code Chat | configure via the installer integration |

Everything else works the same as the native agent — including Claude Code's
`/model` picker, which lists your configured FCC models. For Claude Code,
Fable / Opus / Sonnet / Haiku route to the equivalent supported models.

**Installing an agent (example — Claude Code):**

```bash
npm install -g @anthropic-ai/claude-code --allow-scripts=@anthropic-ai/claude-code
```

The `--allow-scripts` flag matters — see Troubleshooting, section 9.1.

**Backgrounding the server:** `fcc-server` runs in the foreground. Either
keep its terminal open, launch `fcc-desktop` instead, or run
`nohup fcc-server &`.

---

## 6. Usage Manual — API & Messaging

### Use the API directly

Any client or SDK for these APIs can call FCC:

- OpenAI Chat Completions, OpenAI Responses: base URL `http://127.0.0.1:8082/v1`
- Anthropic Messages, Gemini generateContent: base URL `http://127.0.0.1:8082`

Every FCC model works on every endpoint. If Proxy Authentication is enabled,
use the proxy token as the client's API key.

### ChatGPT Desktop (MCP tools)

Connect the **ChatGPT Desktop** card in **Admin UI → Integrations**. The
ChatGPT desktop app has no custom model gateway, so FCC's MCP endpoint is
exposed instead: copy the URL the card shows and add it in ChatGPT under
**Plugins → Add custom MCP server**. You then get these tools inside
ChatGPT: `fcc_chat` (one prompt to FCC's selected model),
`fcc_list_models`, and coding-session tools (`fcc_session_create`,
`fcc_session_send`, `fcc_session_status` — these need Codex installed, see
section 5).

Limitations: this does **not** swap ChatGPT's underlying model; plugin
availability depends on your ChatGPT plan, region, and interface; if
ChatGPT cannot reach your machine you need OpenAI's Secure MCP Tunnel;
and only add MCP servers you trust — tool content can be manipulated by
prompt injection. Enable **Proxy Authentication** (section 4.4) before
exposing the endpoint beyond loopback.

### Use from your phone (Discord / Telegram)

1. Admin UI -> **Messaging**, add your Discord bot token or Telegram bot token.
2. Click **Apply**.
3. Message your bot to start a coding session.

Voice notes are supported (local Whisper or NVIDIA NIM ASR).

---

## 7. Managing the Installation

**Check version without starting:**

```bash
fcc-server --version
```

**Update** — stop all running FCC commands first:

```bash
fcc-update
```

If `fcc-update` fails, re-run the install command (section 2). To reinstall or
change optional components, run the installer directly; add `--voice-local`
for local voice support.

**Muse Code only (Windows):**

```powershell
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/Alishahryar1/free-claude-code/main/scripts/install-muse.ps1")))   # install/update
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/Alishahryar1/free-claude-code/main/scripts/uninstall-muse.ps1")))  # remove, keep data
```

**Uninstall** — stop every running FCC command and quit connected apps first.
Removes FCC (including desktop launcher and commands) and `~/.fcc/`. Keeps
uv/Python, your coding agents, RTK, and Headroom:

- macOS/Linux: `scripts/uninstall.sh`
- Windows: `scripts/uninstall.ps1`

Options: `--dry-run`, `--keep-integrations`.

---

## 8. Quick Reference

```bash
# Start
fcc-desktop                      # tray app + Admin UI (macOS/Windows)
fcc-server                       # server only, foreground

# Verify
fcc-server --version
fcc-doctor                       # diagnose config/provider issues

# Run an agent
fcc-claude                       # (fcc-codex, fcc-pi, fcc-opencode, ...)

# Maintain
fcc-update                       # update to latest release
```

Logs: `~/.fcc/logs/server.log` | Settings: `~/.fcc/.env`

---

## 9. Troubleshooting

### 9.1 `Exec format error` when launching an agent (Claude Code)

Symptom:

```text
Could not start process for Claude Code: [Errno 8] Exec format error: '.../bin/claude'
```

Cause: npm 12+ skips package install scripts by default, so Claude Code's
postinstall never downloaded its native binary. What is left in
`.../bin/claude` is a placeholder script with no shebang line — the OS
cannot execute it directly.

Fix (run the installer script manually):

```bash
node "$(npm root -g)/@anthropic-ai/claude-code/install.cjs"
```

Verify with `claude --version` (should print e.g. `2.1.346 (Claude Code)`).

Prevent on future installs/updates:

```bash
npm i -g @anthropic-ai/claude-code --allow-scripts=@anthropic-ai/claude-code
```

The same class of problem can affect any npm-installed agent installed or
updated without install scripts — check `which <agent>`, then run `file` and
`head` on that path: a real binary or a shebang script is fine, an echo error
stub is not.

### 9.2 Claude Code settings bypass FCC

If `~/.claude/settings.json` or a project `.claude/settings.json` contains an
`env` block with keys like `ANTHROPIC_BASE_URL`, requests skip FCC and the
launcher will refuse to start. Remove those keys from the `env` block.

### 9.3 Server fails to start / Admin UI unreachable

- Run `fcc-doctor` and read its output.
- Check `~/.fcc/logs/server.log`.
- Keep the terminal open if using `fcc-server` (it is not daemonized).
- Stop stale processes first: `pkill -f fcc-server` (and `pkill -f fcc-desktop`
  on macOS/Windows).

### 9.4 Disk full

macOS APFS splits free space between the system and data volumes; the data
volume can be at 100% while `df /` still shows room. Check with
`df -h /System/Volumes/Data`. Symptoms: empty/truncated logs, failed model
listings, server restarts. Free space on the data volume, then restart FCC.

### 9.5 Rate limits / provider outages

Add a **Fallback Models** list and multiple numbered API keys per provider
(section 4). FCC retries, rotates keys, and falls back across providers
automatically. Note a fallback may consume quota on more than one provider
before succeeding.
