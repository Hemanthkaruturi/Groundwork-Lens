/* GroundWork Lens — Minimal vanilla client behavior (zero CDN) */
(function () {
  "use strict";

  // Copy buttons in Setup wizard & Not-set-up page
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-copy-target], [data-copy-text]");
    if (!btn) return;
    var text = btn.getAttribute("data-copy-text");
    if (!text) {
      var targetSel = btn.getAttribute("data-copy-target");
      var el = targetSel ? document.querySelector(targetSel) : null;
      text = el ? (el.value !== undefined ? el.value : el.textContent) : "";
    }
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text.trim()).then(function () {
        var orig = btn.textContent;
        btn.textContent = "Copied";
        setTimeout(function () { btn.textContent = orig; }, 1400);
      });
    }
  });

  // Setup wizard: "Let other GitHub accounts install this app" toggles the
  // manifest's `public` flag. Without JS the app is created private.
  document.addEventListener("change", function (ev) {
    var box = ev.target;
    if (!box.matches || !box.matches("[data-manifest-public]")) return;
    var field = document.querySelector(box.getAttribute("data-manifest-public"));
    if (!field) return;
    try {
      var manifest = JSON.parse(field.value);
      manifest["public"] = !!box.checked;
      field.value = JSON.stringify(manifest);
    } catch (e) {
      /* leave the manifest unchanged */
    }
  });

  // Confirmation prompt before approving a document
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    var confirmMsg = form.getAttribute("data-confirm");
    if (confirmMsg && !window.confirm(confirmMsg)) {
      ev.preventDefault();
    }
  });

  // Document page: edit the document in place, like a word processor.
  // The file stays Markdown. Blocks the person did not touch are saved back
  // exactly as written (their source lines are reused), and only changed
  // blocks are turned back into Markdown, so diffs stay small.
  var richDoc = document.querySelector("[data-rich-doc]");
  if (richDoc) setUpRichEditor(richDoc);

  function setUpRichEditor(docEl) {
    var toolbar = document.querySelector("[data-rich-toolbar]");
    var savebar = document.querySelector("[data-rich-savebar]");
    var form = document.querySelector("[data-rich-form]");
    var bodyField = document.querySelector("[data-rich-body]");
    var mdPanel = document.querySelector("[data-md-panel]");
    var mdText = document.getElementById("doc-body-editor");
    var startBtns = document.querySelectorAll("[data-rich-edit-start]");
    if (!toolbar || !savebar || !form || !bodyField || !mdText) return;

    var blockLines;
    try { blockLines = JSON.parse(docEl.getAttribute("data-block-lines") || "[]"); }
    catch (e) { return; } // leave the plain Markdown editor in charge
    var originalBody = mdText.value;
    var srcLines = originalBody.split("\n");
    var originalHTML = docEl.innerHTML;
    var origBlocks = {};
    var editing = false;
    var submitting = false;

    // With JavaScript on, the Markdown panel is a fallback opened on request.
    if (mdPanel) mdPanel.classList.add("hidden");

    function blockId(el) {
      if (el.nodeType !== 1) return null;
      var id = el.getAttribute("data-b");
      if (id === null && el.tagName === "PRE" && el.firstElementChild) id = el.firstElementChild.getAttribute("data-b");
      return id === null ? null : parseInt(id, 10);
    }

    function start() {
      if (mdPanel && !mdPanel.classList.contains("hidden")) {
        mdPanel.scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
      if (editing) { docEl.focus(); return; }
      editing = true;
      origBlocks = {};
      for (var i = 0; i < docEl.children.length; i++) {
        var id = blockId(docEl.children[i]);
        if (id !== null && !(id in origBlocks)) origBlocks[id] = docEl.children[i].outerHTML;
      }
      docEl.setAttribute("contenteditable", "true");
      docEl.setAttribute("spellcheck", "true");
      docEl.classList.add("is-editing");
      toolbar.classList.remove("hidden");
      savebar.classList.remove("hidden");
      for (var s = 0; s < startBtns.length; s++) startBtns[s].classList.add("hidden");
      try {
        document.execCommand("defaultParagraphSeparator", false, "p");
        document.execCommand("styleWithCSS", false, false);
      } catch (e) { /* older browsers: defaults are fine */ }
      toolbar.scrollIntoView({ behavior: "smooth", block: "start" });
      docEl.focus({ preventScroll: true });
    }

    function stop(restore) {
      editing = false;
      if (restore) docEl.innerHTML = originalHTML;
      docEl.removeAttribute("contenteditable");
      docEl.classList.remove("is-editing");
      toolbar.classList.add("hidden");
      savebar.classList.add("hidden");
      for (var s = 0; s < startBtns.length; s++) startBtns[s].classList.remove("hidden");
    }

    function isDirty() { return editing && docEl.innerHTML !== originalHTML; }

    for (var s = 0; s < startBtns.length; s++) {
      startBtns[s].addEventListener("click", function (ev) { ev.preventDefault(); start(); });
    }

    savebar.querySelector("[data-rich-cancel]").addEventListener("click", function () {
      if (isDirty() && !window.confirm("Discard your changes?")) return;
      stop(true);
    });

    savebar.querySelector("[data-rich-to-markdown]").addEventListener("click", function () {
      mdText.value = isDirty() ? toMarkdown() : originalBody;
      stop(true);
      if (mdPanel) {
        mdPanel.classList.remove("hidden");
        mdPanel.scrollIntoView({ behavior: "smooth", block: "start" });
        mdText.focus({ preventScroll: true });
      }
    });

    form.addEventListener("submit", function (ev) {
      if (!isDirty()) {
        ev.preventDefault();
        window.alert("You have not changed anything yet.");
        return;
      }
      bodyField.value = toMarkdown();
      submitting = true;
    });

    window.addEventListener("beforeunload", function (ev) {
      if (isDirty() && !submitting) { ev.preventDefault(); ev.returnValue = ""; }
    });

    // Paste as plain text so styles copied from other apps don't leak in.
    docEl.addEventListener("paste", function (ev) {
      if (!editing) return;
      ev.preventDefault();
      var text = (ev.clipboardData || window.clipboardData).getData("text/plain");
      document.execCommand("insertText", false, text);
    });
    docEl.addEventListener("drop", function (ev) { if (editing) ev.preventDefault(); });

    docEl.addEventListener("keydown", function (ev) {
      if (!editing) return;
      if ((ev.ctrlKey || ev.metaKey) && (ev.key === "k" || ev.key === "K")) {
        ev.preventDefault();
        runCommand("link");
      }
    });

    // ---- Toolbar ----
    toolbar.addEventListener("mousedown", function (ev) {
      if (ev.target.closest("[data-cmd]")) ev.preventDefault(); // keep the text selection
    });
    toolbar.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-cmd]");
      if (!btn || !editing) return;
      runCommand(btn.getAttribute("data-cmd"));
      updateToolbar();
    });

    function selectionInDoc() {
      var sel = window.getSelection();
      if (!sel || !sel.rangeCount) return null;
      var r = sel.getRangeAt(0);
      return docEl.contains(r.commonAncestorContainer) ? r : null;
    }

    function closestIn(node, selector) {
      var el = node && (node.nodeType === 1 ? node : node.parentElement);
      el = el && el.closest(selector);
      return el && docEl.contains(el) && el !== docEl ? el : null;
    }

    function currentBlockTag() {
      var r = selectionInDoc();
      var el = r && closestIn(r.startContainer, "p,h1,h2,h3,h4,h5,h6,pre,blockquote,li,div,td,th");
      return el ? el.tagName.toLowerCase() : "";
    }

    function escapeHTML(t) {
      return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function runCommand(cmd) {
      docEl.focus({ preventScroll: true });
      var r = selectionInDoc();
      if (!r && cmd !== "undo" && cmd !== "redo") return;
      var tag = currentBlockTag();
      switch (cmd) {
        case "p": document.execCommand("formatBlock", false, "<p>"); break;
        case "h2":
        case "h3":
          document.execCommand("formatBlock", false, tag === cmd ? "<p>" : "<" + cmd + ">");
          break;
        case "quote":
          if (closestIn(r.startContainer, "blockquote")) document.execCommand("outdent");
          else document.execCommand("formatBlock", false, "<blockquote>");
          break;
        case "pre": document.execCommand("formatBlock", false, tag === "pre" ? "<p>" : "<pre>"); break;
        case "bold": document.execCommand("bold"); break;
        case "italic": document.execCommand("italic"); break;
        case "ul": document.execCommand("insertUnorderedList"); break;
        case "ol": document.execCommand("insertOrderedList"); break;
        case "undo": document.execCommand("undo"); break;
        case "redo": document.execCommand("redo"); break;
        case "code": {
          var codeEl = closestIn(r.commonAncestorContainer, "code");
          if (codeEl && !codeEl.closest("pre")) {
            var range = document.createRange();
            range.selectNode(codeEl);
            var sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            document.execCommand("insertText", false, codeEl.textContent);
          } else if (!r.collapsed) {
            document.execCommand("insertHTML", false, "<code>" + escapeHTML(r.toString()) + "</code>");
          }
          break;
        }
        case "link": {
          var saved = r.cloneRange();
          var linkEl = closestIn(r.commonAncestorContainer, "a");
          var url = window.prompt("Link address (leave empty to remove the link)", linkEl ? linkEl.getAttribute("href") : "https://");
          if (url === null) return;
          url = url.trim();
          var selNow = window.getSelection();
          selNow.removeAllRanges();
          selNow.addRange(saved);
          if (linkEl && !url) {
            var lr = document.createRange();
            lr.selectNodeContents(linkEl);
            selNow.removeAllRanges();
            selNow.addRange(lr);
            document.execCommand("unlink");
          } else if (url) {
            if (/^\s*(javascript|vbscript|data):/i.test(url)) { window.alert("That kind of link is not allowed."); return; }
            if (linkEl) linkEl.setAttribute("href", url);
            else if (saved.collapsed) document.execCommand("insertHTML", false, '<a href="' + escapeHTML(url) + '">' + escapeHTML(url) + "</a>");
            else document.execCommand("createLink", false, url);
          }
          break;
        }
      }
    }

    function updateToolbar() {
      if (!editing) return;
      var tag = currentBlockTag();
      var r = selectionInDoc();
      var state = {
        p: tag === "p",
        h2: tag === "h2",
        h3: tag === "h3",
        pre: tag === "pre",
        quote: !!(r && closestIn(r.startContainer, "blockquote")),
        ul: !!(r && closestIn(r.startContainer, "ul")),
        ol: !!(r && closestIn(r.startContainer, "ol")),
        code: !!(r && closestIn(r.startContainer, "code") && tag !== "pre"),
        link: !!(r && closestIn(r.startContainer, "a")),
        bold: false,
        italic: false,
      };
      try {
        state.bold = document.queryCommandState("bold");
        state.italic = document.queryCommandState("italic");
      } catch (e) { /* ignore */ }
      var btns = toolbar.querySelectorAll("[data-cmd]");
      for (var i = 0; i < btns.length; i++) {
        var on = !!state[btns[i].getAttribute("data-cmd")];
        btns[i].classList.toggle("is-active", on);
        btns[i].setAttribute("aria-pressed", on ? "true" : "false");
      }
    }
    document.addEventListener("selectionchange", updateToolbar);

    // ---- HTML -> Markdown ----
    var BLOCK_TAGS = /^(P|DIV|H[1-6]|UL|OL|LI|BLOCKQUOTE|PRE|TABLE|THEAD|TBODY|TR|HR|SECTION|ARTICLE)$/;

    function isBlock(node) { return node.nodeType === 1 && BLOCK_TAGS.test(node.tagName); }

    function escapeText(t) {
      var out = "";
      for (var i = 0; i < t.length; i++) {
        var c = t[i];
        var prev = t[i - 1] || " ";
        var next = t[i + 1] || " ";
        if (c === "\\" || c === "*" || c === "`") out += "\\" + c;
        else if (c === "_" && !(/[A-Za-z0-9]/.test(prev) && /[A-Za-z0-9]/.test(next))) out += "\\_";
        else if (c === "]" && /[(\[:]/.test(next)) out += "\\]";
        else if (c === "<" && /[A-Za-z\/!?]/.test(next)) out += "\\<";
        else if (c === "&" && /^&#?[A-Za-z0-9]+;/.test(t.slice(i))) out += "\\&";
        else out += c;
      }
      return out;
    }

    // A changed paragraph must not turn into a heading, list, quote or rule.
    function escapeLineStart(line) {
      var m = line.match(/^(\d+)([.)])(?=\s|$)/);
      if (m) return m[1] + "\\" + line.slice(m[1].length);
      if (/^([#>+=|~-])/.test(line)) return "\\" + line;
      return line;
    }

    function wrap(inner, mark) {
      var m = inner.match(/^(\s*)([\s\S]*?)(\s*)$/);
      return m[2] ? m[1] + mark + m[2] + mark + m[3] : inner;
    }

    function inlineMd(node, inCell) {
      var out = "";
      var kids = node.childNodes;
      for (var i = 0; i < kids.length; i++) {
        var k = kids[i];
        if (k.nodeType === 3) {
          out += escapeText(k.nodeValue.replace(/[\s ]+/g, " "));
          continue;
        }
        if (k.nodeType !== 1) continue;
        switch (k.tagName) {
          case "STRONG": case "B": out += wrap(inlineMd(k, inCell), "**"); break;
          case "EM": case "I": out += wrap(inlineMd(k, inCell), "*"); break;
          case "CODE": {
            var code = k.textContent.replace(/\n/g, " ");
            if (!code) break;
            var runs = code.match(/`+/g) || [];
            var ticks = "`";
            while (runs.indexOf(ticks) !== -1) ticks += "`";
            var pad = /^`|`$/.test(code) ? " " : "";
            out += ticks + pad + code + pad + ticks;
            break;
          }
          case "A": {
            var href = (k.getAttribute("href") || "").trim();
            var text = inlineMd(k, inCell);
            if (!href || href === "#blocked-link") { out += text; break; }
            href = /[\s()<>]/.test(href) ? "<" + href.replace(/[<>]/g, encodeURIComponent) + ">" : href;
            out += "[" + (text || escapeText(href)) + "](" + href + ")";
            break;
          }
          case "IMG":
            out += "![" + escapeText(k.getAttribute("alt") || "") + "](" + (k.getAttribute("src") || "") + ")";
            break;
          case "BR":
            if (i === kids.length - 1) break; // the browser's end-of-line placeholder
            out += inCell ? " " : "\\\n";
            break;
          default:
            out += inlineMd(k, inCell);
            if (isBlock(k)) out += " ";
        }
      }
      return out;
    }

    function paragraphMd(node) {
      return inlineMd(node, false).trim().split("\n").map(function (l) { return escapeLineStart(l.trim()); }).join("\n");
    }

    function indent(text, prefix, firstPrefix) {
      return text.split("\n").map(function (l, i) {
        if (i === 0) return firstPrefix + l;
        return l ? prefix + l : "";
      }).join("\n");
    }

    function listMd(list) {
      var ordered = list.tagName === "OL";
      var n = parseInt(list.getAttribute("start") || "1", 10) || 1;
      var items = [];
      var loose = false;
      for (var i = 0; i < list.children.length; i++) {
        var li = list.children[i];
        if (li.tagName !== "LI") continue;
        var marker = ordered ? (n++) + ". " : "- ";
        var parts = blocksMd(li);
        var hasPara = !!li.querySelector(":scope > p");
        if (hasPara) loose = true;
        var body = parts.join(hasPara ? "\n\n" : "\n").replace(/^\s+/, "");
        items.push(indent(body, " ".repeat(marker.length), marker));
      }
      return items.join(loose ? "\n\n" : "\n");
    }

    function preMd(pre) {
      var code = pre.querySelector("code");
      var lang = "";
      if (code) {
        var m = (code.className || "").match(/language-(\S+)/);
        if (m) lang = m[1];
      }
      var text = pre.textContent.replace(/\n$/, "");
      var fence = "```";
      while (text.indexOf(fence) !== -1) fence += "`";
      return fence + lang + "\n" + text + "\n" + fence;
    }

    function tableMd(table) {
      var rows = table.querySelectorAll("tr");
      if (!rows.length) return "";
      var lines = [];
      var width = 0;
      var cells = [];
      for (var i = 0; i < rows.length; i++) {
        var row = [];
        for (var j = 0; j < rows[i].children.length; j++) {
          row.push(inlineMd(rows[i].children[j], true).trim().replace(/\|/g, "\\|"));
        }
        width = Math.max(width, row.length);
        cells.push(row);
      }
      for (var r = 0; r < cells.length; r++) {
        while (cells[r].length < width) cells[r].push("");
        lines.push("| " + cells[r].join(" | ") + " |");
        if (r === 0) lines.push("|" + new Array(width + 1).join(" --- |"));
      }
      return lines.join("\n");
    }

    function blockMd(el) {
      var tag = el.tagName;
      if (/^H[1-6]$/.test(tag)) {
        var h = inlineMd(el, false).trim().replace(/\\\n/g, " ");
        return h ? new Array(parseInt(tag[1], 10) + 1).join("#") + " " + h : "";
      }
      switch (tag) {
        case "UL": case "OL": return listMd(el);
        case "PRE": return preMd(el);
        case "TABLE": return tableMd(el);
        case "HR": return "---";
        case "BLOCKQUOTE":
          return blocksMd(el).join("\n\n").split("\n").map(function (l) { return l ? "> " + l : ">"; }).join("\n");
        case "P": case "DIV": case "SECTION": case "ARTICLE": case "LI":
          for (var i = 0; i < el.children.length; i++) {
            if (isBlock(el.children[i])) return blocksMd(el).join("\n\n");
          }
          return paragraphMd(el);
        default:
          return paragraphMd(el);
      }
    }

    // Children of a container as a list of Markdown blocks; loose inline
    // content (text typed straight into the page or a list item) becomes a paragraph.
    function blocksMd(container) {
      var out = [];
      var run = document.createElement("div");
      function flush() {
        if (!run.childNodes.length) return;
        var md = paragraphMd(run);
        if (md) out.push(md);
        run = document.createElement("div");
      }
      var kids = Array.prototype.slice.call(container.childNodes);
      for (var i = 0; i < kids.length; i++) {
        if (isBlock(kids[i])) {
          flush();
          var md = blockMd(kids[i]);
          if (md.trim()) out.push(md);
        } else {
          run.appendChild(kids[i].cloneNode(true));
        }
      }
      flush();
      return out;
    }

    function trimTrailingBlank(lines) {
      while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    }

    function toMarkdown() {
      if (docEl.innerHTML === originalHTML) return originalBody;
      var out = [];
      var prevId = null; // source block the previous output block came from, untouched
      var seen = {};
      var run = document.createElement("div");

      function pushChanged(md) {
        if (!md.trim()) return;
        trimTrailingBlank(out);
        if (out.length) out.push("");
        Array.prototype.push.apply(out, md.split("\n"));
        prevId = null;
      }
      function flushRun() {
        if (!run.childNodes.length) return;
        pushChanged(paragraphMd(run));
        run = document.createElement("div");
      }

      var kids = Array.prototype.slice.call(docEl.childNodes);
      for (var i = 0; i < kids.length; i++) {
        var node = kids[i];
        if (!isBlock(node)) {
          if (node.nodeType === 3 && !node.nodeValue.trim() && !run.childNodes.length) continue;
          run.appendChild(node.cloneNode(true));
          continue;
        }
        flushRun();
        var id = blockId(node);
        if (id !== null && !seen[id] && origBlocks[id] === node.outerHTML && blockLines[id]) {
          seen[id] = true;
          var span = blockLines[id];
          if (prevId !== null && id === prevId + 1) {
            // Neighbours in the original too: keep the original spacing between them.
            Array.prototype.push.apply(out, srcLines.slice(blockLines[prevId][1], span[1]));
          } else {
            trimTrailingBlank(out);
            if (out.length) out.push("");
            else if (id === 0) Array.prototype.push.apply(out, srcLines.slice(0, span[0]));
            Array.prototype.push.apply(out, srcLines.slice(span[0], span[1]));
          }
          prevId = id;
        } else {
          pushChanged(blockMd(node));
        }
      }
      flushRun();

      if (prevId !== null && prevId === blockLines.length - 1) {
        Array.prototype.push.apply(out, srcLines.slice(blockLines[prevId][1]));
        return out.join("\n");
      }
      trimTrailingBlank(out);
      return out.join("\n") + "\n";
    }

    // Exposed for tests and debugging only.
    docEl.lensToMarkdown = function () { return toMarkdown(); };
    docEl.lensStartEditing = start;
  }

  // Live markdown preview on Document editor
  var previewBtn = document.getElementById("btn-live-preview");
  if (previewBtn) {
    previewBtn.addEventListener("click", function () {
      var editor = document.getElementById("doc-body-editor");
      var out = document.getElementById("doc-live-preview-pane");
      var csrf = document.querySelector('input[name="_csrf"]');
      if (!editor || !out || !csrf) return;
      var body = new URLSearchParams();
      body.set("_csrf", csrf.value);
      body.set("markdown", editor.value);
      fetch("/api/preview-markdown", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: body.toString(),
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          out.innerHTML = data.html || "";
          out.classList.remove("hidden");
        })
        .catch(function () {});
    });
  }

  // Screenshot count & size guard before submit
  var imgInput = document.getElementById("request-images-input");
  var imgPreview = document.getElementById("request-images-info");
  if (imgInput && imgPreview) {
    imgInput.addEventListener("change", function () {
      var files = imgInput.files || [];
      if (files.length > 5) {
        imgPreview.textContent = "You can attach up to 5 images per request.";
        return;
      }
      var names = [];
      for (var i = 0; i < files.length; i++) {
        if (files[i].size > 5 * 1024 * 1024) {
          imgPreview.textContent = files[i].name + " is larger than 5 MB.";
          return;
        }
        names.push(files[i].name);
      }
      imgPreview.textContent = names.length ? "Selected: " + names.join(", ") : "";
    });
  }

  // Project picker: fill a repo's branch suggestions the first time its field is used
  document.addEventListener("focusin", function (ev) {
    var input = ev.target;
    if (!input.matches || !input.matches("input[data-branches-repo]")) return;
    var list = document.getElementById(input.getAttribute("list"));
    if (!list || list.getAttribute("data-branches-loaded")) return;
    list.setAttribute("data-branches-loaded", "1");
    var qs = new URLSearchParams();
    qs.set("host_id", input.getAttribute("data-branches-host"));
    qs.set("repo", input.getAttribute("data-branches-repo"));
    fetch("/api/branches?" + qs.toString(), { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        (data.branches || []).forEach(function (name) {
          var opt = document.createElement("option");
          opt.value = name;
          list.appendChild(opt);
        });
      })
      .catch(function () {});
  });

  // Project picker: filter the repo list as you type. Hidden repos stay selected.
  var repoSearch = document.querySelector("[data-repo-search]");
  if (repoSearch) {
    var searchInput = repoSearch.querySelector("input");
    var searchCount = repoSearch.querySelector("[data-repo-search-count]");
    var searchEmpty = document.querySelector("[data-repo-search-empty]");
    var repoCards = document.querySelectorAll("[data-repo-name]");
    repoSearch.classList.remove("hidden");
    var applyRepoSearch = function () {
      var terms = searchInput.value.toLowerCase().split(/\s+/).filter(Boolean);
      var shown = 0;
      for (var k = 0; k < repoCards.length; k++) {
        var name = repoCards[k].getAttribute("data-repo-name");
        var match = terms.every(function (t) { return name.indexOf(t) !== -1; });
        repoCards[k].classList.toggle("hidden", !match);
        if (match) shown++;
      }
      searchCount.textContent = terms.length ? shown + " of " + repoCards.length + " shown" : "";
      if (searchEmpty) searchEmpty.classList.toggle("hidden", shown > 0);
    };
    searchInput.addEventListener("input", applyRepoSearch);
    searchInput.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") ev.preventDefault(); // don't submit the form from the search box
    });
  }

  // Project picker: follow a repo on another branch by adding a field for it
  var addBranchBtns = document.querySelectorAll("[data-add-branch]");
  for (var b = 0; b < addBranchBtns.length; b++) {
    addBranchBtns[b].classList.remove("hidden");
    addBranchBtns[b].addEventListener("click", function (ev) {
      ev.preventDefault();
      var wrap = ev.currentTarget.closest("[data-branch-list]");
      var first = wrap && wrap.querySelector("input.branch-input");
      if (!first) return;
      var input = first.cloneNode(false);
      input.value = "";
      input.placeholder = "another branch, e.g. dev";
      wrap.insertBefore(input, ev.currentTarget);
      input.focus();
    });
  }

  // Project page: sections fold open and shut, and Lens remembers which ones
  // you closed. Browser storage can be missing or blocked, so every access is
  // guarded and the page works the same without it (all sections open).
  var foldKey = function (name) { return "lens.fold." + name; };
  var folds = document.querySelectorAll("details[data-fold]");
  for (var f = 0; f < folds.length; f++) {
    try {
      if (window.localStorage.getItem(foldKey(folds[f].getAttribute("data-fold"))) === "closed") {
        folds[f].open = false;
      }
    } catch (e) { /* storage unavailable: leave it open */ }
    folds[f].addEventListener("toggle", function (ev) {
      var el = ev.currentTarget;
      try {
        if (el.open) window.localStorage.removeItem(foldKey(el.getAttribute("data-fold")));
        else window.localStorage.setItem(foldKey(el.getAttribute("data-fold")), "closed");
      } catch (e) { /* ignore */ }
    });
  }

  // Opening a section from "At a glance" (or a #link) unfolds it first
  var openFoldFor = function (hash) {
    if (!hash || hash.length < 2) return;
    var target = document.getElementById(decodeURIComponent(hash.slice(1)));
    var fold = target && target.closest("details[data-fold]");
    if (fold && !fold.open) fold.open = true;
  };
  window.addEventListener("hashchange", function () { openFoldFor(window.location.hash); });
  document.addEventListener("click", function (ev) {
    var link = ev.target.closest && ev.target.closest('a[href^="#"]');
    if (link) openFoldFor(link.getAttribute("href"));
  });
  openFoldFor(window.location.hash);

  // Long lists show their first rows and a "Show all N" button
  var clampLists = document.querySelectorAll("[data-clamp]");
  for (var c = 0; c < clampLists.length; c++) {
    var extra = clampLists[c].querySelectorAll(".is-extra");
    if (!extra.length) continue;
    var total = clampLists[c].querySelectorAll(".list-row").length;
    clampLists[c].classList.add("is-clamped");
    var more = document.createElement("button");
    more.type = "button";
    more.className = "list-more";
    more.textContent = "Show all " + total;
    more.addEventListener("click", function (ev) {
      var btn = ev.currentTarget;
      var list = btn.previousElementSibling;
      var clamped = list.classList.toggle("is-clamped");
      btn.textContent = clamped ? "Show all " + list.querySelectorAll(".list-row").length : "Show fewer";
    });
    clampLists[c].parentNode.insertBefore(more, clampLists[c].nextSibling);
  }

  // Back buttons: return to the Lens page the person came from, keeping its
  // scroll position; opened from a bookmark or another site, follow the link.
  var backLinks = document.querySelectorAll("a[data-back]");
  for (var b = 0; b < backLinks.length; b++) {
    backLinks[b].addEventListener("click", function (ev) {
      var cameFromLens = false;
      try {
        cameFromLens = !!document.referrer && new URL(document.referrer).origin === window.location.origin &&
          document.referrer !== window.location.href;
      } catch (e) { cameFromLens = false; }
      if (cameFromLens && window.history.length > 1) {
        ev.preventDefault();
        window.history.back();
      }
    });
  }

  // Format ISO timestamps in viewer's local timezone
  var timeEls = document.querySelectorAll("time[data-iso]");
  for (var i = 0; i < timeEls.length; i++) {
    var iso = timeEls[i].getAttribute("data-iso");
    if (!iso) continue;
    var d = new Date(iso);
    if (!isNaN(d.getTime())) {
      timeEls[i].title = d.toLocaleString();
      if (timeEls[i].getAttribute("data-format") === "datetime") {
        try {
          timeEls[i].textContent = d.toLocaleString(undefined, {
            day: "numeric", month: "short", year: "numeric",
            hour: "2-digit", minute: "2-digit"
          });
        } catch (e) { /* keep the server-rendered UTC text */ }
      }
    }
  }
})();
