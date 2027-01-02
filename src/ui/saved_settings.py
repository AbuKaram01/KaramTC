# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The saved choices of the user, read into domain objects.

Defines every settings.json key the UI uses, so that no key is spelled twice, and is the one place that turns the
saved OCR choices of a tool into engine settings. The PDF and the Image tool each have their own OCR choices; a tool
that never made one uses the choice saved before the tools had settings of their own (see ``ocr_get``).
"""

from __future__ import annotations

import settings as app_settings
from core.media import DEVICE_AUTO, DEVICES, MODEL_SOURCES, SOURCE_CUSTOM, SOURCE_MANAGED, EngineSettings
from core.media import model_store
from core.media.hardware import default_cpu_threads
from core.media.model_location import ModelStatus, model_status
from history_store import DEFAULT_HISTORY_LIMIT, clamp_limit
from providers import tessdata_manager
from providers.engine_settings import EDGES_VARIABLE, SYSTEM_LANG_SOURCE, OcrEngineSettings
from providers.ocr_types import DEFAULT_OEM, DEFAULT_PSM, TESSERACT_TOGGLE_VARIABLES, OcrOptions
from providers.tesseract import DEFAULT_CPU_USAGE, threads_for_usage

# OCR choices. Each of the PDF and Image tools keeps them under its own name ("pdf_ocr_psm", "image_ocr_psm"); the
# names below are the part after the tool (see ``ocr_get``), and the names that earlier versions shared between both.
OCR_LANG_SOURCE = "ocr_lang_source"
OCR_CPU_USAGE = "ocr_cpu_usage"
OCR_OEM = "ocr_oem"
OCR_PSM = "ocr_psm"
OCR_PRESERVE_SPACES = "ocr_preserve_spaces"
OCR_CUSTOM_PARAMS = "ocr_custom_params"
OCR_EDGES_ENABLED = "ocr_edges_max_children_enabled"
OCR_EDGES_VALUE = "ocr_edges_max_children_value"
PDF_IMAGE_DPI = "pdf_image_dpi"
PDF_JPEG_QUALITY = "pdf_jpeg_quality"

# Remembered between sessions
LAST_OCR_LANG = "last_ocr_lang"
OCR_OUTPUT_FORMAT = "ocr_output_format"
PDF_PAGE_NUMBERS = "pdf_page_numbers"
PDF_ENHANCE_CONTRAST = "pdf_enhance_contrast"
PDF_IMAGE_MODE = "pdf_image_mode"
PDF_OUTPUT_DIR = "pdf_output_dir"

# Speech Settings and the Audio/Video tab
SPEECH_MODEL_SOURCE = "speech_model_source"
# Which downloadable model (core.media.model_store.MODELS).
SPEECH_MODEL_CHOICE = "speech_model_choice"
SPEECH_MODEL_DIR = "speech_model_dir"
SPEECH_DEVICE = "speech_device"
SPEECH_THREADS = "speech_cpu_threads"
SPEECH_RESUME = "speech_resume"
# An empty string means "detect the language".
MEDIA_LANGUAGE = "media_language"
MEDIA_OUTPUT_FORMAT = "media_output_format"
MEDIA_TEXT_LAYOUT = "media_text_layout"
MEDIA_TIMESTAMPS = "media_timestamps"
MEDIA_OUTPUT_DIR = "media_output_dir"

# The window and its tabs, remembered between sessions
# The normal (not maximized) size of the window.
WINDOW_WIDTH = "window_width"
WINDOW_HEIGHT = "window_height"
WINDOW_MAXIMIZED = "window_maximized"
LAST_TAB = "last_tab"

# Window sizes are (width, height) pairs.
WINDOW_DEFAULT_SIZE = (700, 620)
# The smallest the window can be made.
WINDOW_MIN_SIZE = (400, 540)
# Upper bound for a restored size, so that a damaged settings file cannot ask for an absurd window.
WINDOW_MAX_SIZE = (16384, 16384)

# Allowed (minimum, maximum) number of threads for speech recognition.
SPEECH_THREADS_RANGE = (1, 64)

EDGES_DEFAULT_VALUE = 40
# A Tesseract tuning value, normally 1-100; clamped so that a damaged setting cannot pass nonsense.
EDGES_VALUE_RANGE = (1, 1000)


def toggle_setting_key(variable: str) -> str:
    """Return the name of a Tesseract toggle variable as a setting (for example "ocr_chop_enable")."""
    return f"ocr_{variable}"


def ocr_get(tool: str, key: str, default):
    """Read an OCR choice of a tool (``PDF`` or ``IMAGE``).

    A tool keeps a choice under its own name (``pdf_ocr_psm``). A tool that never made that choice reads the one
    saved before the tools had settings of their own (``ocr_psm``), so nobody loses their settings to the split, and
    then the default.
    """
    own = f"{tool}_{key}"
    if own in app_settings.load():
        return app_settings.get(own, default)
    return app_settings.get(key, default)


def ocr_set(tool: str, key: str, value) -> None:
    """Save an OCR choice of a tool, under the name of that tool only."""
    app_settings.set(f"{tool}_{key}", value)


def valid_lang_source(tool: str) -> str:
    """Return the language-data source ("system" or a quality tier) of a tool, or "system" if the stored value is not one.

    The source is used to build folder names, so an arbitrary string from a damaged settings file must never get
    through.
    """
    source = ocr_get(tool, OCR_LANG_SOURCE, SYSTEM_LANG_SOURCE)
    valid_sources = (SYSTEM_LANG_SOURCE, *(tier for tier, _label in tessdata_manager.QUALITY_TIERS))
    return source if source in valid_sources else SYSTEM_LANG_SOURCE


def cpu_threads_setting(tool: str) -> int | None:
    """Return the thread limit for the "CPU usage" choice of a tool (None = leave Tesseract alone)."""
    return threads_for_usage(ocr_get(tool, OCR_CPU_USAGE, DEFAULT_CPU_USAGE))


def read_tess_extra_settings(tool: str) -> dict:
    """Return the named Tesseract toggles chosen for a tool.

    The result has the shape that OcrEngineSettings.extra_variables expects.
    """
    extra = {
        variable: ocr_get(tool, toggle_setting_key(variable), False)
        for variable in TESSERACT_TOGGLE_VARIABLES
    }
    if ocr_get(tool, OCR_EDGES_ENABLED, False):
        low, high = EDGES_VALUE_RANGE
        extra[EDGES_VARIABLE] = max(low, min(high, ocr_get(tool, OCR_EDGES_VALUE, EDGES_DEFAULT_VALUE)))
    return extra


def read_engine_settings(tool: str) -> OcrEngineSettings:
    """Return the OCR engine settings of a tool, built from its saved OCR choices."""
    return OcrEngineSettings(
        oem=ocr_get(tool, OCR_OEM, DEFAULT_OEM),
        psm=ocr_get(tool, OCR_PSM, DEFAULT_PSM),
        preserve_interword_spaces=ocr_get(tool, OCR_PRESERVE_SPACES, False),
        custom_params=ocr_get(tool, OCR_CUSTOM_PARAMS, ""),
        lang_source=valid_lang_source(tool),
        extra_variables=read_tess_extra_settings(tool),
    )


def build_ocr_options(tool: str, want_pdf: bool = False, want_confidence: bool = True) -> OcrOptions:
    """Return OcrOptions built from the saved OCR choices of a tool.

    Used by the Image tab, which has no per-job settings of its own (unlike the resumable jobs of the PDF tab).
    """
    return read_engine_settings(tool).to_ocr_options(
        want_pdf=want_pdf, want_confidence=want_confidence, threads=cpu_threads_setting(tool),
    )


def speech_model_source() -> str:
    """Return the saved speech-model source, or the managed download if the stored value is not a known one."""
    source = app_settings.get(SPEECH_MODEL_SOURCE, SOURCE_MANAGED)
    return source if source in MODEL_SOURCES else SOURCE_MANAGED


def speech_model_id() -> str:
    """Return the id of the saved downloadable model, or of the default (recommended) one.

    The default is used when the stored value is not in the catalog: a damaged settings file must never pick a model
    that does not exist.
    """
    choice = app_settings.get(SPEECH_MODEL_CHOICE, model_store.DEFAULT_MODEL_ID)
    known = any(choice == model.id for model in model_store.MODELS)
    return choice if known else model_store.DEFAULT_MODEL_ID


def speech_device() -> str:
    """Return the saved compute device for speech recognition, or automatic selection if the value is not known."""
    device = app_settings.get(SPEECH_DEVICE, DEVICE_AUTO)
    return device if device in DEVICES else DEVICE_AUTO


def speech_threads() -> int:
    """Return the saved thread count for speech recognition, kept within SPEECH_THREADS_RANGE."""
    low, high = SPEECH_THREADS_RANGE
    return max(low, min(high, app_settings.get(SPEECH_THREADS, default_cpu_threads())))


def read_speech_engine_settings() -> EngineSettings:
    """Return how the speech model is loaded, from the saved Speech Settings."""
    if speech_model_source() == SOURCE_CUSTOM:
        model_dir = app_settings.get(SPEECH_MODEL_DIR, "")
    else:
        model_dir = model_store.managed_model_dir(speech_model_id())
    return EngineSettings(model_dir, speech_device(), speech_threads())


def speech_model_status() -> ModelStatus:
    """Return whether the chosen speech model can be used right now, and a sentence saying why not."""
    return model_status(speech_model_source(), app_settings.get(SPEECH_MODEL_DIR, ""), speech_model_id())


def speech_resume_enabled() -> bool:
    """Return whether interrupted transcriptions continue where they stopped instead of starting over.

    On unless the user turned it off: after a power cut the transcription has to be able to go on from what it had.
    """
    return bool(app_settings.get(SPEECH_RESUME, True))


def window_size() -> tuple[int, int]:
    """Return the saved window size as ``(width, height)``, kept within what a window can sensibly be."""
    width, height = (
        max(low, min(high, app_settings.get(key, default)))
        for key, default, low, high in (
            (WINDOW_WIDTH, WINDOW_DEFAULT_SIZE[0], WINDOW_MIN_SIZE[0], WINDOW_MAX_SIZE[0]),
            (WINDOW_HEIGHT, WINDOW_DEFAULT_SIZE[1], WINDOW_MIN_SIZE[1], WINDOW_MAX_SIZE[1]),
        )
    )
    return width, height


def window_maximized() -> bool:
    """Return whether the window was maximized the last time its state was saved."""
    return bool(app_settings.get(WINDOW_MAXIMIZED, False))


def notify_key(tool: str) -> str:
    """The setting that says whether a tool tells the user that a job ended."""
    return f"{tool}_notify_when_done"


def notify_when_done(tool: str) -> bool:
    """Whether the tool tells the user that a job ended (on unless the user turned it off)."""
    return bool(app_settings.get(notify_key(tool), True))


def history_enabled_key(tool: str) -> str:
    """The setting that says whether a tool keeps a history."""
    return f"{tool}_history_enabled"


def history_limit_key(tool: str) -> str:
    """The setting that says how many jobs the history of a tool keeps."""
    return f"{tool}_history_limit"


def history_enabled(tool: str) -> bool:
    """Whether the tool keeps a history of the jobs that ended (on unless the user turned it off)."""
    return bool(app_settings.get(history_enabled_key(tool), True))


def history_keep(tool: str) -> int:
    """How many jobs the history of the tool keeps: the saved limit, kept within the allowed range."""
    return clamp_limit(app_settings.get(history_limit_key(tool), DEFAULT_HISTORY_LIMIT))
