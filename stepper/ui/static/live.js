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

  function card(id) {
    var all = document.querySelectorAll("[data-card]");
    for (var i = 0; i < all.length; i++) {
      if (all[i].getAttribute("data-card") === id) { return all[i]; }
    }
    return null;
  }
  function known(id) { return section(id) || card(id); }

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

  // ── the grid: one card per run (Live with two or more) ──────────────────────

  function clock(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s2 = sec % 60;
    var mm = (h ? String(m).padStart(2, "0") : String(m)) + ":" + String(s2).padStart(2, "0");
    return h ? h + ":" + mm : mm;
  }

  function plan(el) {
    try { return JSON.parse(el.getAttribute("data-plan") || "[]"); } catch (e) { return []; }
  }

  function paintCard(id) {
    var job = jobs[id], el = card(id);
    if (!job || !el) { return; }
    var steps = plan(el), total = steps.length || job.total || 0;
    var done = 0, failed = 0, failedAt = null, ms = 0;
    for (var k in job.rows) {
      var r = job.rows[k];
      done += 1;
      ms += typeof r.duration_ms === "number" ? r.duration_ms : 0;
      if (r.status === "failed") { failed += 1; if (failedAt === null || r.num < failedAt) { failedAt = r.num; } }
    }
    var running = job.state === "running", queued = job.state === "queued";
    if (el.getAttribute("data-status") !== job.state) {
      if ((el.getAttribute("data-status") === "queued") !== queued) { unknown(id, true); }   // a queued card has another shape: reload once to re-render it
      el.setAttribute("data-status", job.state);
    }
    setBadge(part(el, "badge"), job.state);
    if (job.started_at) { el.setAttribute("data-started", String(job.started_at)); }
    var link = part(el, "link");
    if (link) {
      link.href = !LIVE[job.state] && job.run_id ? "/runs/" + encodeURIComponent(job.run_id)
        : "/live/" + encodeURIComponent(id);
    }
    if (queued) {
      var q = part(el, "queue");
      if (q && job.queue_pos) {
        var n = job.queue_pos, sfx = (n % 100 > 10 && n % 100 < 14) ? "th" : ({1: "st", 2: "nd", 3: "rd"}[n % 10] || "th");
        q.textContent = "Queued, " + n + sfx + " in line";
      }
      return;
    }
    var text = part(el, "progress-text");
    if (text) {
      text.textContent = running ? "Step " + Math.min(done + 1, total) + " of " + total
        : failedAt !== null ? "Failed at step " + failedAt + " of " + total
        : done + " of " + total + " steps";
    }
    var bar = part(el, "bar");
    if (bar) {
      bar.className = "meter " + (running ? "meter--live" : (job.state === "passed" || job.state === "healed") ? "meter--passed" : "meter--failed");
      bar.setAttribute("aria-valuenow", String(done));
      bar.setAttribute("aria-valuemax", String(total));
      var fill = part(bar, "meter");
      if (fill) { fill.style.width = (total ? Math.round(100 * done / total) : 0) + "%"; }
    }
    var now = part(el, "now");
    if (now) {
      now.hidden = !running || done >= total;
      var nt = part(now, "now-text");
      if (nt) { nt.textContent = steps[done] || ""; }
    }
    var chip = part(el, "fail-chip");
    if (chip) { chip.hidden = !(running && failed); var fn = part(chip, "fail-n"); if (fn) { fn.textContent = String(failed); } }
    var err = part(el, "error");
    if (err) { err.textContent = job.error || ""; err.hidden = !job.error; }
    var pill = part(el, "live-pill");
    if (pill) { pill.hidden = !running; }
    var c = part(el, "clock");
    if (c && !running) { c.textContent = seconds(ms); c.title = "Duration"; }
    var foot = part(el, "foot-text");
    if (foot && !running) { foot.textContent = job.run_id ? "Finished · Report →" : "Finished"; }
    var stop = part(el, "stop");
    if (stop && !LIVE[job.state]) { stop.parentNode.removeChild(stop); }
  }

  function cardShot(id, runId, name) {
    var el = card(id);
    if (!el || !runId || !name) { return; }
    var img = part(el, "shot"), none = part(el, "shot-empty");
    if (!img) { return; }
    img.src = "/runs/" + encodeURIComponent(runId) + "/screenshots/" + encodeURIComponent(name);
    img.hidden = false;
    if (none) { none.hidden = true; }
  }

  function paintBanner() {
    var banner = document.getElementById("live-banner");
    if (!banner) { return; }
    var n = { running: 0, queued: 0, finished: 0, failed: 0 }, done = 0, total = 0;
    for (var id in jobs) {
      var job = jobs[id];
      if (job.state === "running") {
        n.running += 1;
        var el = card(id), t = el ? plan(el).length : 0;
        total += t;
        done += Math.min(Object.keys(job.rows).length, t);
      } else if (job.state === "queued") { n.queued += 1; }
      else {
        n.finished += 1;
        if (job.state === "failed" || job.state === "not_started" || job.state === "stopped") { n.failed += 1; }
      }
    }
    Object.keys(n).forEach(function (k) {
      var b = banner.querySelector("[data-count='" + k + "']");
      if (b) { b.textContent = String(n[k]); }
    });
    var wrap = part(banner, "failed-wrap");
    if (wrap) { wrap.hidden = !n.failed; }
    var ow = part(banner, "overall-wrap");
    if (ow) { ow.hidden = !total; }
    var text = part(banner, "overall-text");
    if (text) { text.textContent = done + " of " + total + " steps"; }
    var fill = part(banner, "overall");
    if (fill) {
      fill.style.width = (total ? Math.round(100 * done / total) : 0) + "%";
      var bar = fill.parentNode;
      bar.setAttribute("aria-valuenow", String(done));
      bar.setAttribute("aria-valuemax", String(total));
    }
  }

  function tickClocks() {
    var all = document.querySelectorAll("[data-card][data-status='running']");
    var nowS = Date.now() / 1000;
    for (var i = 0; i < all.length; i++) {
      var started = Number(all[i].getAttribute("data-started"));
      var c = part(all[i], "clock");
      if (c && started) { c.textContent = clock(nowS - started); }
    }
  }

  function paintAny(id) {
    if (section(id)) { paintHead(id); paintSteps(id); }
    if (card(id)) { paintCard(id); }
    paintBanner();
  }

  function navCount() {
    // a single run's page follows only that run: its count would be wrong, so leave the server's
    var host = document.querySelector("[data-stream]");
    if (host && host.getAttribute("data-stream").indexOf("job=") !== -1) { return; }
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

  function unknown(id, force) {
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
    if (head.started_at !== undefined) { job.started_at = head.started_at; }
    if (head.queue_pos !== undefined) { job.queue_pos = head.queue_pos; }
    if (head.total_steps !== undefined) { job.total = head.total_steps; }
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
      if (!known(j.job_id)) { unknown(j.job_id); return; }
      paintAny(j.job_id);
      showShot(j.job_id, j.run_id, j.latest_screenshot);
      cardShot(j.job_id, j.run_id, j.latest_screenshot);
      var log = section(j.job_id) && part(section(j.job_id), "log");
      if (log && j.log) { log.textContent = j.log.join("\n"); }
    });
    navCount();
  }

  function onJob(data) {
    var before = jobs[data.job_id] && jobs[data.job_id].state;
    remember(data);
    if (!known(data.job_id)) { unknown(data.job_id); return; }
    paintAny(data.job_id);
    showShot(data.job_id, data.run_id, data.latest_screenshot);
    cardShot(data.job_id, data.run_id, data.latest_screenshot);
    if (before !== data.state && !LIVE[data.state]) {
      announce(data.flow + (data.size ? " on " + data.size : "") + " ended: " + label(data.state)[0]);
    }
    navCount();
  }

  function onStep(data) {
    if (!jobs[data.job_id]) { return; }
    addRow(data.job_id, data.step);
    paintAny(data.job_id);
    var shots = data.step && data.step.screenshots;
    if (shots && shots.length) {
      var run = data.run_id || jobs[data.job_id].run_id, name = shots[shots.length - 1];
      showShot(data.job_id, run, name);
      cardShot(data.job_id, run, name);
    }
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
    var host = document.querySelector("[data-stream]");
    source = new EventSource((host && host.getAttribute("data-stream")) || "/live/stream");
    if (document.querySelector("[data-card]")) { window.setInterval(tickClocks, 1000); tickClocks(); }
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
