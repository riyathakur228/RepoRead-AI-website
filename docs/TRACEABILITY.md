# RepoRead AI — Gap-to-Feature Traceability Checklist

This checklist maps every gap identified in the mid-term project report to the
feature that answers it, the file that implements it, and the test that proves
it works. It is the traceability artefact required by section 9 of the project
brief (gap **G10**).

Each row can be checked independently: open the named file, run the named test,
and confirm the behaviour in the browser.

---

## Gap → feature map

| Gap ID | Gap area | Implementing feature | Primary source file(s) | Test |
| --- | --- | --- | --- | --- |
| **G01** | Repository orientation — a raw file list does not explain folder purposes | "Important folders" card in the Overview panel: every major folder is described, with the file count it contains and a note when the purpose is not documented | `services/importance.py` (`describe_folders`), `services/repository_analyzer.py`, `static/js/dashboard.js` (`renderFolderList`) | `tests/test_repository_analyzer.py`, `scripts/live_check.py` (TC-02) |
| **G02** | Key-file discovery — beginners cannot find entry points | Evidence-ranked "Important files" panel with the reason each file matters, plus a gold highlight on those files inside the tree | `services/importance.py` (`detect_important_files`), `static/js/dashboard.js` | `tests/test_importance.py`, `scripts/live_check.py` (TC-02) |
| **G03** | Plain-language explanations — source code deters first-time readers | 1–2 sentence beginner-friendly summary card per file, with an "Explain in more detail" action for a longer walkthrough | `services/file_analyzer.py`, `services/ai_service.py` (`explain_file`), `static/js/dashboard.js` | `tests/test_chat_and_history.py` (detailed level), `scripts/live_check.py` (TC-05) |
| **G04** | Module relationships — imports are scattered across folders | Mermaid module graph built from parsed local imports, plus a text list of every rendered edge with its evidence | `services/flow_generator.py`, `static/js/dashboard.js` (`buildMermaidCode`) | `tests/test_flow_generator.py`, `scripts/live_check.py` (TC-06) |
| **G05** | Execution path — READMEs do not explain runtime startup | Startup command detection from manifests/docs, an entry-point → module flow, and explicit "inferred" labelling on every non-detected link | `services/flow_generator.py` (`detect_startup`), `services/importance.py` | `tests/test_flow_generator.py`, `scripts/live_check.py` (TC-06) |
| **G06** | Setup instructions — dependencies and commands are split across files | Ordered setup guide built from README + manifests + Dockerfile + Makefile, every command carries its source file and a copy button | `services/setup_generator.py`, `static/js/dashboard.js` (`renderSetupGuide`) | `tests/test_setup_generator.py`, `scripts/live_check.py` (TC-07) |
| **G07** | Missing documentation — stale or absent READMEs | Evidence is taken from manifests and config files even when no README exists; anything unverifiable is printed as `[UNKNOWN — Not found in repository documentation]` | `services/setup_generator.py`, `services/repository_analyzer.py` | `tests/test_setup_generator.py`, `scripts/live_check.py` (TC-03) |
| **G08** | Tree-to-explanation context switching | Split-screen explorer: the directory tree stays on the left while the selected-file explanation updates on the right, with search, type filter and persistent selection | `templates/dashboard.html`, `static/js/dashboard.js` (`selectFile`) | `tests/test_api_routes.py`, manual browser check |
| **G09** | Analysis continuity — no way to revisit earlier work | SQLite history with search, reopen and delete, plus a stored conversation per analysis | `database.py`, `routes/api_routes.py` (`/api/history`), `static/js/history.js` | `tests/test_chat_and_history.py`, `scripts/live_check.py` (TC-04, TC-09) |
| **G10** | Trust and traceability — AI summaries can overstate reality | Every answer and explanation cites source paths, inferred content is labelled, confidence is shown, and limitations are stated instead of guessed | `services/chat_service.py`, `services/ai_service.py`, `static/js/dashboard.js` | `tests/test_chat_and_history.py`, `scripts/live_check.py` (TC-11) |
| **G11** | Real conversational AI — generic chat is not grounded in the repository | Gemini Q&A with Student/Mentor system instructions, saved context, conversation history, citation filtering and explicit UNKNOWN notes | `services/context_builder.py`, `services/gemini_client.py`, `gemini-service/{server,prompts,grounding}.mjs`, `routes/api_routes.py` (`/api/ask`), `static/js/chat.js` | `tests/test_gemini_integration.py`, `gemini-service/test/prompts.test.mjs` |
| **G12** | Public Relations output — project facts are not presentation-ready | PR Studio generates Press Release, LinkedIn Post, Project Pitch, Media Kit and Project Introduction from verified facts; user claims are separate and drafts persist in SQLite | `templates/pr_studio.html`, `static/js/pr_studio.js`, `routes/api_routes.py` (`/api/pr/generate`, `/api/pr/content`), `database.py` (`pr_content`) | `tests/test_gemini_integration.py` (generate + CRUD) |
| **G13** | Secure configuration — keys must not reach the browser or Git | `.env.local` precedence, Git-ignored secrets/runtime folders, server-side GitHub token, optional private repos, loopback-only sidecar and a status-only Settings page | `config.py`, `.env.example`, `.gitignore`, `services/github_service.py`, `services/gemini_client.py`, `templates/settings.html`, `static/js/settings.js` | `tests/test_api_routes.py`, `tests/test_gemini_integration.py` (settings endpoint) |
| **G14** | Persistence across sessions and redeployment | Configurable `DATABASE_PATH`, SQLite migrations for context/chat/PR tables, cascade deletes, and reusable analysis records | `database.py`, `config.py`, `services/context_builder.py` | `tests/test_gemini_integration.py` (two app instances), `tests/test_api_routes.py` |

---

## How to verify each row

1. **Automated tests** — `.\.venv\Scripts\python.exe -m pytest -q` runs the full
   Flask suite (142 tests) with no network access. The sidecar prompt and
   grounding rules are covered by `cd gemini-service && npm test`.
2. **Live API checks** — with the server running, `.\.venv\Scripts\python.exe
   scripts\live_check.py` exercises the real workflow against public GitHub
   repositories and prints a PASS/FAIL line per check. Real Gemini Q&A and PR
   generation additionally require `GEMINI_API_KEY`, Node 22+ and `npm install`
   in `gemini-service`.
3. **Browser** — open `http://127.0.0.1:5000/`, paste a repository URL, and
   walk the dashboard panels in the order below.

### Browser walkthrough per gap

| Gap | Where to look |
| --- | --- |
| G01 | Dashboard → **Overview** → *Important folders* card |
| G02 | Dashboard → **Important files** tab; tree rows highlighted in gold |
| G03 | Dashboard → **Explorer** → select a file → *Explanation* card → "Explain in more detail" |
| G04 | Dashboard → **Execution flow** → diagram (click a node to open its file) |
| G05 | Dashboard → **Execution flow** → *Startup evidence* + *Relationships* cards |
| G06 | Dashboard → **Setup guide** → each step shows its command and source file |
| G07 | Dashboard → **Setup guide** → *Unknowns and notes* panel |
| G08 | Dashboard → **Explorer** → tree on the left, explanation on the right |
| G09 | **History** page → search, reopen, delete |
| G10 | Any explanation/answer → *Evidence* chips, confidence label, disclaimers |
| G11 | Dashboard → **AI Code Assistant** → switch Student/Mentor, ask a question, inspect cited paths and UNKNOWN notes |
| G12 | **PR Studio** → choose analysis and module → generate → edit/copy/save → inspect verified facts and unknowns |
| G13 | **Settings** → integration status only; confirm no key value is displayed and `.env.local` is Git-ignored |
| G14 | **History** → reopen an analysis after a Flask restart; PR drafts and chat messages remain attached to the analysis |

---

## Traceability rules enforced in code

- Every explanation is derived from retrieved file content, never from the
  file name alone (`services/file_analyzer.py`).
- Setup commands are only shown when a repository file supports them
  (`services/setup_generator.py` → `validate_ai_setup_observations`).
- Chat answers and model-cited paths are filtered against the stored
  repository tree, so a hallucinated path cannot be displayed as evidence
  (`services/chat_service.py`, `services/ai_service.py`
  `_normalize_chat_payload`).
- Import edges are labelled `import`; startup links are labelled `inferred`
  and state that they are not a runtime trace
  (`services/flow_generator.py`).
- Repository code is never executed, and setup commands are never run
  (`services/setup_generator.py`, `static/js/dashboard.js`).
- Gemini receives only a bounded context of files actually fetched during
  analysis; file paths in the tree without loaded content are UNKNOWN
  (`services/context_builder.py`, `gemini-service/prompts.mjs`).
- Gemini backticked path citations are checked against `allowedPaths` twice:
  in the sidecar (`gemini-service/grounding.mjs`) and again in Flask before
  storage/display (`routes/api_routes.py`).
- PR copy must attribute user-supplied details as claims and list missing
  information as UNKNOWN; it is not allowed to invent users, awards, funding or
  metrics (`gemini-service/prompts.mjs`, `templates/pr_studio.html`).
- Secrets are loaded only by Flask and the loopback sidecar; `/api/config` and
  `/api/settings` expose configured/not-configured status, model names and
  counts, never values (`config.py`, `services/gemini_client.py`).
