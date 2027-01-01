# Agents

Turn to browse coding sessions and terminals. Press to focus the exact split or tab on your Mac. Hold to see its terminal and process identifiers. The selected project, current Git branch when available, and any fresh usage counters stay on the screen. A closing or replaced process invalidates the selection. Turn again if the session list changed.

The display name is **Agents**. Existing presets, configuration keys, adapters and command-line tools still use `relay`. A displayed session reporting **Working** or **Active** keeps Agents awake. When it finishes or disconnects, the full idle interval starts. Press **•••** to enter Stand-by immediately even during work.

## Reading the grid

The 48 × 6 grid fills down each column, from left to right. A session reporting 42% context fills 121 of the 288 squares. A bright highlight moves through the filled area when the agent is working. Color variation is decorative. The highlight does not measure tokens per second. If the provider reports no percentage the grid stays gray, with a gray highlight during activity. Exact counts are available by pressing the dial on an agent.

![Agents with sample Codex telemetry](native-relay.png)

## Native Mac app

[Dash.app](mac-app.md) automatically reads local Codex, Claude Code and OpenCode telemetry using a compiled Swift provider. Local sessions appear on the Mac where the agent is running. The optional read-only link is off by default.

## Claude Code and Codex

Run `sh scripts/mac-bridge.sh` or enable `BLOOD_THING_AGENTS=1` on the loopback Blood host. The Python adapter reads Codex’s local SQLite database in read-only mode. Turn to browse agents. Press an agent to see exact token counts and press again to return. Terminal entries keep their focus shortcut. The Agents app refreshes about once a second while visible. Counts change when a provider writes a usage record.

- Codex shows up to eight recent, unarchived CLI or desktop threads from the past day. The context percentage divides the latest reported token count by the reported window. Total tokens include prior requests. Active means an update within two minutes when no explicit turn status is available. A visible start event without a later stop or completion keeps the task marked Working even during long quiet steps. A missing completion event can leave a stale status.
- Claude Code shows up to twelve running sessions, including idle ones. Context counts the most recent request input, including cache reads and writes. A current cumulative snapshot supplies total tokens when available. Otherwise the middle figure shows the latest request plus response and the last figure shows output. A dash means the event or value was unavailable.
- The Agents app checks the session folder for a Git branch or detached commit. “Last branch” comes from session metadata. A thread started outside a checkout may have no branch.

The helper reads local metadata in `~/.claude/sessions` and `~/.codex/state_5.sqlite` plus the last 512 KiB of each corresponding local event log under `~/.claude/projects` or `~/.codex/sessions`. These are version-dependent formats. Provider updates, unusually large events or disabled logging can leave gaps. No hooks or provider settings are changed. The display receives session names, folder basenames, branch names, coarse activity, counters and an opaque ID. These names can be sensitive. Raw messages, commands and tool results stay off the wire. Omit the flag to disable this reader.

### Name a Codex project

If you started Codex in a parent folder, have the agent run `python3 -I -B apps/agents/relay.py project "Dash"` from this checkout. Choose a label up to 18 characters. The Agents app will show that label and read this checkout’s current branch for that thread. The thread title stays separate. The mapping lives in `.local/projects/` on this Mac. Run `python3 -I -B apps/agents/relay.py project --clear` in the same thread to restore automatic detection.

## Ghostty

Run the local Blood host from this checkout with Python 3.11 or newer on its search path. If the host is already running, restart it with the setting below. The linked device uses the same host as the simulator.

```sh
BLOOD_THING_GHOSTTY=1 blood run
```

Start the [bridge](standalone.md#connect-the-companion) in another terminal and open Agents. macOS may request permission for the host to automate Ghostty. Leave the variable unset to disable discovery. Network previews never query these sessions.

The Agents app needs a macOS [Ghostty AppleScript](https://ghostty.org/docs/features/applescript) dictionary with terminal IDs, process IDs, TTYs, working directories and focus support. Agents lists up to 64 terminal surfaces, including shells. It recognizes named Codex, Claude Code and OpenCode executables running in that terminal. Generic launchers, remote sessions and multiplexers can appear under Ghostty. The dial switches the outer terminal surface. On a detached checkout the current short commit replaces the branch name. If neither is available within the refresh budget, The Agents app shows the terminal instead.

## Apple Terminal

Start an agent from its project directory in an Apple Terminal tab. Use one of `codex`, `claude` or `opencode` in the command below.

```sh
python3 -I -B /absolute/path/to/blood-thing/apps/agents/agent.py codex
```

The wrapper registers a private file under `.local/sessions` until the child exits. The helper checks that the registered PID still belongs to that TTY. This approach works without enabling Ghostty.

## Optional terminal usage counters

For a terminal row, use this separate integration. The helper reads one JSON object on standard input. Run it as a child of the matching agent on the same controlling terminal. It rejects a missing terminal, unrecognized parent process or missing counts. Only numeric counters, provider name, PID and timestamp are saved in `.local/relay` with owner-only access. A reading expires on screen after five minutes or when the matching process disappears. New readings replace the previous file for that terminal.

- For [Claude Code status line](https://code.claude.com/docs/en/statusline) data, a status line command can run `python3 -I -B /absolute/path/to/blood-thing/apps/agents/relay.py meter claude`. It reads the reported context percentage and sums the reported input and output token counts. It also prints a compact status line. If you already have a status line, preserve its output and forward only the `context_window` object to this helper.
- For a Codex integration, pass the current thread's [token usage notification](https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/schema/json/v2/ThreadTokenUsageUpdatedNotification.json) to `python3 -I -B apps/agents/relay.py meter codex`. It displays cumulative tokens and computes context usage from the most recent token count and reported context limit when both are available.
- For an [OpenCode plugin](https://opencode.ai/docs/plugins/), forward an assistant `message.updated` event to `python3 -I -B apps/agents/relay.py meter opencode`. Include only the event type, `properties.info.role` and `properties.info.tokens`. The Agents app shows the reported total, or sums the input, output, reasoning and cache counters when all are present. This event does not supply a context limit.

The helper installs no hooks. A detached server or desktop client with no matching terminal parent cannot publish readings through this interface. The terminal meter does not read agent transcripts or command arguments. The Mac uses the working directory for local branch lookup and sends the folder name, branch, terminal metadata and available counters to the display. Project and branch names may contain private information. The offline catalog includes none of them.

## Development checks

Run `python3 -I -B tests/test_agents.py` and `blood test apps/agents/app.blood`. These checks use simulated terminal metadata and storage. To check a local integration manually, open two splits on different branches, select a split, then close it. A subsequent press must never focus a replacement by position.
