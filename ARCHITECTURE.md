# Architecture

Textrium is a GTK 4 desktop application with five tabs. Each tab is a
standalone tool with its own purpose and workflow, and the tabs do not
import one another. Each tab drives a GUI-free engine; the interface only
starts jobs, shows progress and stops them.

## Layers

```mermaid
flowchart TD
    UI["ui/ — window, PDF / Image / Audio-Video tabs, dialogs"] --> CORE["core/ — book (PDF), media (speech)"]
    UI --> WEB["web/ — Articles and Telegram"]
    UI --> PROV["providers/ — OCR (Tesseract)"]
    CORE --> PROV
```

`core/`, `providers/` and the engines in `web/core` and `web/telegram`
import no GTK, so they run in tests and scripts. `config.py`, `settings.py`,
`tools.py`, `history_store.py`, `atomic_file.py` and `pending.py` sit under every layer. `web/` is self-contained: its own
engine, archiver and front-end (`web/gui`); `ui/` only mounts its tabs.

## Layout

```
src/
├── main.py          Entry point: Windows runtime set-up, libadwaita check
├── config.py        Constants, application id, per-user folders
├── settings.py      settings.json: atomic writes, read-through
├── tools.py         The five tools (pdf, image, media, articles, telegram) and their labels
├── history_store.py One JSON history file per tool: atomic writes, newest first
├── atomic_file.py   Write a file whole or not at all (temp file, fsync, replace)
├── pending.py       A note per tool of the job it is in the middle of (found again after a power cut)
├── winsupport.py    Windows start-up: VC++ runtime, GTK runtime, logging
├── ui/              Main window, PDF / Image / Audio-Video tabs, dialogs
├── core/
│   ├── book/        PDF → text and searchable PDF
│   └── media/       Audio and video → text and subtitles
├── providers/       OCR contract, registry, Tesseract implementation
└── web/
    ├── core/        Article engine
    ├── telegram/    Channel archiver
    └── gui/         GTK front-end of the Articles and Telegram tabs
```

| Module | Responsibility |
|--------|----------------|
| `core/book/extraction.py` | The hybrid PDF pipeline |
| `core/book/classification.py` | Per page: native text or OCR |
| `core/book/page_ocr.py` | OCR of one page; a page-level failure stays page-level |
| `core/book/assembly.py` | Final searchable PDF |
| `core/book/workdir.py`, `progress.py` | The `<book>_pages` folder; saved progress |
| `core/media/engine.py` | `WhisperEngine` interface over faster-whisper |
| `core/media/model_store.py` | Resumable, checksum-verified model downloads |
| `core/media/journal.py` | Segment journal for resuming a transcription |
| `core/media/segments.py` | Transcript output: text, SRT, WebVTT |
| `providers/ocr_types.py` | `OcrOptions` / `OcrResult`: the engine-independent contract |
| `providers/registry.py` | Finds an OCR provider by id and runs it |
| `providers/tesseract/` | Process runner, program lookup, options, language lists |
| `providers/tessdata_manager.py` | In-app language-data downloads |
| `core/pdf_backend.py` | The one place PyMuPDF is imported |
| `web/core/` | `scraper`, `fetching`, `extractor`, `storage`, `history`, `browser` |
| `web/telegram/` | `archiver`, `auth`, `client`, `credentials`, `state`, `channels`, `batch`, `runner` |

## PDF pipeline

```
Start / resume   continue an interrupted job, or start a clean one
Stage 0          classify each page: text (native) or image (scanned / garbled)
Stage 1          convert image pages to compressed JPEGs, one at a time
Stage 2          text pages → PyMuPDF · image pages → OCR
Finalize         assemble the searchable PDF, if requested
```

*Image mode* `on` treats every page as an image; `off` classifies only to
count weak pages and then trusts native text everywhere.

## Audio/Video pipeline

```
Check → Resume → Load model → Transcribe → Save
```

Each segment is appended to the journal the moment it is decoded. The
journal is used only when resuming is requested and only if the media
file (size and modification time), model and language still match. The
transcript is written atomically and the journal then discarded.

## Articles and Telegram

```
Articles    links → fetchers in order → extractor → Markdown storage
                    1. plain HTTP, wrapped by robots.txt and pacing
                    2. headless Chromium (Playwright), last resort

Telegram    runner thread (asyncio) → batch → archiver
                    one channel after another · state saved per channel
```

The scraper yields `ScrapeEvent` objects and prints nothing. Channels run
sequentially because Telegram rate-limits an account, and a failing
channel never stops the next. Per-channel state records how far text and
files each got and what filter they were run with, so a later run can
continue, or restart only the part whose settings changed.

## Design decisions

* **Engines are GUI-free.** Progress leaves them through callbacks and
  events, and Stop arrives as a cancel event checked at safe points.
* **Optional libraries stay optional.** faster-whisper, trafilatura,
  Playwright and Telethon load only when used. The app starts without
  them, and the affected tab explains what to install.
* **Resume without trust.** A saved record that no longer matches its
  input is discarded, never half-used. A resumed PDF job keeps the
  settings it started with.
* **Atomic writes.** `atomic_file.write_atomically`: a temporary file of the
  writer's own, forced onto the disk, then `os.replace`, then the folder is
  synced. Downloads use `.part` files that are synced before they get their
  real name. A damaged JSON file is set aside; one that the system refuses
  for a moment (Windows) is not damaged and is left alone or tried again.
* **Finished-job notifications.** A tool reports the end of a job through a
  callback (`on_finished`, or `Host.notify_finished` for the web tabs); the
  window's `JobNotifier` (`ui/notifications.py`) decides where to say it: nowhere
  when the user is looking at that tool, a message with a *Show* button when the
  window is in front on another tool, a desktop notification (a toast on
  Windows) when it is not. Every tool has its own notification id
  (`job-finished-<tool>`) so simultaneous jobs do not replace each other, a click
  runs `app.show-tool` with the tool name, and the notifications are withdrawn
  when the window comes back. A job the user stopped is not announced. The
  switch is `<tool>_notify_when_done` (PDF, Image, Audio/Video) or the web
  settings of Articles and Telegram; all default to on.
* **Power loss.** What each tool has finished is on the disk, and what it was
  in the middle of is offered again at the next start. PDF keeps a progress
  file and the text of every page; Audio/Video syncs every segment to its
  journal and goes on from it by default; Articles writes each article whole;
  Telegram syncs the text before the progress that says it was written, and
  each download before its name; Image keeps a result that was not saved.
  `pending.py` holds one note per tool while a job runs and removes it when
  the job ends in any way the program saw. A note found at start means a cut,
  a crash or "Quit anyway": the window asks each tool to put back what it
  can (`restore_interrupted`) and shows one message.
* **One provider contract.** The UI builds `OcrOptions` from the saved OCR
  choices of a tool (`pdf_ocr_*`, `image_ocr_*`; a tool that never chose
  reads the older shared `ocr_*` name), so another OCR engine needs no UI
  change. The language data on disk is the only thing the two tools share.
* **Threads.** Blocking work runs on worker threads and returns to the
  GTK main thread through `run_on_main_thread`.
* **All five tools at once.** Each tool runs its job on a thread of its own
  (Telegram on a private asyncio loop) and shares nothing mutable with the
  others: every Tesseract run gets its own temporary folder and its own
  `tessdata` argument, each tool has its own settings keys and history file,
  and the few files they all write (`settings.json`) are written under a
  lock, through a temporary file of their own. Only the language data on
  disk is shared, so its manager stays closed while an OCR job runs. The
  quit prompt lists every job that is running.
* **Windows.** `winsupport` runs before GTK is imported. `ascii_paths`
  keeps non-ASCII paths away from `tesseract.exe`.

## Persistence

Locations follow XDG on Linux and `%APPDATA%` / `%LOCALAPPDATA%` on
Windows, below a folder named after the application id.
`XDG_CONFIG_HOME` and `XDG_DATA_HOME` override both.

| Item | Folder | Content |
|------|--------|---------|
| `settings.json` | config | Preferences |
| `telegram.json` | config | Telegram API credentials |
| `history/<tool>.json` | data | One history per tool: `pdf`, `image`, `media`, `articles`, `telegram` (the old `history.json` is split between Articles and Telegram on first start) |
| `telegram/` | data | Session and per-channel state |
| `telegram_channels.json` | data | The channel list |
| `transcripts/` | data | Transcription journals |
| `pending/` | data | The note of each job in progress, and the Image result not saved yet |
| `tessdata/<tier>/` | data | OCR language data |
| speech models | data, or a folder you choose | Whisper models |
| `browsers/` | install folder, else data | Downloaded Chromium |

## Packaging

| Target | How |
|--------|-----|
| `.deb`, `.rpm` | `packaging/build.sh`. PyMuPDF, Pillow and PyGObject come from the distribution; `setup-venv` creates `/opt/textrium/venv` for the rest |
| Arch | `packaging/arch/PKGBUILD`, built by `build-arch.sh`. Same setup script; a pacman hook refreshes the environment |
| Windows | `packaging/build-windows.ps1` compiles an Inno Setup installer carrying GTK 4, Tesseract, the Python installer, a wheelhouse and the VC++ runtime, then runs `scripts/install-windows.ps1` |

Each Linux format has a `textrium` (CPU) and a `textrium-cuda` variant. The
CUDA variant adds NVIDIA's cuBLAS and cuDNN to the environment, and the
launcher points `LD_LIBRARY_PATH` at them.

## Testing and CI

The `tests/` suite runs with pytest; GUI tests run under Xvfb on Linux.

* **Every push and pull request:** `linux`, `windows-core`, `windows-gtk`,
  `installer`, and `linux-packages`, which builds and installs the
  packages in containers for Ubuntu, Debian and Fedora.
* **Manual:** `windows-installer-run`, `windows-full-install`.
