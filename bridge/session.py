"""Bounded native display protocol. Only the loopback Blood host can run actions."""

import asyncio
import base64
import hashlib
import http.client
import json
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass

from apps.spotify.artwork import cover
from apps.video.mirror import Mirror
from apps.video.cast import Cast

HOST_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    RuntimeError,
    KeyError,
    AttributeError,
    http.client.HTTPException,
    subprocess.SubprocessError,
)
LIVE = {"relay", "mac", "video", "spotify"}
ACTIONS = {
    "1": "turn",
    "2": "press",
    "3": "hold",
    "4": "back",
    "9": "previous",
    "10": "next",
}
VISUALS = {
    "signal": 0,
    "bars": 0,
    "sun": 1,
    "orb": 2,
    "record": 3,
    "presence": 4,
    "camera": 5,
}
BINDINGS = {"left", "right", "press", "hold", "back", "save", "menu"}
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class Catalog:
    data: str
    ids: list
    cfg: dict


def bounded(n, low, high):
    if type(n) is not int or not low <= n <= high:
        raise ValueError(f"Expected an integer from {low} to {high}")
    return n


def field(value, limit=240, *, required=False, strict=False):
    if (
        not isinstance(value, str)
        or len(value.encode()) > limit
        or required
        and not value.strip()
    ):
        raise ValueError(f"Expected display text up to {limit} UTF-8 bytes")
    if (required or strict) and CONTROL.search(value):
        raise ValueError("Unexpected separator in display text")
    return CONTROL.sub(" ", value)


def line(*fields):
    return "\t".join(map(str, fields)) + "\n"


def row(item, step=None, strict=False):
    metrics = item.get("metrics") or []
    if not isinstance(metrics, list) or len(metrics) > 3:
        raise ValueError("Invalid metrics")
    level = item.get("level")
    flags = (
        (1 if item.get("command") else 0)
        | (2 if item.get("transport") else 0)
        | (64 if item.get("status_hint") else 0)
    )
    return [
        field(item["id"], 100, required=True),
        *(
            field(item.get(key, ""), required=strict and key == "title", strict=strict)
            for key in ("label", "title", "subtitle", "description", "status")
        ),
        -1 if level is None else bounded(level, 0, 100),
        bounded(step or item.get("step", 1), 1, 100),
        int(bool(item.get("on"))),
        flags,
        *(field(x, 72, strict=strict) for x in metrics + [""] * (3 - len(metrics))),
    ]


def pack_catalog(apps, cfg, strands=16):
    bounded(strands, 0, 128)
    for key, low, high in (
        ("holdMs", 200, 2000),
        ("idleSeconds", 0, 86400),
        ("refreshMs", 1000, 60000),
        ("dragPixels", 3, 100),
    ):
        bounded(cfg[key], low, high)
    presets, disabled = cfg["presets"], cfg["disabled"]
    if (
        not re.fullmatch("#[a-fA-F0-9]{6}", cfg["accent"])
        or not isinstance(presets, list)
        or len(presets) != 4
        or len(set(presets)) != 4
        or not isinstance(disabled, list)
        or not isinstance(cfg["steps"], dict)
        or not isinstance(cfg["keys"], dict)
    ):
        raise ValueError("Check accent, presets, disabled apps, steps and keys")
    indexed = {}
    count = 0
    for app in apps:
        key = app["menu"]["id"]
        if key in indexed or not re.fullmatch("[a-z][a-z0-9-]{0,31}", key):
            raise ValueError("Invalid or duplicate app ID")
        items = app["channels"]
        if not isinstance(items, list) or len({x["id"] for x in items}) != len(items):
            raise ValueError("Invalid or duplicate channels")
        n = bounded(len(items), 1, 1024)
        index = bounded(app["index"], 0, n - 1)
        name = field(app["menu"]["name"], 62, required=True)
        visual = VISUALS[app["visual"]]
        block = [line("A", key, name, 6 if key == "inbox" else visual, index, n)]
        for item in items:
            bounded(item.get("step", 1), 1, 100)
            block.append(line("R", *row(item, cfg["steps"].get(key), True)))
        indexed[key] = "".join(block)
        if key not in disabled:
            count += n
    if not set(disabled) <= indexed.keys() or not set(presets) <= indexed.keys() - set(
        disabled
    ):
        raise ValueError("Unknown or disabled app in presets")
    for key, step in cfg["steps"].items():
        if key not in indexed:
            raise ValueError("Unknown app in steps")
        bounded(step, 1, 100)
    for code, action in cfg["keys"].items():
        if not code.strip() or (action not in BINDINGS and action not in indexed):
            raise ValueError("Invalid key binding")
    ids = presets + [
        key for key in indexed if key not in disabled and key not in presets
    ]
    bounded(len(ids), 1, 64)
    bounded(count, 1, 4096)
    header = line(
        "B", 1, cfg["accent"][1:], cfg["holdMs"], cfg["idleSeconds"], strands, len(ids)
    )
    return Catalog(header + "".join(indexed[key] for key in ids) + "END\n", ids, cfg)


def card_record(card):
    count = bounded(card["count"], 0, 12)
    choices = card.get("choices", [])
    if (
        not isinstance(choices, list)
        or len(choices) > 4
        or bool(choices) != bool(count)
        or any(not isinstance(c, str) or not c.strip() for c in choices)
    ):
        raise ValueError("Invalid choices")
    return line(
        "C",
        count,
        field(card["id"], 64, required=True) if count else "",
        field(card.get("source", ""), 32),
        field(card.get("prompt", ""), 100),
        *(field(c, 36) for c in choices + [""] * (4 - len(choices))),
    )


def host_request(path, body=None):
    conn = http.client.HTTPConnection(
        "127.0.0.1", 8174, timeout=0.9 if path == "/boot" else 4.5
    )
    try:
        headers = {
            "Content-Type": "application/json",
            "X-Blood-Thing": "dial",
            "Origin": "http://127.0.0.1:8174",
        }
        if path == "/inbox":
            # Native cards do not need the HTML rendered for browser clients.
            headers = {"Content-Type": "application/json", "X-Blood-Thing": "display"}
        conn.request(
            "GET" if path == "/boot" else "POST",
            path,
            json.dumps(body).encode() if body is not None else None,
            headers,
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Blood host request failed")
        data = response.read(512 * 1024 + 1)
        if len(data) > 512 * 1024:
            raise ValueError("Oversized host response")
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise TypeError("Invalid host response")
        return payload
    finally:
        conn.close()


async def request(path, body=None):
    return await asyncio.to_thread(host_request, path, body)


def switcher_page(frame):
    icons = frame.get("icons")
    if frame["app"] != "mac" or not icons:
        return None
    if not isinstance(icons, list) or len(icons) > 14:
        raise ValueError("Invalid app strip")
    grid = isinstance(icons[0], str) and len(icons[0]) == 3456
    if not grid and len(icons) > 7:
        raise ValueError("Invalid app strip")
    side = 36 if grid else 48
    cols, stride = 144 // side, side * 2
    data = bytearray(41472)
    for i, icon in enumerate(icons):
        if icon == "":
            continue
        if not isinstance(icon, str) or len(icon) != stride * side * 4 // 3:
            raise ValueError("Invalid app icon")
        tile = base64.b64decode(icon, validate=True)
        if len(tile) != stride * side:
            raise ValueError("Invalid app tile")
        base = (i // cols) * side * 288 + (i % cols) * stride
        for y in range(side):
            start = base + y * 288
            data[start : start + stride] = tile[y * stride : (y + 1) * stride]
    key = ("icons-g-" if grid else "icons-") + hashlib.sha256(data).hexdigest()[:24]
    return {
        "id": key,
        "artwork": key,
        "bytes": data,
        "volume": icons.index("") + 1 if "" in icons else 0,
    }


def frame_record(frame, seq, catalog, media, hints, page):
    count = bounded(frame["count"], 1, 1024)
    index = bounded(frame["index"], 0, count - 1)
    app, item = frame["app"], frame["item"]
    fields = row(item, catalog.cfg["steps"].get(app))
    if page:
        if frame.get("detail"):
            fields[9] |= 32
        fields[11:13] = [page["volume"], page["id"]]
    if not hints:
        fields[9] &= ~64
    if app == "spotify" and media:
        if item.get("dial") == "volume":
            fields[9] |= 16
        if frame.get("detail"):
            fields[9] |= 32
    return line(
        "D",
        app,
        seq,
        index,
        count,
        *(field(frame.get(x, "")) for x in ("previous", "next", "note")),
        *fields,
    )


def art_records(key, data):
    if len(data) != 41472:
        raise ValueError("Invalid artwork size")
    for i in range(0, len(data), 1728):
        yield line("ART", key, i, base64.b64encode(data[i : i + 1728]).decode("ascii"))


async def snapshot_records(catalog, app, fetch=request):
    if app not in catalog.ids or app not in LIVE:
        raise ValueError("Choose an installed live adapter")
    frame = await fetch("/input", {"app": app, "action": "read"})
    if not frame.get("live") or frame["app"] != app:
        raise ValueError("Live app unavailable")
    page = switcher_page(frame)
    record = frame_record(frame, 0, catalog, True, True, page)
    item = page or frame["item"]
    if page or (app == "spotify" and item.get("artwork")):
        data = (
            page["bytes"] if page else await asyncio.to_thread(cover, item["artwork"])
        )
        record += "".join(art_records(item["id"], data))
    return record


class Session:
    """One transport lifetime. No queued command or stale reply crosses a generation."""

    def __init__(self, catalog, send, kind="USB", fetch=request):
        self.catalog, self.send, self.kind, self.fetch = catalog, send, kind, fetch
        self.active = self.serialized = ""
        self.stream2 = self.grid14 = self.online = self.media = self.hints = self.checking = self.waiting = False
        self.version = self.generation = self.last_read = self.focus_version = 0
        self.minute = -1
        self.mirror = self.latest = self.artwork = self.card = self.origin = (
            self.worker
        ) = None
        self.queue = deque()
        self.tasks = set()

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def stop_mirror(self):
        if self.mirror:
            self.mirror.stop()
            self.mirror = None

    def select(self, app):
        self.generation += 1
        self.stop_mirror()
        self.active = app
        self.latest = self.origin = self.artwork = None
        self.queue.clear()
        self.last_read = time.monotonic()

    def disconnect(self):
        self.select(self.active)
        self.version += 1
        self.checking = self.waiting = False
        self.card = None
        self.serialized = ""
        if self.online:
            self.send(line("S", 0))
        self.online = False

    def dispose(self):
        self.online = False
        self.disconnect()
        self.active = ""
        for task in self.tasks:
            task.cancel()

    def reset(self, catalog):
        self.disconnect()
        self.catalog = catalog
        self.active = ""
        self.minute = -1
        self.send(catalog.data)

    def publish_card(self, card):
        record = card_record(card)
        self.card = card
        if record != self.serialized:
            self.send(record)
            self.serialized = record

    async def poll(self, token):
        try:
            inbox = "inbox" in self.catalog.ids
            data = (
                await self.fetch("/inbox", {"action": "read"})
                if inbox
                else await self.fetch("/boot")
            )
            if token != self.version:
                return
            if not self.online:
                self.online = True
                self.send(line("S", 1))
                self.dispatch("read")
            if inbox:
                self.publish_card(data)
        except HOST_ERRORS:
            if token == self.version:
                self.disconnect()
        finally:
            if token == self.version:
                self.checking = False

    async def answer(self, key, index, token):
        try:
            data = await self.fetch(
                "/inbox", {"action": "answer", "id": key, "index": index}
            )
            if token == self.version:
                self.publish_card(data)
                self.send(
                    line(
                        "N",
                        {"answered": "Answer sent", "dismissed": "Dismissed"}.get(
                            data.get("status"), "Question changed"
                        ),
                    )
                )
        except HOST_ERRORS:
            if token == self.version:
                self.disconnect()
                self.send(line("N", "Check connection before trying again"))
        finally:
            if token == self.version:
                self.waiting = False

    def publish(self, frame, seq):
        page = switcher_page(frame)
        self.send(frame_record(frame, seq, self.catalog, self.media, self.hints, page))
        item = page or frame["item"]
        if (
            not self.media
            or not item.get("artwork")
            or not (page or frame["app"] == "spotify")
        ):
            self.artwork = None
            return
        key = (item["id"], item["artwork"])
        if (
            self.artwork
            and self.artwork[0] == key
            and time.monotonic() < self.artwork[1]
        ):
            return
        self.artwork = [key, float("inf")]
        self.spawn(self.publish_art(item, self.artwork))

    async def publish_art(self, item, job):
        try:
            data = (
                item["bytes"]
                if "bytes" in item
                else await asyncio.to_thread(cover, item["artwork"])
            )
            for record in art_records(item["id"], data):
                if self.artwork is not job:
                    return
                self.send(record)
                delay = 0 if self.kind == "USB" else 0.006
                await asyncio.sleep(delay if "bytes" in item else 0.024)
        except HOST_ERRORS:
            job[1] = time.monotonic() + 30

    def dispatch(self, action, delta=0, selected="", seq=0):
        app = self.active
        if not self.online or app not in self.catalog.ids or app not in LIVE:
            return
        live = self.latest and self.latest.get("live") is True
        if action != "read" and not live:
            return
        item = self.latest["item"] if live else {}
        if action != "read":
            self.focus_version += 1
        turning = action == "turn"
        adjustable = (
            app == "spotify"
            and turning
            and selected == item.get("id")
            and item.get("dial") in ("volume", "seek")
        )
        if adjustable and self.queue:
            last = self.queue[-1]
            if (
                last["adjust"]
                and last["selected"] == selected
                and last["delta"] * delta > 0
            ):
                last.update(delta=max(-100, min(100, last["delta"] + delta)), seq=seq)
                return
        if len(self.queue) >= 24:
            self.send(line("N", "Host busy"))
            return
        matched = selected == item.get("id") or (
            turning and self.worker and self.origin == selected
        )
        self.origin = selected if turning and matched else None
        self.queue.append(
            {
                "action": action,
                "delta": delta,
                "selected": selected,
                "seq": seq,
                "adjust": adjustable,
                "matched": bool(matched),
                "revision": self.focus_version,
            }
        )
        if self.worker is None:
            self.worker = self.spawn(self.process())

    async def settle_focus(self, generation, revision, frame, seq):
        await asyncio.sleep(0.2)
        if (self.generation == generation and self.focus_version == revision
                and self.latest is frame and self.worker is None):
            self.dispatch("focus", 0, frame["item"]["id"], seq)

    async def process(self):
        try:
            while self.queue:
                job = self.queue.popleft()
                app, token = self.active, self.generation
                action, seq, selected = job["action"], job["seq"], job["selected"]
                body = {"app": app, "action": action, "delta": job["delta"]}
                if app == "mac" and self.grid14:
                    body["grid14"] = True
                if (
                    action == "read"
                    and app in ("mac", "spotify")
                    and self.latest is None
                ):
                    body["opening"] = True
                if action != "read":
                    if (
                        not self.online
                        or not self.latest
                        or self.latest.get("live") is not True
                    ):
                        continue
                    current = self.latest["item"]["id"]
                    if not job["matched"] or (
                        current != selected
                        and (action != "turn" or app in ("video", "spotify"))
                    ):
                        self.publish(self.latest, seq)
                        self.send(line("N", "State changed · Check the selection"))
                        continue
                    body.update(live=True, selected=current)
                try:
                    frame = await self.fetch("/input", body)
                    if token != self.generation:
                        continue
                    if frame["app"] != app:
                        raise ValueError("Unexpected app")
                    self.last_read = time.monotonic()
                    if frame.get("live") is True:
                        self.publish(frame, seq)
                    elif self.latest and self.latest.get("live"):
                        self.stop_mirror()
                        self.artwork = None
                        self.send(line("L", app))
                    self.latest = frame
                    if (app == "mac" and action == "turn" and job["delta"]
                            and frame.get("live") and not frame.get("detail") and not frame.get("note")
                            and frame["item"].get("command") and frame["item"]["id"] != body["selected"]):
                        self.spawn(self.settle_focus(token, job["revision"], frame, seq))
                except HOST_ERRORS:
                    if token == self.generation:
                        self.stop_mirror()
                        self.latest = self.artwork = None
                        self.send(line("L", app))
                        self.send(line("N", "Host action unavailable"))
        finally:
            self.worker = None

    def tick(self):
        now = time.localtime()
        local = 60 * now.tm_hour + now.tm_min
        if local != self.minute:
            self.minute = local
            self.send(line("T", local))
        if not self.checking and not self.waiting:
            self.checking = True
            self.spawn(self.poll(self.version))
        refresh = {"video": 0.5, "relay": 0.9, "spotify": 1.2}.get(
            self.active, self.catalog.cfg["refreshMs"] / 1000
        )
        if not self.worker and time.monotonic() - self.last_read >= refresh:
            self.dispatch("read")

    def receive(self, message):
        match message.split("\t"):
            case ["MIRROR", "STOP"]:
                self.stop_mirror()
            case ["MIRROR", "ACK"] if self.mirror:
                self.mirror.ack()
            case [source, "START"] if (
                source in ("CAST", "MIRROR") and
                self.active == "video"
                and self.online
                and self.latest
                and self.latest.get("live")
                and self.latest["item"]["id"] == "media"
            ):
                self.stop_mirror()
                self.mirror = (Cast(self.send, self.kind, rolling=self.stream2)
                               if source == "CAST" else Mirror(self.send, self.kind))
            case ["CAP", "STREAM2"]:
                self.stream2 = True
            case ["CAP", "HINTS1"]:
                self.hints = True
            case ["CAP", "GRID14"]:
                self.grid14 = True
            case ["CAP", "MEDIA1"]:
                self.media = True
            case ["COVER"]:
                self.select("")
            case ["OPEN", key] if key in self.catalog.ids:
                self.select(key)
                self.dispatch("read")
            case ["EVENT", key, seq, code, delta, selected] if (
                key == self.active
                and code in ACTIONS
                and selected
                and re.fullmatch("[1-9][0-9]{0,7}", seq)
                and int(seq) <= 10000000
                and re.fullmatch("-?[0-9]{1,3}", delta)
                and abs(int(delta)) <= 100
            ):
                self.dispatch(ACTIONS[code], int(delta), selected, int(seq))
            case ["ANSWER", key, i] if i in ("0", "1", "2", "3"):
                if (
                    not self.online
                    or self.waiting
                    or not key
                    or not self.card
                    or self.card.get("id") != key
                    or int(i) >= len(self.card.get("choices", []))
                ):
                    self.send(line("N", "Check the current question and press again"))
                    return
                self.version += 1
                self.checking = False
                self.waiting = True
                self.card = None
                self.spawn(self.answer(key, int(i), self.version))
