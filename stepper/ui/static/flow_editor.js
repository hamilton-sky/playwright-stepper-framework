/* The flow editor: a text area over the same text in colour, one undo list, and a
   step list read back from the text. The text is the only copy of the flow; the
   server checks it (POST /flows/check) and saves it (POST /flows/<name>/save). */
(function () {
  "use strict";
  var LINE = 22;                                  // px, as .fe-code's line-height in app.css
  var data = JSON.parse(document.getElementById("fe-data").textContent);
  var area = document.getElementById("fe-text");
  var S = { text: data.text, saved: data.text, own: data.own, flow: null, bad: null, check: null,
            sel: null, hist: [data.text], at: 0, saving: false,
            pos: null };                          // pos: where a new step goes, set by the actions panel
  var hooks = { change: [], pick: [], gap: [] };
  function tell(name, value) { hooks[name].forEach(function (f) { f(value); }); }

  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
  function lineOf(text, i) { return text.slice(0, i).split("\n").length - 1; }

  /* Put the real values back, each only under the key it came from. */
  function reveal(text) {
    return text.replace(/("(?:\\.|[^"\\])*")(\s*:\s*)("(?:\\.|[^"\\])*")/g, function (all, key, colon, value) {
      try {
        var mask = data.masks[JSON.parse(value)];
        return mask && mask.key === JSON.parse(key) ? key + colon + JSON.stringify(mask.value) : all;
      } catch (e) { return all; }
    });
  }

  /* The first and last line of every top-level step, however the text is laid out. */
  function stepLines(text) {
    var out = [], stack = [], key = null, last = null, from = 0;
    for (var i = 0; i < text.length; i++) {
      var c = text[i];
      if (c === '"') {
        var j = i + 1;
        while (j < text.length && text[j] !== '"') { j += text[j] === "\\" ? 2 : 1; }
        last = text.slice(i + 1, j);
        i = j;
      } else if (c === ":" && stack.length === 1) { key = last;
      } else if (c === "{" || c === "[") {
        stack.push(c);
        if (stack.length === 3 && key === "steps" && c === "{") { from = i; }
      } else if (c === "}" || c === "]") {
        if (stack.length === 3 && key === "steps" && c === "}") { out.push([lineOf(text, from), lineOf(text, i)]); }
        stack.pop();
      }
    }
    return out;
  }

  function parse() {
    try {
      var flow = JSON.parse(S.text);
      if (!flow || !Array.isArray(flow.steps)) { throw new Error("no steps"); }
      S.flow = flow;
      S.bad = false;
    } catch (e) { S.bad = true; }
  }

  /* ---- undo: one list of texts, a pause in typing makes an entry ---- */
  function commit() {
    if (S.hist[S.at] === S.text) { return; }
    S.hist = S.hist.slice(0, S.at + 1);
    S.hist.push(S.text);
    if (S.hist.length > 200) { S.hist.shift(); }
    S.at = S.hist.length - 1;
  }
  function travel(by) {
    commit();
    var to = S.at + by;
    if (to < 0 || to >= S.hist.length) { return; }
    var was = S.text;
    S.at = to;
    S.text = S.hist[to];
    S.sel = null;
    changed();
    // Leave the caret where the text changed.
    var i = 0;
    while (i < was.length && i < S.text.length && was[i] === S.text[i]) { i++; }
    area.setSelectionRange(i, i);
    $("fe-code").scrollTop = Math.max(0, lineOf(S.text, i) * LINE - 120);
  }

  /* Take a text made elsewhere as one change to undo, and show step `sel` of it. */
  function apply(text, sel) {
    commit();
    S.text = text;
    commit();
    S.sel = null;
    changed();
    if (sel !== null) { show(sel); }
  }

  /* ---- drawing ---- */
  function colour(line) {
    var out = "", i = 0;
    line.replace(/("(?:\\.|[^"\\])*")(\s*:)?|-?\b\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\b|\b(?:true|false|null)\b/g, function (all, str, colon, at) {
      out += esc(line.slice(i, at));
      var kind = str ? (colon ? "k" : "s") : /^[tfn]/.test(all) ? "l" : "n";
      out += '<span class="' + kind + '">' + esc(str || all) + "</span>" + (colon || "");
      i = at + all.length;
      return all;
    });
    return out + esc(line.slice(i));
  }
  function drawCode() {
    var spans = stepLines(S.text), sel = S.sel === null ? null : spans[S.sel], bad = {};
    if (S.check && !S.check.ok) {
      if (S.check.line) { bad[S.check.line - 1] = true; }
      S.check.problems.forEach(function (p) {
        if (p.severity === "error" && p.step !== null && spans[p.step]) { bad[spans[p.step][0]] = true; }
      });
    }
    document.querySelector("#fe-code pre").innerHTML = S.text.split("\n").map(function (line, i) {
      var cls = "fe-line" + (sel && i >= sel[0] && i <= sel[1] ? " is-sel" : "") + (bad[i] ? " is-bad" : "");
      return '<span class="' + cls + '" data-n="' + (i + 1) + '">' + colour(line) + "</span>";
    }).join("");
    if (area.value !== S.text) { area.value = S.text; }
  }
  function drawOutline() {
    $("flow-editor").classList.toggle("is-stale", S.bad);
    if (S.bad) { return; }
    function gap(i) {
      if (S.pos === null) { return ""; }
      var on = S.pos === i, word = on ? "New step goes here" : "Insert here";
      return '<button type="button" class="fe-gap" data-gap="' + i + '" aria-pressed="' + on + '" aria-label="' + word +
        (i ? ", after step " + i : ", at the start") + '"><span>' + word + "</span></button>";
    }
    if (S.pos !== null) { S.pos = Math.min(S.pos, S.flow.steps.length); }
    $("fe-outline").innerHTML = "<ol>" + S.flow.steps.map(function (s, i) {
      s = s && typeof s === "object" ? s : {};
      return "<li>" + gap(i) + '<button type="button" class="fe-step" data-step="' + i + '" aria-current="' + (S.sel === i) + '"><span class="o-n">' + (i + 1) +
        '</span><span><span class="o-a">' + esc(s.action || s.include || "?") + '</span><span class="o-d">' + esc(s.description || "") + "</span></span></button></li>";
    }).join("") + "<li>" + gap(S.flow.steps.length) + "</li></ol>";
  }
  function note() { return S.text === S.saved ? "No changes yet" : "Unsaved changes"; }
  function drawStatus() {
    var c = S.check, html = "";
    if (!c) { html = '<span class="subtle">Checking</span>';
    } else if (c.failed) { html = '<span class="check check--bad">' + esc(c.failed) + "</span>";
    } else if (S.bad && c.line) {
      html = '<span class="check check--bad">Not valid JSON, line ' + c.line + '</span><span class="subtle">' + esc(c.problems[0].text) + "</span>";
    } else {
      var errors = c.problems.filter(function (p) { return p.severity === "error"; }).length;
      html = c.ok ? '<span class="check check--ok">Valid</span><span class="subtle">' + note() + "</span>"
        : '<span class="check check--bad">' + errors + " problem" + (errors === 1 ? "" : "s") + " to fix before saving</span>";
      if (c.problems.length) {
        html += "<ul>" + c.problems.map(function (p) {
          var words = (p.step === null ? "" : "Step " + (p.step + 1) + ": ") + p.text;
          var cls = p.severity === "error" ? "is-error" : "is-warning";
          return '<li class="' + cls + '">' + (p.step === null ? esc(words) : '<button type="button" data-goto="' + p.step + '">' + esc(words) + "</button>") + "</li>";
        }).join("") + "</ul>";
      }
    }
    if ($("fe-status").innerHTML !== html) { $("fe-status").innerHTML = html; }
  }
  function off(id, isOff) { $(id).setAttribute("aria-disabled", isOff ? "true" : "false"); }
  function drawButtons() {
    off("fe-save", S.saving || S.bad || !S.check || !S.check.ok || (S.own && S.text === S.saved));
    off("fe-undo", S.at === 0 && S.hist[0] === S.text);
    off("fe-redo", S.at >= S.hist.length - 1 || S.hist[S.at] !== S.text);
  }
  function changed() {
    parse();
    drawCode(); drawOutline(); drawButtons();
    // The last answer stays up until the next one, but this part is known now.
    var said = $("fe-status").querySelector(".check--ok + .subtle");
    if (said) { said.textContent = note(); }
    askCheck();
    tell("change");
  }

  /* ---- the server ---- */
  function post(url, body) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().catch(function () { return { error: "Stepper answered " + r.status + "." }; })
          .then(function (answer) { answer.status = r.status; return answer; });
      });
  }
  var checkTimer, checkNo = 0;
  function askCheck(now) {
    clearTimeout(checkTimer);
    var no = ++checkNo;
    S.check = null;
    checkTimer = setTimeout(function () {
      post("/flows/check", { text: reveal(S.text) }).then(function (answer) {
        if (no !== checkNo) { return; }
        S.check = answer.problems ? answer : { failed: answer.error || "The check did not work.", ok: false, problems: [] };
      }, function () {
        if (no === checkNo) { S.check = { failed: "Stepper is not answering. Is it still running?", ok: false, problems: [] }; }
      }).then(function () {
        if (no === checkNo) { drawCode(); drawStatus(); drawButtons(); }
      });
    }, now ? 0 : 300);
  }

  var toastTimer;
  function toast(message) {
    var t = $("toast");
    t.hidden = false;
    t.textContent = message;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, 5000);
  }
  function ask(title, body, choices) {
    var d = $("fe-dialog");
    d.innerHTML = '<h2 id="fe-dialog-title">' + esc(title) + "</h2><p>" + esc(body) + '</p><div class="btn-row">' + choices.map(function (c, i) {
      return '<button type="button" class="btn' + (i ? "" : " btn--primary") + '" data-choice="' + i + '">' + esc(c[0]) + "</button>";
    }).join("") + "</div>";
    d.onclick = function (e) {
      var b = e.target.closest("[data-choice]");
      if (b) { d.close(); choices[+b.getAttribute("data-choice")][1](); }
    };
    d.showModal();
  }
  function keep() { area.focus({ preventScroll: true }); }

  function saveAs() {
    S.own = false;
    $("fe-saveas").hidden = false;
    $("fe-name").value = data.copy_name;
    $("fe-file").textContent = data.copy_name + ".json";
    $("fe-save").textContent = "Save copy";
    if ($("fe-sched")) { $("fe-sched").hidden = true; }
    drawButtons();
    $("fe-name").focus();
    $("fe-name").select();
  }
  var leaving = false;
  function leave(url) { leaving = true; window.location.assign(url); }
  function save() {
    if ($("fe-save").getAttribute("aria-disabled") === "true") { return; }
    commit();
    S.saving = true;
    drawButtons();
    var body = { text: reveal(S.text), version: data.version };
    if (!S.own) { body.save_as = $("fe-name").value.trim(); }
    post("/flows/" + encodeURIComponent(data.name) + "/save", body).then(function (answer) {
      if (answer.saved) {
        try { window.sessionStorage.setItem("stepper.saved", "Saved " + answer.shown + ". It has not run yet."); } catch (e) { /* no storage: no message */ }
        leave("/flows/" + encodeURIComponent(answer.name));
        return;
      }
      if (answer.code === "changed") {
        ask("This file changed on disk", data.name + ".json was changed or removed after you opened it. Saving now would lose that change.", [
          ["Save mine as a new flow", saveAs],
          ["Load the disk version", function () { leave(window.location.pathname); }],
          ["Keep editing", keep]
        ]);
      } else { toast(answer.error || "That could not be saved."); }
    }, function () { toast("Stepper is not answering, so nothing was saved."); })
      .then(function () { S.saving = false; drawButtons(); });
  }

  function show(i) {
    S.sel = i;
    drawCode(); drawOutline();
    var span = stepLines(S.text)[i];
    if (span) { $("fe-code").scrollTop = Math.max(0, span[0] * LINE - 2 * LINE); }
    var b = document.querySelector('.fe-step[data-step="' + i + '"]');
    if (b) { b.focus({ preventScroll: true }); }
  }

  function showHidden() {
    $("fe-reveal").hidden = true;
    commit();
    // Showing a value is not a change: every text to undo to shows it too.
    S.hist = S.hist.map(reveal);
    S.saved = reveal(S.saved);
    S.text = S.hist[S.at];
    changed();
    keep();
  }

  /* ---- events ---- */
  var typing;
  area.addEventListener("input", function () {
    S.text = area.value;
    S.sel = null;
    changed();
    clearTimeout(typing);
    typing = setTimeout(function () { commit(); drawButtons(); }, 500);
  });
  $("fe-name").addEventListener("input", function () { $("fe-file").textContent = $("fe-name").value.trim() + ".json"; });
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (t.closest("[aria-disabled='true']")) { return; }
    var step = t.closest("[data-step]"), go = t.closest("[data-goto]"), gap = t.closest("[data-gap]");
    if (step || go) {
      if (S.bad) { return; }
      var i = +(step ? step.getAttribute("data-step") : go.getAttribute("data-goto"));
      show(i);
      tell("pick", i);
      return;
    }
    if (gap) {
      if (S.bad) { return; }
      S.pos = +gap.getAttribute("data-gap");
      S.sel = null;
      drawCode(); drawOutline();
      document.querySelector('[data-gap="' + S.pos + '"]').focus({ preventScroll: true });
      tell("gap", S.pos);
      return;
    }
    if (t.closest("#fe-save")) { save(); return; }
    if (t.closest("#fe-undo")) { travel(-1); return; }
    if (t.closest("#fe-redo")) { travel(1); return; }
    if (t.closest("#fe-reveal")) { showHidden(); return; }
    if (t.closest("#fe-cancel") && S.text !== S.saved) {
      e.preventDefault();
      ask("Discard your changes?", "They have not been saved.", [["Keep editing", keep],
        ["Discard", function () { leave($("fe-cancel").getAttribute("href")); }]]);
    }
  });
  document.addEventListener("keydown", function (e) {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || $("fe-dialog").open) { return; }
    var k = e.key.toLowerCase();
    if (k === "s") { e.preventDefault(); save(); return; }
    // Undo in another field is that field's own.
    if (e.target !== area && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) { return; }
    if (k === "z") { e.preventDefault(); travel(e.shiftKey ? 1 : -1); }
    if (k === "y") { e.preventDefault(); travel(1); }
  });
  window.addEventListener("beforeunload", function (e) {
    if (!leaving && S.text !== S.saved) { e.preventDefault(); e.returnValue = ""; }
  });

  // What the panel beside the text works through; the text stays the only copy.
  window.StepperEditor = { state: S, data: data, esc: esc, post: post, apply: apply, toast: toast,
    reveal: reveal, outline: drawOutline, on: function (name, f) { hooks[name].push(f); } };

  // A reload can bring back what the browser remembers of the field: the file wins.
  area.value = S.text;
  changed();
  askCheck(true);
  drawStatus();
  area.setSelectionRange(0, 0);
  area.focus({ preventScroll: true });
})();
