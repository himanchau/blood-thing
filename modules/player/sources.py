"""Validate user input before opening a USB session. Never interpolate raw URLs."""

import http.client
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
ID = r"[A-Za-z0-9_-]{11}"
MEDIA = (
    r"https://video[.]twimg[.]com/(?:amplify_video|ext_tw_video)/[0-9]{1,22}/pl/"
    r"(?:avc1/(?:640x360|480x270)/)?[a-zA-Z0-9_-]{1,128}[.]m3u8(?:[?]tag=[0-9]{1,6})?"
)
POST = (
    r"https://(?:www[.])?(?:x|twitter)[.]com/([A-Za-z0-9_]{1,15})/status/([0-9]{1,22})"
)


def youtube_id(value):
    if re.fullmatch(ID, value):
        return value
    url = urlsplit(value)
    if url.scheme == "https":
        if url.netloc == "youtu.be":
            video = url.path[1:]
        elif (
            url.netloc in ("youtube.com", "www.youtube.com", "m.youtube.com")
            and url.path == "/watch"
        ):
            ids = parse_qs(url.query).get("v", [])
            video = ids[0] if len(ids) == 1 else ""
        else:
            video = ""
        if re.fullmatch(ID, video):
            return video
    raise ValueError("Expected a YouTube ID or watch URL")


def playlist_from_preview(data, author, post):
    tweet = data["tweet"]
    if (
        str(tweet["id"]) != post
        or tweet["author"]["screen_name"].lower() != author.lower()
    ):
        raise ValueError("Mismatched post")
    for media in tweet["media"]["all"]:
        for item in media.get("formats", []):
            if item.get("container") == "m3u8" and re.fullmatch(
                MEDIA, item.get("url", "")
            ):
                return item["url"]
    raise ValueError("No compatible public playlist")


def x_playlist(value, lookup=False):
    if re.fullmatch(MEDIA, value):
        return value
    # Only contact a third-party preview service by explicit request. Drop all
    # share parameters, fragments, redirects and any user-supplied headers.
    match = re.fullmatch(POST, value.split("?", 1)[0].split("#", 1)[0])
    if not (match and lookup):
        raise ValueError("Use a public X video playlist or opt in to post lookup")
    author, post = match.groups()
    conn = http.client.HTTPSConnection("api.fxtwitter.com", timeout=10)
    try:
        conn.request(
            "GET", f"/{author}/status/{post}", headers={"Accept": "application/json"}
        )
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError("Metadata service unavailable")
        data = res.read(1_048_577)
        if len(data) > 1_048_576:
            raise ValueError("Metadata too large")
        return playlist_from_preview(json.loads(data), author, post)
    finally:
        conn.close()


def page(service, value, start=0):
    if service == "youtube":
        if type(start) is not int or not 0 <= start <= 604800:
            raise ValueError("Invalid start time")
        src = (ROOT / "receiver/youtube.html").read_text()
        return src.replace("START_AT", str(start)).replace(
            "VIDEO_ID", youtube_id(value)
        )
    if service == "x" and re.fullmatch(MEDIA, value) and not start:
        return (ROOT / "receiver/x.html").read_text().replace("PLAYLIST_URL", value)
    raise ValueError("Invalid playback source")


def handoff(env):
    """One wheel press. Pause only after rechecking the same source."""
    import time

    def run(args, timeout=6):
        return subprocess.run(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
        ).stdout

    result = subprocess.run(
        [ROOT / "handoff/arm", "--arm"],
        env=env,
        stdout=subprocess.PIPE,
        timeout=315,
        check=True,
    )
    match = re.fullmatch(rb"([A-Za-z0-9_-]{11})\t[0-9]{1,6}\n", result.stdout)
    if not match:
        raise ValueError("Invalid handoff")

    def current():
        raw = run([env["DASH_HANDOFF"]])
        if len(raw) > 512:
            raise ValueError("Oversized metadata")
        item = json.loads(raw)
        if item["id"] != match[1].decode() or type(item["playing"]) is not bool:
            raise ValueError("Source changed")
        return item

    item = current()
    if item["playing"]:
        run([env["DASH_MEDIA_CONTROL"], "pause"])
        for _ in range(4):
            time.sleep(0.2)
            item = current()
            if not item["playing"]:
                break
    if (
        item["playing"]
        or type(item["position"]) not in (int, float)
        or not 0 <= item["position"] <= 604800
    ):
        raise ValueError("Could not pause the selected video")
    return page("youtube", item["id"], int(item["position"]))


def handoff_env(adb, serial):
    env = dict(os.environ, ADB=adb, DASH_SERIAL=serial)
    default = Path.home() / "Applications/Dash.app"
    app = (
        Path(
            env.get(
                "DASH_APP", default if default.exists() else "/Applications/Dash.app"
            )
        )
        / "Contents"
    )
    for key, rel in [
        ("DASH_HANDOFF", "MacOS/dash-handoff"),
        ("DASH_MEDIA_CONTROL", "Resources/media/bin/media-control"),
    ]:
        path = Path(env.setdefault(key, str(app / rel)))
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("Missing Dash helper")
    return env
