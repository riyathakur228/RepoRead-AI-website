/* RepoRead AI — analysis dashboard: tree explorer, file cards, flow and setup guide. */
(function () {
  "use strict";

  const app = window.RepoRead || {};
  const api = app.api;
  const format = app.format || {};
  const el = app.el;
  const ui = app.ui || {};
  const toast = ui.toast || function () {};
  const copyText = ui.copyText || function () { return Promise.resolve(false); };
  const icon = ui.icon || function () { return document.createElement("span"); };
  const clear = ui.clear || function (node) { if (node) node.textContent = ""; };
  const debounce = ui.debounce || function (fn) { return fn; };
  const prettyLabel = ui.prettyLabel || function (value) { return String(value || ""); };

  if (!api || !el) return;

  const UNKNOWN_PREFIX = "[UNKNOWN";
  const CODE_EXTENSIONS = [
    ".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java",
    ".kt", ".kts", ".rb", ".php", ".cs", ".c", ".cpp", ".h", ".hpp", ".swift",
    ".dart", ".vue", ".svelte", ".sql", ".sh", ".ps1", ".yml", ".yaml", ".toml",
  ];

  const state = {
    analysisId: null,
    data: null,
    repoUrl: null,
    lastRepoUrl: null,
    abortController: null,
    progressTimer: null,
    progressStep: 0,
    tree: null,
    treeLoaded: false,
    treeLoading: false,
    treeError: null,
    nodesByPath: {},
    importantPaths: new Set(),
    filter: "",
    typeFilter: "all",
    selectedPath: null,
    fileCache: new Map(),
    fileRequestToken: 0,
    flowRendered: false,
    mermaidCode: "",
    isSample: false,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function setText(id, value, fallback) {
    const node = $(id);
    if (!node) return;
    const text = value === null || value === undefined || value === "" ? fallback : value;
    node.textContent = text === null || text === undefined ? "" : String(text);
  }

  function hide(node) {
    if (node) node.hidden = true;
  }

  function show(node) {
    if (node) node.hidden = false;
  }

  function textOr(value, fallback) {
    if (value === null || value === undefined) return fallback;
    const text = String(value).trim();
    return text ? text : fallback;
  }

  function basename(path) {
    return format.basename ? format.basename(path) : String(path || "").split("/").pop();
  }

  function toNumber(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : 0;
  }

  function normalizeRepoUrl(raw) {
    const value = String(raw || "").trim();
    if (!value) {
      throw new Error("Enter a public GitHub repository URL.");
    }
    const candidate = /^https?:\/\//i.test(value) ? value : "https://" + value;
    let parsed;
    try {
      parsed = new URL(candidate);
    } catch (error) {
      throw new Error("That is not a valid URL. Use https://github.com/owner/repo.");
    }
    if (parsed.protocol !== "https:") {
      throw new Error("Use an https://github.com URL.");
    }
    if (parsed.username || parsed.password || parsed.port) {
      throw new Error("Credentials and custom ports are not supported.");
    }
    const host = parsed.hostname.toLowerCase();
    if (host !== "github.com" && host !== "www.github.com") {
      throw new Error("Only github.com repository URLs are supported.");
    }
    const parts = parsed.pathname.split("/").filter(Boolean).map(decodeURIComponent);
    if (parts.length < 2) {
      throw new Error("Include both the owner and the repository name.");
    }
    const owner = parts[0];
    const repo = parts[1].replace(/\.git$/i, "");
    if (!/^[A-Za-z0-9_.-]+$/.test(owner) || !/^[A-Za-z0-9_.-]+$/.test(repo)) {
      throw new Error("The owner or repository name contains unsupported characters.");
    }
    if (owner.toLowerCase() === "www" || ["settings", "marketplace", "topics", "features"].includes(owner.toLowerCase())) {
      throw new Error("That GitHub page is not a repository.");
    }
    if (parts.length === 2) {
      return "https://github.com/" + owner + "/" + repo;
    }
    if (parts[2] !== "tree" || parts.length < 4) {
      throw new Error("Use the repository root URL. A /tree/<branch> URL is also accepted.");
    }
    const branch = parts.slice(3).join("/");
    if (!branch) {
      throw new Error("The branch in the URL is missing.");
    }
    return "https://github.com/" + owner + "/" + repo + "/tree/" + branch;
  }

  function repoLabelFromUrl(url) {
    try {
      const parsed = new URL(url);
      const parts = parsed.pathname.split("/").filter(Boolean);
      return parts.slice(0, 2).join("/");
    } catch (error) {
      return url;
    }
  }

  function buildSourceUrl() {
    const data = state.data;
    if (!data || !data.overview) return "#";
    const overview = data.overview;
    const branch = data.branch || overview.default_branch || "main";
    return (
      "https://github.com/" +
      encodeURIComponent(overview.owner) +
      "/" +
      encodeURIComponent(overview.repo_name) +
      "/tree/" +
      branch.split("/").map(encodeURIComponent).join("/")
    );
  }

  function buildAnalysisUrl() {
    if (!state.analysisId) return window.location.href;
    return window.location.origin + window.location.pathname + "?id=" + encodeURIComponent(state.analysisId);
  }

  function setUrl(params) {
    try {
      const url = new URL(window.location.href);
      url.search = "";
      Object.keys(params || {}).forEach(function (key) {
        if (params[key] !== null && params[key] !== undefined && params[key] !== "") {
          url.searchParams.set(key, params[key]);
        }
      });
      window.history.replaceState(null, "", url.pathname + (url.search ? url.search : ""));
    } catch (error) {
      /* History API is optional; the page still works without it. */
    }
  }

  function resetUrl() {
    try {
      window.history.replaceState(null, "", window.location.pathname);
    } catch (error) {
      /* Ignore. */
    }
  }

  /* ----------------------------------------------------------------------- */
  /* Loading and errors                                                       */
  /* ----------------------------------------------------------------------- */

  function hideAllStates() {
    hide($("emptyState"));
    hide($("analysisLoading"));
    hide($("analysisError"));
    hide($("analysisResult"));
  }

  function resetProgress(animate) {
    window.clearInterval(state.progressTimer);
    state.progressTimer = null;
    state.progressStep = 0;
    const steps = Array.prototype.slice.call(document.querySelectorAll("#progressSteps [data-step]"));
    steps.forEach(function (node, index) {
      node.classList.toggle("is-active", animate && index === 0);
      node.classList.toggle("is-done", false);
    });
    if (animate) {
      state.progressTimer = window.setInterval(function () {
        const items = Array.prototype.slice.call(document.querySelectorAll("#progressSteps [data-step]"));
        if (!items.length) return;
        if (state.progressStep < items.length - 1) {
          items[state.progressStep].classList.remove("is-active");
          items[state.progressStep].classList.add("is-done");
          state.progressStep += 1;
          items[state.progressStep].classList.add("is-active");
        }
      }, 1400);
    }
  }

  function finishProgress() {
    window.clearInterval(state.progressTimer);
    state.progressTimer = null;
    const items = Array.prototype.slice.call(document.querySelectorAll("#progressSteps [data-step]"));
    items.forEach(function (node) {
      node.classList.remove("is-active");
      node.classList.add("is-done");
    });
  }

  function showLoading(options) {
    const settings = options || {};
    hideAllStates();
    show($("analysisLoading"));
    setText("loadingTitle", settings.title, "Reading repository evidence…");
    setText("loadingSubtitle", settings.subtitle, "Fetching repository metadata, tree and selected files from GitHub.");
    const steps = $("progressSteps");
    if (steps) steps.hidden = settings.animate === false;
    resetProgress(settings.animate !== false);
    if (settings.animate === false) {
      const items = Array.prototype.slice.call(document.querySelectorAll("#progressSteps [data-step]"));
      items.forEach(function (node) {
        node.classList.add("is-done");
        node.classList.remove("is-active");
      });
    }
  }

  function showEmpty() {
    hideAllStates();
    show($("emptyState"));
    state.analysisId = null;
    state.data = null;
    setText("dashboardRepoUrl", "");
    resetUrl();
  }

  function showError(options) {
    const settings = options || {};
    hideAllStates();
    window.clearInterval(state.progressTimer);
    show($("analysisError"));
    setText("errorTitle", settings.title, "Something went wrong.");
    setText("errorMessage", settings.message, "The analysis could not be completed.");
    setText("errorCode", settings.code, "");
    setText("errorRepo", settings.repo, "");
    state.lastRepoUrl = settings.repoUrl || state.lastRepoUrl;
    const codeNode = $("errorCode");
    if (codeNode) codeNode.hidden = !settings.code;
    const repoNode = $("errorRepo");
    if (repoNode) repoNode.hidden = !settings.repo;
  }

  function friendlyError(error) {
    const code = (error && error.code) || "request_failed";
    const messages = {
      network_error: "Could not reach the RepoRead AI server. Check that the Flask app is running.",
      github_rate_limit:
        "GitHub's unauthenticated API rate limit was reached. Wait for the limit to reset, or add a GITHUB_TOKEN to the server environment.",
      github_not_found:
        "GitHub could not find that repository. Check the owner and repository name, and confirm that the repository is public.",
      github_forbidden:
        "GitHub refused the request. The repository may be private, or the server token may not have access.",
      github_timeout: "GitHub took too long to respond. Try again in a moment.",
      invalid_repo_url: "That URL is not a valid public GitHub repository URL.",
      empty_repository: "This repository has no files on the selected branch.",
      unsupported_file_type: "That file is binary and cannot be explained as text.",
      sensitive_file: "For safety, environment and secret-key files are not displayed.",
      file_not_found: "That file is not part of the stored repository tree.",
      analysis_not_found: "That saved analysis does not exist.",
      analysis_not_ready: "That analysis does not have its stored outputs yet.",
    };
    if (error instanceof app.ApiError && error.status === 429) {
      return messages.github_rate_limit;
    }
    return messages[code] || (error && error.message) || "The request failed.";
  }

  /* ----------------------------------------------------------------------- */
  /* Analysis lifecycle                                                       */
  /* ----------------------------------------------------------------------- */

  async function loadSampleRepository() {
    let sampleUrl = "";
    let sampleLabel = "";
    try {
      const config = await api.config();
      const sample = (config && config.sample_repository) || {};
      sampleUrl = sample.url || "";
      sampleLabel = sample.label || "";
    } catch (error) {
      sampleUrl = "https://github.com/pallets/flask";
      sampleLabel = "pallets/flask";
    }
    if (!sampleUrl) {
      showError({
        title: "No sample repository is configured.",
        message:
          "Set SAMPLE_REPO_URL in the server environment to choose which public repository the sample button loads.",
        code: "sample_not_configured",
      });
      return;
    }
    state.isSample = true;
    setText("sampleBadge", "Sample repository", "Sample repository");
    show($("sampleBadge"));
    const input = $("dashboardRepoUrl");
    if (input) input.value = sampleUrl;
    toast(
      "Loading the sample repository " + (sampleLabel || sampleUrl) + " live from GitHub.",
      "info",
      4200
    );
    startAnalysis(sampleUrl, true);
  }

  async function startAnalysis(repoUrl, isSample) {
    let normalized;
    try {
      normalized = normalizeRepoUrl(repoUrl);
    } catch (error) {
      showFormError(error.message);
      const input = $("dashboardRepoUrl");
      if (input) input.focus();
      return;
    }
    showFormError("");
    const input = $("dashboardRepoUrl");
    if (input) input.value = normalized;
    state.repoUrl = normalized;
    state.lastRepoUrl = normalized;
    state.analysisId = null;
    state.data = null;
    state.tree = null;
    state.treeLoaded = false;
    state.treeError = null;
    state.nodesByPath = {};
    state.importantPaths = new Set();
    state.selectedPath = null;
    state.fileCache = new Map();
    state.flowRendered = false;
    state.isSample = Boolean(isSample);
    const sampleBadge = $("sampleBadge");
    if (sampleBadge) sampleBadge.hidden = !state.isSample;

    if (state.abortController) state.abortController.abort();
    state.abortController = new AbortController();

    showLoading({
      title: "Reading " + repoLabelFromUrl(normalized) + "…",
      subtitle: "Fetching repository metadata, the file tree, documentation and manifests from GitHub.",
      animate: true,
    });

    try {
      const result = await api.analyze(normalized, { signal: state.abortController.signal });
      if (!result || !result.analysis_id) {
        throw new app.ApiError("The server returned an incomplete analysis.", { code: "invalid_response" });
      }
      finishProgress();
      state.analysisId = result.analysis_id;
      state.data = result;
      setUrl({ id: result.analysis_id });
      renderAnalysis(result);
      toast("Analysis saved to history.", "success");
    } catch (error) {
      if (error && error.name === "AbortError") {
        showEmpty();
        toast("Analysis display cancelled. It may still finish and appear in History.", "warning", 6000);
        return;
      }
      showError({
        title: "Analysis could not be completed.",
        message: friendlyError(error),
        code: error && error.code,
        repo: repoLabelFromUrl(normalized),
        repoUrl: normalized,
      });
    } finally {
      window.clearInterval(state.progressTimer);
      state.progressTimer = null;
      state.abortController = null;
    }
  }

  async function loadSavedAnalysis(id) {
    showLoading({
      title: "Opening saved analysis…",
      subtitle: "Loading the stored overview, tree, flow and setup guide from SQLite.",
      animate: false,
    });
    try {
      const result = await api.getAnalysis(id);
      if (!result) throw new app.ApiError("The saved analysis was empty.", { code: "invalid_response" });
      if (result.status === "failed") {
        const info = result.error || {};
        showError({
          title: "This saved analysis failed.",
          message: info.message || "The stored analysis did not complete.",
          code: info.code,
          repo: (result.owner || "") + "/" + (result.repo_name || ""),
          repoUrl: result.repo_url,
        });
        return;
      }
      if (result.status !== "completed" || !result.overview) {
        showError({
          title: "This analysis is still processing.",
          message: "The stored analysis does not have completed outputs yet. Refresh this page in a moment.",
          code: result.status || "processing",
          repo: (result.owner || "") + "/" + (result.repo_name || ""),
          repoUrl: result.repo_url,
        });
        return;
      }
      state.analysisId = result.analysis_id || Number(id);
      state.data = result;
      state.repoUrl = result.repo_url;
      state.lastRepoUrl = result.repo_url;
      state.tree = null;
      state.treeLoaded = false;
      state.treeError = null;
      state.nodesByPath = {};
      state.importantPaths = new Set();
      state.selectedPath = null;
      state.fileCache = new Map();
      state.flowRendered = false;
      renderAnalysis(result);
      setUrl({ id: state.analysisId });
    } catch (error) {
      showError({
        title: "Saved analysis could not be opened.",
        message: friendlyError(error),
        code: error && error.code,
        repo: "",
        repoUrl: "",
      });
    }
  }

  function showFormError(message) {
    const node = $("dashboardFormError");
    if (!node) return;
    node.textContent = message || "";
    node.hidden = !message;
    const input = $("dashboardRepoUrl");
    if (input) {
      input.classList.toggle("is-invalid", Boolean(message));
      input.setAttribute("aria-invalid", message ? "true" : "false");
    }
  }

  /* ----------------------------------------------------------------------- */
  /* Overview                                                                 */
  /* ----------------------------------------------------------------------- */

  function renderAnalysis(data) {
    const overview = data.overview || {};
    hideAllStates();
    show($("analysisResult"));

    const fullName = overview.full_name || (data.owner || "") + "/" + (data.repo_name || "");
    document.title = fullName + " — RepoRead AI";

    setText("repoOwner", overview.owner || data.owner, "owner");
    setText("repoName", overview.repo_name || data.repo_name, "repository");
    setText(
      "repoDescription",
      textOr(overview.description, "GitHub did not provide a description for this repository.")
    );

    const mode = data.analysis_mode || overview.analysis_mode || "heuristic";
    const modeBadge = $("analysisModeBadge");
    if (modeBadge) {
      modeBadge.textContent = mode === "ai" ? "AI-assisted" : "Heuristic mode";
      modeBadge.classList.toggle("is-ai", mode === "ai");
    }
    const ai = data.ai || {};
    const aiBadge = $("aiProviderBadge");
    if (aiBadge) {
      const aiLabel = ai.enabled
        ? textOr(ai.label, ai.provider && ai.provider !== "none" ? ai.provider : "AI configured")
        : "Deterministic fallback";
      aiBadge.textContent = aiLabel;
      aiBadge.title = ai.succeeded
        ? "The configured model returned validated structured output."
        : ai.enabled
          ? "The AI request was attempted but the deterministic output was used."
          : "No LLM key is configured on the server. Heuristics are being used.";
      aiBadge.classList.toggle("is-ai", mode === "ai");
    }

    setText("branchChip", overview.default_branch || data.branch, "main");
    setText("languageChip", overview.primary_language, "Language not reported");
    setText(
      "starsChip",
      format.compact ? format.compact(overview.stargazers_count || 0) + " stars" : String(overview.stargazers_count || 0) + " stars",
      "0 stars"
    );
    setText("licenseChip", overview.license, "No license");
    setText("analyzedAtChip", format.date ? format.date(data.created_at) : data.created_at, "—");

    const githubLink = $("githubLink");
    if (githubLink) githubLink.href = buildSourceUrl();

    setText("statFiles", format.number ? format.number(overview.file_count || 0) : String(overview.file_count || 0), "0");
    setText("statFolders", format.number ? format.number(overview.folder_count || 0) : String(overview.folder_count || 0), "0");
    setText(
      "statLanguages",
      String((overview.language_breakdown || []).length || Object.keys(overview.languages || {}).length),
      "0"
    );
    setText(
      "statImportant",
      format.number ? format.number(overview.important_file_count || (data.important_files || []).length) : String(overview.important_file_count || 0),
      "0"
    );
    setText(
      "statFlow",
      format.number
        ? format.number(overview.flow_node_count || (data.execution_flow && data.execution_flow.stats && data.execution_flow.stats.node_count) || 0)
        : String(overview.flow_node_count || 0),
      "0"
    );

    setText("treeRepoName", overview.repo_name || data.repo_name, "Repository");
    setText("treeRootLine", "", "");
    const rootLine = $("treeRootLine");
    if (rootLine) {
      clear(rootLine);
      rootLine.appendChild(el("span", { class: "root-dot", "aria-hidden": "true" }));
      rootLine.appendChild(
        el("span", { text: (overview.owner || data.owner || "") + " / " + (overview.repo_name || data.repo_name || "") })
      );
    }

    renderWarnings(data.warnings || []);
    renderArchitecture(overview, ai);
    renderLanguages(overview);
    renderFolders(overview);
    renderDetails(overview, data);
    renderImportantFiles(data.important_files || []);
    renderSetupGuide(data.setup_guide || {}, overview);
    renderSetupSources(data.setup_guide || {});

    /* Reset lazy panels for this analysis. */
    state.flowRendered = false;
    state.mermaidCode = "";
    const treeContainer = $("treeContainer");
    if (treeContainer) {
      clear(treeContainer);
      treeContainer.appendChild(
        el("div", { class: "tree-loading" }, el("span", { class: "mini-spinner" }), " Loading repository tree…")
      );
    }
    const flowFallback = $("flowFallback");
    if (flowFallback) hide(flowFallback);
    const mermaidWrap = $("mermaidWrap");
    if (mermaidWrap) show(mermaidWrap);
    const diagramLoading = $("diagramLoading");
    if (diagramLoading) show(diagramLoading);
    clear($("mermaidDiagram"));
    clear($("fallbackNodes"));
    clear($("flowEdgeList"));
    clear($("startupInfo"));
    clear($("flowNotes"));
    setText("flowDisclaimer", "");
    setText("flowNodeCount", "0");
    setText("flowImportCount", "0");
    setText("flowInferredCount", "0");
    setText("flowLanguages", "—");

    resetFilePanel();
    setActiveTab("overview");
  }

  function renderWarnings(warnings) {
    const strip = $("warningStrip");
    const list = $("warningList");
    if (!strip || !list) return;
    clear(list);
    const items = (warnings || []).filter(function (item) {
      return item && item.message;
    });
    if (!items.length) {
      hide(strip);
      return;
    }
    show(strip);
    items.forEach(function (item) {
      list.appendChild(
        el(
          "li",
          { class: item.severity === "info" ? "is-info" : "" },
          el("span", { text: item.message }),
          item.source ? el("code", { text: " " + item.source }) : null
        )
      );
    });
    const toggle = $("toggleWarningsBtn");
    if (toggle) {
      list.hidden = false;
      toggle.textContent = "Hide";
      toggle.setAttribute("aria-expanded", "true");
    }
  }

  function renderArchitecture(overview, ai) {
    const source = overview.architecture_summary_source || "heuristic";
    setText("architectureSource", source === "ai" ? "AI-assisted" : "Heuristic");
    setText(
      "architectureSummary",
      textOr(
        overview.architecture_summary,
        "No architecture summary could be produced from the available repository evidence."
      )
    );
    const notice = $("architectureNotice");
    if (notice) {
      notice.textContent = source === "ai"
        ? "AI-generated from supplied repository evidence. Verify architectural claims against the cited paths."
        : "Generated from repository metadata, the tree and parsed files. Verify against source paths.";
    }
    if (ai && ai.enabled && !ai.succeeded) {
      const target = $("architectureNotice");
      if (target) {
        target.textContent += " AI enrichment was requested but unavailable, so deterministic output was used.";
      }
    }
  }

  function renderLanguages(overview) {
    const container = $("languageBars");
    if (!container) return;
    clear(container);
    const items = overview.language_breakdown || [];
    if (!items.length) {
      container.appendChild(
        el("p", {
          class: "chip-empty",
          text: "GitHub did not report language statistics for this repository.",
        })
      );
      setText("languageNote", "No language data was returned by the GitHub languages endpoint.");
      return;
    }
    items.slice(0, 10).forEach(function (item) {
      const percent = Number(item.percent);
      const safePercent = Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : 0;
      container.appendChild(
        el(
          "div",
          { class: "language-row" },
          el(
            "div",
            { class: "language-row-head" },
            el("span", { text: item.name || "Unknown" }),
            el("strong", { text: safePercent.toFixed(1) + "%" })
          ),
          el(
            "div",
            { class: "language-track" },
            el("div", {
              class: "language-fill",
              style: { width: Math.max(safePercent, safePercent > 0 ? 2 : 0) + "%" },
            })
          )
        )
      );
    });
    const note = items.length > 10
      ? "Showing the top 10 of " + items.length + " languages reported by GitHub."
      : "Language percentages are based on GitHub's language endpoint.";
    setText("languageNote", note);
  }

  function renderFolders(overview) {
    const container = $("folderList");
    if (!container) return;
    clear(container);
    const folders = overview.important_folders || [];
    if (!folders.length) {
      container.appendChild(
        el("p", { class: "chip-empty", text: "No notable folders were identified from the repository tree." })
      );
      return;
    }
    folders.forEach(function (folder) {
      container.appendChild(
        el(
          "div",
          { class: "folder-item" + (folder.documented ? "" : " is-undocumented") },
          el("span", { class: "folder-item-icon", "aria-hidden": "true" }, icon("folder")),
          el(
            "div",
            { style: { "min-width": "0" } },
            el("strong", { text: folder.path || "/" }),
            el("p", {
              text: textOr(folder.description, "No documentation description was found for this folder."),
            })
          ),
          el("span", {
            class: "folder-count",
            text: format.number ? format.number(folder.file_count || 0) + " files" : String(folder.file_count || 0) + " files",
          })
        )
      );
    });
  }

  function addDetail(list, label, value) {
    if (value === null || value === undefined || value === "") return;
    list.appendChild(
      el("div", {}, el("dt", { text: label }), el("dd", { text: String(value) }))
    );
  }

  function renderDetails(overview, data) {
    const list = $("detailList");
    if (!list) return;
    clear(list);
    addDetail(list, "Repository", overview.full_name || "—");
    addDetail(list, "Default branch", overview.default_branch || data.branch || "—");
    addDetail(list, "Primary language", overview.primary_language || "Not reported");
    addDetail(list, "Files in tree", format.number ? format.number(overview.file_count || 0) : overview.file_count);
    addDetail(list, "Folders in tree", format.number ? format.number(overview.folder_count || 0) : overview.folder_count);
    addDetail(list, "README", overview.readme_path || "Not found");
    addDetail(list, "License", overview.license || "Not declared");
    addDetail(list, "Stars", format.number ? format.number(overview.stargazers_count || 0) : overview.stargazers_count);
    addDetail(list, "Forks", format.number ? format.number(overview.forks_count || 0) : overview.forks_count);
    addDetail(list, "Open issues", format.number ? format.number(overview.open_issues_count || 0) : overview.open_issues_count);
    addDetail(list, "Created", format.date ? format.date(overview.created_at, { day: "2-digit", month: "short", year: "numeric" }) : overview.created_at);
    addDetail(list, "Last push", format.date ? format.date(overview.pushed_at, { day: "2-digit", month: "short", year: "numeric" }) : overview.pushed_at);
    if (Array.isArray(overview.topics) && overview.topics.length) {
      addDetail(list, "Topics", overview.topics.slice(0, 10).join(", "));
    }
    addDetail(list, "Archived", overview.archived ? "Yes" : "No");
    addDetail(list, "Analysis mode", (data.analysis_mode || overview.analysis_mode) === "ai" ? "AI-assisted" : "Deterministic heuristics");
    const ai = data.ai || {};
    addDetail(list, "AI provider", ai.enabled ? textOr(ai.label, ai.provider) : "Not configured");
    addDetail(list, "Generated", format.date ? format.date(overview.generated_at) : overview.generated_at);
    if (!list.children.length) {
      list.appendChild(el("p", { class: "chip-empty", text: "No repository metadata was stored." }));
    }
  }

  /* ----------------------------------------------------------------------- */
  /* Tabs                                                                     */
  /* ----------------------------------------------------------------------- */

  function setActiveTab(name) {
    const tabs = Array.prototype.slice.call(document.querySelectorAll(".workspace-tab"));
    const panels = Array.prototype.slice.call(document.querySelectorAll(".workspace-panel"));
    tabs.forEach(function (tab) {
      const active = tab.dataset.tab === name;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.setAttribute("tabindex", active ? "0" : "-1");
    });
    panels.forEach(function (panel) {
      const active = panel.dataset.panel === name;
      panel.classList.toggle("is-active", active);
      panel.hidden = !active;
    });
    if (name === "explorer") ensureTree();
    if (name === "flow") renderFlow();
  }

  function bindTabs() {
    const tabs = Array.prototype.slice.call(document.querySelectorAll(".workspace-tab"));
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        setActiveTab(tab.dataset.tab);
      });
      tab.addEventListener("keydown", function (event) {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
        event.preventDefault();
        const index = tabs.indexOf(tab);
        const next = event.key === "ArrowRight"
          ? tabs[(index + 1) % tabs.length]
          : tabs[(index - 1 + tabs.length) % tabs.length];
        next.focus();
        setActiveTab(next.dataset.tab);
      });
    });
  }

  /* ----------------------------------------------------------------------- */
  /* Important files                                                          */
  /* ----------------------------------------------------------------------- */

  function renderImportantFiles(items) {
    const grid = $("importantGrid");
    if (!grid) return;
    clear(grid);
    state.importantPaths = new Set((items || []).map(function (item) { return item.path; }));
    setText(
      "importantCount",
      (format.number ? format.number((items || []).length) : String((items || []).length)) +
        ((items || []).length === 1 ? " file" : " files")
    );
    if (!items || !items.length) {
      grid.appendChild(
        el("div", {
          class: "panel-empty",
          text: "No strong important-file signals were found. You can still browse every file in the Explorer.",
        })
      );
      return;
    }
    items.forEach(function (item) {
      const card = el(
        "button",
        {
          class: "important-card",
          type: "button",
          title: "Open " + item.path + " in the explorer",
          onclick: function () {
            openFile(item.path);
          },
        },
        el(
          "div",
          { class: "important-card-head" },
          el(
            "div",
            { class: "important-path" },
            el("span", { class: "tree-icon", "aria-hidden": "true" }, icon("file")),
            el(
              "div",
              { style: { "min-width": "0" } },
              el("strong", { text: item.path }),
              el("small", { text: textOr(item.file_type, "File") + (item.size ? " · " + format.bytes(item.size) : "") })
            )
          ),
          el("span", { class: "important-score", text: "score " + toNumber(item.score) })
        ),
        el("p", { class: "reason", text: textOr(item.reason, "Selected from repository evidence.") }),
        el(
          "div",
          { class: "important-card-foot" },
          el(
            "span",
            { class: "entry-flag" + (item.is_likely_entry_point ? "" : " is-quiet"), hidden: !item.is_likely_entry_point },
            "Entry-point candidate"
          ),
          el("span", { text: "Open explanation →" })
        )
      );
      grid.appendChild(card);
    });
  }

  /* ----------------------------------------------------------------------- */
  /* Explorer tree                                                            */
  /* ----------------------------------------------------------------------- */

  function isCodePath(path) {
    const lower = String(path || "").toLowerCase();
    return CODE_EXTENSIONS.some(function (extension) { return lower.endsWith(extension); });
  }

  const DOC_EXTENSIONS = [".md", ".rst", ".txt", ".adoc", ".org"];
  const CONFIG_EXTENSIONS = [
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env",
    ".properties", ".xml", ".lock", ".sum", ".editorconfig", ".gitignore",
  ];
  const DATA_EXTENSIONS = [
    ".csv", ".tsv", ".jsonl", ".sql", ".db", ".sqlite", ".parquet", ".png",
    ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".woff", ".woff2", ".ttf",
    ".pdf", ".mp4", ".mp3", ".wav",
  ];

  /** Classify a file so the explorer can filter by type. */
  function fileCategory(path) {
    const lower = String(path || "").toLowerCase();
    const name = lower.split("/").pop() || "";
    if (isCodePath(lower)) return "code";
    if (DOC_EXTENSIONS.some(function (ext) { return lower.endsWith(ext); })) return "docs";
    if (CONFIG_EXTENSIONS.some(function (ext) { return lower.endsWith(ext); })) return "config";
    if (DATA_EXTENSIONS.some(function (ext) { return lower.endsWith(ext); })) return "data";
    if (name.startsWith("dockerfile") || name === "makefile" || name.endsWith(".mk")) return "config";
    if (name.startsWith(".")) return "config";
    return "other";
  }

  function matchesTypeFilter(node) {
    if (state.typeFilter === "all") return true;
    if (node.type === "file") return fileCategory(node.path) === state.typeFilter;
    // Keep a folder when it still contains something that matches.
    return (node.children || []).some(function (child) {
      return matchesTypeFilter(child);
    });
  }

  function treeItem(node, depth) {
    const isFolder = node.type === "folder";
    const button = el(
      "button",
      {
        class:
          "tree-item " +
          (isFolder ? "is-folder" : "is-file") +
          (!isFolder && isCodePath(node.path) ? " is-code" : ""),
        type: "button",
        style: { "--depth": String(depth) },
        dataset: { path: node.path },
        title: node.path,
        "aria-label": (isFolder ? "Folder " : "File ") + node.path,
      },
      isFolder
        ? el("span", { class: "tree-chevron", "aria-hidden": "true" }, icon("chevron"))
        : el("span", { class: "tree-chevron", "aria-hidden": "true" }),
      el("span", { class: "tree-icon", "aria-hidden": "true" }, icon(isFolder ? "folder" : "file")),
      el("span", { class: "tree-name", text: node.name }),
      state.importantPaths.has(node.path)
        ? el("span", { class: "tree-badge", text: "key", title: "Ranked as an important file" })
        : null
    );
    return button;
  }

  function renderTree() {
    const container = $("treeContainer");
    if (!container || !state.tree) return;
    clear(container);
    state.nodesByPath = {};
    const list = el("ul", { class: "tree-list", role: "group" });
    const rootChildren = (state.tree.children || []).slice();
    if (!rootChildren.length) {
      container.appendChild(el("div", { class: "tree-empty", text: "The repository tree is empty." }));
      return;
    }
    rootChildren.forEach(function (child) {
      if (!matchesTypeFilter(child)) return;
      list.appendChild(buildTreeNode(child, 0));
    });
    if (!list.children.length) {
      container.appendChild(
        el("div", {
          class: "tree-empty",
          text: "No files match this filter. Choose a different file type.",
        })
      );
      return;
    }
    container.appendChild(list);
    updateSelectedTreeItem();
  }

  function buildTreeNode(node) {
    const depth = String(node.path || "").split("/").length - 1;
    const item = el("li", { role: "treeitem" });
    const button = treeItem(node, Math.max(0, depth));
    item.appendChild(button);
    state.nodesByPath[node.path] = node;

    if (node.type === "folder") {
      button.setAttribute("aria-expanded", "false");
      const childList = el("ul", { class: "tree-list", role: "group", hidden: true });
      item.appendChild(childList);
      let built = false;
      button.addEventListener("click", function () {
        if (!built) {
          (node.children || []).forEach(function (child) {
            if (!matchesTypeFilter(child)) return;
            childList.appendChild(buildTreeNode(child));
          });
          built = true;
        }
        const open = button.classList.toggle("is-open");
        button.setAttribute("aria-expanded", open ? "true" : "false");
        childList.hidden = !open;
      });
    } else {
      button.addEventListener("click", function () {
        selectFile(node.path);
      });
    }
    return item;
  }

  function flattenNodes(node, files, folders) {
    const children = node.children || [];
    children.forEach(function (child) {
      if (child.type === "file") {
        files.push(child);
      } else {
        folders.push(child);
        flattenNodes(child, files, folders);
      }
    });
  }

  function renderFilteredTree(query) {
    const container = $("treeContainer");
    if (!container || !state.tree) return;
    clear(container);
    const needle = query.trim().toLowerCase();
    const files = [];
    const folders = [];
    flattenNodes(state.tree, files, folders);
    const matches = folders
      .filter(function (node) { return node.path.toLowerCase().includes(needle); })
      .map(function (node) { return { node: node, folder: true }; })
      .concat(
        files
          .filter(function (node) { return node.path.toLowerCase().includes(needle); })
          .map(function (node) { return { node: node, folder: false }; })
      );

    if (!matches.length) {
      container.appendChild(
        el("div", { class: "tree-empty", text: "No path matches “" + query.trim() + "”." })
      );
      return;
    }
    const list = el("ul", { class: "tree-list", role: "group" });
    matches.slice(0, 400).forEach(function (entry) {
      const node = entry.node;
      const button = el(
        "button",
        {
          class: "tree-item is-match " + (entry.folder ? "is-folder" : "is-file") + (!entry.folder && isCodePath(node.path) ? " is-code" : ""),
          type: "button",
          style: { "--depth": "0" },
          dataset: { path: node.path },
          title: node.path,
        },
        el("span", { class: "tree-chevron", "aria-hidden": "true" }),
        el("span", { class: "tree-icon", "aria-hidden": "true" }, icon(entry.folder ? "folder" : "file")),
        el("span", { class: "tree-name", text: node.path }),
        state.importantPaths.has(node.path)
          ? el("span", { class: "tree-badge", text: "key" })
          : null
      );
      if (entry.folder) {
        button.addEventListener("click", function () {
          clearSearch();
          const target = state.nodesByPath[node.path];
          if (target) {
            /* The matching folder is rendered in the normal tree; expand it by simulating a click. */
            const selector = '.tree-item[data-path="' + cssEscape(node.path) + '"]';
            const original = document.querySelector(selector);
            if (original) original.click();
          }
        });
      } else {
        button.addEventListener("click", function () {
          selectFile(node.path);
        });
      }
      list.appendChild(el("li", { role: "treeitem" }, button));
    });
    if (matches.length > 400) {
      list.appendChild(
        el("li", { class: "tree-empty", text: "Showing the first 400 of " + matches.length + " matches. Refine the filter." })
      );
    }
    container.appendChild(list);
    updateSelectedTreeItem();
  }

  function cssEscape(value) {
    if (window.CSS && typeof window.CSS.escape === "function") return window.CSS.escape(value);
    return String(value).replace(/["\\]/g, "\\$&");
  }

  function clearSearch() {
    const input = $("treeSearch");
    if (input) input.value = "";
    state.filter = "";
    const clearButton = $("clearTreeSearch");
    if (clearButton) clearButton.hidden = true;
    renderTree();
  }

  function ensureTree() {
    if (state.treeLoaded) {
      if (state.filter) renderFilteredTree(state.filter);
      return Promise.resolve(state.tree);
    }
    if (state.treeLoading) return state.treeLoading;
    if (!state.analysisId) return Promise.resolve(null);

    const container = $("treeContainer");
    if (container) {
      clear(container);
      container.appendChild(
        el("div", { class: "tree-loading" }, el("span", { class: "mini-spinner" }), " Loading repository tree…")
      );
    }
    state.treeLoading = api
      .getTree(state.analysisId)
      .then(function (payload) {
        state.tree = payload.tree || null;
        state.treeLoaded = Boolean(state.tree);
        state.treeError = null;
        setText("treeFileCount", format.number ? format.number(payload.file_count || 0) + " files" : String(payload.file_count || 0) + " files");
        setText(
          "treeTruncationNote",
          payload.truncated
            ? "The tree was truncated by the configured limit; some paths may be missing."
            : "",
          ""
        );
        renderTree();
        return state.tree;
      })
      .catch(function (error) {
        state.treeError = error;
        state.treeLoaded = false;
        const target = $("treeContainer");
        if (target) {
          clear(target);
          target.appendChild(
            el(
              "div",
              { class: "tree-empty" },
              el("p", { text: "The repository tree could not be loaded." }),
              el("p", { text: friendlyError(error), class: "muted-note" }),
              el(
                "button",
                {
                  class: "btn btn-ghost btn-sm",
                  type: "button",
                  onclick: function () {
                    state.treeLoading = null;
                    ensureTree();
                  },
                },
                "Try again"
              )
            )
          );
        }
        throw error;
      })
      .finally(function () {
        state.treeLoading = null;
      });
    return state.treeLoading;
  }

  function updateSelectedTreeItem() {
    const items = Array.prototype.slice.call(document.querySelectorAll("#treeContainer .tree-item[data-path]"));
    items.forEach(function (item) {
      item.classList.toggle("is-selected", item.dataset.path === state.selectedPath);
    });
  }

  function openFile(path) {
    setActiveTab("explorer");
    ensureTree()
      .then(function () {
        selectFile(path);
      })
      .catch(function () {
        /* Error already rendered in the tree panel. */
      });
  }

  function resetFilePanel() {
    state.selectedPath = null;
    hide($("fileLoading"));
    hide($("fileError"));
    hide($("fileContent"));
    show($("fileEmptyState"));
    updateSelectedTreeItem();
  }

  function showFileLoading(message, detail) {
    hide($("fileEmptyState"));
    hide($("fileError"));
    hide($("fileContent"));
    show($("fileLoading"));
    const loading = $("fileLoading");
    if (loading) {
      const strong = loading.querySelector("strong");
      const paragraph = loading.querySelector("p");
      if (strong) strong.textContent = message || "Reading file evidence…";
      if (paragraph) paragraph.textContent = detail || "Fetching the file from GitHub and preparing its explanation.";
    }
  }

  function showFileError(message, path) {
    hide($("fileEmptyState"));
    hide($("fileLoading"));
    hide($("fileContent"));
    show($("fileError"));
    setText("fileErrorMessage", message, "The file explanation could not be prepared.");
    state.selectedPath = path || state.selectedPath;
    updateSelectedTreeItem();
  }

  function selectFile(path, force, detail) {
    if (!path) return;
    const useForce = Boolean(force);
    const level = detail === "detailed" ? "detailed" : "brief";
    state.selectedPath = path;
    updateSelectedTreeItem();

    const cached = state.fileCache.get(path);
    if (cached && !useForce) {
      if (level === "brief" || cached.detail_level === "detailed") {
        renderFile(cached);
        return;
      }
    }

    const token = ++state.fileRequestToken;
    showFileLoading(
      useForce ? "Regenerating explanation…" : "Reading file evidence…",
      useForce
        ? "Fetching the latest file content and producing a fresh explanation."
        : "Fetching the file from GitHub and preparing its explanation."
    );

    const request =
      useForce || level === "detailed"
        ? api.explainFile(state.analysisId, path, level)
        : api.getFile(state.analysisId, path);
    request
      .then(function (payload) {
        if (token !== state.fileRequestToken) return;
        const file = payload && payload.file ? payload.file : payload;
        if (!file) throw new Error("The server returned no file explanation.");
        state.fileCache.set(path, file);
        renderFile(file);
      })
      .catch(function (error) {
        if (token !== state.fileRequestToken) return;
        showFileError(friendlyError(error), path);
      });
  }

  function fileBadgeLabel(file) {
    const name = basename(file.path);
    const lower = name.toLowerCase();
    if (lower === "dockerfile" || lower.startsWith("dockerfile.")) return "DOCK";
    if (lower === "makefile") return "MAKE";
    if (lower.startsWith("readme")) return "MD";
    if (lower.startsWith("license") || lower.startsWith("licence")) return "LIC";
    const match = name.match(/\.([A-Za-z0-9]+)$/);
    if (!match) return "TXT";
    const extension = match[1].toUpperCase();
    return extension.length > 4 ? extension.slice(0, 4) : extension;
  }

  function renderFile(file) {
    hide($("fileEmptyState"));
    hide($("fileLoading"));
    hide($("fileError"));
    show($("fileContent"));

    setText("fileTypeIcon", fileBadgeLabel(file), "TXT");
    setText("fileName", basename(file.path), "file");
    setText("filePath", file.path, "path");
    setText("fileTypeChip", textOr(file.file_type, "File"));
    setText("fileConfidenceChip", prettyLabel(file.confidence || "medium") + " confidence");
    setText("fileSourceChip", file.is_ai ? "AI-assisted" : "Heuristic");
    setText("filePurpose", textOr(file.purpose, "No purpose could be derived from this file."));
    setText("fileSummary", textOr(file.summary, "No explanation could be derived from this file."));

    const aiChip = $("fileAiChip");
    if (aiChip) aiChip.hidden = !file.is_ai;
    setText(
      "fileAiNote",
      file.ai_note ||
        (file.is_ai
          ? "AI-assisted explanation grounded in the supplied file content."
          : "Deterministic explanation parsed from the file. No AI model was used for this card.")
    );

    const sourceLink = $("fileSourceLink");
    if (sourceLink) {
      sourceLink.href = file.source_url || buildSourceUrl();
      sourceLink.hidden = !file.source_url;
    }

    const symbols = $("fileSymbols");
    if (symbols) {
      clear(symbols);
      const items = file.important_symbols || [];
      if (!items.length) {
        symbols.appendChild(el("span", { class: "chip-empty", text: "No supported symbols were parsed." }));
      } else {
        items.forEach(function (item) {
          symbols.appendChild(
            el(
              "span",
              { class: "code-chip", title: (item.kind || "symbol") + (item.line ? " at line " + item.line : "") },
              el("span", { text: item.name || "symbol" }),
              el("span", { class: "chip-kind", text: item.kind || "symbol" }),
              item.line ? el("span", { class: "chip-line", text: "L" + item.line }) : null
            )
          );
        });
      }
    }

    const imports = $("fileImports");
    if (imports) {
      clear(imports);
      const items = file.imports || [];
      if (!items.length) {
        imports.appendChild(el("span", { class: "chip-empty", text: "No imports were detected in this file." }));
      } else {
        items.forEach(function (item) {
          imports.appendChild(
            el(
              "span",
              { class: "code-chip", title: (item.kind || "import") + (item.line ? " at line " + item.line : "") },
              el("span", { text: item.module || "module" }),
              el("span", { class: "chip-kind", text: item.kind || "import" }),
              item.line ? el("span", { class: "chip-line", text: "L" + item.line }) : null
            )
          );
        });
      }
    }

    const related = $("fileRelated");
    if (related) {
      clear(related);
      const items = file.related_files || [];
      if (!items.length) {
        related.appendChild(
          el("span", { class: "chip-empty", text: "No matching repository paths were resolved for its imports." })
        );
      } else {
        items.forEach(function (path) {
          related.appendChild(
            el(
              "button",
              {
                class: "related-link",
                type: "button",
                title: "Open " + path,
                onclick: function () {
                  selectFile(path);
                },
              },
              icon("link"),
              el("span", { text: path })
            )
          );
        });
      }
    }

    state.selectedPath = file.path;
    updateSelectedTreeItem();
  }

  /* ----------------------------------------------------------------------- */
  /* Execution flow                                                           */
  /* ----------------------------------------------------------------------- */

  function safeDiagramLabel(value, limit) {
    return String(value == null ? "" : value)
      .replace(/["<>]/g, "")
      .replace(/[|#]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, Number(limit) || 70);
  }

  function buildMermaidCode(flow) {
    const nodes = flow.nodes || [];
    const edges = flow.edges || [];
    const lines = ["flowchart TD"];
    nodes.forEach(function (node) {
      if (!node || !node.id) return;
      const safeId = String(node.id).replace(/[^A-Za-z0-9_]/g, "_");
      const label = safeDiagramLabel(node.label || basename(node.path) || "Module", 60) || "Module";
      lines.push("  " + safeId + '["' + label + '"]');
    });
    edges.forEach(function (edge) {
      if (!edge || !edge.from || !edge.to) return;
      const from = String(edge.from).replace(/[^A-Za-z0-9_]/g, "_");
      const to = String(edge.to).replace(/[^A-Za-z0-9_]/g, "_");
      const label = safeDiagramLabel(edge.label || edge.type || "link", 44);
      const arrow = edge.type === "inferred" ? "-.->" : "-->";
      lines.push("  " + from + " " + arrow + "|" + label + "| " + to);
    });
    lines.push("  classDef entry fill:#3a2f12,stroke:#d4af37,color:#f5f0e3,stroke-width:1.5px;");
    lines.push("  classDef file fill:#1c1c1c,stroke:#4a4232,color:#f5f5f5,stroke-width:1px;");
    lines.push("  classDef startup fill:#241d0a,stroke:#f5d76e,color:#f5d76e,stroke-width:1.5px;");
    nodes.forEach(function (node) {
      if (!node || !node.id) return;
      const safeId = String(node.id).replace(/[^A-Za-z0-9_]/g, "_");
      const className = node.kind === "startup" ? "startup" : node.kind === "entry" ? "entry" : "file";
      lines.push("  class " + safeId + " " + className + ";");
    });
    // Clicking a node opens that file in the explorer (G04/G05 traceability).
    nodes.forEach(function (node) {
      if (!node || !node.id || !node.path) return;
      const safeId = String(node.id).replace(/[^A-Za-z0-9_]/g, "_");
      lines.push('  click ' + safeId + ' call openFlowNode("' + safeId + '")');
    });
    return lines.join("\n");
  }

  function nodeLabel(flow, id) {
    const node = (flow.nodes || []).find(function (item) { return item.id === id; });
    if (!node) return id || "unknown";
    return node.path || node.label || node.id;
  }

  /* ----------------------------------------------------------------------- */
  /* Flow viewport: zoom, pan, fit-to-screen and clickable nodes              */
  /* ----------------------------------------------------------------------- */

  const flowView = {
    scale: 1,
    x: 0,
    y: 0,
    dragging: false,
    startX: 0,
    startY: 0,
    originX: 0,
    originY: 0,
    moved: false,
  };

  function flowSvg() {
    const holder = $("mermaidDiagram");
    return holder ? holder.querySelector("svg") : null;
  }

  function applyFlowTransform() {
    const svg = flowSvg();
    if (!svg) return;
    svg.style.transformOrigin = "0 0";
    svg.style.transform =
      "translate(" + flowView.x + "px, " + flowView.y + "px) scale(" + flowView.scale + ")";
    svg.style.maxWidth = "none";
    const label = $("flowZoomLabel");
    if (label) label.textContent = Math.round(flowView.scale * 100) + "%";
  }

  function setFlowScale(next, anchor) {
    const clamped = Math.min(3, Math.max(0.25, next));
    if (anchor) {
      const ratio = clamped / flowView.scale;
      flowView.x = anchor.x - (anchor.x - flowView.x) * ratio;
      flowView.y = anchor.y - (anchor.y - flowView.y) * ratio;
    }
    flowView.scale = clamped;
    applyFlowTransform();
  }

  function fitFlowToScreen() {
    const svg = flowSvg();
    const holder = $("mermaidDiagram");
    if (!svg || !holder) return;
    let width = svg.viewBox && svg.viewBox.baseVal ? svg.viewBox.baseVal.width : 0;
    let height = svg.viewBox && svg.viewBox.baseVal ? svg.viewBox.baseVal.height : 0;
    if (!width || !height) {
      width = svg.getBoundingClientRect().width || 1;
      height = svg.getBoundingClientRect().height || 1;
    }
    const rect = holder.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const target = Math.min(rect.width / width, rect.height / height, 1.5);
    flowView.scale = Math.max(0.2, target);
    flowView.x = Math.round((rect.width - width * flowView.scale) / 2);
    flowView.y = Math.round((rect.height - height * flowView.scale) / 2);
    applyFlowTransform();
  }

  function resetFlowView() {
    flowView.scale = 1;
    flowView.x = 0;
    flowView.y = 0;
    applyFlowTransform();
  }

  function bindFlowViewport() {
    const holder = $("mermaidDiagram");
    if (holder) {
      holder.addEventListener(
        "wheel",
        function (event) {
          if (!flowSvg()) return;
          event.preventDefault();
          const rect = holder.getBoundingClientRect();
          setFlowScale(
            flowView.scale + (event.deltaY < 0 ? 0.12 : -0.12),
            { x: event.clientX - rect.left, y: event.clientY - rect.top }
          );
        },
        { passive: false }
      );

      holder.addEventListener("pointerdown", function (event) {
        if (event.button !== 0) return;
        flowView.dragging = true;
        flowView.moved = false;
        flowView.startX = event.clientX;
        flowView.startY = event.clientY;
        flowView.originX = flowView.x;
        flowView.originY = flowView.y;
        holder.classList.add("is-panning");
      });

      window.addEventListener("pointermove", function (event) {
        if (!flowView.dragging) return;
        const dx = event.clientX - flowView.startX;
        const dy = event.clientY - flowView.startY;
        if (Math.abs(dx) > 3 || Math.abs(dy) > 3) flowView.moved = true;
        flowView.x = flowView.originX + dx;
        flowView.y = flowView.originY + dy;
        applyFlowTransform();
      });

      window.addEventListener("pointerup", function () {
        if (!flowView.dragging) return;
        flowView.dragging = false;
        if (holder) holder.classList.remove("is-panning");
      });
    }

    const zoomIn = $("flowZoomInBtn");
    if (zoomIn) {
      zoomIn.addEventListener("click", function () {
        setFlowScale(flowView.scale + 0.15);
      });
    }
    const zoomOut = $("flowZoomOutBtn");
    if (zoomOut) {
      zoomOut.addEventListener("click", function () {
        setFlowScale(flowView.scale - 0.15);
      });
    }
    const fit = $("flowFitBtn");
    if (fit) {
      fit.addEventListener("click", function () {
        fitFlowToScreen();
        toast("Diagram fitted to the panel.", "info", 1800);
      });
    }
    const reset = $("flowResetBtn");
    if (reset) {
      reset.addEventListener("click", function () {
        resetFlowView();
      });
    }
  }

  /** Mermaid click callback: open the clicked node's file in the explorer. */
  function openFlowNode(nodeId) {
    if (!state.data) return;
    const flow = state.data.execution_flow || {};
    const node = (flow.nodes || []).find(function (item) { return item.id === nodeId; });
    if (!node) return;
    if (!node.path) {
      toast("That node is a command, not a file. Open the setup guide for the command.", "info");
      return;
    }
    selectFile(node.path);
    const panel = $("filePanel");
    if (panel && panel.scrollIntoView) {
      panel.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  window.openFlowNode = openFlowNode;

  function renderFlowFallback(flow, reason) {
    const wrap = $("mermaidWrap");
    const fallback = $("flowFallback");
    const nodes = $("fallbackNodes");
    if (wrap) hide(wrap);
    if (fallback) show(fallback);
    if (!nodes) return;
    clear(nodes);
    if (reason) {
      nodes.appendChild(el("p", { class: "muted-note", text: reason }));
    }
    const edges = flow.edges || [];
    if (!edges.length) {
      nodes.appendChild(
        el("p", { class: "chip-empty", text: "No module connections were detected among the parsed files." })
      );
      return;
    }
    edges.forEach(function (edge) {
      const inferred = edge.type === "inferred";
      nodes.appendChild(
        el(
          "div",
          { class: "fallback-edge" },
          el("span", { text: nodeLabel(flow, edge.from) }),
          el("span", { class: "edge-arrow" + (inferred ? " inferred" : ""), text: inferred ? "⇢" : "→" }),
          el("span", { text: nodeLabel(flow, edge.to) }),
          el("span", {
            class: "edge-type " + (inferred ? "inferred" : "import"),
            text: inferred ? "inferred" : "import",
          })
        )
      );
    });
  }

  async function renderFlow() {
    if (!state.data) return;
    const flow = state.data.execution_flow || {};
    const stats = flow.stats || {};
    setText("flowNodeCount", format.number ? format.number(stats.node_count || (flow.nodes || []).length) : String(stats.node_count || 0));
    setText("flowImportCount", format.number ? format.number(stats.detected_import_edges || 0) : String(stats.detected_import_edges || 0));
    setText("flowInferredCount", format.number ? format.number(stats.inferred_edges || 0) : String(stats.inferred_edges || 0));
    setText("flowLanguages", (stats.languages || []).join(", "), "—");
    renderStartupInfo(flow);
    renderEdgeList(flow);
    renderFlowNotes(flow);

    if (state.flowRendered) return;
    state.flowRendered = true;

    const nodes = flow.nodes || [];
    state.mermaidCode = buildMermaidCode(flow);
    if (!nodes.length) {
      renderFlowFallback(flow, "No source files were parsed, so no module graph could be built from evidence.");
      return;
    }

    const loading = $("diagramLoading");
    if (loading) show(loading);
    const wrap = $("mermaidWrap");
    if (wrap) show(wrap);
    const fallback = $("flowFallback");
    if (fallback) hide(fallback);

    try {
      if (!window.mermaid) throw new Error("Mermaid is unavailable.");
      const mermaid = window.mermaid;
      mermaid.initialize({
        startOnLoad: false,
        // "antiscript" keeps HTML in labels encoded while still allowing the
        // click callbacks used to open a file from the diagram.
        securityLevel: "antiscript",
        theme: "dark",
        themeVariables: {
          fontFamily: "Inter, system-ui, sans-serif",
          primaryColor: "#1c1c1c",
          primaryTextColor: "#f5f5f5",
          primaryBorderColor: "#4a4232",
          lineColor: "#d4af37",
          secondaryColor: "#f5d76e",
          tertiaryColor: "#141414",
          background: "#090909",
          mainBkg: "#1c1c1c",
          nodeBorder: "#4a4232",
          clusterBkg: "#141414",
          titleColor: "#f5f5f5",
          edgeLabelBackground: "#141414",
        },
        flowchart: { curve: "basis", htmlLabels: false, useMaxWidth: false },
      });
      const rendered = await mermaid.render("repoReadFlowDiagram", state.mermaidCode);
      const target = $("mermaidDiagram");
      if (target) target.innerHTML = rendered.svg;
      if (loading) hide(loading);
      flowView.scale = 1;
      flowView.x = 0;
      flowView.y = 0;
      applyFlowTransform();
    } catch (error) {
      if (loading) hide(loading);
      renderFlowFallback(flow, "The diagram renderer could not draw this graph, so the accessible node/edge view is shown instead.");
    }
  }

  function renderStartupInfo(flow) {
    const container = $("startupInfo");
    if (!container) return;
    clear(container);
    const startup = flow.startup;
    if (!startup) {
      container.appendChild(
        el(
          "div",
          { class: "unknown-item" },
          el("strong", { text: "Unknown" }),
          el(
            "div",
            { class: "unknown-item-body" },
            el("p", {
              text: "No documented run command or manifest script could be linked to an existing entry file. No startup link was invented.",
            })
          )
        )
      );
      return;
    }
    container.appendChild(
      el("span", {
        class: "startup-badge " + (startup.documented ? "documented" : "inferred"),
        text: startup.documented ? "Documented command" : "Inferred from manifest",
      })
    );
    container.appendChild(
      el("div", { class: "startup-row" }, el("span", { text: "Command" }), el("code", { text: startup.command || "—" }))
    );
    container.appendChild(
      el("div", { class: "startup-row" }, el("span", { text: "Entry path" }), el("strong", { text: startup.entry_path || "—" }))
    );
    container.appendChild(
      el("div", { class: "startup-row" }, el("span", { text: "Evidence source" }), el("code", { text: startup.source || "—" }))
    );
    if (startup.reason) {
      container.appendChild(
        el("div", { class: "startup-row" }, el("span", { text: "Why this link" }), el("strong", { text: startup.reason }))
      );
    }
  }

  function renderEdgeList(flow) {
    const container = $("flowEdgeList");
    if (!container) return;
    clear(container);
    const edges = flow.edges || [];
    if (!edges.length) {
      container.appendChild(
        el("p", { class: "chip-empty", text: "No edges were rendered for this analysis." })
      );
      return;
    }
    edges.forEach(function (edge) {
      const inferred = edge.type === "inferred";
      container.appendChild(
        el(
          "div",
          { class: "edge-row" },
          el("span", { text: edge.from === "startup" ? "Startup command" : nodeLabel(flow, edge.from) }),
          el("span", { class: "edge-arrow" + (inferred ? " inferred" : ""), text: inferred ? "⇢" : "→" }),
          el("span", { text: nodeLabel(flow, edge.to) }),
          el("span", { class: "edge-type " + (inferred ? "inferred" : "import"), text: edge.label || edge.type }),
          edge.evidence ? el("span", { class: "edge-evidence", text: "Evidence: " + edge.evidence }) : null
        )
      );
    });
  }

  function renderFlowNotes(flow) {
    const container = $("flowNotes");
    if (!container) return;
    clear(container);
    (flow.notes || []).forEach(function (note) {
      container.appendChild(el("div", { class: "flow-note", text: note }));
    });
    setText(
      "flowDisclaimer",
      flow.disclaimer ||
        "This diagram is a static, evidence-based summary. It is not a verified runtime call graph or execution trace."
    );
  }

  /* ----------------------------------------------------------------------- */
  /* Setup guide                                                              */
  /* ----------------------------------------------------------------------- */

  function commandBadge(command) {
    const note = String(command.note || "").toLowerCase();
    if (note.includes("ai-suggested")) return "AI-validated";
    if (command.documented) return "Documented";
    if (command.derived) return "Derived";
    return "Evidence";
  }

  function renderSetupGuide(guide, overview) {
    const container = $("setupSteps");
    if (!container) return;
    clear(container);

    const steps = guide.steps || [];
    if (!steps.length) {
      container.appendChild(
        el("div", { class: "panel-empty", text: "No setup steps could be generated from repository evidence." })
      );
    }

    steps.forEach(function (step) {
      const unknown = Boolean(step.unknown);
      const body = el("div", { class: "setup-step-body" });
      const head = el(
        "div",
        { class: "setup-step-head" },
        el("h3", { text: textOr(step.title, prettyLabel(step.kind || "Step")) }),
        step.kind ? el("span", { class: "status-pill subtle", text: prettyLabel(step.kind) }) : null,
        unknown ? el("span", { class: "status-pill", text: "Needs verification" }) : null
      );
      body.appendChild(head);
      body.appendChild(
        el("p", { class: "setup-step-desc", text: textOr(step.description, "Evidence-based setup step.") })
      );

      const facts = step.facts || [];
      if (facts.length) {
        const factList = el("div", { class: "setup-facts" });
        facts.forEach(function (fact) {
          factList.appendChild(
            el(
              "div",
              { class: "setup-fact" + (fact.unknown ? " is-unknown" : "") },
              el("span", { text: textOr(fact.text, "") }),
              fact.source ? el("span", { class: "setup-fact-source", text: " — " + fact.source }) : null
            )
          );
        });
        body.appendChild(factList);
      }

      const commands = step.commands || [];
      if (commands.length) {
        const commandList = el("div", { class: "command-list" });
        commands.forEach(function (command) {
          const isUnknown = String(command.command || "").indexOf(UNKNOWN_PREFIX) === 0;
          const main = el("div", { class: "command-main" });
          main.appendChild(el("div", { class: "command-code", text: command.command || UNKNOWN_PREFIX + "]" }));
          const meta = el("div", { class: "command-meta" });
          meta.appendChild(
            el("span", {
              class: "command-badge " + (isUnknown ? "" : command.documented ? "documented" : "derived"),
              text: isUnknown ? "Unknown" : commandBadge(command),
            })
          );
          if (command.source) {
            meta.appendChild(el("span", { class: "command-source", text: "Source: " + command.source }));
          }
          main.appendChild(meta);
          if (command.note) {
            main.appendChild(el("p", { class: "command-note", text: command.note }));
          }

          const row = el(
            "div",
            { class: "command-row" + (isUnknown ? " is-unknown" : "") },
            main,
            isUnknown
              ? null
              : el(
                  "button",
                  {
                    class: "copy-command",
                    type: "button",
                    title: "Copy command",
                    "aria-label": "Copy command",
                    onclick: function () {
                      copyText(command.command || "");
                    },
                  },
                  "Copy"
                )
          );
          commandList.appendChild(row);
        });
        body.appendChild(commandList);
      }

      const notes = step.notes || [];
      if (notes.length) {
        const noteList = el("div", { class: "setup-step-notes" });
        notes.forEach(function (note) {
          noteList.appendChild(el("p", { class: "setup-step-note", text: note }));
        });
        body.appendChild(noteList);
      }

      const sources = step.sources || [];
      if (sources.length) {
        const sourceList = el("div", { class: "setup-step-sources" });
        sources.forEach(function (source) {
          sourceList.appendChild(
            el("span", { class: "source-chip" }, icon("file"), el("span", { text: source }))
          );
        });
        body.appendChild(sourceList);
      }

      container.appendChild(
        el(
          "article",
          { class: "setup-step" + (unknown ? " is-unknown" : "") },
          el("div", { class: "setup-step-number", text: String(step.order || "") }),
          body
        )
      );
    });

    setText(
      "setupUnknownCount",
      (format.number ? format.number(overview.setup_unknown_count || 0) : String(overview.setup_unknown_count || 0)) +
        ((overview.setup_unknown_count || 0) === 1 ? " unknown" : " unknowns")
    );

    renderEnvironmentVariables(guide.environment_variables || []);
    renderUnknowns(guide);
    return container;
  }

  function renderEnvironmentVariables(items) {
    const container = $("envVariables");
    if (!container) return;
    clear(container);
    if (!items.length) {
      container.appendChild(
        el("p", {
          class: "chip-empty",
          text: "No environment variable names were found in a template or documentation.",
        })
      );
      return;
    }
    items.forEach(function (item) {
      container.appendChild(
        el(
          "div",
          { class: "env-row" },
          el("code", { text: item.name || "VARIABLE" }),
          el("span", { text: item.source || "source not recorded" })
        )
      );
    });
  }

  function renderUnknowns(guide) {
    const container = $("setupUnknowns");
    if (!container) return;
    clear(container);
    const unknowns = guide.unknowns || [];
    if (!unknowns.length) {
      container.appendChild(
        el(
          "div",
          { class: "unknown-item is-clear" },
          el("strong", { text: "Clear" }),
          el(
            "div",
            { class: "unknown-item-body" },
            el("p", { text: "No setup detail was left unverified by the extracted evidence." })
          )
        )
      );
    } else {
      unknowns.forEach(function (item) {
        container.appendChild(
          el(
            "div",
            { class: "unknown-item" },
            el("strong", { text: prettyLabel(item.step || "unknown") }),
            el(
              "div",
              { class: "unknown-item-body" },
              el("p", { text: item.message || UNKNOWN_PREFIX + "]" }),
              item.source ? el("code", { text: item.source }) : null
            )
          )
        );
      });
    }
    (guide.notes || []).forEach(function (note) {
      container.appendChild(
        el(
          "div",
          { class: "unknown-item is-clear" },
          el("strong", { text: "Note" }),
          el("div", { class: "unknown-item-body" }, el("p", { text: note }))
        )
      );
    });
  }

  function renderSetupSources(guide) {
    const container = $("setupSources");
    if (!container) return;
    clear(container);
    const sources = guide.sources || [];
    if (!sources.length) {
      container.appendChild(
        el("span", { class: "chip-empty", text: "No evidence files were recorded for this setup guide." })
      );
      return;
    }
    sources.forEach(function (source) {
      container.appendChild(
        el("span", { class: "source-chip" }, icon("file"), el("span", { text: source }))
      );
    });
  }

  /* ----------------------------------------------------------------------- */
  /* Bindings                                                                 */
  /* ----------------------------------------------------------------------- */

  function bindForm() {
    const form = $("dashboardRepoForm");
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        const input = $("dashboardRepoUrl");
        startAnalysis(input ? input.value : "");
      });
    }
    Array.prototype.slice.call(document.querySelectorAll(".sample-chip[data-repo]")).forEach(function (chip) {
      chip.addEventListener("click", function () {
        const input = $("dashboardRepoUrl");
        if (input) input.value = chip.dataset.repo || "";
        startAnalysis(chip.dataset.repo || "");
      });
    });
    const input = $("dashboardRepoUrl");
    if (input) {
      input.addEventListener("input", function () {
        if (input.value.trim()) showFormError("");
      });
    }
    const sampleButton = $("dashboardSampleBtn");
    if (sampleButton) {
      sampleButton.addEventListener("click", function () {
        loadSampleRepository();
      });
    }
  }

  function bindResultActions() {
    const copyButton = $("copyAnalysisUrlBtn");
    if (copyButton) {
      copyButton.addEventListener("click", function () {
        copyText(buildAnalysisUrl());
      });
    }
    const reanalyze = $("reanalyzeBtn");
    if (reanalyze) {
      reanalyze.addEventListener("click", function () {
        const data = state.data;
        if (!data) return;
        let url = data.repo_url || state.repoUrl || "";
        const overview = data.overview || {};
        const branch = data.branch || overview.default_branch;
        if (url && branch && overview.default_branch && branch !== overview.default_branch) {
          url += "/tree/" + branch.split("/").map(encodeURIComponent).join("/");
        }
        startAnalysis(url);
      });
    }
    const toggleWarnings = $("toggleWarningsBtn");
    if (toggleWarnings) {
      toggleWarnings.addEventListener("click", function () {
        const list = $("warningList");
        if (!list) return;
        const showList = list.hidden;
        list.hidden = !showList;
        toggleWarnings.textContent = showList ? "Hide" : "Show";
        toggleWarnings.setAttribute("aria-expanded", showList ? "true" : "false");
      });
    }
    const cancel = $("cancelAnalysisBtn");
    if (cancel) {
      cancel.addEventListener("click", function () {
        if (state.abortController) state.abortController.abort();
        else showEmpty();
      });
    }
    const retry = $("retryAnalysisBtn");
    if (retry) {
      retry.addEventListener("click", function () {
        const input = $("dashboardRepoUrl");
        startAnalysis((input && input.value) || state.lastRepoUrl || "");
      });
    }
    const newAnalysis = $("newAnalysisBtn");
    if (newAnalysis) {
      newAnalysis.addEventListener("click", function () {
        showEmpty();
        const input = $("dashboardRepoUrl");
        if (input) {
          input.value = "";
          input.focus();
        }
      });
    }
    const copyMermaid = $("copyMermaidBtn");
    if (copyMermaid) {
      copyMermaid.addEventListener("click", function () {
        if (!state.mermaidCode) {
          toast("No diagram code is available for this analysis.", "warning");
          return;
        }
        copyText(state.mermaidCode);
      });
    }
  }

  function bindExplorer() {
    const search = $("treeSearch");
    if (search) {
      search.addEventListener(
        "input",
        debounce(function () {
          state.filter = search.value;
          const clearButton = $("clearTreeSearch");
          if (clearButton) clearButton.hidden = !search.value;
          if (!state.treeLoaded) {
            if (search.value) ensureTree();
            return;
          }
          if (search.value.trim()) renderFilteredTree(search.value);
          else renderTree();
        }, 170)
      );
    }
    const clearButton = $("clearTreeSearch");
    if (clearButton) {
      clearButton.addEventListener("click", function () {
        clearSearch();
        if (search) search.focus();
      });
    }
    const typeFilter = $("treeTypeFilter");
    if (typeFilter) {
      typeFilter.addEventListener("change", function () {
        state.typeFilter = typeFilter.value || "all";
        if (!state.treeLoaded) {
          ensureTree();
          return;
        }
        if (state.filter) renderFilteredTree(state.filter);
        else renderTree();
        const note = $("treeFilterNote");
        if (note) {
          note.textContent =
            state.typeFilter === "all" ? "" : "Showing " + typeFilter.selectedOptions[0].textContent.toLowerCase() + " only";
        }
      });
    }
    const retryFile = $("retryFileBtn");
    if (retryFile) {
      retryFile.addEventListener("click", function () {
        if (state.selectedPath) selectFile(state.selectedPath, true);
      });
    }
    const refreshFile = $("refreshFileBtn");
    if (refreshFile) {
      refreshFile.addEventListener("click", function () {
        if (state.selectedPath) selectFile(state.selectedPath, true);
      });
    }
    const copyPath = $("copyFilePathBtn");
    if (copyPath) {
      copyPath.addEventListener("click", function () {
        if (state.selectedPath) copyText(state.selectedPath);
      });
    }
    const detailButton = $("explainDetailBtn");
    if (detailButton) {
      detailButton.addEventListener("click", function () {
        if (!state.selectedPath) {
          toast("Select a file first, then ask for a detailed explanation.", "info");
          return;
        }
        selectFile(state.selectedPath, true, "detailed");
      });
    }
  }

  function init() {
    bindForm();
    bindTabs();
    bindResultActions();
    bindExplorer();
    bindFlowViewport();

    const params = new URLSearchParams(window.location.search);
    const id = params.get("id");
    const repo = params.get("repo");
    if (id) {
      if (!/^\d+$/.test(id)) {
        showError({
          title: "Invalid analysis link.",
          message: "The id in this URL is not a valid saved analysis id.",
          code: "invalid_analysis_id",
        });
        return;
      }
      loadSavedAnalysis(id);
      return;
    }
    if (repo) {
      const input = $("dashboardRepoUrl");
      if (input) input.value = repo;
      startAnalysis(repo);
      return;
    }
    const sample = params.get("sample");
    if (sample === "1") {
      const sampleInput = $("dashboardRepoUrl");
      if (sampleInput) sampleInput.value = "";
      loadSampleRepository();
      return;
    }
    showEmpty();
  }

  // Bridge used by the chatbot panel to open files from an answer or a
  // diagram node without coupling the two modules.
  app.dashboard = {
    getAnalysisId: function () {
      return state.analysisId;
    },
    selectFile: function (path) {
      selectFile(path);
    },
    getData: function () {
      return state.data;
    },
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

