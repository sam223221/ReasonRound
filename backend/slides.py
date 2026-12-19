"""Slide decks: an uploaded PDF or PowerPoint file, turned once into one PNG per slide.

A deck lives in <database folder>/slides/<deck>/ as 001.png, 002.png, ... and deck.json. <deck> is a hash of
the uploaded bytes, so a deck never changes: a session that started with it keeps its slides even when the
lesson's deck is replaced later. Every screen shows these same pictures, so none needs PowerPoint or a PDF reader.
"""

import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw
from PIL import Image
from pptx import Presentation

from . import config

WIDTH = 1920  # pixels; every slide picture is this wide, unless that would make it taller than MAX_HEIGHT
MAX_HEIGHT = 4320  # pixels; a long, narrow page is scaled down to this height instead
MAX_BYTES = 60 * 1024 * 1024
CONVERT_SECONDS = 120

DECK_NAME = re.compile(r"[0-9a-f]{16}")

TOO_LARGE = "That file is larger than 60 MB."
NOT_SLIDES = "That file isn't a PDF or a PowerPoint file."
NO_POWERPOINT = "This server can't open PowerPoint files. Export it from PowerPoint with File › Export › PDF and upload that."
PDF_UNREADABLE = "That PDF couldn't be opened."
NO_SLIDES = "That file has no slides."
CONVERT_FAILED = "PowerPoint couldn't convert that file."

# PDFium isn't safe to call from several threads at once, and each route runs in its own thread.
_pdfium = threading.Lock()


class SlideError(Exception):
    """The upload can't become a deck; `message` is for the teacher."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _root() -> Path:
    # Read per call: the database location is a setting, and tests point it at a temporary folder.
    return config.DB_PATH.parent / "slides"


def soffice() -> str | None:
    """LibreOffice's command line program, which turns a PowerPoint file into a PDF. None where it isn't installed."""
    return os.environ.get("LEAGUE_SOFFICE") or shutil.which("soffice")


def meta(deck: str) -> dict | None:
    """{"deck", "name", "count", "aspect", "notes"} for a finished deck; None if there is no such deck."""
    if not DECK_NAME.fullmatch(deck):
        return None
    try:
        data = json.loads((_root() / deck / "deck.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {"deck": deck, **data}


def image(deck: str, n: int) -> Path | None:
    """The picture of slide n (the first slide is 1), or None."""
    if not DECK_NAME.fullmatch(deck) or n < 1:
        return None
    path = _root() / deck / f"{n:03d}.png"
    return path if path.is_file() else None


def pptx_notes(data: bytes) -> list[str]:
    """The speaker notes of each slide in order; "" for a slide without any.
    Hidden slides are left out, as LibreOffice leaves them out of the PDF."""
    notes = []
    for slide in Presentation(io.BytesIO(data)).slides:
        if slide._element.get("show") == "0":
            continue
        frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        notes.append(frame.text.strip() if frame is not None else "")
    return notes


def ingest(data: bytes, filename: str) -> dict:
    """Turns an uploaded PDF or PowerPoint file into a deck, once. The same bytes always give the same deck."""
    if len(data) > MAX_BYTES:
        raise SlideError(413, TOO_LARGE)
    name = Path(filename.replace("\\", "/")).name.strip()[:200] or "slides"
    kind = _kind(data, name)
    if not kind:
        raise SlideError(400, NOT_SLIDES)
    binary = None
    if kind == "pptx":
        binary = soffice()
        if not binary:
            raise SlideError(400, NO_POWERPOINT)

    deck = hashlib.sha256(data).hexdigest()[:16]
    done = meta(deck)
    if done:
        return _summary(done)

    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    # Built beside its final place and renamed into it, so a half-written deck is never visible.
    building = Path(tempfile.mkdtemp(prefix=".building-", dir=root))
    try:
        if kind == "pdf":
            count, aspect = _render(data, building, PDF_UNREADABLE)
            notes = [""] * count
        else:
            count, aspect, notes = _from_pptx(data, binary, building)
        (building / "deck.json").write_text(json.dumps({"name": name, "count": count, "aspect": aspect, "notes": notes}), encoding="utf-8")
        try:
            building.rename(root / deck)
        except OSError:
            if not (root / deck).is_dir():  # otherwise another upload of the same file finished first
                raise
    finally:
        shutil.rmtree(building, ignore_errors=True)
    return _summary(meta(deck))


def _summary(deck: dict) -> dict:
    return {k: deck[k] for k in ("deck", "name", "count", "aspect")}


def _kind(data: bytes, name: str) -> str | None:
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data[:4] == b"PK\x03\x04" and name.lower().endswith(".pptx"):
        return "pptx"
    return None


def _from_pptx(data: bytes, binary: str, building: Path) -> tuple[int, float, list[str]]:
    try:
        notes = pptx_notes(data)
    except Exception:  # python-pptx raises a different error for each way a file can be broken
        raise SlideError(400, CONVERT_FAILED) from None
    count, aspect = _render(_to_pdf(data, binary), building, CONVERT_FAILED)
    # Notes that don't line up one to one with the pictures would sit under the wrong slides, so show none.
    return count, aspect, notes if len(notes) == count else [""] * count


def _to_pdf(data: bytes, binary: str) -> bytes:
    # A folder that can't be removed (soffice still writing to it) mustn't turn the SlideError into another error.
    with tempfile.TemporaryDirectory(prefix="aita-soffice-", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        source = folder / "deck.pptx"
        source.write_bytes(data)
        command = [
            binary, f"-env:UserInstallation={(folder / 'profile').as_uri()}",  # its own profile: no clash with other runs
            "--headless", "--convert-to", "pdf", "--outdir", str(folder), str(source),
        ]
        try:
            # In its own process group: soffice starts soffice.bin, which does the work, and a timeout has to stop
            # both, or soffice.bin would keep running on the server with nobody waiting for it.
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as proc:
                try:
                    proc.communicate(timeout=CONVERT_SECONDS)
                except BaseException:  # the timeout, mostly
                    os.killpg(proc.pid, signal.SIGKILL)
                    raise
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, command)
            return (folder / "deck.pdf").read_bytes()
        except (OSError, subprocess.SubprocessError):
            raise SlideError(400, CONVERT_FAILED) from None


# PDFium refuses a PDF that has no pages without saying why, and keeps whatever error it reported last.
# Failing a load on purpose first leaves this code behind, so only a refusal with no reason still shows it.
_NO_ERROR_SET = pdfium_raw.FPDF_ERR_FILE


def _open(pdf: bytes) -> pdfium.PdfDocument:
    pdfium_raw.FPDF_LoadDocument(b"/no/such/file.pdf", None)
    return pdfium.PdfDocument(pdf)


def _render(pdf: bytes, folder: Path, unreadable: str) -> tuple[int, float]:
    """Writes 001.png, 002.png, ... for each page. Returns the page count and the first page's width / height."""
    with _pdfium:
        try:
            doc = _open(pdf)
        except pdfium.PdfiumError as e:
            raise SlideError(400, NO_SLIDES if e.err_code == _NO_ERROR_SET else unreadable) from None
        try:
            count = len(doc)
            if count == 0:
                raise SlideError(400, NO_SLIDES)
            aspect = 0.0
            for i in range(count):
                page = doc[i]
                try:
                    width, height = page.get_size()
                    if width <= 0 or height <= 0:
                        raise SlideError(400, unreadable)
                    scale = min(WIDTH / width, MAX_HEIGHT / height)
                    picture = page.render(scale=scale).to_pil()
                finally:
                    page.close()
                # PDFium rounds up, so a page width such as 595.28 pt can come out a pixel wide (or a long page a pixel tall).
                wide = min(WIDTH, max(1, round(width * scale)))
                if picture.width != wide or picture.height > MAX_HEIGHT:
                    tall = min(MAX_HEIGHT, max(1, round(picture.height * wide / picture.width)))
                    picture = picture.resize((wide, tall), Image.Resampling.LANCZOS)
                picture.save(folder / f"{i + 1:03d}.png", "PNG")
                if i == 0:
                    aspect = round(width / height, 4)
            return count, aspect
        except pdfium.PdfiumError:
            raise SlideError(400, unreadable) from None
        finally:
            doc.close()
