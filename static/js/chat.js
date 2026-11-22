/* RepoRead AI — grounded Gemini Q&A panel.
 *
 * The browser sends the question, the active role and the analysis id to
 * POST /api/ask. Flask rebuilds the repository context from the saved
 * analysis and proxies to the official @google/genai sidecar. No key, and no
 * unverified repository content, is supplied by the browser.
 */
(function () {
  "use strict";

  const app = window.RepoRead || {};
  const api = app.api;
  const el = app.el;
  const ui = app.ui || {};
  const toast = ui.toast || function () {};
  const clear = ui.clear || function (node) { if (node) node.textContent = ""; };
  const icon = ui.icon || function () { return document.createElement("span"); };
  const markdown = app.markdown || { render: function (text) { return "<p></p>"; } };

  if (!api || !el) return;

  const MAX_QUESTION_LENGTH = 500;
  const state = {
    analysisId: null,
    messages: [],
    pending: false,
    suggested: [],
    role: "student",
    lastQuestion: null,
  };

  function $(id) { return document.getElementById(id); }
  function show(node) { if (node) node.hidden = false; }
  function hide(node) { if (node) node.hidden = true; }
  function setText(id, value, fallback) {
    const node = $(id);
    if (!node) return;
    const text = value === null || value === undefined || value === "" ? fallback : value;
    node.textContent = text === null || text === undefined ? "" : String(text);
  }
  function dashboard() { return app.dashboard || {}; }
  function analysisId() {
    if (state.analysisId) return state.analysisId;
    const bridge = dashboard();
    if (bridge.getAnalysisId) return bridge.getAnalysisId();
    const params = new URLSearchParams(window.location.search);
    const raw = params.get("id");
    return raw && /^\d+$/.test(raw) ? Number(raw) : null;
  }
  function currentRole() {
    const checked = document.querySelector('input[name="chatRole"]:checked');
    if (checked && checked.value) return checked.value;
    const select = $("chatRoleSelect");
    return select ? select.value : state.role;
  }

  function referenceButton(path, kind) {
    if (kind === "folder") {
      return el("span", { class: "chat-reference is-folder", title: "Folder in this repository" },
        icon("folder"), el("span", { text: path }));
    }
    return el("button", {
      class: "chat-reference",
      type: "button",
      title: "Open " + path + " in the file explorer",
      onclick: function () {
        const bridge = dashboard();
        if (bridge.selectFile) {
          bridge.selectFile(path);
          const panel = $("filePanel");
          if (panel && panel.scrollIntoView) panel.scrollIntoView({ behavior: "smooth", block: "start" });
        } else {
          toast("Open the analysis dashboard to inspect this file.", "info");
        }
      },
    }, icon("file"), el("span", { text: path }));
  }

  function renderMessage(message) {
    const isUser = message.role === "user";
    const bubble = el("div", { class: "chat-bubble " + (isUser ? "is-user" : "is-assistant") });
    if (!isUser && message.html) {
      const body = el("div", { class: "md-body" });
      body.innerHTML = message.html;
      bubble.appendChild(body);
    } else {
      bubble.appendChild(el("p", { class: "chat-text", text: message.message }));
    }
    const node = el("div", {
      class: "chat-message " + (isUser ? "is-user" : "is-assistant") + (message.failed ? " is-failed" : ""),
    }, bubble);

    const references = message.references || [];
    if (references.length) {
      const list = el("div", { class: "chat-references" });
      list.appendChild(el("span", { class: "chat-references-label", text: "Evidence" }));
      const kinds = message.reference_kinds || {};
      references.forEach(function (path) { list.appendChild(referenceButton(path, kinds[path] || "file")); });
      node.appendChild(list);
    }

    if (!isUser) {
      const meta = [];
      if (message.role_mode) meta.push(message.role_mode === "mentor" ? "TA / Mentor" : "Student / Contributor");
      if (message.model) meta.push(message.model);
      if (message.confidence) meta.push("confidence: " + message.confidence);
      if (meta.length) node.appendChild(el("span", { class: "chat-confidence", text: meta.join(" · ") }));
      const unknown = message.unknown || [];
      if (unknown.length) {
        node.appendChild(el("p", {
          class: "chat-unknown",
          text: "UNKNOWN: " + unknown.slice(0, 3).join("; "),
        }));
      }
    }
    return node;
  }

  function renderMessages() {
    const container = $("chatMessages");
    if (!container) return;
    clear(container);
    if (!state.messages.length) {
      container.appendChild(el("div", { class: "chat-intro" },
        el("p", { text: "Ask anything about this repository. Answers come from the files retrieved during analysis, cite exact paths, and report UNKNOWN when the repository does not establish something." })));
      return;
    }
    state.messages.forEach(function (message) { container.appendChild(renderMessage(message)); });
    container.scrollTop = container.scrollHeight;
  }

  function renderSuggestions() {
    const container = $("chatSuggestions");
    if (!container) return;
    clear(container);
    const questions = state.suggested.length ? state.suggested : [
      "What does this project do?",
      "Where does the application start?",
      "Which file should I read first?",
      "How can I run this project?",
    ];
    questions.slice(0, 6).forEach(function (question) {
      container.appendChild(el("button", {
        class: "chat-suggestion",
        type: "button",
        onclick: function () { ask(question); },
      }, question));
    });
  }

  function setPending(pending) {
    state.pending = pending;
    const loading = $("chatLoading");
    const send = $("chatSendBtn");
    const input = $("chatInput");
    if (loading) pending ? show(loading) : hide(loading);
    if (send) send.disabled = pending;
    if (input) input.disabled = pending;
  }

  function renderError(message, retryable) {
    const box = $("chatError");
    if (!box) return;
    setText("chatErrorMessage", message, "The assistant could not answer that question.");
    const retry = $("chatRetryBtn");
    if (retry) retry.hidden = !retryable;
    show(box);
  }

  async function ask(question) {
    const text = String(question || "").trim();
    if (!text || state.pending) return;
    if (text.length > MAX_QUESTION_LENGTH) {
      renderError("Keep the question under " + MAX_QUESTION_LENGTH + " characters.", false);
      return;
    }
    const id = analysisId();
    if (!id) {
      renderError("Analyse a repository first, then ask questions about it.", false);
      return;
    }

    hide($("chatError"));
    const history = state.messages.filter(function (item) { return !item.failed; }).map(function (item) {
      return { role: item.role, message: item.message };
    });
    state.messages.push({ role: "user", message: text });
    renderMessages();
    setPending(true);
    state.lastQuestion = text;
    state.role = currentRole();

    try {
      const payload = await api.ask({
        question: text,
        role: state.role,
        analysis_id: id,
        chatHistory: history.slice(-8),
      });
      const answer = payload && payload.answer ? payload.answer : "";
      if (!answer) throw new Error("Gemini returned an empty answer. Please retry.");
      state.messages.push({
        role: "assistant",
        message: answer,
        html: markdown.render(answer),
        references: (payload && payload.references) || [],
        reference_kinds: ((payload && payload.reference_details) || []).reduce(function (acc, item) {
          acc[item.path] = item.type;
          return acc;
        }, {}),
        confidence: (payload && payload.confidence) || "medium",
        role_mode: (payload && payload.role) || state.role,
        model: payload && payload.model,
        unknown: (payload && payload.unknown) || [],
        assumptions: (payload && payload.assumptions) || [],
      });
      if (payload && Array.isArray(payload.suggested_questions) && payload.suggested_questions.length) {
        state.suggested = payload.suggested_questions;
      }
      state.lastQuestion = null;
    } catch (error) {
      const userMessage = state.messages[state.messages.length - 1];
      if (userMessage && userMessage.role === "user") userMessage.failed = true;
      const message = (error && error.message) || "The assistant could not answer that question. Try again in a moment.";
      renderError(message, true);
    } finally {
      setPending(false);
      renderMessages();
      renderSuggestions();
      const input = $("chatInput");
      if (input) input.focus();
    }
  }

  function retry() {
    while (state.messages.length && state.messages[state.messages.length - 1].role === "user" && state.messages[state.messages.length - 1].failed) {
      state.messages.pop();
    }
    const question = state.lastQuestion;
    state.lastQuestion = null;
    renderMessages();
    hide($("chatError"));
    if (question) ask(question);
  }

  async function loadConversation() {
    const id = analysisId();
    if (!id) return;
    try {
      const payload = await api.getChat(id);
      const messages = (payload && payload.messages) || [];
      state.messages = messages.map(function (item) {
        return {
          role: item.role,
          message: item.message,
          html: item.role === "assistant" ? markdown.render(item.message) : null,
          references: item.references || [],
          reference_kinds: item.reference_kinds || {},
          confidence: item.confidence,
          role_mode: item.role_mode || null,
          unknown: item.unknown || [],
          assumptions: item.assumptions || [],
        };
      });
      if (payload && Array.isArray(payload.suggested_questions) && payload.suggested_questions.length) {
        state.suggested = payload.suggested_questions;
      }
      renderMessages();
      renderSuggestions();
    } catch (error) {
      /* An empty conversation is a normal state. */
    }
  }

  function bind() {
    const form = $("chatForm");
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        const input = $("chatInput");
        const value = input ? input.value : "";
        if (input) input.value = "";
        ask(value);
      });
    }
    const clearButton = $("chatClearBtn");
    if (clearButton) {
      clearButton.addEventListener("click", async function () {
        const id = analysisId();
        state.messages = [];
        state.lastQuestion = null;
        renderMessages();
        hide($("chatError"));
        if (!id) return;
        try {
          await api.clearChat(id);
          toast("Conversation cleared.", "success", 2000);
        } catch (error) {
          toast("The conversation could not be cleared.", "warning");
        }
      });
    }
    const retryButton = $("chatRetryBtn");
    if (retryButton) retryButton.addEventListener("click", retry);
    document.querySelectorAll('input[name="chatRole"]').forEach(function (radio) {
      radio.addEventListener("change", function () {
        state.role = currentRole();
        const note = $("chatRoleNote");
        if (note) {
          note.textContent = state.role === "mentor"
            ? "Mentor mode: concise architecture, dependency flow and review guidance."
            : "Student mode: step-by-step explanations, beginner-friendly files and terminology.";
        }
      });
    });
  }

  function init() {
    bind();
    state.role = currentRole();
    renderMessages();
    renderSuggestions();
    loadConversation();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  app.chat = {
    reset: function () {
      state.messages = [];
      state.lastQuestion = null;
      renderMessages();
    },
    ask: ask,
    retry: retry,
  };
})();
