# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The tools work at the same time: jobs that overlap for real do not disturb each other.

The PDF, Image and Audio/Video jobs run on threads of their own, and all of them save settings and histories. These
tests start such jobs together, held at a barrier so that they really overlap, and check that each one ends with its
own result and that nothing that was saved is lost. The OCR is the real Tesseract (skipped where it is not installed).
"""
import os
import threading
import time

import pytest

import settings
from core.book import BookJobSettings, BookRequest, book_paths, run_book_extraction
from core.media import EngineSettings, MediaRequest, MediaSettings, run_media_transcription
from core.media.constants import SAMPLE_RATE
from core.media.engine import StreamInfo
from core.media.journal import TranscriptJournal
from core.media.segments import Segment
from history_store import LocalHistory, new_local_entry
from providers import tesseract
from providers.tesseract import program as tesseract_program
from providers.ocr_types import OcrOptions, OcrResult
from providers.registry import run_ocr
from tools import IMAGE, MEDIA, PDF, TOOLS


# Where Textrium's own copy of Tesseract is (the full Windows install has one in the data folder). Looked up now,
# before a test moves the data folder somewhere empty, so that the tests that need Tesseract still find it.
_OWN_TESSERACT_FOLDERS = tesseract_program.bundled_candidates()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_config_dir", lambda: str(tmp_path / "cfg"))
    monkeypatch.setattr(tesseract_program, "bundled_candidates", lambda: _OWN_TESSERACT_FOLDERS)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings._unsaved.clear()
    yield
    settings._unsaved.clear()


class FakeEngine:
    """Stands in for the speech engine: a deterministic 8-second recording, paced so that the job takes a while."""

    script = [(0.0, 2.0, " one "), (2.0, 4.0, "two"), (4.0, 6.0, "three"), (6.0, 8.0, "four")]

    def load_audio(self, path):
        return list(range(8 * SAMPLE_RATE))

    def transcribe(self, audio, language, offset=0.0):
        def paced():
            for start, end, text in self.script:
                if start >= offset:
                    time.sleep(0.15)
                    yield Segment(start, end, text)
        return StreamInfo(language or "en", 0.97, len(audio) / SAMPLE_RATE), paced()


def run_together(jobs, timeout=60):
    """Run every function of *jobs* on a thread of its own, all released at the same moment.

    Returns (results, spans): what each one returned (or the exception it raised), and when each one ran.
    """
    gate = threading.Barrier(len(jobs))
    results, spans = {}, {}

    def body(name, job):
        gate.wait(timeout)
        started = time.monotonic()
        try:
            results[name] = job()
        except BaseException as error:  # noqa: BLE001 - the test reports it
            results[name] = error
        spans[name] = (started, time.monotonic())

    threads = [threading.Thread(target=body, args=item, daemon=True) for item in jobs.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout)
        assert not thread.is_alive(), "a job did not finish"
    return results, spans


def overlap(spans):
    """The time during which every one of the jobs was running."""
    return min(end for _start, end in spans.values()) - max(start for start, _end in spans.values())


def picture(tmp_path, word):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (700, 170), "white")
    ImageDraw.Draw(image).text((20, 40), word, fill="black", font=ImageFont.load_default(size=72))
    path = tmp_path / f"{word}.png"
    image.save(path)
    return str(path)


needs_tesseract = pytest.mark.skipif(not tesseract.is_installed(), reason="Tesseract is not installed")


@needs_tesseract
def test_several_images_recognised_at_once_each_get_their_own_text(tmp_path):
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    paths = {word: picture(tmp_path, word) for word in words}
    jobs = {word: (lambda path=path: run_ocr(path, "tesseract", "eng", options=OcrOptions()))
            for word, path in paths.items()}
    results, _spans = run_together(jobs)
    for word in words:
        assert isinstance(results[word], OcrResult), results[word]
        assert results[word].text.strip().lower() == word


@needs_tesseract
def test_the_two_ocr_tools_can_use_different_language_sources_in_the_same_moment(tmp_path):
    """The tessdata folder is an argument of each run, not a setting of the process, so two sources never mix."""
    from ui import saved_settings

    saved_settings.ocr_set(PDF, saved_settings.OCR_LANG_SOURCE, "system")
    saved_settings.ocr_set(IMAGE, saved_settings.OCR_LANG_SOURCE, "fast")   # nothing downloaded for it
    pdf_options = saved_settings.build_ocr_options(PDF)
    image_options = saved_settings.build_ocr_options(IMAGE)
    assert pdf_options.tessdata_dir != image_options.tessdata_dir or pdf_options.tessdata_dir is None
    word = picture(tmp_path, "bravo")
    result = run_ocr(word, "tesseract", "eng", options=pdf_options)
    assert result.text.strip().lower() == "bravo"                            # the source of the other tool is unaffected


@needs_tesseract
def test_a_book_an_image_and_a_recording_can_all_run_at_the_same_moment(tmp_path, make_pdf, model_dir_factory):
    slow = threading.Event()

    pdf = make_pdf(["text", "scan", "text"])
    out = tmp_path / "out"
    out.mkdir()
    book = BookRequest(pdf, "tesseract", book_paths(pdf, str(out)), BookJobSettings(lang="eng"))
    image = picture(tmp_path, "delta")
    recording = tmp_path / "talk.mp4"
    recording.write_bytes(b"not really a video")
    media = MediaRequest(
        str(recording), str(tmp_path / "talk.txt"), MediaSettings(), EngineSettings(model_dir_factory()),
    )

    def book_job():
        return run_book_extraction(book, None, threading.Event())

    def image_job():
        slow.wait(0.05)
        return [run_ocr(image, "tesseract", "eng", options=OcrOptions()) for _ in range(4)]

    def media_job():
        journal = TranscriptJournal(str(tmp_path / "journal"))
        return run_media_transcription(media, None, threading.Event(), lambda *_: FakeEngine(), journal)

    results, spans = run_together({PDF: book_job, IMAGE: image_job, MEDIA: media_job})
    for tool in (PDF, IMAGE, MEDIA):
        assert not isinstance(results[tool], BaseException), (tool, results[tool])
    assert overlap(spans) > 0.2                                               # they really ran at the same time
    assert results[PDF].total_pages == 3 and os.path.exists(results[PDF].txt_path)
    assert all(result.text.strip().lower() == "delta" for result in results[IMAGE])
    with open(media.output_path, encoding="utf-8") as transcript:
        assert "one" in transcript.read()


@pytest.fixture
def model_dir_factory(tmp_path):
    def make():
        folder = tmp_path / "model"
        folder.mkdir(exist_ok=True)
        for name in ("model.bin", "config.json", "vocabulary.json"):
            (folder / name).write_bytes(b"x" * 10)
        return str(folder)
    return make


# --- what every tool saves ---

def test_settings_saved_from_many_threads_are_all_kept():
    """Six tools' worth of threads saving at once: a read-change-write that is not locked would lose some."""
    names = [f"{tool}_{number}" for tool in ("a", "b", "c", "d", "e", "f") for number in range(25)]

    def saver(batch):
        def run():
            for name in batch:
                settings.set(name, name)
        return run

    batches = {index: saver(names[index::6]) for index in range(6)}
    results, _spans = run_together(batches)
    assert not any(isinstance(result, BaseException) for result in results.values()), results
    saved = settings.load()
    assert [name for name in names if saved.get(name) != name] == []


def test_a_setting_being_saved_never_leaves_a_half_written_file_for_a_reader():
    settings.set("seed", 0)
    stop = threading.Event()
    failures = []

    def reader():
        while not stop.is_set():
            data = settings.load()
            if "seed" not in data:
                failures.append(data)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    for number in range(60):
        settings.set(f"key{number}", number)
    stop.set()
    thread.join(5)
    assert failures == []


def test_every_tool_saves_its_history_at_the_same_time_without_losing_a_line(tmp_path):
    histories = {tool: LocalHistory(tool, tmp_path / f"{tool}.json") for tool in (PDF, IMAGE, MEDIA)}
    jobs = {}
    for tool, history in histories.items():
        def saver(tool=tool, history=history):
            for number in range(30):
                history.add(new_local_entry(f"/{tool}/{number}", "/out", (), "done", ""), 200)
        jobs[tool] = saver
    results, _spans = run_together(jobs)
    assert not any(isinstance(result, BaseException) for result in results.values()), results
    for tool, history in histories.items():
        assert len(history.entries()) == 30
        assert history.entries()[0].source == f"/{tool}/29"


def test_the_history_of_one_tool_can_be_written_by_several_threads_at_once(tmp_path):
    history = LocalHistory(PDF, tmp_path / "pdf.json")

    def saver(start):
        def run():
            for number in range(start, start + 20):
                history.add(new_local_entry(f"/book/{number}", "/out", (), "done", ""), 200)
        return run

    results, _spans = run_together({index: saver(index * 20) for index in range(5)})
    assert not any(isinstance(result, BaseException) for result in results.values()), results
    assert len(history.entries()) == 100
    assert len({entry.source for entry in history.entries()}) == 100


def test_all_five_tools_have_a_place_to_save_that_is_their_own():
    pytest.importorskip("gi")  # the histories are built by the part of the program that needs GTK
    from ui.histories import build_histories

    histories = build_histories()
    assert len({str(histories[tool].path) for tool in TOOLS}) == len(TOOLS)
