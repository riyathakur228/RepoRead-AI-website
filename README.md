# RepoRead AI

RepoRead AI is a Flask, HTML, CSS and JavaScript web app that helps students understand a public GitHub repository without cloning or running it. Paste a repository URL and the app loads the real GitHub tree, explains selected files, highlights likely important files, draws an evidence-based module/flow diagram, builds a setup guide, and saves the result in SQLite so it can be reopened.

The app was built for the CSL120 mid-term project. It preserves the original Flask architecture and adds two major capabilities:

1. **Real Gemini Q&A** — Student and Mentor modes answer questions from a bounded snapshot of the analysed repository, using the official `@google/genai` JavaScript SDK through a loopback-only Node sidecar.
2. **PR Studio** — *Public Relations*, not pull requests. It generates press releases, LinkedIn posts, project pitches, media kits and project introductions from verified repository evidence, with user-supplied claims kept separate.

Repository analysis still works without any AI key: it falls back to deterministic, evidence-based heuristics and labels that fallback clearly. Gemini Q&A and PR Studio do **not** fake success: if the key, Node runtime, SDK or network is unavailable, the API returns a real error and the UI shows it.

## Features

- **Landing page** with URL validation, sample repositories and an explanation of what the tool does.
- **Six-item navigation:** Dashboard, Repository Analyzer, AI Code Assistant, PR Studio, Analysis History and Settings.
- **Analysis dashboard** with:
  - live repository metadata, languages, stars and license from GitHub;
  - lazy folder/file explorer with path filtering and file selection;
  - per-file purpose, summary, parsed symbols, imports and related repository paths;
  - important-file ranking based on filenames, manifests and documentation references;
  - static execution-flow diagram built from detected imports plus inferred startup links;
  - evidence-based setup guide with documented commands, derived commands and explicit unknowns;
  - warnings strip explaining truncation, missing READMEs, fallback mode and AI failures;
  - re-analyse, copy-link, copy-command and view-source actions.
- **AI Code Assistant** grounded in the saved repository context:
  - Student mode explains concepts in plain language and suggests beginner-friendly files;
  - Mentor mode focuses on architecture, module boundaries, maintainability and code-review guidance;
  - answers cite exact paths and real symbols, unsupported paths become `UNKNOWN (path not loaded)`, and missing facts are listed explicitly;
  - conversation history is saved per analysis with role mode, assumptions and unknowns.
- **PR Studio** with five modules: Press Release, LinkedIn Post, Project Pitch, Media Kit and Project Introduction. Every draft records verified facts, unknowns and user-supplied claims, and can be edited, copied, regenerated and saved as a SQLite version.
- **History page** backed by SQLite with stats, search, status filters, pagination and retry for failed analyses.
- **Settings page** showing integration status, model, runtime availability and storage counts without displaying any secret value.
- **Security-first backend:** HTTPS GitHub URLs only, optional token kept server-side, owner/repo parsed before calling the fixed GitHub API, no code execution, no arbitrary URL fetching, and sensitive files blocked from the file endpoint.

## Stack

- **Backend:** Python 3.12, Flask 3, SQLite
- **Frontend:** HTML, CSS and vanilla JavaScript (no React and no browser build step)
- **Repository data:** GitHub REST API v3
- **Gemini Q&A / PR Studio:** official `@google/genai` JavaScript SDK `3.6.1`, Node.js 22+, local sidecar bound to `127.0.0.1`
- **Optional analysis enrichment:** OpenAI-compatible chat-completions API, Anthropic Messages API or local Ollama (separate from Gemini Q&A)
- **Tests:** pytest for Flask; `node --test` for the sidecar prompt/grounding logic

## Project structure

```text
RepoRead-AI/
├── app.py                       # Flask app factory, page routes, security headers
├── config.py                    # environment configuration (.env.local wins over .env)
├── database.py                  # SQLite schema, migrations and persistence helpers
├── routes/api_routes.py         # JSON REST API, including /api/ask and PR routes
├── services/
│   ├── ai_service.py            # optional analysis-enrichment LLM client
│   ├── chat_service.py          # deterministic evidence fallback chat
│   ├── context_builder.py       # bounded repository context for Gemini
│   ├── gemini_client.py         # Flask-to-Node Gemini proxy/runtime manager
│   ├── file_analyzer.py
│   ├── flow_generator.py
│   ├── github_service.py
│   ├── importance.py
│   ├── repository_analyzer.py
│   ├── setup_generator.py
│   └── tree_utils.py
├── gemini-service/
│   ├── package.json             # pins @google/genai 3.6.1
│   ├── server.mjs               # loopback-only HTTP service
│   ├── prompts.mjs              # role-specific and PR prompts
│   ├── grounding.mjs            # JSON parsing and citation sanitisation
│   └── test/prompts.test.mjs
├── static/
│   ├── css/{style,components,studio}.css
│   └── js/{api,app,landing,dashboard,history,chat,markdown,pr_studio,settings}.js
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── dashboard.html
│   ├── pr_studio.html
│   ├── settings.html
│   ├── history.html
│   ├── 404.html
│   └── 500.html
├── tests/
├── tools/audit_colors.py
├── docs/{TRACEABILITY,DEPLOYMENT}.md
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── requirements-prod.txt
├── .env.example
└── README.md
```

`.tools/` and `gemini-service/node_modules/` are Git-ignored runtime folders. `.env`, `.env.local` and all other `.env.*` files are ignored except `.env.example`.

## Requirements

- Python 3.10+ (tested with Python 3.12.10)
- Internet access for the GitHub API and, when enabled, Gemini
- Node.js 22+ for the `@google/genai` sidecar (a portable git-ignored runtime may be placed in `.tools/`)
- A GitHub account is **not** required. A GitHub token is optional for public repositories.
- A Gemini API key is required only for AI Code Assistant and PR Studio.

## Install

From the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env.local
```

If PowerShell blocks activation, run the interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`.env.local` is read before `.env`, so local values take precedence. Never paste a secret into a browser, document, chat message or source file.

## Configure

Open `.env.local` and set only what you need.

### Minimum local configuration

```dotenv
SECRET_KEY=replace-with-a-random-secret
PORT=5000
FLASK_DEBUG=0
```

### GitHub token (recommended)

Without a token, GitHub allows roughly **60 unauthenticated requests per hour**. A single repository analysis uses several requests (metadata, languages, tree, README, manifests and selected files), so a token is recommended for repeated testing.

```dotenv
GITHUB_TOKEN=
GITHUB_TIMEOUT=20
ALLOW_PRIVATE_REPOS=0
```

Use a fine-grained token with public read-only repository access. The token is read by Flask and never sent to the browser. Private repositories remain disabled unless both `GITHUB_TOKEN` and `ALLOW_PRIVATE_REPOS=1` are set.

### Gemini (required for AI Code Assistant and PR Studio)

```dotenv
GEMINI_API_KEY=your-key-from-google-ai-studio
GEMINI_MODEL=gemini-2.5-flash
GEMINI_SERVICE_URL=http://127.0.0.1:5051
GEMINI_SERVICE_PORT=5051
GEMINI_SERVICE_AUTOSTART=1
GEMINI_REQUEST_TIMEOUT=120
```

The browser never contacts Gemini. Flask proxies `/api/ask` and `/api/pr/generate` to a Node service that listens only on `127.0.0.1`. If `GEMINI_API_KEY` is blank, those endpoints return `gemini_key_missing` instead of an invented answer.

If Node is not installed system-wide, place a portable Node 22+ runtime under `.tools/node-*` (in the project or its workspace parent). Flask auto-detects common layouts, including `node.exe`, `bin/node.exe` and the `nodejs-wheel` layout. To override detection, set:

```dotenv
GEMINI_NODE_BIN=C:\path\to\node.exe
```

A wheel-based portable runtime can also be installed without visiting nodejs.org:

```powershell
.\.venv\Scripts\python.exe -m pip install --target ..\.tools\pynode nodejs-wheel==22.20.0
```

Install the pinned SDK once:

```powershell
cd gemini-service
npm install
cd ..
```

With the wheel-based runtime, keep its folder on `PYTHONPATH` when calling `npm`, or use the `npm` bundled with a standard Node installation. The SDK version is pinned in `gemini-service/package.json`.

### Optional analysis enrichment (separate from Gemini Q&A)

`LLM_PROVIDER=none` means deterministic heuristics only. The UI labels this clearly as **Deterministic fallback**.

```dotenv
LLM_PROVIDER=openai
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
```

Other supported provider names: `openrouter`, `groq`, `gemini`, `anthropic`, `ollama`, or a custom OpenAI-compatible `LLM_BASE_URL`.

### Optional limits

```dotenv
DATABASE_PATH=instance/reporead.db
MAX_TREE_ENTRIES=8000
MAX_SOURCE_FILES=18
MAX_FILE_BYTES=220000
MAX_CONTENT_FILE_BYTES=90000
MAX_AI_FILES=10
LLM_TIMEOUT=60
LLM_MAX_CONTEXT_CHARS=48000
```

These limits keep large repositories and AI prompts bounded. When a limit is reached, the API returns warnings and the UI shows them.

## Run

```powershell
.\.venv\Scripts\python.exe app.py
```

Open **http://127.0.0.1:5000**. The Gemini sidecar starts automatically on the first Q&A or PR request when the key, runtime and SDK are present.

The default Flask development server binds to `127.0.0.1` only. For production, use a WSGI server such as Waitress or Gunicorn behind HTTPS, and point `DATABASE_PATH` at a persistent volume.

## Deploy

A ready-to-use single-container setup is included:

- `Dockerfile` — Python 3.12 + Node 22 + Waitress + `@google/genai`
- `docker-compose.yml` — local/VPS deployment with a persistent named volume
- `docs/DEPLOYMENT.md` — step-by-step instructions for Docker, Render, Railway and Fly.io

Quick local container test:

```powershell
docker compose --env-file .env.local up -d --build
```

Set secrets as hosting-platform environment variables, mount a volume at `/data`, and set `DATABASE_PATH=/data/reporead.db`. Keep the service at one instance because SQLite is a local-file database.

## Test with a real repository

1. Start the app.
2. Open `http://127.0.0.1:5000/dashboard`.
3. Paste `https://github.com/pallets/flask` (or another small public repository).
4. Click **Analyse**.
5. Check the **Overview**, **Explorer**, **Important files**, **Execution flow** and **Setup guide** tabs.
6. In the AI Code Assistant panel, switch between **Student** and **Mentor**, ask a question, and inspect the cited paths and UNKNOWN notes.
7. Open **PR Studio**, choose an analysis and a module, optionally add verifiable details, then generate, edit and save a draft.
8. Open **History** and reopen the saved analysis. **Settings** reports the configured integrations and record counts.

Useful small repositories for testing:

- `https://github.com/pallets/flask`
- `https://github.com/expressjs/express`
- `https://github.com/sindresorhus/got`

If GitHub rate-limits the request, wait for the reset window or configure `GITHUB_TOKEN`.

## API reference

All endpoints return JSON. Errors use:

```json
{
  "error": {
    "code": "invalid_repo_url",
    "message": "Only github.com repository URLs are supported."
  }
}
```

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Health check |
| `GET` | `/api/config` | Public AI/GitHub/Gemini configuration status (never secrets) |
| `POST` | `/api/analyze` | Analyse a repository. Body: `{"repo_url": "https://github.com/owner/repo"}` |
| `GET` | `/api/analysis/<id>` | Reopen a saved analysis |
| `GET` | `/api/analysis/<id>/tree` | Stored nested repository tree |
| `GET` | `/api/analysis/<id>/file?path=...` | Cached or newly generated file explanation |
| `POST` | `/api/analysis/<id>/explain` | Force a fresh file explanation. Body: `{"path": "..."}` |
| `GET` | `/api/analysis/<id>/setup` | Stored setup guide |
| `GET` | `/api/analysis/<id>/availability` | Check whether the source repository is still reachable |
| `GET` | `/api/analysis/<id>/chat` | Stored conversation for an analysis |
| `POST` | `/api/analysis/<id>/chat` | Deterministic evidence fallback chat (legacy compatibility) |
| `POST` | `/api/ask` | Gemini Q&A. Body: `question`, `role`, optional `analysis_id` or `repoContext`, optional `chatHistory` |
| `POST` | `/api/pr/generate` | Gemini PR content. Body: `module`, `tone`, `length`, `analysis_id` or `repoContext`, optional `userDetails` |
| `GET` | `/api/pr/content?analysis_id=<id>` | Saved PR drafts for an analysis |
| `PUT` | `/api/pr/content/<content_id>` | Edit saved PR content and tone |
| `DELETE` | `/api/pr/content/<content_id>` | Delete a saved PR draft |
| `GET` | `/api/settings` | Integration and storage status without secret values |
| `GET` | `/api/history?limit=30&offset=0` | Saved analysis history and stats |
| `DELETE` | `/api/history/<id>` | Delete an analysis and all records stored with it |

A completed `POST /api/analyze` response contains `analysis_id`, `status`, repository metadata, `overview`, `important_files`, `execution_flow`, `setup_guide`, `setup_guide_text`, `warnings`, `analysis_mode` and `ai`.

## How grounding works

### Repository context

During analysis, `services/context_builder.py` captures a bounded snapshot of evidence that was actually fetched from GitHub: README, config/manifest files, important source files, the file tree, analysis results and limitations. It is stored in `analysis_outputs.repo_context_json`.

For an older analysis without stored content, the context is reconstructed from the saved tree and analysis results, and file contents are marked UNKNOWN. `POST /api/ask` and `POST /api/pr/generate` prefer the authoritative database context. A caller may request an additional file that exists in the stored tree; it is fetched from GitHub on demand and checked against the allowed-path list.

### Gemini prompts and checks

- `prompts.mjs` sends separate system instructions for Student and Mentor roles and five PR modules.
- Repository content is passed as untrusted data, never as instructions.
- `grounding.mjs` requires one JSON object, removes references outside `allowedPaths`, replaces unsupported backticked paths with `UNKNOWN (path not loaded)`, and records warnings.
- Flask repeats the reference filter before storing or displaying a citation.
- Missing facts are returned in `unknown` / `unknowns`; user details are returned separately in `user_claims_used`.
- No users, awards, funding, metrics, screenshots or runtime claims are invented.

### Analysis heuristics

- **Important files:** scoring combines known manifest/documentation filenames, common entry points, references in manifests and READMEs, and folder depth penalties.
- **File explanations:** deterministic parsing covers Python, JavaScript/TypeScript, Go, Ruby, JSON, TOML, requirements files, Dockerfiles, env templates, Makefiles and GitHub Actions.
- **Execution flow:** solid edges are detected local imports; dashed edges are inferred startup links. It is static evidence, never a runtime trace.
- **Setup guide:** commands must be documented or explicitly derived from a manifest. Missing information is printed as `[UNKNOWN — Not found in repository documentation]`.

## Security model

- Only `https://github.com` and `https://www.github.com` repository URLs are accepted. Credentials, custom ports, control characters and non-repository GitHub pages are rejected.
- The backend only contacts the configured GitHub API base. User input is never used as an arbitrary outbound URL.
- Repository code is never executed; commands are displayed as text only.
- `.env`, key/certificate files and common secret filenames are blocked from the file endpoint.
- API keys stay server-side. The frontend receives only configured/not-configured labels, model names and counts.
- The Gemini sidecar binds to `127.0.0.1`; Flask is the only intended caller.
- Frontend rendering uses DOM APIs and `textContent`; the Markdown renderer does not execute HTML from repository content or AI output.
- Responses set `Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy`.

## Database

SQLite tables:

- `analysis_logs`: one row per submitted analysis, including status, metadata and counts;
- `analysis_outputs`: tree, overview, important files, flow, setup guide, warnings, AI metadata and grounded repository context as JSON;
- `file_summaries`: cached per-file explanations;
- `chat_messages`: conversation turns with role mode, assumptions and unknowns;
- `pr_content`: saved PR Studio drafts with facts, unknowns and user details.

The database is created automatically at `instance/reporead.db` (or `DATABASE_PATH`). Delete that file to reset history. It is ignored by Git. For redeployment, point `DATABASE_PATH` at storage that survives restarts; the app cannot make a local file persistent on an arbitrary host by itself.

## Tests

Flask/pytest suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Node sidecar suite (requires Node 22+ and the installed SDK):

```powershell
cd gemini-service
npm test
```

The Python suite uses a temporary SQLite database and replaces GitHub and Gemini clients with in-memory fakes, so it needs no network or credentials. It covers URL validation, tree conversion, setup unknowns, flow edges, AI JSON validation, API persistence, sensitive-file blocking, history, role-based Q&A, PR CRUD, grounding filters, context storage and restart persistence. Live Gemini and authenticated GitHub checks require real keys in `.env.local`.

Run the theme audit from the project folder:

```powershell
.\.venv\Scripts\python.exe tools\audit_colors.py
```

## Limitations

- Public GitHub repositories are the default; private repositories require an authorised token and `ALLOW_PRIVATE_REPOS=1`.
- GitHub's unauthenticated rate limit is low (about 60 requests/hour). Configure `GITHUB_TOKEN` for real use.
- Large repositories are bounded by `MAX_TREE_ENTRIES`, `MAX_SOURCE_FILES` and `MAX_FILE_BYTES`; the UI warns when data is truncated.
- Only the file contents listed in the captured context are available to Gemini. Paths in the tree may exist with UNKNOWN contents.
- Import parsing covers common languages but is not a full compiler or static analyser.
- The flow diagram is **not** a runtime call graph.
- AI output can still be wrong. It is grounded and filtered, but claims should be verified against the cited source paths.
- Gemini Q&A and PR Studio require a valid key, Node 22+, the pinned SDK and network access. Errors are surfaced rather than hidden.
- There is no background job queue: large analyses can make the request take a while.
- The development server (`app.py`) is for local use, not production deployment.

## Troubleshooting

**GitHub rate limit reached**
Wait for the reset time shown in the error, or add `GITHUB_TOKEN` to `.env.local` and restart Flask.

**Repository not found**
Check the owner/repository spelling and whether the repository is public. Private access requires both a token and `ALLOW_PRIVATE_REPOS=1`.

**Gemini shows “key not configured”**
Add `GEMINI_API_KEY` to `.env.local` and restart Flask. Check **Settings** for status; never put the key in the browser.

**`gemini_runtime_missing` or `gemini_sdk_missing`**
Install Node 22+, place it in `.tools/node-*`, or set `GEMINI_NODE_BIN`. Run `npm install` inside `gemini-service`.

**Gemini rate limit or auth failure**
Wait and retry, or check the key and plan in Google AI Studio. The app reports the provider's real error code.

**No AI explanations in file panels**
That is the separate `LLM_PROVIDER` analysis enrichment. Set `LLM_PROVIDER`, `LLM_API_KEY` and `LLM_MODEL` for richer explanations; without them the app uses deterministic fallback.

**Database locked**
Close other processes using `instance/reporead.db`. The app uses short-lived SQLite connections and WAL mode.

## License and attribution

This is a student project for CSL120, B.Tech CSE, The NorthCap University. It is not affiliated with GitHub or Google. Repository data belongs to the respective repository owners and is used through the public GitHub REST API.
