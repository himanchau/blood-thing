"""One user-queued HTTPS clip. The paired panel owns the playback clock."""
import asyncio
import base64
import os
from pathlib import Path
import shutil
import stat
import struct
import tempfile
import time
from urllib.parse import urlsplit

from .mirror import packets

LOCAL = Path(__file__).resolve().parents[2] / ".local"
QUEUE = LOCAL / "cast.url"
LIMIT = 24 * 1024 * 1024
SOURCE_LIMIT = 128 * 1024 * 1024


def take_url(path=QUEUE):
    # No web API, clipboard polling or device-supplied fetch destinations.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_mode & 0o077 or st.st_nlink != 1):
            raise ValueError("Private queue required")
        data = source.read(4097)
        if os.path.samestat(st, path.lstat()):
            path.unlink()
    if not 0 <= time.time() - st.st_mtime <= 900:
        raise FileNotFoundError("Expired link")
    if not data or len(data) > 4096 or any(x < 33 or x > 126 or x in (34,92) for x in data):
        raise ValueError("Invalid link")
    url = data.decode("ascii")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None:
        raise ValueError("Use a direct HTTPS video link")
    return url


async def fetch(url, dest):
    # Keep signed URLs out of argv, logs and bridge traffic.
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/curl", "--disable", "--fail", "--silent", "--location",
        "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "4",
        "--max-filesize", str(SOURCE_LIMIT), "--max-time", "90",
        "--output", str(dest), "--config", "-",
        stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await proc.communicate(f'url = "{url}"\n'.encode())
        if proc.returncode or not 0 < dest.stat().st_size <= SOURCE_LIMIT:
            raise OSError("Download failed")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def encoder_args(source, bluetooth):
    binary = shutil.which("ffmpeg") or shutil.which(str(LOCAL / "ffmpeg"))
    if not binary:
        raise FileNotFoundError("ffmpeg")
    w, h, fps, rate = (384,216,20,"240k") if bluetooth else (640,360,24,"500k")
    vf = (f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,format=yuv420p")
    return [
        binary, "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file",
        "-format_whitelist", "mov,matroska,webm", "-i", str(source),
        "-map", "0:v:0", "-an", "-sn", "-dn", "-vf", vf,
        "-c:v", "libvpx", "-threads", "3", "-deadline", "realtime",
        "-cpu-used", "5", "-g", str(fps//2), "-lag-in-frames", "0",
        "-auto-alt-ref", "0", "-b:v", rate, "-f", "ivf", "pipe:1",
    ]


async def frames(reader, rolling=False):
    header = await reader.readexactly(32)
    if header[:4] != b"DKIF" or header[8:12] != b"VP80":
        raise ValueError("Invalid video")
    size = count = 0
    while True:
        try:
            frame = await reader.readexactly(12)
        except asyncio.IncompleteReadError as error:
            if error.partial or not count:
                raise ValueError("Truncated video") from error
            return
        n = struct.unpack_from("<I", frame)[0]
        count += 1
        size += n
        if not 3 <= n <= 65535 or (not rolling and (size > LIMIT or count > 7200)):
            raise ValueError("Clip exceeds player limits")
        yield await reader.readexactly(n)


class Cast:
    def __init__(self, send, kind, rolling=False):
        self.rolling = rolling
        self.send = send
        self.bluetooth = kind == "Bluetooth"
        self.pending = 0
        self.credit = asyncio.Event()
        self.task = asyncio.create_task(self.run())

    def stop(self):
        self.task.cancel()

    def ack(self):
        if self.pending:
            self.pending -= 1
            self.credit.set()

    async def run(self):
        try:
            try:
                url = take_url()
            except FileNotFoundError:
                self.send("VEND\tNo queued video\n")
                return
            with tempfile.TemporaryDirectory(prefix="dash-clip-") as tmp:
                source = Path(tmp) / "media"
                args = encoder_args(source, self.bluetooth)
                self.send("N\tDownloading video…\n")
                await fetch(url, source)
                proc = await asyncio.create_subprocess_exec(
                    *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
                )
                try:
                    fps = 20 if self.bluetooth else 24
                    mode = "\tCLIP" if self.rolling else ""
                    self.send(f"VSTART\t{fps}{mode}\n")
                    async for data in frames(proc.stdout, rolling=self.rolling):
                        while self.pending >= 6:
                            self.credit.clear()
                            # The rolling decoder withholds credits while paused.
                            await asyncio.wait_for(self.credit.wait(), None if self.rolling else 12)
                        self.pending += 1
                        self.send(packets(base64.b64encode(data).decode("ascii")))
                    if await proc.wait():
                        raise ValueError("Encoder failed")
                    self.send("VEOF\n")
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.communicate()
        except FileNotFoundError:
            self.send("VEND\tInstall FFmpeg with VP8 on the Mac\n")
        except (OSError, ValueError, asyncio.IncompleteReadError):
            self.send("VEND\tUse a direct HTTPS MP4 or WebM clip\n")
