# Deploying RepoRead AI

RepoRead AI is a single Flask application plus a loopback-only Node sidecar. The
included `Dockerfile` packages both runtimes in one container, installs the
pinned `@google/genai` SDK, serves Flask with Waitress, and stores SQLite data
in `/data`.

> The site is not a static website. It needs a server because GitHub tokens,
> Gemini keys and database writes must stay server-side.

---

## 1. What you need

- A host that can run Docker: Render, Railway, Fly.io, an Ubuntu VPS, etc.
- A Gemini API key if you want AI Code Assistant and PR Studio to work.
- A GitHub token is optional but recommended to avoid the low unauthenticated
  rate limit.
- A **persistent volume** mounted at `/data` if you want history and PR drafts
  to survive restarts and redeploys.

Never put key values in source files, HTML, JavaScript or a public repository.
Set them as environment variables on the hosting platform.

---

## 2. Environment variables

Set these on the host (not by editing `.env.local` in the image):

| Variable | Required | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | Recommended | Flask session/application secret |
| `DATABASE_PATH` | Recommended | Set to `/data/reporead.db` so SQLite uses the mounted volume |
| `GEMINI_API_KEY` | For Gemini features | Real key from Google AI Studio |
| `GEMINI_MODEL` | No | Defaults to `gemini-2.5-flash` |
| `GEMINI_SERVICE_AUTOSTART` | No | Keep `1`; Flask starts the loopback Node service |
| `GEMINI_SERVICE_PORT` | No | Keep `5051` (internal only) |
| `GITHUB_TOKEN` | Recommended | Server-side GitHub token |
| `ALLOW_PRIVATE_REPOS` | No | Set to `1` only if the token is authorised for private repositories |
| `LLM_PROVIDER` | No | Separate analysis enrichment; default `none` |
| `PORT` | Platform-dependent | The container honours the host-provided port; local default is `5000` |

`.env.local` is excluded from the Docker image by `.dockerignore`, so a local
secret file cannot leak into a deployment.

---

## 3. Deploy with Docker Compose (VPS or local test)

From `RepoRead-AI/`:

```powershell
docker compose --env-file .env.local up -d --build
```

Open `http://127.0.0.1:5000`.

To stop it:

```powershell
docker compose down
```

The named volume `reporead-data` keeps `reporead.db` between container
recreations. Removing the volume resets all saved analyses, chats and PR
drafts.

For a public VPS, put Nginx or Caddy in front of the container for HTTPS, or use
a platform that provides HTTPS automatically.

---

## 4. Deploy to Render / Railway / Fly.io

These platforms can build from the included `Dockerfile`.

1. Create a new **Web Service** from your repository.
2. Select **Docker** as the runtime/build method.
3. Set the build context to the `RepoRead-AI` folder if the repository root is
   the workspace folder.
4. Add the environment variables from the table above in the platform's
   dashboard.
5. Attach a persistent disk/volume and mount it at `/data`.
   - Set `DATABASE_PATH=/data/reporead.db`.
6. Set the health check path to `/api/health`.
7. Deploy.

Important platform notes:

- Keep the service at **one instance**. SQLite is a local file database; running
  multiple containers against the same file is not safe without a shared file
  system and locking strategy.
- Free tiers often have ephemeral filesystems. If the disk is not persistent,
  history will disappear after a restart.
- If the platform injects `PORT`, the container uses it automatically.
- The Gemini sidecar binds only to `127.0.0.1`, so do not expose port `5051`.

---

## 5. Verify the deployment

Visit:

```text
https://your-domain/api/health
https://your-domain/api/config
https://your-domain/settings
```

Expected:

- `/api/health` returns `{"status":"ok","service":"RepoRead AI"}`.
- `/api/config` reports GitHub/Gemini configured status but never key values.
- `/settings` reports `runtime: available` for Node.

Then:

1. Open `/dashboard` and analyse a small public repository such as
   `https://github.com/pallets/flask`.
2. Open `/history` and confirm the analysis is saved.
3. Add `GEMINI_API_KEY` and restart, then ask a Student/Mentor question and
   generate a PR Studio draft.
4. Restart the container and reopen history to confirm persistence.

If the key is missing, `/api/ask` and `/api/pr/generate` return a real
`gemini_key_missing` error instead of fake content. That is expected.

---

## 6. Common problems

**`gemini_runtime_missing`**
Node was not copied into the image. Rebuild using the provided `Dockerfile`.

**`gemini_sdk_missing`**
`npm ci` did not run during build. Confirm `package.json` and the lockfile are
in the build context.

**History disappears after restart**
The volume is not persistent or `DATABASE_PATH` is not `/data/reporead.db`.

**Gemini rate limit / auth error**
Check the key in the platform dashboard, then redeploy or restart. The app
shows the provider's real error code.

**GitHub rate limit**
Add `GITHUB_TOKEN` in the platform dashboard and restart.

**Two instances / database locked**
Scale the service back to one instance. SQLite does not support multiple
concurrent writers across containers.
