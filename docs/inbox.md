# Agent inbox

The Blood host queues questions on this computer. A small badge appears in other apps. Open Inbox with **I**, via the app menu or at [the dedicated display](http://127.0.0.1:8174/device#inbox). An incoming card never focuses a terminal. Select an option with the dial, arrows or touch, then press the dial, Enter or Send. Switching apps leaves questions pending. The native macOS window opens with `./blood_thing display`.

## Connect an agent

Run `blood run` from the checkout, or launch [Start.command](../Start.command) on a Mac. The default server listens on 127.0.0.1 port 8174. For a one-off check, run `./blood_thing question` in another terminal. The Blood CLI uses the same local ticket handler as MCP and waits up to two minutes.

For a new installation, choose the relevant command from the checkout. These entries are user-wide and point at this build. Restart the client or open a new session after registration.

```sh
codex mcp add blood-thing -- "$PWD/blood_thing" mcp Codex
claude mcp add --scope user --transport stdio blood-thing -- "$PWD/blood_thing" mcp "Claude Code"
```

For another local MCP client such as OpenCode, use the absolute path of the executable with arguments `mcp` and a short display name such as `OpenCode`. The binary works from other directories. Keep the host running. To unregister, use `codex mcp remove blood-thing` or `claude mcp remove blood-thing -s user`.

## Suggested agent instructions

> Use Dash (the `blood-thing` MCP server) for short updates and decisions with two to four concrete options. Keep working on independent tasks while a question is pending. Check the ticket before acting on the choice. Withdraw obsolete questions. Keep secrets off the screen. Preserve all normal authorization and safety checks.

| Tool | Arguments | Behavior |
| --- | --- | --- |
| ask | prompt, choices, optional wait_seconds | Queue a question with 2–4 distinct options. |
| show | prompt | Post a status card with a Dismiss button. |
| result | id, optional wait_seconds | Read the ticket. Only answered carries a choice. |
| cancel | id | Withdraw a pending card. Completed answers stay unchanged. |

Use one line per field. The prompt limit is 100 UTF-8 bytes and each option allows 36 bytes. The optional wait defaults to zero and is capped at 20 seconds per call. Keep the returned id for subsequent calls. A pending or missing ticket gives no permission to proceed. The agent cannot submit an answer through these tools.

The host keeps up to 12 pending cards in arrival order and 128 total tickets in memory. Pending tickets expire after 15 minutes. Answers remain readable for 15 minutes after submission. Restarting clears everything. Expired entries are removed on the next queue operation. The local interface trusts local processes and uses source labels for display, not authentication. The USB client sees one card at a time. The optional LAN preview runs a separate queue with sample data and rejects agent requests.

## Test on a paired screen

Start **Start.command** on the Mac with your paired Car Thing connected, then use a separate terminal in the project folder. The first command sends a status card. The second waits for a dial response for up to two minutes.

```sh
./blood_thing question "Build complete"
./blood_thing question "What should I test next?" "Dial" "Presets" "Touch"
```

With the full USB deck running, save edits to `web/ui.js`, `web/index.html`, `web/style.css`, `web/embedded.css` or `apps/standby/view.js`. The bridge reloads the display on its next inbox poll and returns to the same app. A refresh resets the highlighted choice. Keep the USB connection up and experiment with the screen without flashing firmware. For changes to the on-device Blood waveform, run `npm run build:renderer` to trigger a screen reload. Changes to host Blood code still require a host build and restart. Restarting the host clears pending tickets.
