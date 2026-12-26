// Before and after in one place: a click, Enter or Space on a pair swaps the two pictures.
(function () {
  "use strict";

  function setUp(pair) {
    var sides = pair.querySelectorAll(".cmp-side");
    if (pair.querySelectorAll("img").length < 2) { return; }
    var bar = document.createElement("div");
    bar.className = "btn-row";
    var button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn--sm";
    bar.appendChild(button);
    pair.parentNode.insertBefore(bar, pair);

    function show(which) {            // null: side by side, 0: before, 1: after
      pair.classList.toggle("is-single", which !== null);
      sides[0].hidden = which === 1;
      sides[1].hidden = which === 0;
      button.textContent = which === null ? "Show in one place" : "Show side by side";
      pair.dataset.shown = which === null ? "" : String(which);
    }

    function swap() { show(pair.dataset.shown === "1" ? 0 : 1); }

    button.addEventListener("click", function () { show(pair.dataset.shown ? null : 1); });
    pair.addEventListener("click", swap);
    pair.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); swap(); }
    });
    show(null);
  }

  document.querySelectorAll("[data-compare]").forEach(setUp);
})();
