"""VT decoding through a pinned xterm engine and terminal input encoding."""

from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path


KEYS = {
    "enter": b"\r", "tab": b"\t", "escape": b"\x1b", "backspace": b"\x7f",
    "up": b"\x1b[A", "down": b"\x1b[B", "right": b"\x1b[C", "left": b"\x1b[D",
    "home": b"\x1b[H", "end": b"\x1b[F", "pageup": b"\x1b[5~", "pagedown": b"\x1b[6~",
    "insert": b"\x1b[2~", "delete": b"\x1b[3~", "f1": b"\x1bOP", "f2": b"\x1bOQ",
    "f3": b"\x1bOR", "f4": b"\x1bOS", "f5": b"\x1b[15~", "f6": b"\x1b[17~",
    "f7": b"\x1b[18~", "f8": b"\x1b[19~", "f9": b"\x1b[20~", "f10": b"\x1b[21~",
    "f11": b"\x1b[23~", "f12": b"\x1b[24~", "ctrl-home": b"\x1b[1;5H",
    "f13": b"\x1b[25~", "f14": b"\x1b[26~", "f15": b"\x1b[28~", "f16": b"\x1b[29~",
    "f17": b"\x1b[31~", "f18": b"\x1b[32~", "f19": b"\x1b[33~", "f20": b"\x1b[34~",
    "ctrl-end": b"\x1b[1;5F", "shift-right": b"\x1b[1;2C", "shift-left": b"\x1b[1;2D",
    "shift-insert": b"\x1b[2;2~", "ctrl-insert": b"\x1b[2;5~", "shift-delete": b"\x1b[3;2~",
    "ctrl-f2": b"\x1b[1;5Q", "shift-f3": b"\x1b[1;2R",
    "alt-tab": b"\x1b\t",
}

ALT_KEYS = {
    "alt-shift-right": b"\x1b[1;4C", "alt-shift-left": b"\x1b[1;4D",
    "alt-shift-h": b"\x1bH",
    "alt-comma": b"\x1b,", "alt-dot": b"\x1b.", "alt-equal": b"\x1b=",
    "alt-h": b"\x1bh", "alt-minus": b"\x1b-", "alt-plus": b"\x1b=",
    "alt-underscore": b"\x1b_",
}


def key_bytes(name: str, application_cursor: bool = False) -> bytes:
    if name == "ctrl-space":
        return b"\x00"
    if name.startswith("ctrl-") and len(name) == 6 and name[-1].isalpha():
        return bytes([ord(name[-1].upper()) - 64])
    if name.startswith("alt-"):
        data = ALT_KEYS.get(name)
        if data is not None:
            return data
        if len(name) == 5:
            return b"\x1b" + name[-1].encode()
    data = KEYS.get(name)
    if data is None:
        if len(name) == 1:
            return name.encode()
        raise ValueError(f"unknown key {name!r}")
    if application_cursor and name in ("up", "down", "left", "right"):
        return data.replace(b"[", b"O")
    return data


def mouse_bytes(x: int, y: int, button: int = 0, *, release: bool = False,
                motion: bool = False, sgr: bool = True) -> bytes:
    """Coordinates are one-based terminal cells, never host pixels."""
    if x < 1 or y < 1:
        raise ValueError("mouse coordinates must be positive")
    code = button | (32 if motion else 0)
    if sgr:
        return f"\x1b[<{code};{x};{y}{'m' if release else 'M'}".encode()
    if max(x, y) > 223:
        raise ValueError("legacy mouse coordinates exceed 223")
    return b"\x1b[M" + bytes([32 + (3 if release else code), 32 + x, 32 + y])


class Terminal:
    def __init__(self, cols: int = 120, rows: int = 40):
        bridge = Path(__file__).with_name("terminal.mjs")
        self.process = subprocess.Popen(
            ["node", str(bridge)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1,
        )
        self.request("reset", cols=cols, rows=rows)

    def request(self, op: str, **kwargs) -> dict:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps({"op": op, **kwargs}) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            assert self.process.stderr is not None
            raise RuntimeError("VT engine stopped: " + self.process.stderr.read()[-2000:])
        result = json.loads(line)
        if "error" in result:
            raise RuntimeError(result["error"])
        return result

    def feed(self, data: bytes) -> list[bytes]:
        result = self.request("feed", data=base64.b64encode(data).decode())
        return [base64.b64decode(value) for value in result["replies"]]

    def snapshot(self) -> dict:
        return self.request("snapshot")["screen"]

    def resize(self, cols: int, rows: int) -> None:
        self.request("resize", cols=cols, rows=rows)

    def close(self) -> None:
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        for stream in (self.process.stdout, self.process.stderr):
            if stream:
                stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def render(screen: dict, path: Path) -> None:
    """Render decoded cells; this is not an approved human terminal baseline."""
    from PIL import Image, ImageDraw, ImageFont

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    font = ImageFont.truetype(font_path, 14)
    width, height = 9, 18
    image = Image.new("RGB", (screen["cols"] * width, screen["rows"] * height), "black")
    draw = ImageDraw.Draw(image)
    palette = ["#111111", "#cc3333", "#44bb44", "#cccc44", "#5588dd", "#bb55bb",
               "#44bbbb", "#cccccc", "#777777", "#ff6666", "#88ee88", "#eeee88",
               "#88aaff", "#ee88ee", "#88eeee", "#ffffff"]

    def color(value, mode, default):
        if value < 0 or mode == 0:
            return default
        if mode == 0x3000000:
            return f"#{value:06x}"
        if value < 16:
            return palette[value]
        if value >= 232:
            shade = 8 + (value - 232) * 10
            return (shade, shade, shade)
        value -= 16
        steps = [0, 95, 135, 175, 215, 255]
        return (steps[value // 36], steps[value // 6 % 6], steps[value % 6])

    for y, row in enumerate(screen["cells"]):
        for x, cell in enumerate(row):
            text, span, fg, bg, fm, bm, bold, inverse, underline, italic = cell
            foreground, background = color(fg, fm, "#dddddd"), color(bg, bm, "#111111")
            if inverse:
                foreground, background = background, foreground
            draw.rectangle((x * width, y * height, (x + 1) * width - 1,
                            (y + 1) * height - 1), fill=background)
            if span:
                draw.text((x * width, y * height), text, fill=foreground, font=font,
                          stroke_width=int(bold))
                if underline:
                    draw.line((x * width, (y + 1) * height - 2,
                               (x + max(span, 1)) * width - 1, (y + 1) * height - 2), fill=foreground)
    x, y = screen["cursor"]
    draw.rectangle((x * width, y * height, (x + 1) * width - 1, (y + 1) * height - 1), outline="#ffffff")
    image.save(path)
