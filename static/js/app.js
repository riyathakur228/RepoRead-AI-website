/* RepoRead AI — shared UI helpers, navigation and toasts. */
(function () {
  "use strict";

  const root = (window.RepoRead = window.RepoRead || {});
  const SVG_NS = "http://www.w3.org/2000/svg";

  const ICONS = {
    chevron: '<path d="m7.5 4.5 5.5 5.5-5.5 5.5" />',
    folder:
      '<path d="M3 6.2A2.2 2.2 0 0 1 5.2 4h3.1l1.9 2h4.6A2.2 2.2 0 0 1 17 8.2v6.6A2.2 2.2 0 0 1 14.8 17H5.2A2.2 2.2 0 0 1 3 14.8Z" />',
    file: '<path d="M5.5 3h6l4 4v10H5.5Z" /><path d="M11.5 3v4h4" />',
    branch:
      '<circle cx="6" cy="5" r="1.6" /><circle cx="6" cy="15" r="1.6" /><circle cx="14" cy="8" r="1.6" /><path d="M6 6.6v6.8M14 9.6c0 2.2-1.7 3.4-4 4" />',
    link: '<path d="M8.2 11.8a3 3 0 0 0 4.2 0l2.2-2.2a3 3 0 0 0-4.2-4.2L9.2 6.6" /><path d="M11.8 8.2a3 3 0 0 0-4.2 0L5.4 10.4a3 3 0 0 0 4.2 4.2l1.2-1.2" />',
    external: '<path d="M8 4H4v12h12v-4" /><path d="M12 4h4v4M16 4 8 12" />',
    check: '<path d="m5 10 3.2 3.2L15 6.5" />',
    info: '<circle cx="10" cy="10" r="7.5" /><path d="M10 9.2v4.2M10 6.6v.2" />',
    copy: '<rect x="7" y="7" width="9" height="9" rx="1.5" /><path d="M13 7V5.5A1.5 1.5 0 0 0 11.5 4h-6A1.5 1.5 0 0 0 4 5.5v6A1.5 1.5 0 0 0 5.5 13H7" />',
    arrow: '<path d="M4 10h12M11 5l5 5-5 5" />',
    code: '<path d="m6.5 6.5-3.5 3.5 3.5 3.5M13.5 6.5l3.5 3.5-3.5 3.5M11.5 4.5l-3 11" />',
    star: '<path d="m10 2.8 2.2 4.5 5 .7-3.6 3.5.9 5-4.5-2.4-4.5 2.4.9-5L2.8 8l5-.7Z" />',
    alert:
      '<path d="M10 6.5v3.5" /><circle cx="10" cy="13.5" r=".5" fill="currentColor" /><path d="M8.6 3.4 2.5 14a1.6 1.6 0 0 0 1.4 2.4h12.2a1.6 1.6 0 0 0 1.4-2.4L11.4 3.4a1.6 1.6 0 0 0-2.8 0Z" />',
  };

  function prettyLabel(value) {
    return String(value || "")
      .replace(/[_-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .replace(/^\w/, function (character) {
        return character.toUpperCase();
      });
  }

  function el(tag, attributes) {
    const node = document.createElement(tag);
    const attrs = attributes || {};
    Object.keys(attrs).forEach(function (key) {
      const value = attrs[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "class" || key === "className") {
        node.className = String(value);
        return;
      }
      if (key === "text") {
        node.textContent = String(value);
        return;
      }
      if (key === "style" && typeof value === "object") {
        Object.keys(value).forEach(function (property) {
          node.style.setProperty(property, String(value[property]));
        });
        return;
      }
      if (key === "dataset" && typeof value === "object") {
        Object.keys(value).forEach(function (property) {
          node.dataset[property] = String(value[property]);
        });
        return;
      }
      if (key.indexOf("on") === 0 && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
        return;
      }
      if (value === true) {
        node.setAttribute(key, "");
        return;
      }
      node.setAttribute(key, String(value));
    });

    const children = Array.prototype.slice.call(arguments, 2);
    appendChildren(node, children);
    return node;
  }

  function appendChildren(node, children) {
    children.forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      if (Array.isArray(child)) {
        appendChildren(node, child);
        return;
      }
      node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    });
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function icon(name, className) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 20 20");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.7");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    if (className) svg.setAttribute("class", className);
    svg.innerHTML = ICONS[name] || ICONS.file;
    return svg;
  }

  function debounce(callback, wait) {
    let timer = null;
    return function () {
      const args = arguments;
      const context = this;
      window.clearTimeout(timer);
      timer = window.setTimeout(function () {
        callback.apply(context, args);
      }, wait);
    };
  }

  function toast(message, type, duration) {
    const region = document.getElementById("toastRegion");
    if (!region) return;
    const node = el(
      "div",
      { class: "toast " + (type || "success"), role: "status" },
      el("span", { class: "toast-dot", "aria-hidden": "true" }),
      el("span", { text: message })
    );
    region.appendChild(node);
    const timeout = Number.isFinite(duration) ? duration : 4400;
    window.setTimeout(function () {
      node.classList.add("is-leaving");
      window.setTimeout(function () {
        if (node.parentNode) node.parentNode.removeChild(node);
      }, 220);
    }, Math.max(1200, timeout));
  }

  async function copyText(text) {
    const value = String(text == null ? "" : text);
    if (!value) {
      toast("There is nothing to copy.", "warning");
      return false;
    }
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(value);
      } else {
        const helper = el("textarea", {
          style: { position: "fixed", top: "-1000px", opacity: "0" },
          readonly: true,
        });
        helper.value = value;
        document.body.appendChild(helper);
        helper.select();
        const copied = document.execCommand("copy");
        document.body.removeChild(helper);
        if (!copied) throw new Error("copy failed");
      }
      toast("Copied to clipboard.", "success", 2200);
      return true;
    } catch (error) {
      toast("Copy failed. Select the text and copy it manually.", "error");
      return false;
    }
  }

  function setupNavigation() {
    const header = document.getElementById("siteHeader");
    const toggle = document.getElementById("navToggle");
    const nav = document.getElementById("primaryNav");

    if (header) {
      const updateHeader = function () {
        header.classList.toggle("is-scrolled", window.scrollY > 8);
      };
      updateHeader();
      window.addEventListener("scroll", updateHeader, { passive: true });
    }

    if (!toggle || !nav) return;

    const closeNav = function () {
      nav.classList.remove("is-open");
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-label", "Open navigation");
    };

    toggle.addEventListener("click", function () {
      const open = !nav.classList.contains("is-open");
      nav.classList.toggle("is-open", open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
    });

    nav.addEventListener("click", function (event) {
      if (event.target && event.target.closest("a")) closeNav();
    });

    document.addEventListener("click", function (event) {
      if (!nav.classList.contains("is-open")) return;
      if (nav.contains(event.target) || toggle.contains(event.target)) return;
      closeNav();
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && nav.classList.contains("is-open")) {
        closeNav();
        toggle.focus();
      }
    });

    window.addEventListener("resize", function () {
      if (window.innerWidth > 900) closeNav();
    });
  }

  function init() {
    setupNavigation();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  root.el = el;
  root.ui = {
    clear: clear,
    icon: icon,
    debounce: debounce,
    toast: toast,
    copyText: copyText,
    prettyLabel: prettyLabel,
  };
})();
