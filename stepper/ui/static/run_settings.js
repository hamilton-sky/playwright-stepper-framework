// Run settings dialog. Every [data-run-settings] control is a plain link or
// a GET form button to /run-settings, which works with no script at all. With
// script, that page's form is fetched and shown in <dialog id="rs-dialog">
// instead: Esc and Cancel close it, focus starts on its heading and returns
// to the opener. The form still posts to /runs, so the server does all checks.
(function () {
  "use strict";
  var opener = null;

  function selectedUrl(button) {
    var form = button.form;
    var params = new URLSearchParams();
    if (form) {
      var boxes = document.querySelectorAll('input[name="flow"][form="' + form.id + '"]:checked');
      boxes.forEach(function (b) { params.append("flow", b.value); });
    }
    return params.toString() ? "/run-settings?" + params.toString() : null;
  }

  function close(dialog) {
    if (dialog.open) { dialog.close(); }
    dialog.innerHTML = "";
    if (opener) { opener.focus(); opener = null; }
  }

  function open(url, from) {
    var dialog = document.getElementById("rs-dialog");
    if (!dialog || typeof dialog.showModal !== "function") { window.location.href = url; return; }
    fetch(url, { credentials: "same-origin", headers: { "Accept": "text/html" } })
      .then(function (r) { return r.text().then(function (t) { return { ok: r.ok, text: t }; }); })
      .then(function (got) {
        var doc = new DOMParser().parseFromString(got.text, "text/html");
        var sheet = doc.getElementById("rs-form");
        if (!sheet) { window.location.href = url; return; }
        dialog.innerHTML = "";
        dialog.appendChild(document.importNode(sheet, true));
        opener = from;
        dialog.showModal();
        var title = dialog.querySelector("#rs-title");
        if (title && title.tagName === "H1") {
          // The page behind already has its h1: inside the dialog the title is an h2.
          var h2 = document.createElement("h2");
          h2.id = title.id;
          h2.textContent = title.textContent;
          title.parentNode.replaceChild(h2, title);
          title = h2;
        }
        var head = dialog.querySelector(".rs-head");
        if (head && !head.querySelector("[data-rs-close]")) {
          var x = document.createElement("button");
          x.type = "button";
          x.className = "btn btn--ghost btn--icon";
          x.setAttribute("data-rs-close", "");
          x.setAttribute("aria-label", "Close");
          var NS = "http://www.w3.org/2000/svg";
          var svg = document.createElementNS(NS, "svg");
          svg.setAttribute("class", "icon");
          svg.setAttribute("aria-hidden", "true");
          var use = document.createElementNS(NS, "use");
          use.setAttribute("href", "#i-x");
          svg.appendChild(use);
          x.appendChild(svg);
          head.appendChild(x);
        }
        if (title) { title.setAttribute("tabindex", "-1"); title.focus(); }
        dialog.querySelectorAll("[data-rs-close]").forEach(function (c) {
          c.addEventListener("click", function (e) { e.preventDefault(); close(dialog); });
        });
      })
      .catch(function () { window.location.href = url; });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var dialog = document.getElementById("rs-dialog");
    if (dialog) {
      dialog.addEventListener("cancel", function (e) { e.preventDefault(); close(dialog); });
    }
    document.querySelectorAll("[data-run-settings]").forEach(function (el) {
      el.addEventListener("click", function (e) {
        var url = el.tagName === "A" ? el.getAttribute("href") : selectedUrl(el);
        e.preventDefault();
        if (!url) {
          var note = document.getElementById("run-note") || document.getElementById("toast");
          if (note) { note.hidden = false; note.textContent = "Select at least one flow first."; }
          return;
        }
        open(url, el);
      });
    });
  });
})();
