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
