<div align="center">

# 朝夕工作台 · transcript-lens

**A local student-affairs workbench for university counselors**

Import registrar grade exports, maintain student rosters and sensitive records, search school
regulations, rank scholarships, build growth archives, and generate policy-grounded advice with
an on-device AI model — fully offline, with every record staying on this machine.

</div>

## Why it exists

Counselors juggle scattered Excel files: registrar grade exports, a hand-maintained
moral-education sheet, student rosters and phone lists, the latest school regulations, and a
pile of rankings nobody can reproduce. Every scholarship round means rebuilding the same tables.

transcript-lens collapses that into one desktop app: **import once, then every statistic comes
out of an encrypted local store** with fixed, reproducible definitions. Student identity is
always keyed by student ID; regulations are searched by school, academic year, and effective
date, so AI advice cites the school's own clauses. Moving machines only requires carrying one
data directory.

## Features

### Workbench
- Home page after login: one-click student picker card, standalone today's to-dos card,
  mental-health alert ring chart, and quick actions
- The mental-health ring shows a locked placeholder while the sensitive vault is locked (and
  clears immediately on lock, sign-out, or account switch); once unlocked, hovering or clicking
  an alert sector lists the matching students and jumps straight to their detail page by ID
- Metric cards and charts animate in and stop when the page is hidden

### Academic analysis
- Reads `.xlsx` / `.xls`; the engine is picked from the file's magic bytes, so "fake xlsx"
  exports from registrars still load
- Semester selector (freshman fall → senior spring); imports are appended to the growth archive
- Three-step manual confirmation (category, credits, anchor check) before anything is written
- Three weighting scopes at any time: required only / required + limited-elective / all
- Click column headers to toggle ascending / descending / default order stably (without
  changing export order), keeping empty values at the bottom
- Per-row warnings: failed courses, absences, out-of-range scores, credit anomalies, with
  one-click drill-down into that student's profile

### Student records and sensitive vault
- Import rosters, phone lists, and photos; match against the student master record and flag
  duplicates, conflicts, and missing classes in the preview
- **Student master record**: ID, name, class, notes, archive state; add, edit, delete, or
  archive. Renaming a student ID migrates grades, profiles, chat history, moral scores, and tags
- Birth date uses a drop-down calendar (optional, never later than today); age is derived
  from a valid birth date
- Contacts, photos, interview records, psychological status, and manual summaries live in a
  **separately unlocked sensitive vault** with 5 / 10 / 30-minute auto-lock and an immediate
  lock action
- **Interview records**: calendar time, method, location, participants, topic tags, follow-up;
  filterable timeline
- **Manual summaries**: 2-second debounced drafts, last 5 versions, and confirmed restore
- **Psychological counseling**: five status levels (unmarked / good / needs attention /
  priority / crisis), an editable registration and follow-up form, draft continuation, and
  Word export

### Growth archive and side profiles
- Semester-by-semester history with a clear Δ trend
- **Two-level drill-down**: archive timeline → semester side profile, with a back button
- **Student-wide profile**: an overall summary across all imported semesters, editable and saved
- **Semester profile**: streamed generation, editable, stored in the local encrypted store

### Regulation search and AI advice
- **Regulation knowledge base**: import and manage school regulations with title, source,
  school, academic year, and effective/expiry date validation
- Search by current school, academic year, effective date, and version; returns a catalog,
  excerpts, and publication source. When no clause matches, it says evidence is insufficient
  instead of inventing text
- AI advice follows a fixed structure: one conclusion, 3–5 executable steps with owner and
  deadline, ready-to-use talking points, materials to verify, and risks; school policy is woven
  into the advice
- Per-student chat history is encrypted by student ID
  (`cache/chat_history_<student-id>.json.enc`, capped at 400 messages — user and assistant
  each count as one) and shared by the student
  details and archive entry points
- Streaming "blur to clear" output, cross-chunk redaction, and immediate stop-and-clear when
  the sensitive vault locks

### Party development
- "All students" plus five stage pages: League member, activist, development target,
  probationary member, full member; students in the same class are grouped together
- Multi-select, select-all-on-page, bulk save, and bulk clear; the whole batch is validated
  before one write
- Academic year starts in September (last 8 years selectable); the formal confirmation date
  uses a calendar and cannot be later than today
- Stage badges use rounded red-and-gold capsules with a shared breathing glow

### Mentor self-check
- "Photo → name" and "name → photo" rounds of 20 questions, with live question and correct
  counters
- Class-scoped mistake practice, per-round statistics, per-question detail; progress is kept
  when exiting mid-round
- Photo drills use the photos already imported on this machine and never access the network;
  face-vector matching only uses photos with a separate, unexpired consent record

### Scholarships
- `final = academic weighted average (required + limited-elective) × 0.7 + moral score × 0.3`
- Per-class quotas for 1st/2nd/3rd prize; a special prize (top X and every course ≥ 90)
  that does not consume a quota and is not stacked by default
- A missing moral score counts as 0 **and is labelled as such** — never silently faked
- When a year's grades are incomplete, moral scores can be entered first and ranking is
  enabled once the grades are complete

### Model center and local inference
- GGUF catalog pulled from Gitee, annotated **easy / tight / hard** for this machine's
  RAM and VRAM
- One-click download (resume + SHA256), install, uninstall; failed downloads fall back to
  "copy link"
- Only easy models are checked by default; hard rows are disabled
- Semantic-search and face-matching models are grouped as auxiliary models and are optional
- The inference backend can be installed into the app-private directory; on failure the full
  command is shown for manual retry

### Schedule-aware student picker
- Reads directly from the student master record (`sid:` key); period tables, class/personal
  schedules, student exceptions, pause pools, and draw history are all encrypted as `.enc`
- Imports `.xls` / `.xlsx` / `.csv` schedules with merge/replace preview, filters busy students by
  "student exception → personal schedule → class schedule" priority, and supports undo, new
  rounds, and force draw

### Diagnostics
- Every critical error dialog has a **Copy error info** button that puts the full
  traceback, log path, and log tail on the clipboard
- **Account center**: floating card grid with an editable display name decoupled from the
  login username, session tokens, and recovery code
- **One-click full export**: Settings supports both encrypted full archive (re-authenticated,
  separate passphrase, excluding credentials/tokens/recovery secrets) and redacted summary
  workbook with atomic overwrite protection
- Tiered encrypted local storage (grades / app data / sensitive records), bulk moral-score import, grade-store deletion with
  inventory and double confirmation, grade-change audit log, configurable GPA, appearance and
  animation toggles, online update with split publishing

## Privacy and security

| | |
|---|---|
| Where data lives | `%LOCALAPPDATA%\SGMS\` — never in the repo or next to the exe |
| On disk | business records are stored only as `.enc` blobs; **plaintext grades, chats, interviews, and counseling records never touch the disk**. The account index `users.json` and Word files the user exports are ordinary files |
| Crypto | password level (grades) + app level (moral scores, archives, profiles, chats, student records) + sensitive vault (contacts, photos, interviews, counseling, summaries; unlocked separately) |
| Identity | always keyed by student ID (`sid:<id>`) — same-name students never collide |
| Network | only user-triggered paths: password-recovery and registration-code SMTP, update check (GitHub manifest first, Gitee fallback), user-confirmed update download, remote model catalog read when the model center opens, user-confirmed model download, and inference-backend installation. No auto-update, telemetry, or silent requests |
| LLM | on-device GGUF only, works fully offline; the cloud adapter is an inert placeholder |
| AI boundary | counseling records and sensitive-vault content stay out of AI prompts by default; only after the user unlocks the vault and ticks "include the current student's interviews and manual summary" are redacted excerpts and the summary used as local-inference context |

No real grade sheets or credentials are in this repository — test data is limited to
`tests/fixtures/fake_*.xlsx`.

## Quick start

**Install on 64-bit Windows 10/11.** Run the setup wizard you received and choose an installation
folder. Launch from the chosen folder, or select the Start menu shortcut in the wizard. The standalone EXE also runs directly.
The wizard detects an existing installation on launch (reading matching registry records atomically) and lets you overwrite-upgrade or quit the running app and uninstall the old version first (if the uninstaller is missing or unverified, manual uninstall is required; downgrades require double confirmation with a local-vault compatibility warning and are aborted in silent mode); neither path touches sign-in or grade data in `%LOCALAPPDATA%\SGMS`. For the standalone build, replace the same-named EXE.
If installation or startup fails, right-click the corresponding EXE and choose **Run as administrator**.

Public builds are distributed through
[GitHub Releases](https://github.com/wuhaotian-door/transcript-lens/releases). The Gitee mirror
carries source and the online update manifest; installers are not published there separately.

#### v2.1.0 local release candidate

Built from commit `aa01be9`.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `朝夕工作台-2.1.0.exe` | 168,612,344 | `eaa3ba39ca976f17418bf25351281ff5a6d881a1c41dffed40f72b07cc76a870` |
| `朝夕工作台-2.1.0-安装向导.exe` | 169,457,707 | `10f898d810db804ad66accbca12fa1aba99f6183b26578971902d7cf70b3284d` |

The frozen standalone EXE passed `--selfcheck` and `--bootcheck`. Task #66 passed the 150% DPI spot checks in normal and maximized windows.

The installation matrix (#65) was accepted under Plan A. Cases 1–4 passed on Windows: clean installation, silent upgrade from 2.0.2 to 2.1.0, same-version reinstall, and silent downgrade blocking. Case 11 was accepted based on `--selfcheck` and `--bootcheck` passing after a default-path installation and the separate uninstall cleanup log from case 02. Custom-path installation and the final uninstall were not run. The remaining six interactive paths passed static review of the Inno Setup script. The test evidence records `6a4e7db` and the package was built from `aa01be9`. Both commits have the same installer and build scripts. The recorded installed EXE hash matches the local and distribution standalone EXEs.

**From source** (Windows 10/11, Python 3.13):

```bat
git clone https://github.com/wuhaotian-door/transcript-lens.git
cd transcript-lens
pip install -r requirements.txt
python main.py
```

Optional local inference engine (everything else works without it):

```bat
pip install llama-cpp-python
```

or use **Model center → install inference backend**. Put GGUF files under
`%LOCALAPPDATA%\SGMS\models\<name>\*.gguf` and the model center picks them up.

**Build it yourself**

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File .\build_exe.ps1 -Both
```

The local executable is `dist\transcript-lens.exe`. The distributable single-file build is in `release\`.
See the [Windows distribution guide](docs/DISTRIBUTION.md#windows-安装向导) for the setup wizard.

A single-file build unpacks itself into `%LOCALAPPDATA%\SGMS_RunCache` (the `--runtime-tmpdir`
chosen at build time); if security software blocks that step you get
`[PYI-xxxx:ERROR] Could not create temporary directory!` — use the onedir build
(`.\build_exe.ps1 -Target debug`) or make sure that folder is writable. Changing `TEMP`
does not move the unpack location.

## Workflow

1. **Workbench** → review today's overview, to-dos, and quick actions; import student records first
2. **Academic analysis** → pick semester and class, import the grade sheet → confirm categories
   and credits → anchor check → save
3. Review weighted scores and warnings; export; click **Profile** to open that student's archive
4. **Archive** → drill into semester profiles; maintain student details, interviews, summaries,
   and counseling
5. **Party development** → select students and bulk-mark stage, academic year, and confirmation date
6. **Mentor self-check** → after importing photos and rosters, run photo/name and mistake drills
7. **Student picker** → import class/personal schedules and period times, then draw available students
8. **Scholarships** → import moral scores (bulk supported) → quotas → results
9. **Settings** → regulation library, full data export, updates, GPA scheme, privacy and security,
   appearance, delete the grade store

## Layout

```
core/        parsing, validation, weighting, encrypted storage, sensitive vault, schedule lottery,
             full export, policy search, photo matching, updater, local inference
ui/          PySide6 interface (frameless windows, pages, dialogs, mist materials, stylesheet)
ai/          local templates (cloud adapter is an inert placeholder)
tests/       unit tests and fake fixtures (1330 cases, including 44 under tools/)
tools/       release helpers (part splitting)
update/      version manifest (GitHub raw first, Gitee fallback) and model manifest (Gitee raw)
docs/        developer handbook, 2.0 contract, update guide, distribution and release SOP
main.py      entry point (GUI / --selfcheck / --bootcheck / --mailcheck)
```

## Development

```bat
REM full suite (includes the 44 cases under tools/; do not run tests/ alone)
python -m pytest -q
REM source self-check (frozen hashes, gates, manifest consistency)
python main.py --selfcheck
dist\transcript-lens.exe --bootcheck
```

Read `AGENTS.md` (construction rules) and `docs/DEV_SUMMARY.md` before changing code.
The version lives only in `core/version.py`; bumping it requires adding a migration hop in
`core/migrator.py`.

## Known limitations

- The GPA settings include six presets and up to ten custom table-based or linear schemes.
- A missing moral score counts as 0 (and is labelled); empty cells are not 0
- Blank score ≠ 0: unselected courses stay out of the denominator, an absent mark `0` counts
- Scores above 100 drop out of the weighted denominator (still listed) — the UI forces confirmation
- The 1.5 s welcome screen is a documented value, not a stall
- Exported counseling Word documents are ordinary unencrypted files and must be stored by the user
- Semantic search and face matching require auxiliary models downloaded separately; related
  features clearly report when they are missing

## License

[MIT](LICENSE) © 2026 wuhaotian
