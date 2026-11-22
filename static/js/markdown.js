/* RepoRead AI — small, dependency-free Markdown renderer for AI answers.
 * All text is HTML-escaped before markup is applied; only https links are
 * emitted. Code blocks get lightweight token highlighting. */
(function () {
  "use strict";

  const root = (window.RepoRead = window.RepoRead || {});

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(value) {
    try {
      const url = new URL(String(value), window.location.href);
      return ["http:", "https:"].indexOf(url.protocol) !== -1 ? escapeHtml(url.href) : null;
    } catch (error) {
      return null;
    }
  }

  function inline(text) {
    let html = escapeHtml(text);
    html = html.replace(/`([^`]+)`/g, function (_match, code) {
      return '<code class="md-inline">' + code + "</code>";
    });
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");
    html = html.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (match, label, href) {
      const url = safeUrl(href.replace(/&amp;/g, "&"));
      return url ? '<a href="' + url + '" target="_blank" rel="noopener noreferrer">' + label + "</a>" : label;
    });
    return html;
  }

  const KEYWORDS = /\b(const|let|var|function|return|class|def|import|from|export|default|async|await|if|else|elif|for|while|try|except|catch|new|this|self|public|private|void|int|str|bool|true|false|True|False|None|null|undefined|interface|type|extends|implements|raise|throw|yield|lambda|package|fn|struct|impl|use)\b/;

  function highlight(code, language) {
    const tokenRe = /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\/\/[^\n]*|#[^\n]*|\/\*[\s\S]*?\*\/|\b\d+(?:\.\d+)?\b|\b[A-Za-z_$][\w$]*\b)/g;
    let html = "";
    let last = 0;
    let match;
    while ((match = tokenRe.exec(code)) !== null) {
      html += escapeHtml(code.slice(last, match.index));
      const token = match[0];
      let cls = "md-tok";
      if (/^["'`]/.test(token)) cls = "md-tok-string";
      else if (/^(\/\/|#|\/\*)/.test(token)) cls = "md-tok-comment";
      else if (/^\d/.test(token)) cls = "md-tok-number";
      else if (KEYWORDS.test(token)) cls = "md-tok-keyword";
      html += '<span class="' + cls + '">' + escapeHtml(token) + "</span>";
      last = match.index + token.length;
    }
    html += escapeHtml(code.slice(last));
    const label = language && /^[\w+-]{1,20}$/.test(language) ? language : "text";
    return '<pre class="md-code" data-language="' + label + '"><code>' + html + "</code></pre>";
  }

  function renderBlocks(text) {
    const source = String(text == null ? "" : text).replace(/\r\n/g, "\n");
    const parts = source.split(/```/);
    let html = "";
    for (let index = 0; index < parts.length; index += 1) {
      const segment = parts[index];
      if (index % 2 === 1) {
        const newline = segment.indexOf("\n");
        const language = newline === -1 ? "" : segment.slice(0, newline).trim();
        const code = newline === -1 ? segment : segment.slice(newline + 1);
        html += highlight(code.replace(/\n$/, ""), language);
        continue;
      }
      html += renderProse(segment);
    }
    return html;
  }

  function renderProse(segment) {
    const lines = segment.split("\n");
    const out = [];
    let listType = null;
    function closeList() {
      if (listType) {
        out.push("</" + listType + ">");
        listType = null;
      }
    }
    for (const raw of lines) {
      const line = raw.trim();
      if (!line) {
        closeList();
        continue;
      }
      const heading = line.match(/^(#{1,4})\s+(.+)$/);
      if (heading) {
        closeList();
        const level = Math.min(heading[1].length + 1, 6);
        out.push("<h" + level + ">" + inline(heading[2]) + "</h" + level + ">");
        continue;
      }
      const unordered = line.match(/^[-*+]\s+(.+)$/);
      const ordered = line.match(/^\d+[.)]\s+(.+)$/);
      if (unordered || ordered) {
        const wanted = unordered ? "ul" : "ol";
        if (listType !== wanted) {
          closeList();
          out.push("<" + wanted + ">");
          listType = wanted;
        }
        out.push("<li>" + inline((unordered || ordered)[1]) + "</li>");
        continue;
      }
      closeList();
      out.push("<p>" + inline(line) + "</p>");
    }
    closeList();
    return out.join("");
  }

  root.markdown = { render: renderBlocks, escapeHtml: escapeHtml };
})();
