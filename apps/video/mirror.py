"""On physical request, share one Mac window with at most one frame in flight."""

import asyncio
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def player_pid(info):
    pid = info.get("processIdentifier")
    if (
        info.get("mediaType") == "kMRMediaRemoteNowPlayingInfoTypeVideo"
        and type(pid) is int
        and 0 < pid < 2147483647
    ):
        return pid
    return 0


def video_player():
    try:
        out = subprocess.check_output(
            ["media-control", "get", "--no-artwork", "--allow-missing-title"],
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        )
        if len(out) <= 65536:
            return player_pid(json.loads(out))
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    return 0


def packets(frame):
    if (
        not frame
        or len(frame) > 87384
        or len(frame) % 4
        or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", frame)
    ):
        raise ValueError("Invalid video frame")
    return "".join(
        f"V\t{i}\t{len(frame)}\t{frame[i : i + 3072]}\n"
        for i in range(0, len(frame), 3072)
    )


class Mirror:
    def __init__(self, send, kind):
        self.send = send
        self.pending = False
        self.latest = ""
        self.timeout = asyncio.get_running_loop().call_later(
            60, self.finish, "Video capture timed out"
        )
        self.task = asyncio.create_task(self.run(kind))
        self.stopped = False

    def stop(self):
        self.stopped = True
        self.timeout.cancel()
        self.task.cancel()

    def finish(self, reason):
        if not self.stopped:
            self.stop()
            self.send(f"VEND\t{reason}\n")

    def ack(self):
        if self.pending:
            self.pending = False
            self.timeout.cancel()
            self.flush()

    def flush(self):
        if self.pending or self.stopped or not self.latest:
            return
        try:
            frame = packets(self.latest)
        except ValueError:
            self.finish("Invalid video frame")
            return
        self.latest = ""
        self.pending = True
        self.timeout.cancel()
        self.timeout = asyncio.get_running_loop().call_later(
            5, self.finish, "Video connection stalled"
        )
        self.send(frame)

    async def run(self, kind):
        proc = None
        try:
            pid = await asyncio.to_thread(video_player)
            proc = await asyncio.create_subprocess_exec(
                "/bin/sh",
                "apps/video/mirror.sh",
                kind,
                str(pid),
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                limit=88000,
            )
            while line := await proc.stdout.readline():
                frame = line.decode("ascii").rstrip("\r\n")
                if frame == "PICK":
                    self.send("N\tChoose one window on your Mac\n")
                else:
                    self.latest = frame
                    self.flush()
            status = await proc.wait()
            self.finish(
                {0: "Sharing ended", 42: "Run brew install webp on your Mac"}.get(
                    status, "Check screen sharing on Mac"
                )
            )
        except (OSError, ValueError):
            self.finish("Video capture unavailable")
        finally:
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
