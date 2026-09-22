# Security Policy

## Supported versions

| Version | Supported |
|---------|-----------|
| 0.1.x   | ✅ |

Only the latest release receives fixes.

## Reporting a vulnerability

Do not open a public issue.

1. Use **Security → Report a vulnerability** on the
   [repository](https://github.com/AbuKaram01/Textrium/security/advisories/new), or
2. email **abukaram01@proton.me**.

Include the version, operating system, reproduction steps and impact.

| Step | Target |
|------|--------|
| Acknowledgement | 7 days |
| Assessment and plan | 14 days |
| Coordinated disclosure | 90 days, sooner once a fix ships |

## Scope

**In scope:** the application (`src/`), the install and packaging scripts
(`scripts/`, `packaging/`) and the CI workflow.

**Out of scope:**

* Flaws in third-party components. Report them upstream (see
  [Notice/](Notice/)).
* The behavior of the websites and Telegram channels you choose to save.
* Attacks that need an already-compromised account or machine.

## Security model

* **Local processing.** OCR and speech recognition run on the machine.
  Network code exists only for model and OCR-data downloads, the Articles
  tab, the Telegram tab and the Chromium download. There is no telemetry
  and no update check.
* **Verified models.** Each speech-model file is checked against the size
  and SHA-256 the repository reports, so a truncated or corrupt model is
  never used. Downloads resume from a `.part` file and are renamed only
  once complete.
* **Telegram secrets.** The API credentials and the session file are
  owner-only on Linux (`0600`), are never sent anywhere but Telegram, and
  the session is deleted on **Sign Out**.
* **Responsible fetching.** Only `http` and `https` links are accepted.
  `robots.txt` is honored and requests are paced.
* **Safe file names.** Article names are reduced to letters, digits and
  dashes plus a URL hash, and the site folder is the host name. Telegram
  attachment names are sanitized against path separators, `..` and
  characters Windows refuses.
* **Atomic writes.** Settings, history, progress and downloads are written
  to a temporary file and renamed. A damaged history file is set aside
  instead of overwritten.
* **Contained working folders.** The `<book>_pages` folder may already
  belong to the user, so only files the application itself created are
  ever touched.
* **No shell strings.** External programs are started with argument
  lists, never through a shell command line. Tesseract has a time limit
  and is killed on Stop.
* **Browser sandbox.** Chromium is launched headless with its default
  sandbox enabled.
* **Per-user Windows install.** No administrator rights. The Tesseract
  download is pinned to a SHA-256; the GTK runtime is checked against the
  digest GitHub publishes for the release.
* **Dependency hygiene.** Dependabot updates the GitHub Actions weekly.

## Known limitations

* OCR language data is fetched over HTTPS from `main` branches with only a
  minimum-size check. Integrity relies on TLS and GitHub.
* Model checksums come from the same hosting service as the files, so
  they catch corruption, not a compromised repository.
* The Telegram session grants full account access. It is protected by
  file permissions only, not encrypted.
* Links are fetched as given, including `localhost` and private-network
  addresses. Only add links you trust.
* Web pages are untrusted input, parsed by lxml and, for JavaScript pages,
  run in Chromium. Keep Chromium and the Python libraries up to date.
* Linux packages run `pip install` as root at install time, with
  dependencies bounded by `requirements.txt` rather than pinned.
* Untrusted PDFs, images and media are decoded by native libraries
  (MuPDF, Pillow, FFmpeg via PyAV, Tesseract).

## Disclosure

Reporters are credited in the release notes unless they ask otherwise.
Good-faith research that follows this policy is welcome.
