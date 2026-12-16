(function () {
  "use strict";
  var links = [];
  var box = null;
  var img = null;
  var index = 0;
  var opener = null;

  function show(i) {
    index = (i + links.length) % links.length;
    var a = links[index];
    img.src = a.getAttribute("href");
    img.alt = (a.querySelector("img") || {}).alt || "";
  }

  function close() {
    if (!box) { return; }
    document.removeEventListener("keydown", onKey);
    box.remove();
    box = null;
    if (opener) { opener.focus(); }
  }

  function onKey(e) {
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); show(index - 1); }
    else if (e.key === "ArrowRight") { e.preventDefault(); show(index + 1); }
    else if (e.key === "Tab") { e.preventDefault(); box.querySelector("button").focus(); }
  }

  function open(a) {
    opener = a;
    box = document.createElement("div");
    box.className = "lightbox";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-label", "Screenshot");
    img = document.createElement("img");
    var button = document.createElement("button");
    button.type = "button";
    button.className = "btn lightbox-close";
    button.textContent = "Close";
    button.addEventListener("click", close);
    box.addEventListener("click", function (e) { if (e.target === box) { close(); } });
    box.appendChild(img);
    box.appendChild(button);
    document.body.appendChild(box);
    show(links.indexOf(a));
    document.addEventListener("keydown", onKey);
    button.focus();
  }

  // Delegated, and the list is read at each click: the Live page adds and changes
  // its screenshot links after load.
  function collect() {
    var seen = {};
    return Array.prototype.filter.call(document.querySelectorAll("a[data-lightbox]"), function (a) {
      var href = a.getAttribute("href");
      return !a.hidden && href && !seen[href] && (seen[href] = true);
    });
  }

  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest("a[data-lightbox]") : null;
    if (!a || box) { return; }
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) { return; }
    e.preventDefault();
    links = collect();
    if (links.indexOf(a) < 0) {
      a = links.filter(function (l) { return l.getAttribute("href") === a.getAttribute("href"); })[0];
    }
    if (a) { open(a); }
  });
})();
