"""Builds the one-glyph "AITA Display Zero" faces: Atkinson Hyperlegible Next's zero without its slash.

Atkinson's zero is slashed and the font has no plain alternative (and no `zero` feature to switch), so at
display sizes "0 stuck" reads as "Ø stuck". These faces carry only U+0030: the outer ring of Atkinson's
zero, with one counter (the ring scaled into the slashed counters' bounds) instead of the two halves.
CSS lists the face before Atkinson for big numbers and figure columns (`--font-display-num`, `.num`); code and body text keep
the slashed zero, where telling 0 from O matters.

The font is under the SIL Open Font License 1.1, which allows modified versions; this one is renamed.

    python3 -m venv /tmp/fonttools && /tmp/fonttools/bin/pip install fonttools brotli
    /tmp/fonttools/bin/python scripts/display_zero.py
"""

from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.reverseContourPen import ReverseContourPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "frontend/node_modules/@fontsource/atkinson-hyperlegible-next/files/atkinson-hyperlegible-next-latin-{w}-normal.woff2"
OUT = ROOT / "frontend/src/assets/fonts/aita-display-zero-{w}.woff2"
FAMILY = "AITA Display Zero"
WEIGHTS = (400, 500, 600, 700, 800)


def contours(glyph_set, name):
    pen = RecordingPen()
    glyph_set[name].draw(pen)
    out, current = [], []
    for op, args in pen.value:
        current.append((op, args))
        if op in ("closePath", "endPath"):
            out.append(current)
            current = []
    return out


def bounds(contour):
    pen = BoundsPen(None)
    for op, args in contour:
        getattr(pen, op)(*args)
    return pen.bounds


def replay(contour, pen):
    for op, args in contour:
        getattr(pen, op)(*args)


def build(weight):
    font = TTFont(str(SOURCE).format(w=weight))
    options = Options()
    options.layout_features = ["tnum"]  # keep the tabular zero, so tabular numbers stay aligned
    options.name_IDs = []
    options.notdef_outline = True
    subsetter = Subsetter(options)
    subsetter.populate(unicodes=[0x30])
    subsetter.subset(font)

    glyph_set = font.getGlyphSet()
    parts = sorted(contours(glyph_set, "zero"), key=lambda c: -(bounds(c)[2] - bounds(c)[0]) * (bounds(c)[3] - bounds(c)[1]))
    assert len(parts) == 3, "expected the outer ring and the two halves of the slashed counter"
    outer, halves = parts[0], parts[1:]
    ox0, oy0, ox1, oy1 = bounds(outer)
    boxes = [bounds(c) for c in halves]
    ix0, iy0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    ix1, iy1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    sx, sy = (ix1 - ix0) / (ox1 - ox0), (iy1 - iy0) / (oy1 - oy0)

    pen = TTGlyphPen(glyph_set)
    replay(outer, pen)
    # The counter: the ring's own shape scaled into the counter's box, drawn the other way round.
    replay(outer, ReverseContourPen(TransformPen(pen, (sx, 0, 0, sy, ix0 - ox0 * sx, iy0 - oy0 * sy))))
    font["glyf"]["zero"] = pen.glyph()

    names = font["name"]
    names.names = []
    names.setName(FAMILY, 1, 3, 1, 0x409)
    names.setName("Regular" if weight < 700 else "Bold", 2, 3, 1, 0x409)
    names.setName(f"{FAMILY} {weight}", 4, 3, 1, 0x409)
    names.setName(f"AITADisplayZero-{weight}", 6, 3, 1, 0x409)
    names.setName("Derived from Atkinson Hyperlegible Next (SIL OFL 1.1): the zero without its slash.", 10, 3, 1, 0x409)
    names.setName("SIL Open Font License 1.1, https://openfontlicense.org", 13, 3, 1, 0x409)
    font.flavor = "woff2"
    out = Path(str(OUT).format(w=weight))
    out.parent.mkdir(parents=True, exist_ok=True)
    font.save(out)
    print(out.relative_to(ROOT), out.stat().st_size, "bytes")


if __name__ == "__main__":
    for w in WEIGHTS:
        build(w)
