"""Entry point for the Astral Age pilot.

make.fun runs this program (Python 3.13, standard library only) in a
sandbox with no network. It copies the pre-made stills sheet
(keyframes.jpg) to /output/entry.png and prints that path.

The gate caps entry.png at 1 MiB and 1024x1024 px; the sheet is
1004x886 and ~165 KB, well under both, but this checks before copying
so a bad sheet fails loudly instead of being handed in.
"""
import os
import shutil
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "keyframes.jpg")
MAX_BYTES = 1_048_576
MAX_DIM = 1024


def _jpeg_size(path):
    """Return (width, height) of a JPEG by reading its SOF0 marker."""
    with open(path, "rb") as f:
        data = f.read(2)
        if data != b"\xff\xd8":
            raise ValueError("keyframes.jpg is not a JPEG")
        while True:
            marker = f.read(2)
            if len(marker) < 2 or marker[0] != 0xFF:
                raise ValueError("no SOF marker found in keyframes.jpg")
            if marker[1] in (0xC0, 0xC1, 0xC2):
                f.read(2)  # segment length
                f.read(1)  # sample precision
                h, w = struct.unpack(">HH", f.read(4))
                return w, h
            length = struct.unpack(">H", f.read(2))[0]
            f.seek(length - 2, 1)


out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
os.makedirs(out_dir, exist_ok=True)
if not os.path.isfile(SRC):
    raise FileNotFoundError(f"missing stills sheet: {SRC}")
size = os.path.getsize(SRC)
if size > MAX_BYTES:
    raise ValueError(f"keyframes.jpg is {size} bytes, over the 1 MiB gate")
w, h = _jpeg_size(SRC)
if w > MAX_DIM or h > MAX_DIM:
    raise ValueError(f"keyframes.jpg is {w}x{h}, over the 1024x1024 gate")
out = os.path.join(out_dir, "entry.png")
shutil.copyfile(SRC, out)
print(out)
