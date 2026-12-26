# Project Context & Agent Directives: Le-Francais.ru

This document serves as the primary system context for **Antigravity CLI (`agy`)** and other autonomous developer agents working in the `le-francais` repository. Read this file completely before inspecting files or making changes.

---

## 1. Core Metadata & Production Architecture

* **Project**: Le-Francais.ru (Educational French language learning and certification platform).
* **Production Hosting**: Render.com (`render.yaml`, `Dockerfile`).
* **Production Git Branch**: **`render`** (⚠️ **CRITICAL:** The primary production branch is **`render`**, NOT `master` or `main`. All feature branches, diffs, and production pull requests must be based on and targeted to `render`).
* **Default Encoding**: UTF-8.

---

## 2. Technology Stack & Exact Version Matrix

| Layer | Technology | Exact Version | Notes / Constraints |
|---|---|---|---|
| **Language** | Python | **3.7.16** | **Strict version floor & ceiling.** Python 3.8+ breaks Django 1.11 / Wagtail 2.1 (`collections.abc` changes, C-extension build failures). All code must use Python 3.7 compatible syntax (no `:=` walrus, no `match/case`). |
| **Web Framework** | Django | **1.11.29** | Legacy LTS release (`django >= 1.11.29, < 2.0.0`). |
| **CMS** | Wagtail | **2.1** | Uses `wagtail.core`, `wagtail.admin`. Requires rich-text patch `bin/wagtail_nbsp.patch` applied via `pypatch`. |
| **Primary Database** | PostgreSQL | **16.x** | Database engine: `django.db.backends.postgresql_psycopg2`. Adapter: `psycopg2-binary==2.8.6`. Port: **5433** in local dev. Local cluster uses `-A trust` authentication on `127.0.0.1` to eliminate `scram-sha-256` password negotiation issues with older `psycopg2`. |
| **Secondary Database** | PostgreSQL (`courses`) | **16.x** | Secondary database routing via `COURSES_DATABASE_URL` (`DATABASES['courses']`). |
| **Runtime Manager** | Micromamba | **2.9.x** | Portable conda runner (`tools\bin\micromamba.exe`). Keeps all caches isolated to `tools\mamba_root` via `MAMBA_ROOT_PREFIX`. |
| **Frontend Assets** | Vanilla CSS / JS | Pre-compiled | Compiled static assets are tracked in Git in `static_compiled/`. **No Node.js or Gulp installation is needed for backend Python/template development.** |
| **Forum Post Editor** | TipTap 3 (ProseMirror) + markdown-it | `forum_editor_src/package.json` | Source in `forum_editor_src/` (ES modules, esbuild, Vitest; Node ≥ 20 — only needed when changing the editor). Built bundle `home/static/js/forum-editor.js` (+ `.map`) is committed. Legacy jQuery editor kept as `home/static/js/forum-editor-legacy.js` behind `FORUM_EDITOR_LEGACY`. See **`forum_editor_src/README.md`**. |
| **GeoIP Location** | MaxMind GeoIP2 | `geoip2==3.0.0` | Uses databases `geoip/GeoLite2-City.mmdb` and `geoip/GeoLite2-Country.mmdb`. `le_francais.middleware.GeoIpSessionMiddleware` runs on every request. |
| **Payment Gateway** | Tinkoff Merchant | Custom app | Located in `tinkoff_merchant/`. Requires combined Russian root CA certificates bundle `tinkoff_merchant/certs/combined_ca.pem`. |
| **Audio & TTS** | FFmpeg & Yandex / AWS | Custom apps | `ffmpeg/ffmpeg.exe` appended to PATH by `yandex_speechkit/models.py`. Polly integration in `polly/`. |

---

## 3. Directory Structure & App Responsibilities

```text
le-francais/
├── le_francais/                   # Core Django project configuration
│   ├── settings/
│   │   ├── base.py                # Base project settings, installed apps, middleware, DB definitions
│   │   ├── dev.py                 # Local development settings (DEBUG=True, local caches)
│   │   ├── production.py          # Render production settings
│   │   └── local.py               # Machine-specific developer overrides (gitignored)
│   ├── middleware.py              # GeoIpSessionMiddleware, CourseMiddleware, UserSessionMiddleware
│   ├── urls.py                    # Root URL router
│   └── wsgi.py                    # WSGI entrypoint (gunicorn)
├── home/                          # Main Wagtail CMS models (HomePage, LessonPage, ArticlePage, Blocks)
├── custom_user/                   # Custom User model (custom_user.User), auth pipeline, user profiles
├── conjugation/                   # French verb conjugation engine, tables, formulas, verb search
├── le_francais_dictionary/        # Vocabulary database, flashcard packets, pronunciation audio
├── tinkoff_merchant/              # Tinkoff payment notifications, webhooks, receipts, CA certs
├── forum/ & forum_messages/       # PyBBM-based discussion forum and notifications
├── forum_editor_src/              # Forum post editor source (TipTap/ProseMirror, Markdown converter, tests) — see its README.md
├── mass_mailer/                   # Email newsletters and automated student reminder campaigns
├── yandex_speechkit/              # Text-to-speech audio generation via Yandex SpeechKit
├── polly/                         # Text-to-speech audio generation via AWS Polly
├── static_compiled/               # Pre-compiled CSS, JS, and webfonts (served by Whitenoise in dev)
├── geoip/                         # MaxMind GeoLite2-City and Country databases (gitignored)
├── ffmpeg/                        # Portable FFmpeg binary directory (gitignored)
├── tools/                         # Portable Windows development ecosystem (gitignored)
│   ├── bin/micromamba.exe         # Standalone package manager
│   ├── env/                       # Isolated Python 3.7.16 virtual environment
│   ├── pgsql/                     # Standalone PostgreSQL 16 portable binaries
│   ├── data/                      # Local PostgreSQL database cluster (port 5433)
│   ├── mamba_root/                # Isolated micromamba package caches
│   ├── backups/                   # .dir.tar.gz database archives (courses & le_francais)
│   ├── download_tools.ps1         # Downloads & extracts runtime tools
│   ├── encrypt_env.ps1            # AES-256 secrets encryptor
│   ├── decrypt_env.ps1            # AES-256 secrets decryptor (maps DATABASE_URL to 5433)
│   └── generate_certs.py          # Assembles tinkoff_merchant/certs/combined_ca.pem
├── environment.yml                # Locked Python 3.7.16 Conda specification
├── .env.dev.enc                   # AES-256 encrypted development secrets (password: le-francais-dev)
├── setup.bat                      # One-time automated setup wizard
├── start.bat                      # Daily launcher (starts Postgres 5433, starts Django, opens browser)
├── stop.bat                       # Clean database shutdown utility
└── README_WINDOWS_DEV.md          # 3-step assistant quickstart guide
```

---

## 4. How to Execute Commands (Agent Workflow)

### The Golden Rule of Execution
⚠️ **NEVER run `python` or `python.exe` directly.** Unactivated environments on Windows fail to resolve C-extension DLLs located in `tools\env\Library\bin` (causing `ImportError: DLL load failed` for `psycopg2`, `Pillow`, `cryptography`).

**Always run commands through Micromamba:**
```cmd
set MAMBA_ROOT_PREFIX=%~dp0tools\mamba_root
tools\bin\micromamba.exe run -p tools\env python <command>
```
*(In PowerShell: `$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"; tools\bin\micromamba.exe run -p tools\env python <command>`)*

### Common Commands

#### 1. Running Django Management Commands
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py check
tools\bin\micromamba.exe run -p tools\env python manage.py showmigrations
```

#### 2. Running Automated Tests
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
# Test a specific Django app:
tools\bin\micromamba.exe run -p tools\env python manage.py test home
tools\bin\micromamba.exe run -p tools\env python manage.py test custom_user
```

#### 3. Running Django Development Server
```powershell
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python manage.py runserver 127.0.0.1:8000
```

#### 4. Managing Local PostgreSQL (Port 5433)
```powershell
# Check if PostgreSQL is accepting connections:
tools\pgsql\bin\pg_isready.exe -h 127.0.0.1 -p 5433

# Start PostgreSQL manually:
tools\pgsql\bin\pg_ctl.exe -D tools\data -l tools\postgres.log -o "-p 5433" -w start

# Stop PostgreSQL cleanly:
tools\pgsql\bin\pg_ctl.exe -D tools\data -m fast stop

# Execute SQL query:
tools\pgsql\bin\psql.exe -h 127.0.0.1 -p 5433 -U postgres -d le_francais --pset=pager=off -c "SELECT COUNT(*) FROM auth_user;"
```

#### 5. Forum Post Editor (`forum_editor_src/`)
Full details: **`forum_editor_src/README.md`**.
```powershell
cd forum_editor_src
npm install      # once
npm test         # Vitest + jsdom: converter, commands, keys, upload, round-trip fixtures
npm run build    # writes ..\home\static\js\forum-editor.js and .map (commit both with the source change)
cd ..
# Server parity check (renders fixtures / sampled DB posts with the real forum Markdown parser):
$env:MAMBA_ROOT_PREFIX = "$pwd\tools\mamba_root"
tools\bin\micromamba.exe run -p tools\env python forum_editor_src/scripts/parity.py
tools\bin\micromamba.exe run -p tools\env python forum_editor_src/scripts/parity.py --db 500
```

---

## 5. Critical Code Conventions & Development Guardrails

1. **Python 3.7 Compatibility:**
   * No `walrus operator` (`:=`).
   * No positional-only parameters (`def func(a, /, b):`).
   * No standard library `importlib.metadata` (use `import importlib_metadata`).
   * No `match/case` statements.
   * Dictionary order cannot be relied upon in older serialization.

2. **Django 1.11 & Wagtail 2.1 Patterns:**
   * **Foreign Keys:** Always provide explicit `on_delete` parameters (`models.CASCADE`, `models.SET_NULL`, `models.PROTECT`).
   * **Wagtail Page Panels:** Wagtail 2.x panel definitions live in `wagtail.admin.edit_handlers` (`StreamFieldPanel`, `FieldPanel`, `MultiFieldPanel`).
   * **Reverse URLs:** Many apps use namespaces (e.g. `reverse('tinkoff:payment_result_page_success')`, `reverse('pybb:forum_topic_list')`).

3. **Database Baseline & Migrations:**
   * **Do NOT run `manage.py migrate` on clean installs.** The development databases are restored from verified PostgreSQL directory dumps in `tools\backups\` using `pg_restore.exe`.
   * Only create new migrations (`makemigrations <app_name>`) when modifying models as part of a task.

4. **Secrets & Environment:**
   * `.env` is loaded automatically by `settings/base.py` via `python-dotenv`.
   * In local development, `DATABASE_URL` must point to `postgres://postgres@127.0.0.1:5433/le_francais`.
   * Never commit `.env` or plaintext API secrets to Git.

5. **Source Control & Git Mandates:**
   * **Target branch is `render`.**
   * **Always commit your changes and docs.** Commit finished work without asking, on a feature branch, and don't leave uncommitted files behind. Specs, plans and other docs are committed too.
   * Push, open pull requests and merge only when the user asks.
   * Never use `git add .` or `git add -A`. Only stage the specific modified or created files.
   * **Always check the remote before starting work:** run `git fetch origin`, then check whether the current branch has already been merged into `render`. Use `gh pr list --head <current-branch> --state all` together with `git log --oneline origin/render..HEAD`; `git branch -r --merged origin/render` alone misses squash merges.
   * The branch counts as merged when its latest PR is merged and it has no open PR. Commits that are already in `render` don't count as new work. A branch with an open PR is still active, so keep working on it.
   * **Check open pull requests before starting work:** run `gh pr list --state open`, and `gh pr diff <number> --name-only` for any that look related. If an open PR changes the same files or holds changes your task depends on, tell the user before you start and agree whether to wait, build on that branch or go ahead separately.
   * **If the current branch is already merged, do not continue on it.** Start a new branch from the latest `render` (`git switch -c <new-branch> origin/render`). Uncommitted changes in the working tree carry over to the new branch.

6. **Forum Post Editor:**
   * Read **`forum_editor_src/README.md`** before changing the editor, the post form (`home/templates/pybb/post_form.html`) or forum Markdown rendering (`forum/markup_engines.py`).
   * Posts are stored as Markdown for Python-Markdown 2.6 + pymdown-extensions 5.0; the editor's parser/serializer mirror that renderer. After changing either side, run `npm test` and `scripts/parity.py`.
   * Never hand-edit `home/static/js/forum-editor.js`; change `forum_editor_src/src/`, run `npm run build`, commit source + bundle + `.map` together.
   * Do not add `?v=` query strings to `{% static %}` tags — `CompressedManifestStaticFilesStorage` hashes file names at `collectstatic`. Locally (`DEBUG`), hard-reload the page to pick up a rebuilt bundle.
   * Rollback to the legacy editor: env `FORUM_EDITOR_LEGACY=True` (also `true`/`1`/`yes`) or `?editor=legacy` on a page URL.

7. **Render Pull Request Previews:**
   * Render automatically creates a preview for **every** PR into `render`, drafts included.
   * If the PR doesn't need a preview (docs, tests, refactoring, anything not worth opening in a browser), put `[skip preview]` in the PR **title** when you create it: `gh pr create --base render --title "[skip preview] docs: ..."`. It has no effect in a commit message.
   * The tag can be added or removed later, and Render then deletes or creates the preview. Keep it in the title for as long as no preview is wanted.
   * Don't use `[skip render]` in place of `[skip preview]`: it can also skip the production deploy when the PR is merged.
   * Previews have no database of their own in this project, and migrations don't run on them (`bin/pre_deploy.py` skips previews). Treat a preview as connected to production data, and don't expect new migrations to be applied there.
   * Render deletes the preview when the PR is merged or closed.

8. **Documentation Location:**
   * `docs/superpowers/` is only for documents produced by the superpowers skills: designs in `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` and plans in `docs/superpowers/plans/YYYY-MM-DD-<topic>.md`.
   * All other documentation goes in `docs/` or next to the code it describes.
   * **This GitHub repository is public, so every pushed doc is published.** Keep server IPs, personal addresses (email, home, phone), secret file locations, and SSH or firewall configuration out of committed docs. Use placeholders such as `<server-ip>` instead. Check this before committing, because pushed content stays in the Git history even if it is deleted later.

9. **Trello:**
   * Both projects (`le-francais` and `courses-le-francais`) share one Trello board: [Courses Le-Francais - Backlog](https://trello.com/b/RssLdzXU/courses-le-francais-backlog).
   * **Before starting a task**, look for its card. Read the description, checklists and comments, and check "In Progress" for work that overlaps with yours. If there is no card, offer to create one.
   * **Card flow:** topic list (e.g. "Backend", "Studio, Editor & Content") → "In Progress" → "fixed (to be verified)" → "Done". Move a card to "In Progress" when you start and to "fixed (to be verified)" when the work is finished. A person moves it to "Done" after checking it.
   * **Keep the card current:** update the `**Статус:**` line and what is done and left, tick checklist items, and link the PR. Only write what has actually been done and checked.
   * Write cards in Russian, like the rest of the board. Never put secrets, passwords or tokens in them.

10. **Verb Trainer:**
   * The source is a separate private project, `verbs-trainer` (Vue 3, TypeScript). `le_francais_dictionary/static/verbs_trainer/` holds only its built files. Never edit them by hand.
   * To update them, run `npm test` and `npm run export -- <path to this repository>` in `verbs-trainer`, then commit the copied files here.
   * `dictionary/verbs_trainer.html` starts it in the lesson tab, in «Карточки с глаголами» and on the embed page.
   * It pauses when an `<audio>` or `<video>` in the page starts, but cannot notice `new Audio()`. Code that plays one on a lesson page must first send `verbs-trainer:pause` on `document`, as `voice()` in `home/static/js/le_francais.js` does.
   * Rollback to the old trainer: env `VERBS_TRAINER_LEGACY=True`.

---

## 6. Task Execution & Superpowers Directives

* **Always Use Superpowers Skills:** When starting any new task, always invoke and follow the relevant `superpowers` skills (e.g., `using-superpowers`, `brainstorming`, `writing-plans`, `systematic-debugging`, `test-driven-development`).
* **Never Jump Immediately to Implementation:** Never immediately jump into implementing code or modifying files after a user asks for something. Always take the necessary prerequisite steps first: explore user intent and requirements (`brainstorming`), establish an implementation plan (`writing-plans`), or diagnose root causes (`systematic-debugging`) before writing code.
* **Prefer Internal Tools for Reading & Searching:** Always prefer internal agent tools (`read_file`, codebase search tools, or IDE/MCP tools) to inspect, read, and search files. Do not use terminal shell commands (e.g. `Get-Content`, `cat`, `type`, `Select-String`, `grep`, `findstr`) or ad-hoc scripts to read or search codebase files.
* **Prefer Internal Tools for File Modifications:** Always prefer internal agent editing tools (`edit_file`, `write_file`, or IDE/MCP editing tools) to create and modify files. Never modify files through terminal commands or ad-hoc scripts (e.g. `Set-Content`, `Out-File`, shell redirects, `sed`, or one-off python file modifiers) unless it is a massive change that needs to cover multiple places simultaneously.

---

## 7. Lesson DOCX Transcripts & Sticky Materials Standards

1. **Editorial Word Comments (`arnaud-comment`):**
   * Non-timing comments in transcript `.docx` files (i.e. not timing codes like `ts_...`, `s_...`, `f_...`, `p_...`) are editorial annotations (e.g., Arnaud's corrections).
   * They must NOT be stripped or converted to empty comments in production files.
   * Wrap the commented text in:
     `<span class="arnaud-comment" data-container="body" data-content="<COMMENT_TEXT>" data-placement="top" data-toggle="popover"><TARGET_TEXT></span>`.

2. **DOCX `[HTML]` Invariants:**
   * **Single Paragraph**: Every `[HTML]...[/HTML]` block in Word MUST be contained within a **single Word paragraph** (`<w:p>`). All internal line breaks must be soft line breaks (`<w:br/>` / Shift+Enter), never hard paragraph breaks (`Enter`).
   * **Root Tag Placement**: The opening `[HTML]` (or hyperlink `[<a href="#anchor">HTML</a>]`) must be separated from the first HTML tag by a space, NOT a soft line break (`<br/>`), ensuring `data-sticky-until` attaches to the outer container tag (`<div>`) rather than `<br>`.

3. **Textbook Style for Conjugation & Grammar Tables:**
   * **Structure**: Wrap in `<div class="dcf-overflow-x-auto">` with `<table class="dcf-table dcf-table-bordered dcf-table-striped" style="width: auto; min-width: 440px; margin: 12px 0;">`.
   * **Compact Header**: Override the default tall `.dcf-table-bordered thead th` padding with `<th colspan="2" style="text-align: center; padding: 4px 10px; font-weight: 600;">...</th>`.
   * **No Folding**: All `<td>` cells must specify `style="white-space: nowrap; padding: 4px 16px;"` so phrases never wrap across multiple lines.
   * **2 Columns**: Default to 2 columns (Left: Singular / Right: Plural) with French text only (no Russian translations unless requested).

4. **Sticky Anchors & Bookmarks:**
   * Sticky materials link to a target bookmark via internal hyperlink on `HTML` inside the brackets: `[<a href="#target_bookmark">HTML</a>]`.
   * The target replica/paragraph in the DOCX must contain the corresponding bookmark (`<w:bookmarkStart w:name="target_bookmark"/>`).
   * Always verify with `docx_parse_document(document, strict=True)` to confirm zero missing anchors or malformed blocks.



