# What to build for the dial

The first release includes [Agents, Video, Snake, Orbit and Spotify](../README.md#apps). These ideas explore where to take them next.

Keep eight favorites and Settings within one turn of the wheel on the first page. Use the four categories below to browse a larger library when it grows. Keep preset keys stable. Show activity with a dot and let people decide when to open it. A notification should never take over the wheel.

## Productivity

**Agents for Ghostty, Codex, Claude Code and OpenCode** is the first project. Turn to preview sessions without moving keyboard focus. Show the project, branch, last activity and pending question. Press to focus the exact terminal. Hold to inspect context remaining, token use and elapsed time. Show a dash for metrics the agent has not reported. If a question is waiting, open it and require a separate press to submit an answer.

Start with a read-only list of Ghostty terminals. Keep an opaque ID for each session. On press, check that the target still exists before focusing it. Map agent events to a session through a local adapter. Keep credentials and raw transcripts off the device. Prove the design with two agents working on different branches of the same repo, then close one while highlighted. The remaining agent should never receive the closed session's action.

| Companion | Turn | Press | Why keep it on a separate screen? |
| --- | --- | --- | --- |
| Mac workspaces | Preview saved groups of apps, tabs and output devices | Restore the selected group | Return to a project without rebuilding the window layout |
| Zoom and Fathom | Browse call timer, audio controls and bookmarks | Toggle mute or mark a moment when supported | Keep the mute state visible during screen sharing |
| Docker and GitHub | Scan running projects, build steps and failing checks | Open the exact log or check on the Mac | Leave the editor in focus while tests run |
| Linear and Slack | Browse assigned work and saved threads | Jump to the selected item | Keep a small personal queue without a full feed |
| Figma | Scrub a prototype or compare frames | Pin a reference | Preserve canvas space on the Mac |
| Stand-by | Pick clock, focus timer or agent status | Start or pause the timer | Use the blinking eyes as a quiet activity indicator |

## Entertainment

**Video jog wheel.** Explore chapter selection, speed adjustment and frame stepping in players that support them.

**Spotify.** Keep clockwise volume and press for playback. Hold for queue browsing so a turn can preview the next track without interrupting the current one. Add an output picker for moving playback between devices. Validate the desktop and browser control paths separately.

## Games

**Snake.** One detent queues a relative left or right turn. Consume at most one turn per simulation tick so a quick spin cannot reverse into the snake. Press to pause. Increase speed as the trail grows.

**Orbit.** Steer a small craft around a circular track. Gates arrive from the edge in time with a visual pulse. The wheel sets angular position and a press changes lanes. A second challenge could use wheel speed to climb through moving gaps and coast down when released. Keep the entire simulation on the device with fixed time steps and locally rendered frames.

## Smart home

**Home Assistant.** Start with one room and one dimmable lamp. Turn to adjust a preview, press to apply and hold to pick a scene. Combine rapid changes into one update. Mark stale values visibly, keep credentials on the bridge and discard commands on disconnect. Extend to rooms, climate and a door-camera snapshot once the feedback loop is reliable.

## First build order

1. Ghostty session switching with optional agent telemetry.
2. Chrome video seeking and speed control.
3. Snake and Orbit for local dial gameplay.
4. Spotify Desktop transport, volume and scrubbing.

Use the [app SDK](../sdk/README.md) for catalog entries and local controls. Rich game scenes need native renderer work. A new icon can be added independently of both paths using the [launcher guide](native.md#launcher).
