"""Retarget Blood 0.0.28's 32-bit IR before Wasm instruction selection."""

import hashlib
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

work = Path(os.environ["CAPTURE"])


def process(p):
    ir = p.read_text()
    if (
        'target triple = "wasm32-unknown-unknown"' not in ir
        or "@llvm.wasm.memory" in ir
    ):
        return None
    if "define " not in ir:
        return None
    ir = re.sub(r"^@llvm.used = .*$", "", ir, flags=re.MULTILINE)
    ir = re.sub(r' "(wasm-export-name|target-features)"="[^"]*"', "", ir)
    ir = re.sub(r"align (16|32|64|128)\b", "align 8", ir)
    # Direct entry, with no heap, arena, TLS or Wasm host-transition state.
    ir = re.sub(
        r"^  (?:%\w+ = call i32 @__blood_wasm_host_enter\(\)|call void @__blood_wasm_host_leave\(i32 %\w+\))$",
        "",
        ir,
        flags=re.MULTILINE,
    )
    for fn in ["start", "probe", "supervise_check"]:
        name = re.search(
            r"^define hidden fastcc noundef i32 (@blood\$dash_init_dash_init\."
            + fn
            + r"\$[0-9a-f]+)\(\)",
            ir,
            re.MULTILINE,
        )
        if name:
            ir += (
                "\ndefine i32 @arm_"
                + fn
                + "() {\n  %v = call fastcc i32 "
                + name[1]
                + "()\n  ret i32 %v\n}\n"
            )
    obj = p.with_suffix(".o")
    p.write_text(ir)
    subprocess.run(
        [
            "clang",
            "--target=armv7-unknown-linux-gnueabihf",
            "-mcpu=cortex-a53",
            "-mfloat-abi=hard",
            "-Oz",
            "-ffunction-sections",
            "-fdata-sections",
            "-Wno-override-module",
            "-c",
            str(p),
            "-o",
            str(obj),
        ],
        check=True,
    )
    return str(obj)


with ThreadPoolExecutor(4) as pool:
    objs = list(filter(None, pool.map(process, sorted(work.glob("*.ll")))))
for entry, output in [
    ("start", "init"),
    ("probe", "dash"),
    ("supervise_check", "supervisor"),
]:
    obj = str(work / (entry + ".o"))
    subprocess.run(
        [
            "clang",
            "--target=armv7-unknown-linux-gnueabihf",
            "-mcpu=cortex-a53",
            "-DENTRY=arm_" + entry,
            "-c",
            "arm.S",
            "-o",
            obj,
        ],
        check=True,
    )
    subprocess.run(
        [
            os.environ["ZIG"],
            "ld.lld",
            "-static",
            "--gc-sections",
            "-z",
            "noexecstack",
            "-Map=" + str(work / (entry + ".map")),
            "-z",
            "max-page-size=4096",
            "-s",
            "-o",
            str(work / output),
            obj,
            *objs,
            *(["out/helpers.a"] if entry == "probe" else []),
        ],
        check=True,
    )
    if output != "init":
        linked = (work / (entry + ".map")).read_text()
        if any(
            symbol in linked for symbol in ("sys_poweroff", "sys_mount", "arm_start")
        ):
            raise SystemExit("Refusing hardware binary containing VM-only calls")

# Publish the test programs only after every link and safety check succeeded.
manifest = {}
for output in ("init", "dash", "supervisor"):
    binary = work / output
    if output != "init":
        manifest[output] = hashlib.sha256(binary.read_bytes()).hexdigest()
    os.replace(binary, Path("out") / output)
(work / "hardware.json").write_text(json.dumps(manifest))
os.replace(work / "hardware.json", "out/hardware.json")
