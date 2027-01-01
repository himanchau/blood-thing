# What the original Car Thing logs tell us

**Spotify’s power-on to usable-screen time is unknown.** The [11.10 s baseline](performance.md#launcher-cold-boot) measures Linux startup to the launch of an earlier Dash process on Thing Labs. The original backup uses a different clock and records different events.

## One device, 88 startup sequences

The pre-install backup contained 88 complete Supervisor startup sequences. Every sequence used the same fallback date. The clock readings below are seconds past midnight on that date. The last column subtracts Supervisor’s start **within each sequence** before taking the median.

| Logged event | Median reading | Range | Median after Supervisor start |
| --- | ---: | ---: | ---: |
| Supervisor started | 6.213 s | 6.163–6.340 s | — |
| Chromium spawned | 7.226 s | 7.176–7.354 s | 1.014 s |
| Superbird spawned | 7.247 s | 7.197–7.377 s | 1.037 s |

Two retained kernel startup records show the system clock being set to 00:00:03. Syslog stamped the buffered early kernel messages at 00:00:04, without individual monotonic timestamps. There is no reliable anchor for power application or Linux time zero. Both services had `startsecs=0`, so Supervisor could mark them running immediately. Neither log recorded first paint or input readiness.

Both saved system slots had identical Supervisor configurations launching Chromium in kiosk mode with the local Superbird app. Neither had Supervisor overrides. Both USB gadget startup scripts contained only comments, so the three-second USB wait in the later Thing Labs setup was absent here. These checks support the original Spotify launch path. They cannot establish that every firmware byte was factory-original.

## How to repeat the check

Read a private backup offline with `debugfs` in its default read-only mode. Keep raw logs private. The aggregation is equivalent to this pseudocode.

```text
For each "supervisord started" in the Supervisor log, in file order:
    Collect the Chromium and Superbird "spawned" timestamps before the next start.
    Keep sequences with one spawn per service and a consistent date.
    Record clock readings and subtract the start timestamp from each spawn.
Report count, median and range. Check the system log for clock resets.
```

A [March 2022 road test by 9to5Google](https://9to5google.com/2022/03/25/spotify-car-thing-review-android-auto-carplay/) described boot and phone pairing within a few seconds. Playback also depended on the car. A direct comparison would require timing both systems from power application to a screen that responds to the wheel.
