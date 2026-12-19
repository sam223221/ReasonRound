import io
import json
import os
import signal
import time

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

from backend import config, slides

NOT_SLIDES = "That file isn't a PDF or a PowerPoint file."
NO_POWERPOINT = "This server can't open PowerPoint files. Export it from PowerPoint with File › Export › PDF and upload that."


def make_pdf(pages: int, width: float = 1600, height: float = 900) -> bytes:
    doc = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(width, height)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def make_pptx(notes: list[str], hidden: tuple[int, ...] = ()) -> bytes:
    prs = Presentation()
    for i, text in enumerate(notes):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        if text:
            slide.notes_slide.notes_text_frame.text = text
        if i in hidden:
            slide._element.set("show", "0")  # a slide hidden in the slide show
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def deck_dir(deck: str):
    return config.DB_PATH.parent / "slides" / deck


def test_pdf_becomes_png_slides(app):
    result = slides.ingest(make_pdf(3), "talk.pdf")

    assert result["count"] == 3
    assert result["name"] == "talk.pdf"
    assert result["aspect"] == pytest.approx(16 / 9, rel=1e-3)
    assert len(result["deck"]) == 16
    for n in (1, 2, 3):
        path = deck_dir(result["deck"]) / f"{n:03d}.png"
        assert path.is_file()
        with Image.open(path) as img:
            assert img.format == "PNG"
            assert img.width == 1920
    assert json.loads((deck_dir(result["deck"]) / "deck.json").read_text())["notes"] == ["", "", ""]


def test_portrait_deck_is_1920_wide_and_keeps_its_shape(app):
    result = slides.ingest(make_pdf(2, 595.276, 841.89), "handout.pdf")

    assert result["aspect"] == pytest.approx(595.276 / 841.89, rel=1e-3)
    for n in (1, 2):
        with Image.open(deck_dir(result["deck"]) / f"{n:03d}.png") as img:
            assert img.width == 1920
            assert img.height == pytest.approx(1920 / result["aspect"], abs=1)


def test_a_long_page_is_no_taller_than_4320(app):
    """A page ten times taller than wide would be 19 200 px tall at 1920 wide; it is scaled down to fit instead."""
    result = slides.ingest(make_pdf(1, 100, 1000), "scroll.pdf")

    with Image.open(deck_dir(result["deck"]) / "001.png") as img:
        assert img.height <= 4320
        assert img.width == pytest.approx(432, abs=1)


def test_same_file_same_deck(app):
    data = make_pdf(2)
    first = slides.ingest(data, "a.pdf")
    picture = deck_dir(first["deck"]) / "001.png"
    os.utime(picture, (1_000_000_000, 1_000_000_000))

    second = slides.ingest(data, "a.pdf")

    assert second == first
    assert picture.stat().st_mtime == 1_000_000_000


def test_no_half_built_deck_is_left_behind(app):
    good = slides.ingest(make_pdf(1), "a.pdf")["deck"]
    with pytest.raises(slides.SlideError):
        slides.ingest(b"%PDF-1.7 garbage", "b.pdf")
    with pytest.raises(slides.SlideError):
        slides.ingest(make_pdf(0), "c.pdf")

    assert [p.name for p in (config.DB_PATH.parent / "slides").iterdir()] == [good]


def test_not_a_slide_file(app):
    with pytest.raises(slides.SlideError) as e:
        slides.ingest(b"hello", "x.txt")
    assert (e.value.status, e.value.message) == (400, NOT_SLIDES)

    with pytest.raises(slides.SlideError) as e:
        slides.ingest(b"%PDF-1.7 garbage", "x.pdf")
    assert (e.value.status, e.value.message) == (400, "That PDF couldn't be opened.")

    with pytest.raises(slides.SlideError) as e:
        slides.ingest(make_pdf(0), "empty.pdf")
    assert (e.value.status, e.value.message) == (400, "That file has no slides.")


def test_pptx_without_libreoffice(app, monkeypatch):
    monkeypatch.setattr(slides, "soffice", lambda: None)

    with pytest.raises(slides.SlideError) as e:
        slides.ingest(make_pptx(["one"]), "x.pptx")

    assert (e.value.status, e.value.message) == (400, NO_POWERPOINT)


def test_pptx_notes():
    assert slides.pptx_notes(make_pptx(["First note", ""])) == ["First note", ""]


def test_pptx_notes_skip_hidden_slides():
    assert slides.pptx_notes(make_pptx(["First note", "Hidden note", "Third note"], hidden=(1,))) == ["First note", "Third note"]


def test_pptx_that_libreoffice_cannot_convert(app, monkeypatch, tmp_path):
    broken = tmp_path / "soffice"
    broken.write_text("#!/bin/sh\nexit 1\n")
    broken.chmod(0o755)
    monkeypatch.setattr(slides, "soffice", lambda: str(broken))

    with pytest.raises(slides.SlideError) as e:
        slides.ingest(make_pptx(["one"]), "x.pptx")

    assert (e.value.status, e.value.message) == (400, "PowerPoint couldn't convert that file.")


def _alive(pid: int, within: float) -> bool:
    """Whether process `pid` is still running after waiting up to `within` seconds for it to go."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        time.sleep(0.05)
    return True


def test_a_conversion_that_takes_too_long_takes_libreoffice_down_with_it(app, monkeypatch, tmp_path):
    """soffice starts soffice.bin, which does the work; on a timeout both go, so none is left running."""
    child_pid = tmp_path / "child.pid"
    slow = tmp_path / "soffice"
    slow.write_text(f'#!/bin/sh\nsleep 30 >/dev/null 2>&1 &\necho $! > "{child_pid}"\nwait\n')
    slow.chmod(0o755)
    monkeypatch.setattr(slides, "soffice", lambda: str(slow))
    monkeypatch.setattr(slides, "CONVERT_SECONDS", 1)

    with pytest.raises(slides.SlideError) as e:
        slides.ingest(make_pptx(["one"]), "x.pptx")

    assert (e.value.status, e.value.message) == (400, "PowerPoint couldn't convert that file.")
    child = int(child_pid.read_text())
    alive = _alive(child, within=3)
    if alive:
        os.kill(child, signal.SIGKILL)
    assert not alive


def fake_soffice(monkeypatch, tmp_path, pages: int) -> None:
    """A stand-in soffice that writes a ready PDF where LibreOffice would, and records how it was called."""
    pdf = tmp_path / "ready.pdf"
    pdf.write_bytes(make_pdf(pages))
    fake = tmp_path / "soffice"
    fake.write_text(
        "#!/bin/sh\n"
        'echo "$@" > "$(dirname "$0")/args.txt"\n'
        'for last; do :; done\n'
        'outdir=""; prev=""\n'
        'for a; do if [ "$prev" = "--outdir" ]; then outdir="$a"; fi; prev="$a"; done\n'
        f'cp "{pdf}" "$outdir/$(basename "${{last%.*}}").pdf"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setattr(slides, "soffice", lambda: str(fake))


def test_pptx_is_converted_through_libreoffice(app, monkeypatch, tmp_path):
    fake_soffice(monkeypatch, tmp_path, pages=2)

    result = slides.ingest(make_pptx(["Welcome", "Second"]), "lecture.pptx")

    assert result["count"] == 2
    assert result["name"] == "lecture.pptx"
    assert slides.meta(result["deck"])["notes"] == ["Welcome", "Second"]
    args = (tmp_path / "args.txt").read_text()
    assert "--headless" in args and "--convert-to pdf" in args


def test_notes_follow_the_pictures_when_a_slide_is_hidden(app, monkeypatch, tmp_path):
    """LibreOffice leaves hidden slides out of the PDF, so their notes must go too."""
    fake_soffice(monkeypatch, tmp_path, pages=2)

    result = slides.ingest(make_pptx(["One", "Hidden one", "Three"], hidden=(1,)), "lecture.pptx")

    assert result["count"] == 2
    assert slides.meta(result["deck"])["notes"] == ["One", "Three"]


def test_notes_that_do_not_fit_the_pictures_are_dropped(app, monkeypatch, tmp_path):
    fake_soffice(monkeypatch, tmp_path, pages=3)

    result = slides.ingest(make_pptx(["One", "Two"]), "lecture.pptx")

    assert result["count"] == 3
    assert slides.meta(result["deck"])["notes"] == ["", "", ""]


def test_meta_and_image(app):
    deck = slides.ingest(make_pdf(2), "a.pdf")["deck"]

    assert slides.meta(deck) == {"deck": deck, "name": "a.pdf", "count": 2, "aspect": pytest.approx(16 / 9, rel=1e-3), "notes": ["", ""]}
    assert slides.image(deck, 2) == deck_dir(deck) / "002.png"
    assert slides.image(deck, 3) is None
    assert slides.image(deck, 0) is None
    assert slides.meta("0" * 16) is None


def test_deck_names_cannot_climb_out_of_the_slide_folder(app):
    deck = slides.ingest(make_pdf(1), "a.pdf")["deck"]
    (config.DB_PATH.parent / "secret.txt").write_text("x")

    assert slides.meta("..") is None
    assert slides.meta(f"../slides/{deck}") is None
    assert slides.image("../slides/" + deck, 1) is None


def test_teacher_uploads_a_deck(teacher):
    r = teacher.post("/api/teacher/slides", content=make_pdf(3), headers={"X-Filename": "week1.pdf"})

    assert r.status_code == 201
    body = r.json()
    assert (body["count"], body["name"]) == (3, "week1.pdf")
    assert set(body) == {"deck", "name", "count", "aspect"}


def test_upload_name_arrives_url_encoded(teacher):
    # A browser can only put Latin-1 in a header, so the lesson editor sends the file's name URL-encoded.
    r = teacher.post("/api/teacher/slides", content=make_pdf(1), headers={"X-Filename": "Forel%C3%A6sning%20%E2%80%93%20uge%205.pdf"})

    assert r.status_code == 201
    assert r.json()["name"] == "Forelæsning – uge 5.pdf"


def test_upload_is_for_the_teacher_only(app):
    assert TestClient(app).post("/api/teacher/slides", content=make_pdf(1), headers={"X-Filename": "a.pdf"}).status_code == 401


def test_upload_of_something_else_says_so(teacher):
    r = teacher.post("/api/teacher/slides", content=b"hello", headers={"X-Filename": "notes.txt"})

    assert r.status_code == 400
    assert r.json()["detail"] == NOT_SLIDES


def test_upload_over_60_mb_is_refused(teacher):
    r = teacher.post("/api/teacher/slides", content=b"x" * (61 * 1024 * 1024), headers={"X-Filename": "big.pdf"})

    assert r.status_code == 413
    assert r.json()["detail"] == "That file is larger than 60 MB."


def test_teacher_gets_slide_pictures(teacher):
    deck = teacher.post("/api/teacher/slides", content=make_pdf(3), headers={"X-Filename": "a.pdf"}).json()["deck"]

    r = teacher.get(f"/api/slides/{deck}/1.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert Image.open(io.BytesIO(r.content)).width == 1920
    assert teacher.get(f"/api/slides/{deck}/4.png").status_code == 404
    assert teacher.get(f"/api/slides/{deck}/0.png").status_code == 404
    assert teacher.get(f"/api/slides/{'0' * 16}/1.png").status_code == 404


def test_a_participant_whose_lesson_has_no_deck_gets_nothing(teacher, join, app):
    deck = teacher.post("/api/teacher/slides", content=make_pdf(1), headers={"X-Filename": "a.pdf"}).json()["deck"]

    assert join().get(f"/api/slides/{deck}/1.png").status_code == 404
    assert TestClient(app).get(f"/api/slides/{deck}/1.png").status_code == 404
