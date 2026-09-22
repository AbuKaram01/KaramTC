# Third-Party Notices

Textrium is licensed under AGPL-3.0-or-later ([LICENSE](../LICENSE)).
It builds on the components below. Each license text in this folder is
the upstream file, unmodified.

- **Linux packages** take PyMuPDF, Pillow and PyGObject from the
  distribution and download the other Python libraries at install time.
- **The Windows installer** bundles the Python libraries, GTK 4, Tesseract
  and the Visual C++ runtime.
- **Models, OCR language data and Chromium** are downloaded by the
  application on demand and are not distributed with it.

## Direct dependencies

| Component | Version | License | Text | Role |
|-----------|---------|---------|------|------|
| PyMuPDF | 1.28.2 | AGPL-3.0 | [pymupdf.txt](pymupdf.txt) | PDF reading and writing |
| Pillow | 12.3.0 | MIT-CMU | [pillow.txt](pillow.txt) | Image loading |
| faster-whisper | 1.2.1 | MIT | [faster-whisper.txt](faster-whisper.txt) | Speech recognition |
| PyAV (`av`) | 18.1.1 | BSD-3-Clause | [av.txt](av.txt) | Audio decoding |
| trafilatura | 2.4.0 | Apache-2.0 | [trafilatura.txt](trafilatura.txt) | Article text extraction |
| httpx | 0.29.0 | BSD-3-Clause | [httpx.txt](httpx.txt) | Page fetching |
| Playwright | 1.66.1 | Apache-2.0 | [playwright.txt](playwright.txt) | Browser automation |
| Telethon | 1.46.0 | MIT | [telethon.txt](telethon.txt) | Telegram client |
| PyGObject | — | LGPL-2.1-or-later | [pygobject.txt](pygobject.txt) | GTK bindings |

## Transitive dependencies

| Component | Version | License | Text |
|-----------|---------|---------|------|
| CTranslate2 | 4.9.5 | MIT | [ctranslate2.txt](ctranslate2.txt) |
| ONNX Runtime | 1.32.0 | MIT | [onnxruntime.txt](onnxruntime.txt) |
| tokenizers | 0.23.3 | Apache-2.0 | [tokenizers.txt](tokenizers.txt) |
| huggingface_hub | 2.8.0 | Apache-2.0 | [huggingface-hub.txt](huggingface-hub.txt) |
| hf-xet | 1.8.2 | Apache-2.0 | [hf-xet.txt](hf-xet.txt) |
| PyYAML | 6.0.5 | MIT | [pyyaml.txt](pyyaml.txt) |
| NumPy | 2.5.5 | BSD-3-Clause and others | [numpy.txt](numpy.txt) |
| protobuf | 7.37.1 | BSD-3-Clause | [protobuf.txt](protobuf.txt) |
| FlatBuffers | 26.12.11 | Apache-2.0 | [flatbuffers.txt](flatbuffers.txt) |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | [Apache](packaging-Apache-2.0.txt), [BSD](packaging-BSD-2-Clause.txt) |
| tqdm | 4.70.2 | MPL-2.0 AND MIT | [tqdm.txt](tqdm.txt) |
| typing_extensions | 4.16.0 | PSF-2.0 | [typing-extensions.txt](typing-extensions.txt) |
| fsspec | 2026.9.0 | BSD-3-Clause | [fsspec.txt](fsspec.txt) |
| filelock | 4.7.0 | MIT | [filelock.txt](filelock.txt) |
| click | 8.5.1 | BSD-3-Clause | [click.txt](click.txt) |
| httpx2 | 2.18.2 | BSD-3-Clause | [httpx2.txt](httpx2.txt) |
| httpcore2 | 2.18.2 | BSD-3-Clause | [httpcore2.txt](httpcore2.txt) |
| httpcore | 1.0.9 | BSD-3-Clause | [httpcore.txt](httpcore.txt) |
| h11 | 0.16.0 | MIT | [h11.txt](h11.txt) |
| idna | 3.22 | BSD-3-Clause | [idna.txt](idna.txt) |
| anyio | 4.16.0 | MIT | [anyio.txt](anyio.txt) |
| truststore | 0.10.5 | MIT | [truststore.txt](truststore.txt) |
| urllib3 | 2.8.1 | MIT | [urllib3.txt](urllib3.txt) |
| charset-normalizer | 3.5.3 | MIT | [charset-normalizer.txt](charset-normalizer.txt) |
| courlan | 1.5.0 | Apache-2.0 | [courlan.txt](courlan.txt) |
| htmldate | 1.11.0 | Apache-2.0 | [htmldate.txt](htmldate.txt) |
| dateparser | 1.5.1 | BSD-3-Clause | [dateparser.txt](dateparser.txt) |
| lxml | 6.2.1 | BSD-3-Clause | [lxml.txt](lxml.txt), [bundled libraries](lxml-bundled-libraries.txt) |
| python-dateutil | 4.0.0 | BSD-3-Clause and Apache-2.0 | [python-dateutil.txt](python-dateutil.txt) |
| pytz | 2026.6 | MIT | [pytz.txt](pytz.txt) |
| regex | 2026.12.23 | Apache-2.0 AND CNRI-Python | [regex.txt](regex.txt) |
| tzlocal | 5.4.5 | MIT | [tzlocal.txt](tzlocal.txt) |
| tzdata | 2026.6 | Apache-2.0 | [tzdata.txt](tzdata.txt), [Apache](tzdata-Apache-2.0.txt) |
| certifi | 2026.11.20 | MPL-2.0 | [certifi.txt](certifi.txt) |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | [MIT](greenlet.txt), [PSF](greenlet-PSF.txt) |
| pyaes | 1.6.1 | MIT | [pyaes.txt](pyaes.txt) |
| rsa | 4.9.1 | Apache-2.0 | [rsa.txt](rsa.txt) |
| pyasn1 | 0.6.5 | BSD-2-Clause | [pyasn1.txt](pyasn1.txt) |

Versions are those resolved on 2026-12-25; `requirements.txt` sets bounds,
not pins.

## Native and system components

| Component | License | Text | Role |
|-----------|---------|------|------|
| MuPDF | AGPL-3.0 | [pymupdf.txt](pymupdf.txt) | Rendering engine, compiled into PyMuPDF |
| FFmpeg | LGPL-3.0-or-later | [ffmpeg-LGPL-3.0.txt](ffmpeg-LGPL-3.0.txt) | Bundled in the PyAV wheel |
| GTK 4 | LGPL-2.0-or-later | [gtk.txt](gtk.txt) | Interface toolkit |
| libadwaita | LGPL-2.1-or-later | [libadwaita.txt](libadwaita.txt) | Interface components |
| Tesseract OCR | Apache-2.0 | [tesseract.txt](tesseract.txt) | OCR engine |
| Python | PSF-2.0 | [python.txt](python.txt) | Interpreter |
| Chromium | BSD-3-Clause and others | [chromium.txt](chromium.txt) | Page rendering, downloaded on demand |
| Visual C++ Runtime | Microsoft redistributable terms | — | Windows installer only |
| NVIDIA cuBLAS, cuDNN | NVIDIA proprietary | — | `textrium-cuda` only; installed from PyPI, license inside each wheel |

GTK 4 and libadwaita come from the system on Linux and from a pinned
[gvsbuild](https://github.com/wingtk/gvsbuild) release on Windows. The
Windows installer carries a portable Tesseract 5.4.0 build from
UB Mannheim.

## Models and data (downloaded at runtime)

| Component | License | Source |
|-----------|---------|--------|
| Whisper large-v3, large-v3-turbo | MIT ([whisper.txt](whisper.txt)) | `Systran/faster-whisper-large-v3`, `mobiuslabsgmbh/faster-whisper-large-v3-turbo` |
| Tesseract language data | Apache-2.0 ([tesseract.txt](tesseract.txt)) | `tesseract-ocr/tessdata`, `tessdata_fast`, `tessdata_best` |

## Notes

- Textrium and PyMuPDF are both AGPL-3.0; PyMuPDF's commercial license is
  not used.
- Binary wheels can carry further native libraries. ONNX Runtime and
  Playwright ship their own third-party notices inside the wheel; Pillow's
  license file includes the notices of its bundled libraries.
- Development tools (pytest) are not distributed and are not listed.
