(function () {
  "use strict";
  var LIVE = { queued: 1, running: 1 };
  var LABELS = {
    queued: ["Queued", "○"], running: ["Running", "●"], waiting: ["Waiting", "○"],
    stopped: ["Stopped", "■"], not_started: ["Not started", "✕"], empty: ["Empty", "○"],
    passed: ["Passed", "✓"], failed: ["Failed", "✕"], healed: ["Healed", "↻"],
    incomplete: ["Incomplete", "◐"], skipped: ["Skipped", "→"]
  };
  var RELOAD = "stepper.live.reload";
  var MAX_LOG = 200;

  var jobs = {};   // job_id -> {state, run_id, total, rows: {num: row}}
  var source = null;

  function section(id) {
    var all = document.querySelectorAll("section[data-job]");
    for (var i = 0; i < all.length; i++) {
      if (all[i].getAttribute("data-job") === id) { return all[i]; }
    }
    return null;
  }
  function part(root, role) { return root.querySelector("[data-role='" + role + "']"); }

  function label(state) { return LABELS[state] || [state, ""]; }
  function setBadge(el, state) {
    if (!el) { return; }
    var l = label(state);
    el.className = "badge badge--" + state;
    el.textContent = "";
    var glyph = document.createElement("span");
    glyph.setAttribute("aria-hidden", "true");
    glyph.textContent = l[1];
    el.appendChild(glyph);
    el.appendChild(document.createTextNode(" " + l[0]));
  }
  function seconds(ms) {
    if (typeof ms !== "number") { return ""; }
    return ms < 60000 ? (ms / 1000).toFixed(1) + " s" : Math.floor(ms / 60000) + " min " + Math.floor(ms % 60000 / 1000) + " s";
  }

  // The same rule the server renders with: a step with a row has its status; in a running job
  // the first step without one is running; every other step without one is waiting.
  function paintSteps(id) {
    var job = jobs[id], root = section(id);
    if (!job || !root) { return; }
    var running = job.state === "running";
    var items = root.querySelectorAll("li[data-step]");
    var done = 0;
    for (var i = 0; i < items.length; i++) {
      var li = items[i];
      var row = job.rows[li.getAttribute("data-step")];
      var state;
      if (row) { state = row.status || "waiting"; done += 1; }
      else if (running) { state = "running"; running = false; }
      else { state = "waiting"; }
      li.setAttribute("data-state", state);
      setBadge(part(li, "badge"), state);
      var time = part(li, "time");
      if (time) { time.textContent = row ? seconds(row.duration_ms) : ""; }
      if (row && row.description) {
        var desc = part(li, "desc");
        if (desc) { desc.textContent = row.description; }
      }
    }
    var bar = root.querySelector("[role='progressbar']");
    if (bar && items.length) {
      bar.setAttribute("aria-valuenow", String(done));
      var fill = part(bar, "meter");
      if (fill) { fill.style.width = Math.round(100 * done / items.length) + "%"; }
    }
  }

  var HIDE = "stepper.live.shot.hidden";

  function shotUrl(runId, name) {
    return "/runs/" + encodeURIComponent(runId) + "/screenshots/" + encodeURIComponent(name);
  }

  // A step's own screenshot: the last one its row lists, or what the server rendered for it.
  function stepShot(id, num) {
    var job = jobs[id], row = job && job.rows[String(num)];
    var names = row && row.screenshots;
    if (names && names.length) { return names[names.length - 1]; }
    var root = section(id), items = root ? root.querySelectorAll("li[data-step]") : [];
    for (var i = 0; i < items.length; i++) {
      if (items[i].getAttribute("data-step") === String(num)) { return items[i].getAttribute("data-shot"); }
    }
    return null;
  }

  // The panel shows the picked step's screenshot, or the newest one while nothing is picked.
  function paintShot(id) {
    var job = jobs[id] || {}, root = section(id);
    if (!root) { return; }
    var runId = job.run_id || null;
    var pinned = job.pinned || null;
    var name = pinned ? stepShot(id, pinned) : job.latest;
    var img = part(root, "shot"), link = part(root, "shot-link"), none = part(root, "shot-empty");
    var title = part(root, "shot-title"), back = part(root, "shot-latest");
    if (title) { title.textContent = pinned ? "Step " + pinned + " screenshot" : "Latest screenshot"; }
    if (back) { back.hidden = !pinned; }
    var items = root.querySelectorAll("li[data-step]");
    for (var i = 0; i < items.length; i++) {
      var on = items[i].getAttribute("data-step") === String(pinned);
      items[i].classList.toggle("step--picked", on);
      var pick = part(items[i], "pick");
      if (pick) { pick.setAttribute("aria-pressed", on ? "true" : "false"); }
    }
    if (runId && name) {
      var url = shotUrl(runId, name);
      if (img.getAttribute("src") !== url) { img.src = url; }
      img.alt = pinned ? "Screenshot of step " + pinned : "Latest screenshot";
      if (link) { link.href = url; link.hidden = false; }
      if (none) { none.hidden = true; }
    } else {
      if (link) { link.hidden = true; }
      if (none) {
        none.textContent = pinned ? "Step " + pinned + " has no screenshot yet." : "No screenshot yet.";
        none.hidden = false;
      }
    }
  }

  function showShot(id, runId, name) {
    var job = jobs[id];
    if (!job) { return; }
    if (runId) { job.run_id = runId; }
    if (name) { job.latest = name; }
    paintShot(id);
  }

  function hidden() {
    try { return window.localStorage.getItem(HIDE) === "1"; } catch (e) { return false; }
  }
  function paintHidden() {
    var on = hidden();
    var panels = document.querySelectorAll("[data-role='shot-panel']");
    for (var i = 0; i < panels.length; i++) {
      var body = part(panels[i], "shot-body"), toggle = part(panels[i], "shot-toggle");
      if (body) { body.hidden = on; }
      if (toggle) {
        toggle.textContent = on ? "Show" : "Hide";
        toggle.setAttribute("aria-expanded", on ? "false" : "true");
      }
    }
  }

  function onClick(e) {
    var target = e.target.closest
      ? e.target.closest("[data-role='pick'], [data-role='shot-latest'], [data-role='shot-toggle']")
      : null;
    if (!target) { return; }
    var role = target.getAttribute("data-role");
    var root = target.closest("section[data-job]");
    var id = root && root.getAttribute("data-job");
    if (role === "pick" && id) {
      var job = jobs[id] || (jobs[id] = { rows: {} });
      var num = Number(target.closest("li[data-step]").getAttribute("data-step"));
      job.pinned = job.pinned === num ? null : num;
      paintShot(id);
    } else if (role === "shot-latest" && id) {
      if (jobs[id]) { jobs[id].pinned = null; }
      paintShot(id);
    } else if (role === "shot-toggle") {
      try { window.localStorage.setItem(HIDE, hidden() ? "0" : "1"); } catch (err) { /* no storage */ }
      paintHidden();
    }
  }

  function paintHead(id) {
    var job = jobs[id], root = section(id);
    if (!job || !root) { return; }
    root.setAttribute("data-state", job.state);
    setBadge(part(root, "badge"), job.state);
    var report = part(root, "report");
    if (report && job.run_id) {
      report.href = "/runs/" + encodeURIComponent(job.run_id);
      report.hidden = false;
    }
    var stop = part(root, "stop");
    if (stop && !LIVE[job.state]) { stop.parentNode.removeChild(stop); }
    var error = part(root, "error");
    if (error) {
      error.textContent = job.error || "";
      error.hidden = !job.error;
    }
  }

  function navCount() {
    var n = 0;
    for (var id in jobs) { if (LIVE[jobs[id].state]) { n += 1; } }
    var badge = document.getElementById("live-count");
    var link = document.getElementById("live-link");
    if (badge) { badge.textContent = n ? String(n) : ""; badge.hidden = !n; }
    if (link) { link.setAttribute("aria-label", n ? "Live, " + n + " active" : "Live"); }
  }

  function announce(text) {
    var region = document.getElementById("live-status");
    if (region) { region.textContent = text; }
  }

  function unknown(id) {
    // a job the server rendered no section for: show it with one reload, never in a loop
    var last = 0;
    try { last = Number(window.sessionStorage.getItem(RELOAD)) || 0; } catch (e) { last = 0; }
    if (Date.now() - last < 5000) { return; }
    try { window.sessionStorage.setItem(RELOAD, String(Date.now())); } catch (e) { /* no storage */ }
    window.location.reload();
  }

  function remember(head) {
    var old = jobs[head.job_id];
    var job = old || { rows: {} };
    job.state = head.state;
    job.run_id = head.run_id;
    job.error = head.error;
    jobs[head.job_id] = job;
    return job;
  }

  function addRow(id, row) {
    var job = jobs[id];
    if (!job || !row || typeof row.num !== "number") { return; }
    job.rows[String(row.num)] = row;   // keyed by (job_id, num): a re-sent step replaces itself
  }

  function onState(data) {
    data.jobs.forEach(function (j) {
      var job = remember(j);
      job.rows = {};
      (j.steps || []).forEach(function (row) { addRow(j.job_id, row); });
      if (!section(j.job_id)) { unknown(j.job_id); return; }
      paintHead(j.job_id);
      paintSteps(j.job_id);
      showShot(j.job_id, j.run_id, j.latest_screenshot);
      var log = part(section(j.job_id), "log");
      if (log && j.log) { log.textContent = j.log.join("\n"); }
    });
    navCount();
  }

  function onJob(data) {
    var before = jobs[data.job_id] && jobs[data.job_id].state;
    remember(data);
    if (!section(data.job_id)) { unknown(data.job_id); return; }
    paintHead(data.job_id);
    paintSteps(data.job_id);
    showShot(data.job_id, data.run_id, data.latest_screenshot);
    if (before !== data.state && !LIVE[data.state]) {
      announce(data.flow + " ended: " + label(data.state)[0]);
    }
    navCount();
  }

  function onStep(data) {
    if (!jobs[data.job_id]) { return; }
    addRow(data.job_id, data.step);
    paintSteps(data.job_id);
    var shots = data.step && data.step.screenshots;
    if (shots && shots.length) { showShot(data.job_id, data.run_id || jobs[data.job_id].run_id, shots[shots.length - 1]); }
  }

  function onLog(data) {
    var root = section(data.job_id);
    var log = root && part(root, "log");
    if (!log) { return; }
    var lines = log.textContent ? log.textContent.split("\n") : [];
    lines = lines.concat(data.lines).slice(-MAX_LOG);
    log.textContent = lines.join("\n");
    log.scrollTop = log.scrollHeight;
  }

  function parse(handler) {
    return function (event) {
      var data;
      try { data = JSON.parse(event.data); } catch (e) { return; }
      handler(data);
    };
  }

  function start() {
    if (!window.EventSource) { return; }
    source = new EventSource("/live/stream");
    source.addEventListener("state", parse(onState));
    source.addEventListener("job", parse(onJob));
    source.addEventListener("step", parse(onStep));
    source.addEventListener("log", parse(onLog));
    // EventSource reconnects for ever unless it is closed: the server's `end` is the last word.
    source.addEventListener("end", function () { source.close(); source = null; });
  }

  function seed() {
    // what the server rendered, so a step can be picked before the stream says anything
    var all = document.querySelectorAll("section[data-job]");
    for (var i = 0; i < all.length; i++) {
      var id = all[i].getAttribute("data-job");
      var link = part(all[i], "shot-link");
      var href = link && !link.hidden ? link.getAttribute("href") : "";
      var m = /^\/runs\/([^/]+)\/screenshots\/([^/]+)$/.exec(href || "");
      jobs[id] = jobs[id] || { rows: {} };
      if (m) { jobs[id].run_id = decodeURIComponent(m[1]); jobs[id].latest = decodeURIComponent(m[2]); }
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    seed();
    paintHidden();
    var list = document.getElementById("jobs");
    if (list) { list.addEventListener("click", onClick); }
    start();
  });
})();
