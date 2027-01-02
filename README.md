# Textrium

*Independent Tools. One Desktop App.*

Textrium brings a collection of specialized, independent text utilities
together in one desktop application. Each tab is a tool of its own, with
its own purpose and workflow: copying text out of images, PDFs and
recordings, and saving web articles and Telegram channels. Everything runs
on your computer.

## Why Textrium?

* **Independent tools:** Each tab is a standalone tool with its own
  purpose and workflow, so you set up only the ones you use.
* **Local by default:** OCR and speech recognition run on your machine,
  with no cloud service or paid API. The internet is used only for
  downloads and for the Articles and Telegram tabs, which contact only the
  sites and channels you name.
* **Hybrid PDF extraction:** Pages with a real text layer are read
  directly, instantly and exactly. Only scanned pages go through OCR.
* **Tells you when a job is done:** Every tool can notify you when it finishes,
  with a switch of its own in its settings. Jobs of other tools are shown in the
  window; with Textrium in the background you get a desktop notification, and a
  click on it opens that tool.
* **Safe against power loss:** Finished work is forced onto the disk as it is
  made, and what a power cut interrupted is offered again at the next start.
* **Resumable:** A stopped PDF, transcription or archive continues where
  it left off. Safe for large scanned books.
* **Polite to websites:** `robots.txt` is honored and requests are paced.
  Both can be changed in settings.
* **Private:** Telegram credentials and the session stay on this
  computer, readable only by you.

## What it does

| Tab | Input | Output |
|-----|-------|--------|
| **PDF** | A PDF | Text from every page, as `.txt`, a searchable PDF, or both |
| **Image** | JPEG, PNG, WebP | Editable text; copy, `.txt`, or a searchable PDF |
| **Audio/Video** | A recording | A transcript or subtitles (`.txt`, `.srt`, `.vtt`) |
| **Articles** | Web links | One Markdown file per article |
| **Telegram** | Channels you add | Messages as text, photos and files in a folder |

A searchable PDF keeps the original page and adds an invisible, selectable
text layer exactly over it.

**Articles:** One link is one article; Textrium saves exactly the links you
add and never crawls a site. Files go to
`<folder>/<site>/<title>-<hash>.md` (default `Documents/Articles`), and a
re-run skips what is already saved. Pages that only show their content
after JavaScript runs are read with Chromium, which you download once in
*Articles Settings*.

**Telegram:** Sign in once, add channels, and each one gets settings of
its own: what to save (text, files or both), the time period, file types,
words to look for, and whether to continue where it stopped. Output goes
to `Documents/Telegram`. Signing in needs an API ID and hash, which
Telegram gives every user free at <https://my.telegram.org>. **Sign Out**
removes the session.

Every tool has its own history, opened from the menu (*PDF History*, *Image
History*, *Audio/Video History*, *Articles History*, *Telegram History*). A
finished job can be opened again from it, and an article or channel job can be
run again with the same settings.

Every tool has its own settings too, in the same menu (*PDF Settings*, *Image
Settings*, *Audio/Video Settings*, *Articles Settings*, *Telegram Settings*;
`Ctrl+,` opens those of the tab you are on). Each one also decides whether
that tool keeps a history and how many jobs it keeps.

**PDF Settings** and **Image Settings** hold the OCR choices of each of the two
tools: engine mode, page segmentation mode, custom Tesseract parameters, CPU
usage and the language source, so the two tabs can be tuned apart. The
language data itself is downloaded once, in three quality tiers (`fast`,
`standard`, `best`), with no `sudo` and independent of the system packages,
and is shared by both.

## Speech models

Downloaded from inside the app, with resume, and verified against the
size and SHA-256 the repository reports.

| Model | Size |
|-------|------|
| Whisper large-v3 turbo (recommended) | ≈ 1.6 GB |
| Whisper large-v3 | ≈ 3.1 GB |

## Installation

### Pre-built packages (recommended)

Download the latest release for your system from the
[Releases](https://github.com/AbuKaram01/Textrium/releases) page.

**Debian / Ubuntu**
```sh
sudo apt install ./textrium_0.1.0_amd64.deb
```

**Fedora / RHEL**
```sh
sudo dnf install ./textrium-0.1.0-1.x86_64.rpm
```

**Arch Linux**
```sh
packaging/build-arch.sh && sudo pacman -U packaging/dist/textrium-0.1.0-1-x86_64.pkg.tar.*
```

**Windows 10 / 11 (64-bit)**

Run `textrium-0.1.0-windows-setup.exe`. It installs per user and needs no
administrator rights.

> **Note:** Linux packages take PyMuPDF, Pillow and PyGObject from your
> distribution. The remaining Python libraries are installed from PyPI
> into a private environment, `/opt/textrium/venv`, which needs internet
> access once. If that fails the install still succeeds, the affected
> tabs say what is missing, and `sudo /usr/lib/textrium/setup-venv`
> finishes the job.

For NVIDIA GPUs, install the `textrium-cuda` variant of the same package.

### Install from source

```sh
git clone https://github.com/AbuKaram01/Textrium.git
cd Textrium
./scripts/install-debian.sh          # Debian / Ubuntu
./scripts/install-arch.sh            # Arch and derivatives
```

```powershell
scripts\install-windows.ps1          # Windows
```

Requires Python 3.10+, GTK 4 and libadwaita 1.5+ (Linux).

## Usage

Start **Textrium** from the application menu, choose a tab, and follow the
welcome guide on first launch. Language data and the speech model are
downloaded from *OCR Settings* and *Speech Settings*.

## Documentation

* [ARCHITECTURE.md](ARCHITECTURE.md): how the code is organised
* [SECURITY.md](SECURITY.md): security model and reporting
* [Notice/](Notice/): licenses of third-party components

## Built on

[Tesseract](https://github.com/tesseract-ocr/tesseract) ·
[PyMuPDF](https://github.com/pymupdf/PyMuPDF) ·
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) ·
[trafilatura](https://github.com/adbar/trafilatura) ·
[Playwright](https://playwright.dev/python/) ·
[Telethon](https://github.com/LonamiWebs/Telethon) ·
[GTK 4](https://gtk.org) · [libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/)

## License

AGPL-3.0-or-later — see [LICENSE](LICENSE).
