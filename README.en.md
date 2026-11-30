<div align="center">

# 朝夕工作台 · transcript-lens

**A local counselor workbench for Windows — student records, grade analysis, scholarships, counselor self-check, interview timelines, local policy RAG, and on-device face matching.**

Built for university counselors: manage student rosters and encrypted sensitive records locally, compute weighted averages under three scopes, rank scholarships, review regulations with citations, and keep every piece of data on this machine.

</div>

## Why it exists

Counselors juggle three things: grade exports, a hand-maintained moral-education sheet,
and a pile of rankings nobody can reproduce. Every scholarship round means rebuilding
the same tables by hand.

transcript-lens collapses that into one desktop app: **import once, then every statistic
comes out of an encrypted local store** with fixed, reproducible definitions.

## Features

**Academic analysis**
- Reads `.xlsx` / `.xls`; the engine is picked from the file's magic bytes, so "fake xlsx"
  exports from registrars still load
- Three-step manual confirmation (category, credits, anchor check) before anything is written
- Three weighting scopes at any time: required only / required + limited-elective / all
- Per-row warnings: failed courses, absences, out-of-range scores, credit anomalies

**Growth archive & side profiles**
- Two-level interactive view: semester side profile directly embedded into archive
- Full student management: add, edit, delete, or archive; student ID renaming migrates all associated records
- Per-semester AI profiles that can be edited and saved to local encrypted store

**Local AI chat & inference core**
- Redesigned full-width AI assistant UI with multi-line editor, `Enter` to send (`Shift+Enter` for newline)
- Built-in prompt chips for counseling outlines, failing grade interventions, and development plans
- Automatic prompt and installation guidance for the local inference core (`llama-cpp-python`) across all AI touchpoints

**Scholarships**
- `final = weighted average (all categories) × 0.7 + moral score × 0.3`
- Per-class quotas for 1st/2nd/3rd prize; a special prize (top X and every course ≥ 90)
  that does not consume a quota and is not stacked by default
- A missing moral score counts as 0 **and is labelled as such** — never silently faked

**Model center**
- GGUF catalog pulled from Gitee, annotated **easy / tight / hard** for this machine's
  RAM and VRAM
- One-click download (resume + SHA256), install, uninstall; failed downloads fall back to
  "copy link"

**Diagnostics**
- Every critical error dialog has a **Copy error info** button that puts the full
  traceback, log path, and log tail on the clipboard

## Privacy and security

| | |
|---|---|
| Where data lives | `%LOCALAPPDATA%\SGMS\` — never in the repo or next to the exe |
| On disk | only `.enc` blobs; **plaintext grades never touch the disk** |
| Crypto | two layers: password-level (grades) and app-level (moral scores, archives, profiles, chat) |
| Identity | always keyed by student ID (`sid:<id>`) — same-name students never collide |
| Network | only four paths: password-recovery SMTP, update check, and user-confirmed downloads (exe / model) |
| LLM | on-device GGUF only; no cloud API, works fully offline |

No real grade sheets or credentials are in this repository — test data is limited to
`tests/fixtures/fake_*.xlsx`.

## Quick start

**Install on 64-bit Windows 10/11.** Run the setup wizard you received and choose an installation
folder. Launch from the chosen folder, or select the Start menu shortcut in the wizard. The standalone EXE also runs directly.
If installation or startup fails, right-click the corresponding EXE and choose **Run as administrator**.

See [GitHub Releases](https://github.com/wuhaotian-door/transcript-lens/releases) or
[Gitee Releases](https://gitee.com/wuhaotiansystem/transcript-lens/releases) for publicly available builds.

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

A single-file build must unpack itself into a temp folder first; if security software
blocks that step you get `[PYI-xxxx:ERROR] Could not create temporary directory!` —
use the onedir build or `set TEMP=<writable dir>` before launching.

## Workflow

1. **Academic analysis** → pick semester and class, import the grade sheet
2. Confirm categories and credits → anchor check → save
3. Review weighted scores and warnings; export
4. **Scholarships** → import moral scores (bulk supported) → quotas → results
5. **Archive** → open a student's overview for all imported semesters or a semester profile for details
6. **Settings** → updates, GPA scheme, delete the grade store (with inventory and double confirmation)

## Layout

```
core/        parsing, validation, weighting, encrypted storage, logical-table API, updater, inference
ui/          PySide6 interface (frameless windows, pages, dialogs, stylesheet)
ai/          local templates and a disabled cloud adapter skeleton
tests/       unit tests and fake fixtures (887+ cases)
tools/       release helpers (part splitting)
update/      version and model manifests (read from Gitee raw)
docs/        developer handbook, update guide, distribution and release SOP
main.py      entry point (GUI / --selfcheck / --bootcheck / --mailcheck)
```

## Development

```bat
python -m pytest tests -q
python main.py --selfcheck
dist\transcript-lens.exe --bootcheck
```

Read `AGENTS.md` (38 sections of hard rules) and `docs/DEV_SUMMARY.md` before changing code.
The version lives only in `core/version.py`; bumping it requires adding a migration hop in
`core/migrator.py`.

## Known limitations

- The GPA settings include six presets and up to ten custom table-based or linear schemes.
- A missing moral score counts as 0 (and is labelled); empty cells are not 0
- Blank score ≠ 0: unselected courses stay out of the denominator, an absent mark `0` counts
- Scores above 100 drop out of the weighted denominator (still listed) — the UI forces confirmation
- The 1.5 s welcome screen is a documented value, not a stall

## License

[MIT](LICENSE) © 2026 wuhaotian
