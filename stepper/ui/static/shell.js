(function () {
  "use strict";
  var root = document.documentElement;
  var THEME = "stepper.theme";
  var SIDEBAR = "stepper.sidebar";

  function read(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function write(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* storage blocked: the choice lasts this page only */ }
  }
  function isDark() {
    var set = root.getAttribute("data-theme");
    if (set) { return set === "dark"; }
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  // Before first paint: apply what was stored, so there is no flash.
  var theme = read(THEME);
  if (theme === "light" || theme === "dark") { root.setAttribute("data-theme", theme); }
  if (read(SIDEBAR) === "collapsed") { root.classList.add("sidebar-collapsed"); }

  document.addEventListener("DOMContentLoaded", function () {
    var themeButton = document.getElementById("theme-toggle");
    if (themeButton) {
      themeButton.setAttribute("aria-pressed", isDark() ? "true" : "false");
      themeButton.addEventListener("click", function () {
        var next = isDark() ? "light" : "dark";
        root.setAttribute("data-theme", next);
        write(THEME, next);
        themeButton.setAttribute("aria-pressed", next === "dark" ? "true" : "false");
      });
    }

    var sidebarButton = document.getElementById("sidebar-toggle");
    if (sidebarButton) {
      var sync = function () {
        var collapsed = root.classList.contains("sidebar-collapsed");
        sidebarButton.setAttribute("aria-expanded", collapsed ? "false" : "true");
        sidebarButton.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
      };
      sync();
      sidebarButton.addEventListener("click", function () {
        var collapsed = root.classList.toggle("sidebar-collapsed");
        write(SIDEBAR, collapsed ? "collapsed" : "expanded");
        sync();
      });
    }

    // A filter form submits when a control changes; without script the Apply button does it.
    var forms = document.querySelectorAll("form[data-autosubmit]");
    Array.prototype.forEach.call(forms, function (form) {
      form.addEventListener("change", function () { form.submit(); });
    });

    // A button marked aria-disabled stays focusable but does nothing.
    document.addEventListener("click", function (event) {
      var target = event.target.closest ? event.target.closest("[aria-disabled='true']") : null;
      if (target) { event.preventDefault(); }
    });
  });
})();
