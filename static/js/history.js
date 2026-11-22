/* RepoRead AI — saved analysis history backed by SQLite. */
(function () {
  "use strict";

  const app = window.RepoRead || {};
  const api = app.api;
  const format = app.format || {};
  const el = app.el;
  const ui = app.ui || {};
  const toast = ui.toast || function () {};
  const icon = ui.icon || function () { return document.createElement("span"); };
  const clear = ui.clear || function (node) { if (node) node.textContent = ""; };
  const debounce = ui.debounce || function (fn) { return fn; };

  if (!api || !el) return;

  const PAGE_SIZE = 30;

  const state = {
    items: [],
    total: 0,
    loaded: 0,
    stats: { total: 0, completed: 0, repositories: 0 },
    filter: "all",
    query: "",
    loading: false,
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

  function show(node) {
    if (node) node.hidden = false;
  }

  function hide(node) {
    if (node) node.hidden = true;
  }

  function toNumber(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : 0;
  }

  function repoName(item) {
    return (item.owner || "unknown") + "/" + (item.repo_name || "repository");
  }

  function statusLabel(item) {
    const status = String(item.status || "unknown").toLowerCase();
    if (status === "completed") return "Completed";
    if (status === "failed") return "Failed";
    if (status === "processing") return "Processing";
    return status.charAt(0).toUpperCase() + status.slice(1);
  }

  function friendlyHistoryError(error) {
    if (error && error.code === "network_error") {
      return "Could not reach the RepoRead AI server. Check that the Flask app is still running.";
    }
    return (error && error.message) || "The saved analyses could not be loaded.";
  }

  async function loadHistory(append) {
    if (state.loading) return;
    state.loading = true;
    hide($("historyError"));
    const loading = $("historyLoading");
    const loadMore = $("historyLoadMore");
    const refresh = $("refreshHistoryBtn");
    if (!append) {
      if (loading) show(loading);
      hide($("historyList"));
      hide($("historyEmpty"));
      hide($("historyFoot"));
    }
    if (loadMore) {
      loadMore.disabled = true;
      loadMore.textContent = "Loading…";
    }
    if (refresh) refresh.disabled = true;

    try {
      const payload = await api.history(PAGE_SIZE, append ? state.loaded : 0, state.query);
      const items = Array.isArray(payload.items) ? payload.items : [];
      state.items = append ? state.items.concat(items) : items;
      state.total = toNumber(payload.total);
      state.loaded = state.items.length;
      state.stats = payload.stats || state.stats;
      renderStats();
      renderList();
      if (!append && state.total === 0) {
        toast(
          state.query ? "No saved analyses match that search." : "No saved analyses yet.",
          "info",
          2600
        );
      }
    } catch (error) {
      hide($("historyLoading"));
      if (!append) {
        hide($("historyList"));
        hide($("historyEmpty"));
        hide($("historyFoot"));
      }
      show($("historyError"));
      setText("historyErrorMessage", friendlyHistoryError(error), "The saved analyses could not be loaded.");
    } finally {
      state.loading = false;
      hide($("historyLoading"));
      if (loadMore) {
        loadMore.disabled = false;
        loadMore.textContent = "Load more";
      }
      if (refresh) refresh.disabled = false;
      updateFoot();
    }
  }

  function renderStats() {
    const stats = state.stats || {};
    setText("historyTotal", format.number ? format.number(stats.total || 0) : String(stats.total || 0), "0");
    setText("historyCompleted", format.number ? format.number(stats.completed || 0) : String(stats.completed || 0), "0");
    setText(
      "historyRepositories",
      format.number ? format.number(stats.repositories || 0) : String(stats.repositories || 0),
      "0"
    );
  }

  function matches(item) {
    if (state.filter !== "all" && String(item.status || "").toLowerCase() !== state.filter) {
      return false;
    }
    return true;
  }

  function renderList() {
    const list = $("historyList");
    if (!list) return;
    clear(list);
    const visible = state.items.filter(matches);

    if (!state.items.length) {
      hide(list);
      show($("historyEmpty"));
      hide($("historyFoot"));
      return;
    }

    hide($("historyEmpty"));
    show(list);

    if (!visible.length) {
      list.appendChild(
        el(
          "div",
          { class: "panel-empty" },
          el("p", { text: "No saved analyses match this filter." }),
          el("p", {
            class: "muted-note",
            text:
              state.loaded < state.total
                ? "Load more analyses, or clear the search and status filters."
                : "Clear the search and status filters to see every saved analysis.",
          })
        )
      );
      show($("historyFoot"));
      updateFoot(visible.length);
      return;
    }

    visible.forEach(function (item) {
      list.appendChild(renderItem(item));
    });
    show($("historyFoot"));
    updateFoot(visible.length);
  }

  function renderItem(item) {
    const status = String(item.status || "unknown").toLowerCase();
    const main = el(
      "div",
      { class: "history-main" },
      el(
        "div",
        { class: "history-repo-line" },
        el("span", { class: "history-owner", text: item.owner || "unknown" }),
        el("span", { class: "history-owner", text: "/", "aria-hidden": "true" }),
        el("strong", { text: item.repo_name || "repository" }),
        el("span", { class: "status-badge " + status, text: statusLabel(item) }),
        item.analysis_mode === "ai"
          ? el("span", { class: "status-pill is-ai", text: "AI-assisted" })
          : null
      ),
      el("p", {
        class: "history-desc",
        text: item.description || "GitHub did not provide a description for this repository.",
      })
    );

    const meta = el("div", { class: "history-meta" });
    if (item.branch) meta.appendChild(el("span", { class: "meta-chip", text: item.branch }));
    if (item.primary_language) meta.appendChild(el("span", { class: "meta-chip", text: item.primary_language }));
    meta.appendChild(
      el("span", {
        class: "meta-chip",
        text:
          (format.number ? format.number(item.file_count || 0) : String(item.file_count || 0)) +
          " files",
      })
    );
    meta.appendChild(
      el("span", {
        class: "meta-chip",
        text:
          (format.number ? format.number(item.folder_count || 0) : String(item.folder_count || 0)) +
          " folders",
      })
    );
    if (status === "failed" && (item.error_code || item.error_message)) {
      meta.appendChild(
        el("span", {
          class: "meta-chip",
          text: item.error_code || "analysis_failed",
          title: item.error_message || "The stored analysis failed.",
        })
      );
    }
    main.appendChild(meta);

    if (status === "failed" && item.error_message) {
      main.appendChild(
        el("p", {
          class: "history-error-note",
          text: (item.error_code ? item.error_code + ": " : "") + item.error_message,
        })
      );
    }

    const absoluteTime = format.date ? format.date(item.created_at) : item.created_at || "—";
    const relativeTime = format.relative ? format.relative(item.created_at) : absoluteTime;
    const side = el(
      "div",
      { class: "history-side" },
      el("span", { class: "history-time", text: relativeTime, title: absoluteTime })
    );

    const actions = el("div", { class: "history-actions" });
    if (status === "completed") {
      actions.appendChild(
        el(
          "a",
          {
            class: "btn btn-secondary btn-xs",
            href: "/dashboard?id=" + encodeURIComponent(item.id),
            "aria-label": "Open saved analysis for " + repoName(item),
          },
          "Open"
        )
      );
    } else if (status === "failed") {
      actions.appendChild(
        el(
          "button",
          {
            class: "btn btn-primary btn-xs",
            type: "button",
            title: "Retry this repository analysis",
            onclick: function () {
              window.location.href = "/dashboard?repo=" + encodeURIComponent(item.repo_url || "https://github.com/" + repoName(item));
            },
          },
          "Retry"
        )
      );
    } else {
      actions.appendChild(
        el(
          "a",
          {
            class: "btn btn-secondary btn-xs",
            href: "/dashboard?id=" + encodeURIComponent(item.id),
          },
          "Open"
        )
      );
    }
    actions.appendChild(
      el(
        "a",
        {
          class: "btn btn-ghost btn-xs",
          href: item.repo_url || "https://github.com/" + repoName(item),
          target: "_blank",
          rel: "noopener noreferrer",
          title: "Open the repository on GitHub",
          "aria-label": "Open " + repoName(item) + " on GitHub",
        },
        icon("external"),
        el("span", { text: "GitHub" })
      )
    );
    actions.appendChild(
      el(
        "button",
        {
          class: "btn btn-ghost btn-xs is-danger",
          type: "button",
          title: "Delete this saved analysis",
          "aria-label": "Delete the saved analysis for " + repoName(item),
          onclick: function () {
            deleteItem(item);
          },
        },
        "Delete"
      )
    );
    side.appendChild(actions);

    return el("article", { class: "history-item" }, main, side);
  }

  async function deleteItem(item) {
    const label = repoName(item);
    const confirmed = window.confirm(
      "Delete the saved analysis for " + label + "? Its explanations, flow and setup guide will be removed from the local history database."
    );
    if (!confirmed) return;
    try {
      await api.deleteHistory(item.id);
      state.items = state.items.filter(function (entry) { return entry.id !== item.id; });
      state.loaded = state.items.length;
      state.total = Math.max(0, state.total - 1);
      renderList();
      renderStats();
      toast("Deleted " + label + " from the history.", "success", 2600);
    } catch (error) {
      toast(
        (error && error.message) || "That saved analysis could not be deleted.",
        "error",
        4200
      );
    }
  }

  function updateFoot(visibleCount) {
    const foot = $("historyFoot");
    const loadMore = $("historyLoadMore");
    const label = $("historyCountLabel");
    if (!foot) return;
    if (!state.items.length) {
      hide(foot);
      return;
    }
    show(foot);
    const visible = typeof visibleCount === "number" ? visibleCount : state.items.filter(matches).length;
    const parts = [];
    if (state.query || state.filter !== "all") {
      parts.push(visible + (visible === 1 ? " match" : " matches") + " in " + state.loaded + " loaded");
    } else {
      parts.push("Showing " + state.loaded + " of " + state.total);
    }
    parts.push(state.total + (state.total === 1 ? " saved analysis" : " saved analyses"));
    if (label) label.textContent = parts.join(" · ");
    if (loadMore) loadMore.hidden = state.loaded >= state.total;
  }

  function setFilter(value) {
    state.filter = value;
    Array.prototype.slice.call(document.querySelectorAll(".filter-chip[data-status]")).forEach(function (chip) {
      const active = chip.dataset.status === value;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", active ? "true" : "false");
    });
    renderList();
  }

  function init() {
    const refresh = $("refreshHistoryBtn");
    if (refresh) {
      refresh.addEventListener("click", function () {
        loadHistory(false);
      });
    }
    const retry = $("retryHistoryBtn");
    if (retry) {
      retry.addEventListener("click", function () {
        loadHistory(false);
      });
    }
    const loadMore = $("historyLoadMore");
    if (loadMore) {
      loadMore.addEventListener("click", function () {
        loadHistory(true);
      });
    }
    const search = $("historySearch");
    if (search) {
      search.addEventListener(
        "input",
        debounce(function () {
          state.query = search.value;
          const clearButton = $("clearHistorySearch");
          if (clearButton) clearButton.hidden = !search.value;
          // The search runs on the server so it covers every saved analysis,
          // not only the rows that are already loaded.
          loadHistory(false);
        }, 320)
      );
    }
    const clearButton = $("clearHistorySearch");
    if (clearButton) {
      clearButton.addEventListener("click", function () {
        if (search) search.value = "";
        state.query = "";
        clearButton.hidden = true;
        loadHistory(false);
        if (search) search.focus();
      });
    }
    Array.prototype.slice.call(document.querySelectorAll(".filter-chip[data-status]")).forEach(function (chip) {
      chip.addEventListener("click", function () {
        setFilter(chip.dataset.status || "all");
      });
    });

    setFilter("all");
    loadHistory(false);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();


