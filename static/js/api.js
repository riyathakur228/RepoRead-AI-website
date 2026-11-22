/* RepoRead AI — shared API client and formatting helpers. */
(function () {
  "use strict";

  const root = (window.RepoRead = window.RepoRead || {});

  class ApiError extends Error {
    constructor(message, options) {
      super(message);
      this.name = "ApiError";
      this.code = (options && options.code) || "request_failed";
      this.status = (options && options.status) || 0;
      this.details = options && options.details;
    }
  }

  async function request(path, options) {
    const settings = Object.assign({ method: "GET", headers: {} }, options || {});
    settings.headers = Object.assign({ Accept: "application/json" }, settings.headers || {});
    let response;
    try {
      response = await fetch(path, settings);
    } catch (error) {
      throw new ApiError(
        "Could not reach the RepoRead AI server. Check that the Flask app is still running.",
        { code: "network_error", details: error }
      );
    }

    const contentType = response.headers.get("content-type") || "";
    let payload = null;
    if (contentType.indexOf("application/json") !== -1) {
      try {
        payload = await response.json();
      } catch (error) {
        payload = null;
      }
    }

    if (!response.ok) {
      const info = payload && payload.error ? payload.error : {};
      const fallback =
        response.status === 429
          ? "Too many requests. Wait a moment and try again."
          : "The server returned an unexpected response (" + response.status + ").";
      throw new ApiError(info.message || fallback, {
        code: info.code || "http_error",
        status: response.status,
        details: payload,
      });
    }

    if (payload === null) {
      throw new ApiError("The server returned an unreadable response.", {
        code: "invalid_response",
        status: response.status,
      });
    }
    return payload;
  }

  function jsonPost(url, body) {
    return request(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  }

  const api = {
    config: function () {
      return request("/api/config");
    },
    analyze: function (repoUrl, options) {
      const settings = Object.assign({ method: "POST" }, options || {});
      settings.headers = Object.assign(
        { "Content-Type": "application/json" },
        settings.headers || {}
      );
      settings.body = JSON.stringify({ repo_url: repoUrl });
      return request("/api/analyze", settings);
    },
    getAnalysis: function (analysisId) {
      return request("/api/analysis/" + encodeURIComponent(analysisId));
    },
    getTree: function (analysisId) {
      return request("/api/analysis/" + encodeURIComponent(analysisId) + "/tree");
    },
    getFile: function (analysisId, path) {
      return request(
        "/api/analysis/" +
          encodeURIComponent(analysisId) +
          "/file?path=" +
          encodeURIComponent(path)
      );
    },
    explainFile: function (analysisId, path, detail) {
      const body = { path: path };
      if (detail) body.detail = detail;
      return jsonPost(
        "/api/analysis/" + encodeURIComponent(analysisId) + "/explain",
        body
      );
    },
    getSetup: function (analysisId) {
      return request("/api/analysis/" + encodeURIComponent(analysisId) + "/setup");
    },
    chat: function (analysisId, question, history) {
      return jsonPost("/api/analysis/" + encodeURIComponent(analysisId) + "/chat", {
        question: question,
        history: Array.isArray(history) ? history.slice(-8) : [],
      });
    },
    getChat: function (analysisId) {
      return request("/api/analysis/" + encodeURIComponent(analysisId) + "/chat");
    },
    clearChat: function (analysisId) {
      return request("/api/analysis/" + encodeURIComponent(analysisId) + "/chat", {
        method: "DELETE",
      });
    },
    ask: function (payload) {
      return jsonPost("/api/ask", payload || {});
    },
    generatePr: function (payload) {
      return jsonPost("/api/pr/generate", payload || {});
    },
    prContent: function (analysisId) {
      return request("/api/pr/content?analysis_id=" + encodeURIComponent(analysisId));
    },
    savePrContent: function (contentId, content, tone) {
      return request("/api/pr/content/" + encodeURIComponent(contentId), {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: content, tone: tone }),
      });
    },
    deletePrContent: function (contentId) {
      return request("/api/pr/content/" + encodeURIComponent(contentId), { method: "DELETE" });
    },
    availability: function (analysisId) {
      return request("/api/analysis/" + encodeURIComponent(analysisId) + "/availability");
    },
    settings: function () {
      return request("/api/settings");
    },
    history: function (limit, offset, query) {
      const safeLimit = Number.isFinite(Number(limit)) ? Number(limit) : 100;
      const safeOffset = Number.isFinite(Number(offset)) ? Number(offset) : 0;
      const term = String(query || "").trim();
      const search = term ? "&q=" + encodeURIComponent(term) : "";
      return request(
        "/api/history?limit=" + safeLimit + "&offset=" + safeOffset + search
      );
    },
    deleteHistory: function (analysisId) {
      return request("/api/history/" + encodeURIComponent(analysisId), {
        method: "DELETE",
      });
    },
  };

  const numberFormatter = new Intl.NumberFormat("en-US");
  const compactFormatter = new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 1,
  });

  function formatNumber(value) {
    const number = Number(value);
    return Number.isFinite(number) ? numberFormatter.format(number) : "0";
  }

  function formatCompact(value) {
    const number = Number(value);
    return Number.isFinite(number) ? compactFormatter.format(number) : "0";
  }

  function parseDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function formatDate(value, options) {
    const date = parseDate(value);
    if (!date) return "—";
    const settings = Object.assign(
      {
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      },
      options || {}
    );
    try {
      return new Intl.DateTimeFormat(undefined, settings).format(date);
    } catch (error) {
      return date.toISOString();
    }
  }

  function formatRelative(value) {
    const date = parseDate(value);
    if (!date) return "—";
    const seconds = Math.round((date.getTime() - Date.now()) / 1000);
    const absolute = Math.abs(seconds);
    const suffix = seconds < 0 ? " ago" : " from now";
    if (absolute < 10) return "just now";
    if (absolute < 60) return absolute + "s" + suffix;
    if (absolute < 3600) return Math.round(absolute / 60) + " min" + suffix;
    if (absolute < 86400) return Math.round(absolute / 3600) + " h" + suffix;
    if (absolute < 2592000) return Math.round(absolute / 86400) + " d" + suffix;
    if (absolute < 31536000) return Math.round(absolute / 2592000) + " mo" + suffix;
    return Math.round(absolute / 31536000) + " y" + suffix;
  }

  function formatBytes(value) {
    const bytes = Number(value);
    if (!Number.isFinite(bytes) || bytes <= 0) return "—";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1048576) return (bytes / 1024).toFixed(1).replace(/\.0$/, "") + " KB";
    return (bytes / 1048576).toFixed(1).replace(/\.0$/, "") + " MB";
  }

  function truncate(value, length) {
    const text = String(value == null ? "" : value);
    const limit = Number(length) || 120;
    if (text.length <= limit) return text;
    return text.slice(0, Math.max(0, limit - 1)).replace(/\s+\S*$/, "") + "…";
  }

  function titleCase(value) {
    const text = String(value == null ? "" : value);
    if (!text) return "";
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function basename(path) {
    const normalized = String(path || "").replace(/\\/g, "/");
    const parts = normalized.split("/").filter(Boolean);
    return parts.length ? parts[parts.length - 1] : normalized;
  }

  root.api = api;
  root.ApiError = ApiError;
  root.format = {
    number: formatNumber,
    compact: formatCompact,
    date: formatDate,
    relative: formatRelative,
    bytes: formatBytes,
    truncate: truncate,
    titleCase: titleCase,
    basename: basename,
  };
})();
