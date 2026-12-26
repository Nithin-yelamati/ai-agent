#!/usr/bin/env python3
"""The notify-when-done demo GIF and terminal screenshot, drawn from the output of a real run (Jai Surya).

    python skills/notify-when-done/scripts/notify.py run --name "model training" -- \
        python skills/demo/fake_training.py --seconds 8 --works > run.txt 2>&1
    python skills/demo/make_notify_gif.py run.txt

Makes skills/screenshots/notify-when-done-terminal.png and skills/screenshots/notify-when-done-demo.gif. The last
frame of the GIF is the real Telegram screenshot (skills/screenshots/notify-when-done-telegram.png). Needs Pillow.
Nothing is made up: the terminal lines are the run's own output, in order.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SHOTS = HERE.parent / "screenshots"
COMMAND = ('python skills/notify-when-done/scripts/notify.py run --name "model training" -- '
           "python skills/demo/fake_training.py --seconds 8 --works")
WIDTH, HEIGHT, PAD, LINE = 1100, 620, 28, 26
BACK, TEXT, PROMPT, DIM, GOOD = (24, 26, 33), (220, 223, 228), (110, 200, 140), (130, 136, 148), (120, 210, 150)


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split(" "):
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return out + [line]


def terminal(lines: list[tuple[str, tuple]], caption: str = "") -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BACK)
    draw, mono = ImageDraw.Draw(img), font(19)
    draw.rectangle([0, 0, WIDTH, 34], fill=(40, 43, 52))
    for i, color in enumerate(((237, 106, 94), (245, 191, 79), (98, 197, 84))):
        draw.ellipse([16 + i * 22, 11, 28 + i * 22, 23], fill=color)
    draw.text((WIDTH // 2 - 60, 8), "Terminal", font=font(16), fill=DIM)
    y = 34 + PAD
    for text, color in lines[-((HEIGHT - 120) // LINE):]:
        draw.text((PAD, y), text, font=mono, fill=color)
        y += LINE
    if caption:
        draw.rectangle([0, HEIGHT - 56, WIDTH, HEIGHT], fill=(14, 15, 20))
        draw.text((PAD, HEIGHT - 42), caption, font=font(22), fill=(255, 255, 255))
    return img


def phone_frame(caption: str) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), (14, 15, 20))
    shot = Image.open(SHOTS / "notify-when-done-telegram.png").convert("RGB")
    shot.thumbnail((WIDTH - 2 * PAD, HEIGHT - 150))
    img.paste(shot, ((WIDTH - shot.width) // 2, 40))
    draw = ImageDraw.Draw(img)
    draw.text((PAD, HEIGHT - 92), caption, font=font(24), fill=(255, 255, 255))
    draw.text((PAD, HEIGHT - 52), "(a real message from an earlier run of the skill; the computer name is blurred)",
              font=font(16), fill=DIM)
    return img


def frames(output: list[str], took: str) -> list[tuple[Image.Image, int]]:
    typed = [(f"$ {part}" if i == 0 else f"  {part}", PROMPT) for i, part in enumerate(wrap(COMMAND, 88))]
    shown, out = list(typed), [(terminal(typed, "Long job? Ask for a ping when it's done."), 2200)]
    for text in output:
        shown.append((text, GOOD if text.startswith("Saved") else TEXT))
        out.append((terminal(shown, "Go and do something else..."), 700))
    shown.append(("$", PROMPT))
    out.append((terminal(shown, f"Done in {took}. Nothing to watch."), 1800))
    out.append((phone_frame("...and the phone gets a Telegram message."), 3500))
    return out, shown


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    raw = Path(argv[0]).read_text(encoding="utf-8").splitlines()
    output = [line for line in raw if line.strip() and not line.startswith(("real", "user", "sys"))]
    real = next((line.split()[-1] for line in raw if line.startswith("real")), "")  # bash's `time`: 0m11.369s
    minutes, _, seconds = real.rstrip("s").partition("m")
    took = f"{round(int(minutes or 0) * 60 + float(seconds or 0))} s" if real else "a moment"
    made, shown = frames(output, took)
    SHOTS.mkdir(exist_ok=True)
    terminal(shown).save(SHOTS / "notify-when-done-terminal.png")  # the listing's screenshot: no caption
    first, *rest = (img.convert("P", palette=Image.Palette.ADAPTIVE, colors=64) for img, _ in made)
    first.save(SHOTS / "notify-when-done-demo.gif", save_all=True, append_images=rest, loop=0,
               duration=[ms for _, ms in made], optimize=True)
    print("made", SHOTS / "notify-when-done-terminal.png", "and", SHOTS / "notify-when-done-demo.gif")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
