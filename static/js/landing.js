/* RepoRead AI — landing page repository intake. */
(function () {
  "use strict";

  const root = window.RepoRead || {};
  const ui = root.ui || {};
  const ALLOWED_HOSTS = ["github.com", "www.github.com"];

  function showError(form, message) {
    if (!form) return;
    const node = form.querySelector(".field-error");
    if (!node) return;
    node.textContent = message;
    node.hidden = !message;
    const input = form.querySelector('input[name="repo_url"], input[type="url"]');
    if (input) {
      input.setAttribute("aria-invalid", message ? "true" : "false");
    }
  }

  function normalizeRepoUrl(rawValue) {
    const raw = String(rawValue || "").trim();
    if (!raw) {
      throw new Error("Paste a public GitHub repository URL first.");
    }

    let value = raw;
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(value)) {
      if (/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?\/[A-Za-z0-9._-]{1,100}$/.test(value)) {
        value = "https://github.com/" + value;
      } else {
        throw new Error("Enter a full GitHub URL, for example https://github.com/owner/repo.");
      }
    }

    let url;
    try {
      url = new URL(value);
    } catch (error) {
      throw new Error("That does not look like a valid URL. Try https://github.com/owner/repo.");
    }

    if (url.protocol !== "https:") {
      throw new Error("Use the https:// GitHub URL. Other schemes are not accepted.");
    }
    if (ALLOWED_HOSTS.indexOf(url.hostname.toLowerCase()) === -1) {
      throw new Error("Only public github.com repository URLs are supported.");
    }
    if (url.username || url.password || url.port) {
      throw new Error("Remove credentials and ports from the repository URL.");
    }

    const parts = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
    if (parts.length < 2) {
      throw new Error("The URL must include an owner and a repository name.");
    }

    const owner = parts[0];
    let repo = parts[1];
    if (repo.toLowerCase().endsWith(".git")) repo = repo.slice(0, -4);

    if (!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/.test(owner)) {
      throw new Error("The repository owner in that URL is not valid.");
    }
    if (!/^[A-Za-z0-9._-]{1,100}$/.test(repo) || repo === "." || repo === "..") {
      throw new Error("The repository name in that URL is not valid.");
    }

    let branch = "";
    if (parts.length > 2) {
      if (parts[2] !== "tree" || parts.length < 4) {
        throw new Error("Use the repository root URL. Only an optional /tree/<branch> path is supported.");
      }
      branch = parts.slice(3).join("/");
      if (!branch || branch.indexOf("..") !== -1) {
        throw new Error("The branch in that URL is not valid.");
      }
    }

    return "https://github.com/" + owner + "/" + repo + (branch ? "/tree/" + branch : "");
  }

  function attachForm(form) {
    if (!form) return;
    const input = form.querySelector('input[name="repo_url"], input[type="url"]');
    const submit = form.querySelector('button[type="submit"]');

    if (input) {
      input.addEventListener("input", function () {
        showError(form, "");
      });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!input) return;

      let normalized;
      try {
        normalized = normalizeRepoUrl(input.value);
      } catch (error) {
        showError(form, error.message);
        input.focus();
        return;
      }

      showError(form, "");
      input.value = normalized;
      form.classList.add("is-submitting");
      if (submit) {
        submit.disabled = true;
        submit.dataset.originalLabel = submit.textContent;
        submit.textContent = "Opening workspace…";
      }

      window.location.assign("/dashboard?repo=" + encodeURIComponent(normalized));
    });

    form._repoReadNormalize = normalizeRepoUrl;
  }

  function init() {
    document.querySelectorAll(".repo-form").forEach(attachForm);

    document.querySelectorAll(".sample-chip[data-repo]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        const form = chip.closest("section") && chip.closest("section").querySelector(".repo-form");
        const targetForm = form || document.getElementById("landingRepoForm");
        if (!targetForm) return;
        const input = targetForm.querySelector('input[name="repo_url"], input[type="url"]');
        if (!input) return;
        input.value = chip.dataset.repo || "";
        showError(targetForm, "");
        input.focus({ preventScroll: true });
        if (typeof targetForm.requestSubmit === "function") {
          targetForm.requestSubmit();
        } else {
          targetForm.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
        }
      });
    });

    // "Try a Sample Repository" loads a real public repository live through
    // the GitHub API. No sample data is hardcoded anywhere.
    const sampleButton = document.getElementById("landingSampleBtn");
    if (sampleButton) {
      sampleButton.addEventListener("click", function () {
        window.location.assign("/dashboard?sample=1");
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  root.landing = { normalizeRepoUrl: normalizeRepoUrl };
})();
