# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""Draws the icon: a source in the corner of a room and its waves. Writes icon.png and icon.ico."""
import os
from PIL import Image, ImageDraw

S = 1024; im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
d.rounded_rectangle((32, 32, S - 32, S - 32), 200, fill=(30, 94, 176, 255))
room = Image.new("L", (S, S), 0); r = ImageDraw.Draw(room); r.rectangle((190, 190, 834, 834), fill=255)
waves = Image.new("L", (S, S), 0); w = ImageDraw.Draw(waves); x, y = 250, 774
for q in (190, 350, 510, 670):
    w.ellipse((x - q, y - q, x + q, y + q), outline=255, width=60)
w.ellipse((x - 70, y - 70, x + 70, y + 70), fill=255)
im.paste((255, 255, 255, 255), (0, 0), Image.composite(waves, Image.new("L", (S, S), 0), room))
d.rectangle((166, 166, 858, 858), outline=(255, 255, 255, 255), width=30)
here = os.path.dirname(os.path.abspath(__file__))
im.resize((256, 256), Image.LANCZOS).save(os.path.join(here, "icon.png"))
im.resize((256, 256), Image.LANCZOS).save(os.path.join(here, "icon.ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
