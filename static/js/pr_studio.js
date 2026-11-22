/* RepoRead AI — PR Studio (Public Relations, not pull requests). */
(function () {
  "use strict";

  const app = window.RepoRead || {};
  const api = app.api;
  const el = app.el;
  const ui = app.ui || {};
  const toast = ui.toast || function () {};
  const copyText = ui.copyText || function () { return Promise.resolve(false); };
  const clear = ui.clear || function (node) { if (node) node.textContent = ""; };

  if (!api || !el) return;

  const MODULES = {
    press_release: { title: "Press Release", description: "A professional, media-friendly press release built from verified repository evidence." },
    linkedin: { title: "LinkedIn Post", description: "A launch update, technical achievement or open-source introduction for LinkedIn." },
    pitch: { title: "Project Pitch", description: "A short pitch for hackathons, recruiters, collaborators and presentations." },
    media_kit: { title: "Media Kit", description: "A structured kit of verified facts, stack, audience and available assets." },
    introduction: { title: "Project Introduction", description: "A reusable description for README files, portfolios and college presentations." },
  };

  const state = {
    analyses: [],
    analysisId: null,
    module: "press_release",
    result: null,
    loading: false,
  };

  function $(id) { return document.getElementById(id); }
  function show(node) { if (node) node.hidden = false; }
  function hide(node) { if (node) node.hidden = true; }

  function setError(message) {
    const box = $("prError");
    if (!box) return;
    const text = $("prErrorMessage");
    if (text) text.textContent = message || "";
    show(box);
  }

  function selectedAnalysis() {
    return state.analyses.find(function (item) { return item.id === state.analysisId; }) || null;
  }

  async function loadAnalyses() {
    try {
      const payload = await api.history(100, 0);
      state.analyses = ((payload && payload.items) || []).filter(function (item) { return item.status === "completed"; });
      const select = $("prAnalysis");
      if (!select) return;
      clear(select);
      state.analyses.forEach(function (item) {
        const option = el("option", { value: item.id },
          `${item.owner}/${item.repo_name} — ${app.format ? app.format.date(item.created_at) : item.created_at}`);
        select.appendChild(option);
      });
      const params = new URLSearchParams(window.location.search);
      const requested = Number(params.get("id"));
      if (requested && state.analyses.some(function (item) { return item.id === requested; })) {
        state.analysisId = requested;
      } else if (state.analyses.length) {
        state.analysisId = state.analyses[0].id;
      }
      if (state.analysisId) select.value = String(state.analysisId);
      if (!state.analyses.length) {
        hide($("studioGrid"));
        show($("studioEmpty"));
        return;
      }
      show($("studioGrid"));
      hide($("studioEmpty"));
      await loadSource();
      await loadSaved();
    } catch (error) {
      setError((error && error.message) || "Saved analyses could not be loaded.");
    }
  }

  async function loadSource() {
    const summary = $("prSourceSummary");
    if (!summary || !state.analysisId) return;
    clear(summary);
    try {
      const data = await api.getAnalysis(state.analysisId);
      const overview = data.overview || {};
      summary.appendChild(el("h3", { text: overview.full_name || data.repo_name || "Repository" }));
      const description = overview.description || "No GitHub description was provided for this repository.";
      summary.appendChild(el("p", { text: description }));
      const facts = [];
      if (overview.primary_language) facts.push("Language: " + overview.primary_language);
      if (overview.default_branch) facts.push("Branch: " + overview.default_branch);
      if (overview.license) facts.push("License: " + overview.license);
      const important = (data.important_files || []).slice(0, 5).map(function (item) {
        return item.path;
      });
      facts.push.apply(facts, important);
      const list = el("div", { class: "fact-list" });
      facts.forEach(function (fact) { list.appendChild(el("span", { class: "fact-chip", text: fact })); });
      summary.appendChild(list);
    } catch (error) {
      summary.appendChild(el("p", { class: "muted-note", text: "The selected analysis could not be reopened." }));
    }
  }

  async function loadSaved() {
    const container = $("prSavedList");
    if (!container || !state.analysisId) return;
    clear(container);
    try {
      const payload = await api.prContent(state.analysisId);
      const items = (payload && payload.items) || [];
      if (!items.length) {
        container.appendChild(el("p", { class: "muted-note", text: "No saved versions for this analysis." }));
        return;
      }
      items.slice(0, 12).forEach(function (item) {
        const label = MODULES[item.module] ? MODULES[item.module].title : item.module;
        const loadButton = el("button", {
          class: "btn btn-ghost btn-sm",
          type: "button",
          onclick: function () {
            state.result = item;
            const editor = $("prEditor");
            if (editor) editor.value = item.content;
            hide($("prPlaceholder"));
            show($("prResult"));
            renderEvidence(item);
          },
        }, "Open");
        const deleteButton = el("button", {
          class: "btn btn-ghost btn-sm is-danger",
          type: "button",
          onclick: async function () {
            try {
              await api.deletePrContent(item.id);
              toast("Saved version deleted.", "success", 2200);
              await loadSaved();
            } catch (error) {
              toast("That version could not be deleted.", "error");
            }
          },
        }, "Delete");
        container.appendChild(el("div", { class: "saved-item" },
          el("span", { text: `${label} · ${item.tone} · ${app.format ? app.format.date(item.created_at) : item.created_at}` }),
          el("span", {}, loadButton, deleteButton)));
      });
    } catch (error) {
      container.appendChild(el("p", { class: "muted-note", text: "Saved versions could not be loaded." }));
    }
  }

  function renderEvidence(result) {
    const container = $("prEvidence");
    if (!container) return;
    clear(container);
    const blocks = [
      ["Verified repository facts", result.verified_facts || []],
      ["Information the repository does not establish", result.unknowns || []],
      ["User-provided claims used", result.user_claims_used || []],
    ];
    blocks.forEach(function (entry) {
      if (!entry[1].length) return;
      const list = el("ul");
      entry[1].forEach(function (item) { list.appendChild(el("li", { text: String(item) })); });
      container.appendChild(el("div", { class: "evidence-block" }, el("h4", { text: entry[0] }), list));
    });
  }

  async function generate() {
    if (!state.analysisId || state.loading) return;
    hide($("prError"));
    state.loading = true;
    const button = $("prGenerateBtn");
    if (button) button.disabled = true;
    show($("prLoading"));
    hide($("prResult"));
    try {
      const payload = await api.generatePr({
        module: state.module,
        tone: ($("prTone") || {}).value || "professional",
        length: ($("prLength") || {}).value || "standard",
        analysis_id: state.analysisId,
        userDetails: ($("prDetails") || {}).value || "",
      });
      state.result = payload;
      const editor = $("prEditor");
      if (editor) editor.value = payload.content || "";
      const title = $("prPreviewTitle");
      if (title) title.textContent = MODULES[state.module].title;
      const badge = $("prModelBadge");
      if (badge) badge.textContent = payload.model || "Gemini";
      hide($("prPlaceholder"));
      show($("prResult"));
      renderEvidence(payload);
      await loadSaved();
      toast("Content generated from the saved repository evidence.", "success", 2600);
    } catch (error) {
      setError((error && error.message) || "Gemini could not generate PR content.");
      show($("prPlaceholder"));
    } finally {
      state.loading = false;
      if (button) button.disabled = false;
      hide($("prLoading"));
    }
  }

  function bind() {
    const select = $("prAnalysis");
    if (select) {
      select.addEventListener("change", function () {
        state.analysisId = Number(select.value);
        state.result = null;
        hide($("prResult"));
        show($("prPlaceholder"));
        hide($("prError"));
        loadSource();
        loadSaved();
      });
    }
    document.querySelectorAll(".module-btn").forEach(function (button) {
      button.addEventListener("click", function () {
        state.module = button.dataset.module;
        document.querySelectorAll(".module-btn").forEach(function (item) {
          const active = item === button;
          item.classList.toggle("is-active", active);
          item.setAttribute("aria-selected", active ? "true" : "false");
        });
        const description = $("prModuleDescription");
        if (description) description.textContent = MODULES[state.module].description;
        const title = $("prPreviewTitle");
        if (title) title.textContent = MODULES[state.module].title;
      });
    });
    const generateButton = $("prGenerateBtn");
    if (generateButton) generateButton.addEventListener("click", generate);
    const regenerate = $("prRegenerateBtn");
    if (regenerate) regenerate.addEventListener("click", generate);
    const copyButton = $("prCopyBtn");
    if (copyButton) {
      copyButton.addEventListener("click", function () {
        const editor = $("prEditor");
        if (editor) copyText(editor.value);
      });
    }
    const saveButton = $("prSaveBtn");
    if (saveButton) {
      saveButton.addEventListener("click", async function () {
        const editor = $("prEditor");
        if (!editor || !state.result || !state.result.id) {
          toast("Generate content from a saved analysis before saving a version.", "warning");
          return;
        }
        try {
          const payload = await api.savePrContent(state.result.id, editor.value, ($("prTone") || {}).value);
          state.result = payload.item || state.result;
          toast("Version saved to SQLite.", "success", 2400);
          await loadSaved();
        } catch (error) {
          toast((error && error.message) || "Save failed.", "error");
        }
      });
    }
  }

  function init() {
    bind();
    loadAnalyses();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
