import struct
from pathlib import Path

root = Path("out/results")
for program in ["init", "dash", "supervisor"]:
    data = Path("out", program).read_bytes()
    assert data[:6] == b"\x7fELF\x01\x01"
    assert struct.unpack_from("<HH", data, 16) == (2, 40)  # ARM executable
    (offset,) = struct.unpack_from("<I", data, 28)
    size, count = struct.unpack_from("<HH", data, 42)
    for i in range(count):
        (kind,) = struct.unpack_from("<I", data, offset + i * size)
        assert kind not in (2, 3), "dynamic section or interpreter"
    print(f"{program}: {len(data)} bytes, static ARM ELF32")

mounted = "proc sysfs devtmpfs tmpfs mounted"
ran = ["Snake press, turn, tick, pause OK", "app reaped cleanly"]
retry = "restarting app"
cases = {
    "normal": [mounted, *ran],
    "retry": [mounted, "injected app failure", retry, *ran],
    "missing": [
        mounted,
        "exec failed",
        retry,
        "exec failed",
        retry,
        "exec failed",
        "restart budget exhausted",
    ],
    "badmount": ["mount failed"],
}
for mode, sequence in cases.items():
    text = (root / f"{mode}.log").read_text()
    messages = [line[6:] for line in text.splitlines() if line.startswith("Dash: ")]
    assert messages == ["Blood running as PID 1", *sequence, "test shutdown"], (
        mode,
        messages,
    )
    assert "Run /init as init process" in text and "reboot: Power down" in text
    assert "Kernel panic" not in text and "Oops:" not in text
    print(f"{mode}: PASS ({(root / (mode + '.cpio')).stat().st_size} byte initramfs)")
