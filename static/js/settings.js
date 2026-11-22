/* RepoRead AI — Settings status page. */
(function () {
  "use strict";

  const root = (window.RepoRead = window.RepoRead || {});
  const api = root.api || null;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function row(label, value, positive) {
    const line = element("div", "settings-row");
    line.appendChild(element("span", "", label));
    const strong = element("strong", positive === undefined ? "" : positive ? "is-yes" : "is-no", value);
    line.appendChild(strong);
    return line;
  }

  function yesNo(value) {
    return value ? "Yes" : "No";
  }

  function showError(message) {
    const box = document.getElementById("settingsError");
    const text = document.getElementById("settingsErrorMessage");
    if (text) text.textContent = message;
    if (box) box.hidden = false;
  }

  function render(data) {
    const integrations = (data && data.integrations) || {};
    const gemini = integrations.gemini || {};
    const analysis = integrations.analysis_enrichment || {};
    const storage = (data && data.storage) || {};

    const integrationRows = [
      row("GitHub token", yesNo(integrations.github_token_configured), integrations.github_token_configured),
      row("Private repositories", yesNo(integrations.private_repos_allowed), integrations.private_repos_allowed),
      row("Gemini key", yesNo(gemini.configured), gemini.configured),
      row("Gemini model", gemini.configured && gemini.model ? gemini.model : "Not active", gemini.configured),
      row("Node runtime", gemini.runtime === "available" ? "Available" : "Missing", gemini.runtime === "available"),
      row("Gemini service", gemini.autostart ? "Auto-start enabled" : "Manual start", gemini.autostart),
      row("Analysis enrichment", analysis.enabled ? "Enabled" : "Deterministic fallback", analysis.enabled),
    ];

    const storageRows = [
      row("Database engine", storage.engine || "SQLite"),
      row("Custom persistent path", yesNo(storage.persistent_path_configured), storage.persistent_path_configured),
      row("Saved analyses", root.format ? root.format.number(storage.analyses || 0) : String(storage.analyses || 0)),
      row("Saved PR documents", root.format ? root.format.number(storage.pr_documents || 0) : String(storage.pr_documents || 0)),
    ];

    const integrationHost = document.getElementById("settingsIntegrations");
    const storageHost = document.getElementById("settingsStorage");
    if (integrationHost) {
      integrationHost.replaceChildren.apply(integrationHost, integrationRows);
    }
    if (storageHost) {
      storageHost.replaceChildren.apply(storageHost, storageRows);
    }
  }

  async function load() {
    if (!api || typeof api.settings !== "function") {
      showError("The API client failed to load. Refresh the page and try again.");
      return;
    }
    try {
      render(await api.settings());
    } catch (error) {
      showError(error && error.message ? error.message : "The settings status could not be loaded.");
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", load);
  } else {
    load();
  }
})();
