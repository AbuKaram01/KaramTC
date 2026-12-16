<h1 align="center">KaramTC</h1>
<p align="center"><em>Karam Text Copier — copy text out of images, PDFs and recordings, and save web articles and Telegram channels, on your own computer</em></p>

KaramTC has five tabs: **PDF**, **Image**, **Audio/Video**, **Articles** and **Telegram**.

**Image tab:** give it a JPEG, PNG, or WebP image and get the text back —
edit it, copy it, save it as a `.txt` file, or save it as a searchable PDF
(the original image with an invisible, selectable text layer positioned
exactly over it).

**PDF tab:** point it at a PDF and it extracts every page's text. Pages
with real selectable text are read directly (instant, perfect accuracy);
pages that are actually scanned images are converted and run through
Tesseract OCR — all in one pass. Output as a plain `.txt` file, a single
searchable PDF, or both. Extraction can be stopped and resumed later
without starting over, which matters for large scanned books.

**Audio/Video tab:** turn a recording into a text file or into subtitles (SRT or
WebVTT), with a speech model that runs on your computer. The model is
downloaded from the app, in Speech Settings.

**Articles tab:** give it the links of web articles, one by one, and it saves
each article as a Markdown file. One link is one article: KaramTC does not
search a site for articles, it saves exactly the links you add. Pages that only
show their content after JavaScript runs are read with a real browser (Chromium,
driven by Playwright), which you download once, in **Articles and Telegram
Settings**. KaramTC follows `robots.txt` and pauses between requests (both can be
changed there). The articles are saved as `<folder>/<site>/<title>-<hash>.md`
(default folder `Documents/Articles`); running again skips what is already
saved, so an interrupted run can simply be started again.

**Telegram tab:** sign in to your Telegram account once, add the channels you
want, and KaramTC saves each channel's messages into a text file and its photos
and files into a folder (default `Documents/Telegram`). Every channel has
settings of its own: what to save (text, files, or both), the time period, the
types of files, words to look for, and whether to continue from where it
stopped. To sign in you need an API ID and hash, which Telegram gives every user
for free at <https://my.telegram.org> (*API development tools*); type them in
**Articles and Telegram Settings**. They, and the session that keeps you signed
in, stay on this computer; **Sign Out** removes the session.

Every channel and article job that ends is recorded in **Articles and Telegram
History** (main menu), where a job can be run again with the same settings.

**OCR Settings** (gear icon next to the language picker, shared by the PDF and
Image tabs): engine mode and page segmentation mode, custom Tesseract
parameters, and — no `sudo` needed — download Tesseract language data
directly in-app at one of three quality tiers (fast / standard / best),
independent from whatever your system package manager has installed.

Everything runs locally via [Tesseract](https://github.com/tesseract-ocr/tesseract)
and [PyMuPDF](https://github.com/pymupdf/PyMuPDF). No paid API. The PDF, Image
and Audio/Video tabs work fully offline once their languages and speech model
are downloaded; the internet is used for those downloads, and by the Articles
and Telegram tabs, which only talk to the sites and channels you name.

It runs on Linux and on Windows 10/11.

## License

AGPL-3.0-or-later — see [LICENSE](LICENSE).
