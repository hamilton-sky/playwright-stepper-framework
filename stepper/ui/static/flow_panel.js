/* The actions panel beside the flow editor: a list of actions, a form for the one
   picked, and the place its step goes. The server makes the change
   (POST /flows/change), so a step with errors never reaches the text. */
(function () {
  "use strict";
  var ed = window.StepperEditor, S = ed.state, esc = ed.esc;
  var el = document.getElementById("fe-panel"), layout = document.getElementById("fe-layout");
  var actions = ed.data.actions, byName = {};
  actions.forEach(function (a) { byName[a.name] = a; a.aliases.forEach(function (n) { byName[n] = a; }); });
  var OPEN = "stepper.actionsPanel";
  // action: the one in the form; editing: the index of the step it changes, or null for a new step;
  // from: that step as the form was opened with; pending: a request is on its way.
  var P = { open: true, query: "", action: null, editing: null, from: {}, draft: null, errors: {}, pending: false };
  try { P.open = window.localStorage.getItem(OPEN) !== "closed"; } catch (e) { /* no storage: open */ }

  function $(id) { return document.getElementById(id); }
  function icon(name) { return '<svg class="icon" aria-hidden="true"><use href="#i-' + name + '"/></svg>'; }
  function copy(v) { return JSON.parse(JSON.stringify(v)); }
  function steps() { return S.flow ? S.flow.steps : []; }

  /* ---- a value as the form shows it, and back ---- */
  var LONG = { sql: 1, sql_params: 1, text_list: 1, text_or_list: 1, selector_list: 1, object: 1, list: 1, json: 1, steps: 1, text_or_object: 1 };
  var HOW = {
    sql_params: "One value per line. A bare number is a number; put quotes round it to keep it text.",
    text_list: "One per line.", text_or_list: "One per line.", selector_list: "One per line.",
    object: "A JSON object.", list: "A JSON list.", steps: "A JSON list of steps.",
    json: "A JSON value. Put quotes round text.", text_or_object: "Text, or a JSON object."
  };
  var LINES = { text_list: 1, text_or_list: 1, selector_list: 1 };
  var NUMBER = /^-?\d+(\.\d+)?$/;
  function simple(v) { return v === null || typeof v !== "object"; }
  function shown(p, v) {
    if (v === undefined) { return ""; }
    if (Array.isArray(v) && v.every(function (x) { return typeof x === "string" && x.indexOf("\n") < 0; }) && LINES[p.type]) { return v.join("\n"); }
    if (p.type === "sql_params" && Array.isArray(v) && v.every(simple)) {
      return v.map(function (x) {
        return typeof x === "string" && !NUMBER.test(x) && x !== "" && !/^[\s"]|[\s"]$|\n/.test(x) && !/^(true|false|null)$/.test(x) ? x : JSON.stringify(x);
      }).join("\n");
    }
    if (p.type === "json") { return JSON.stringify(v, null, 2); }
    return typeof v === "string" ? v : JSON.stringify(v, null, simple(v) ? 0 : 2);
  }
  function parsed(text) { try { return JSON.parse(text); } catch (e) { return undefined; } }
  function value(p, raw) {
    var text = raw.trim();
    if (!text) { return undefined; }
    var list = text.split("\n").map(function (l) { return l.trim(); }).filter(Boolean);
    if (p.type === "sql_params") {
      if (text[0] === "[" && Array.isArray(parsed(text))) { return parsed(text); }
      return list.map(function (l) { return NUMBER.test(l) || /^".*"$|^(true|false|null)$/.test(l) ? (parsed(l) === undefined ? l : parsed(l)) : l; });
    }
    if (p.type === "text_list") { return list; }
    if (LINES[p.type]) { return list.length > 1 ? list : list[0]; }
    if (p.type === "int" || p.type === "number" || p.type === "bool") { var n = parsed(text); return n === undefined ? text : n; }
    if (LONG[p.type] && p.type !== "sql") { var j = parsed(text); return j === undefined || (p.type === "text_or_object" && simple(j)) ? text : j; }
    if (p.enum) {
      var hit = p.enum.filter(function (x) { return String(x) === text; });
      return hit.length ? hit[0] : text;
    }
    return raw;
  }

  /* ---- drawing ---- */
  function draw() {
    el.hidden = false;
    layout.classList.toggle("has-panel", P.open);
    layout.classList.toggle("has-strip", !P.open);
    el.classList.toggle("is-shut", !P.open);
    var word = P.open ? "Collapse" : "Open";
    var toggle = '<button type="button" class="fe-icon" id="fp-toggle" aria-expanded="' + P.open + '" aria-label="' + word +
      ' the actions panel" title="' + word + ' the actions panel">' + icon("panel") + "</button>";
    if (!P.open) { el.innerHTML = toggle + "<span>Actions</span>"; return; }
    el.innerHTML = P.action ? form(toggle) : '<div class="fe-panel-head"><h3>Actions</h3>' + toggle + '</div><div class="fe-panel-body">' +
      '<input class="input input--sm" id="fp-search" type="search" aria-label="Search actions" placeholder="Search ' + actions.length + ' actions" value="' + esc(P.query) + '" autocomplete="off">' +
      '<div id="fp-list">' + list() + "</div></div>";
    lock();
  }
  function lock() {
    var add = $("fp-add"), remove = $("fp-remove");
    if (add) { add.setAttribute("aria-disabled", S.bad || P.pending ? "true" : "false"); }
    if (remove) { remove.setAttribute("aria-disabled", S.bad || P.pending ? "true" : "false"); }
  }
  function list() {
    var words = P.query.toLowerCase().split(/\s+/).filter(Boolean), groups = [], used = {}, by = {};
    steps().forEach(function (s) { var a = s && byName[s.action]; if (a) { used[a.group] = true; } });
    actions.forEach(function (a) {
      var text = (a.name + " " + a.name.replace(/_/g, " ") + " " + a.aliases.join(" ") + " " + a.group + " " + a.summary).toLowerCase();
      if (!words.every(function (w) { return text.indexOf(w) > -1; })) { return; }
      if (!by[a.group]) { by[a.group] = []; groups.push(a.group); }
      by[a.group].push(a);
    });
    if (!groups.length) { return '<p class="subtle">No action matches "' + esc(P.query) + '".</p>'; }
    groups.sort(function (a, b) { return (used[b] ? 1 : 0) - (used[a] ? 1 : 0); });
    return groups.map(function (g) {
      return '<h4 class="fp-group">' + esc(g) + (used[g] ? ", used in this flow" : "") + "</h4><ul>" + by[g].map(function (a) {
        return '<li><button type="button" class="fp-action" data-action="' + esc(a.name) + '"><b>' + esc(a.name) + "</b><small>" + esc(a.summary) + "</small></button></li>";
      }).join("") + "</ul>";
    }).join("");
  }

  function field(id, label, control, hint, required) {
    var error = P.errors[id];
    var about = (error ? "fpe-" + id + " " : "") + (hint ? "fph-" + id : "");
    return '<div class="fp-field"><label for="fp-' + id + '">' + esc(label) + (required ? "" : ' <i>optional</i>') + "</label>" +
      control(' id="fp-' + id + '"' + (error ? ' aria-invalid="true"' : "") + (required ? ' aria-required="true"' : "") + (about ? ' aria-describedby="' + about.trim() + '"' : "")) +
      (error ? '<p class="fp-error" id="fpe-' + id + '">' + esc(error) + "</p>" : "") +
      (hint ? '<p class="hint" id="fph-' + id + '">' + esc(hint) + "</p>" : "") + "</div>";
  }
  function line(v, placeholder) {
    return function (attrs) {
      return '<input class="input input--sm" value="' + esc(v === undefined ? "" : v) + '" placeholder="' + esc(placeholder || "") + '" autocomplete="off" spellcheck="false"' + attrs + ">";
    };
  }
  function given(p, extra) {
    if (extra[p.name] !== undefined) { return p.name; }
    return (p.aliases || []).filter(function (n) { return extra[n] !== undefined; })[0];
  }
  function paramField(p, extra) {
    var key = given(p, extra), v = key ? extra[key] : undefined, d = p.default;
    var fallback = d === undefined || d === null || d === "" || !simple(d) ? "" : "Default " + d;
    var hint = [p.doc, HOW[p.type]].filter(Boolean).join(" ");
    if (p.type === "bool" && typeof d === "boolean" && (v === undefined || typeof v === "boolean") || p.type === "bool" && p.required && typeof v !== "string") {
      return '<div class="fp-field"><label class="check-line"><input type="checkbox" id="fp-' + p.name + '"' + ((v === undefined ? d : v) ? " checked" : "") +
        ' aria-describedby="fph-' + p.name + '"><span>' + esc(p.name) + "</span></label>" + (P.errors[p.name] ? '<p class="fp-error">' + esc(P.errors[p.name]) + "</p>" : "") +
        '<p class="hint" id="fph-' + p.name + '">' + esc(hint) + "</p></div>";
    }
    var options = p.enum || (p.type === "bool" ? [true, false] : null);
    // A value the list does not hold, such as {{name}}, keeps a plain field.
    if (options && (v === undefined || options.indexOf(v) > -1)) {
      return field(p.name, p.name, function (attrs) {
        return '<select class="input input--sm"' + attrs + '><option value="">' + esc(fallback || "Not set") + "</option>" + options.map(function (o) {
          return "<option" + (o === v ? " selected" : "") + ">" + esc(o) + "</option>";
        }).join("") + "</select>";
      }, hint, p.required);
    }
    return field(p.name, p.name, LONG[p.type] ? function (attrs) {
      return '<textarea class="input" spellcheck="false"' + attrs + ">\n" + esc(shown(p, v)) + "</textarea>";
    } : line(shown(p, v), fallback), hint, p.required);
  }
  var FIND = [["name", "Name", "What the button, link or field says."], ["role", "Role", "Such as button, link, textbox or heading."], ["css", "CSS selector", ""]];
  var FIND_MORE = [["label", "Label", ""], ["placeholder", "Placeholder", ""], ["text", "Text", ""], ["id", "Id", ""], ["xpath", "XPath", ""]];
  var STEP_FIELDS = [["url", "URL", ""], ["input_value", "Text to type", ""], ["wait_for", "Wait for", "A selector, or part of a URL."]];

  /* The names an earlier step or the flow's variables gave a value. */
  function names(upto) {
    var out = Object.keys(S.flow && S.flow.variables && typeof S.flow.variables === "object" ? S.flow.variables : {});
    steps().slice(0, upto).forEach(function (s) {
      var a = s && byName[s.action], extra = s && s.extra;
      if (!a || !extra || typeof extra !== "object") { return; }
      a.params.forEach(function (p) {
        if (p.type === "context_key" && typeof extra[p.name] === "string" && out.indexOf(extra[p.name]) < 0) { out.push(extra[p.name]); }
      });
    });
    return out;
  }
  function places() {
    return '<option value="0"' + (S.pos === 0 ? " selected" : "") + ">At the start</option>" + steps().map(function (s, i) {
      return '<option value="' + (i + 1) + '"' + (S.pos === i + 1 ? " selected" : "") + ">After step " + (i + 1) + ": " + esc(s && (s.action || s.include) || "?") + "</option>";
    }).join("");
  }
  function form(toggle) {
    var a = P.action, s = P.draft || P.from, extra = s.extra && typeof s.extra === "object" ? s.extra : {}, editing = P.editing !== null;
    var find = s.element && typeof s.element === "object" ? s.element : {};
    var has = function (f) { return a.fields.indexOf(f) > -1; };
    var first = a.params.filter(function (p) { return p.required || p.one_of || given(p, extra) || P.errors[p.name]; });
    var rest = a.params.filter(function (p) { return first.indexOf(p) < 0; });
    var known = ["action", "domain", "description", "extra"].concat(a.fields);
    var other = Object.keys(s).filter(function (k) { return known.indexOf(k) < 0; });
    var usable = names(editing ? P.editing : S.pos);
    var finder = function (f) { return field("el-" + f[0], f[1], line(find[f[0]]), f[2]); };
    var moreFind = FIND_MORE.some(function (f) { return find[f[0]] !== undefined; });
    return '<div class="fe-panel-head"><button type="button" class="fe-icon" id="fp-back" aria-label="All actions" title="All actions">' + icon("back") + "</button>" +
      '<h3 class="mono" tabindex="-1" id="fp-title">' + (editing ? "Step " + (P.editing + 1) + ": " : "") + esc(a.name) + "</h3>" + toggle + "</div>" +
      '<form class="fe-panel-body" id="fp-form" novalidate><p class="subtle">' + esc(a.summary) + "</p>" +
      (P.errors[""] ? '<p class="fp-error" role="alert">' + esc(P.errors[""]) + "</p>" : "") +
      field("description", "Description", line(s.description), "Shown in the step list and the run report.", true) +
      (has("element") ? '<fieldset class="fp-find"><legend>Which element' + (a.needs.indexOf("element") > -1 ? "" : " <i>optional</i>") + "</legend>" +
        (P.errors.element ? '<p class="fp-error" id="fpe-element">' + esc(P.errors.element) + "</p>" : "") + FIND.map(finder).join("") +
        "<details" + (moreFind ? " open" : "") + "><summary>Other ways to find it</summary><div>" + FIND_MORE.map(finder).join("") + "</div></details></fieldset>" : "") +
      STEP_FIELDS.filter(function (f) { return has(f[0]) && !(f[0] === "input_value" && has("url") && s.input_value === undefined); }).map(function (f) { return field(f[0], f[1], line(s[f[0]]), f[2], a.needs.indexOf(f[0]) > -1); }).join("") +
      first.map(function (p) { return paramField(p, extra); }).join("") +
      (rest.length ? "<details><summary>" + rest.length + " more option" + (rest.length > 1 ? "s" : "") + "</summary><div>" + rest.map(function (p) { return paramField(p, extra); }).join("") + "</div></details>" : "") +
      (usable.length ? '<p class="subtle">Values you can use here: ' + usable.map(function (n) { return "<code>{{" + esc(n) + "}}</code>"; }).join(", ") + "</p>" : "") +
      (other.length ? '<p class="subtle">This step also sets ' + other.map(function (k) { return "<code>" + esc(k) + "</code>"; }).join(", ") + ". That stays as it is; change it in the JSON.</p>" : "") +
      '</form><div class="fe-panel-foot">' + (editing
        ? '<div class="btn-row"><button type="submit" form="fp-form" class="btn btn--primary" id="fp-add">Update step</button><button type="button" class="btn" id="fp-remove">Remove</button></div>'
        : '<div class="fp-field"><label for="fp-where">Where</label><select class="input input--sm" id="fp-where">' + places() + '</select></div><button type="submit" form="fp-form" class="btn btn--primary" id="fp-add">Add step</button>') + "</div>";
  }

  /* ---- the form as a step: what it does not show is kept as it was ---- */
  function read() {
    var a = P.action, was = P.from, step = copy(was), extra = step.extra && typeof step.extra === "object" ? step.extra : {};
    var text = function (id) { var c = $("fp-" + id); return c ? c.value : ""; };
    step.action = was.action || a.name;
    step.description = text("description").trim();
    if (a.fields.indexOf("element") > -1) {
      var find = step.element && typeof step.element === "object" ? step.element : {};
      FIND.concat(FIND_MORE).forEach(function (f) {
        var v = text("el-" + f[0]).trim();
        if (v) { find[f[0]] = v; } else { delete find[f[0]]; }
      });
      if (Object.keys(find).length) { step.element = find; } else { delete step.element; }
    }
    STEP_FIELDS.forEach(function (f) {
      if (!$("fp-" + f[0]) || text(f[0]) === String(was[f[0]] === undefined ? "" : was[f[0]])) { return; }
      if (text(f[0]).trim()) { step[f[0]] = text(f[0]); } else { delete step[f[0]]; }
    });
    a.params.forEach(function (p) {
      var c = $("fp-" + p.name), key = given(p, extra) || p.name, v = extra[key];
      if (c.type === "checkbox") {
        // Left at its default and never written: stays unwritten.
        if (v === undefined ? c.checked !== !!p.default : c.checked !== v) { extra[key] = c.checked; }
        return;
      }
      if (c.value === shown(p, v).replace(/\r\n/g, "\n")) { return; }          // untouched
      v = value(p, c.value);
      if (v === undefined) { delete extra[key]; } else { extra[key] = v; }
    });
    if (Object.keys(extra).length) { step.extra = extra; } else if (!was.extra) { delete step.extra; }
    return step;
  }
  function refuse(errors, draft) {
    P.errors = errors;
    P.draft = draft;
    draw();
    var bad = el.querySelector("[aria-invalid='true']") || el.querySelector(".fp-error");
    if (bad) {
      var fold = bad.closest("details");
      if (fold) { fold.open = true; }
      if (bad.focus && bad.tagName !== "P") { bad.focus(); } else { bad.scrollIntoView({ block: "center" }); }
    }
  }
  function submit() {
    if (S.bad || P.pending) { return; }
    var a = P.action, step = read(), errors = {};
    if (!step.description) { errors.description = "Say what this step does."; }
    if (a.needs.indexOf("element") > -1 && !step.element) { errors.element = "Say which element: a name, a role or a selector."; }
    if (a.needs.indexOf("url") > -1 && !step.url && !step.input_value) { errors.url = "This action needs a URL."; }
    a.params.forEach(function (p) {
      if (p.required && !given(p, step.extra || {}) && $("fp-" + p.name).type !== "checkbox") { errors[p.name] = "Fill this in."; }
    });
    if (Object.keys(errors).length) { refuse(errors, step); return; }
    var editing = P.editing, index = editing === null ? S.pos : editing;
    if (editing !== null && JSON.stringify(step) === JSON.stringify(P.from)) { ed.toast("Nothing to update."); return; }
    send(editing === null ? "insert" : "replace", index, step, function () {
      if (editing === null) { S.pos = index + 1; }
      return editing === null ? "Added as step " + (index + 1) + "." : "Step " + (index + 1) + " updated.";
    }, index);
  }
  function send(op, index, step, done, select) {
    var sent = S.text;
    P.pending = true;
    lock();
    ed.post("/flows/change", { text: sent, op: op, index: index, step: step }).then(function (answer) {
      P.pending = false;
      if (S.text !== sent) { refuse({ "": "The JSON changed meanwhile. Press the button again." }, step); return; }
      if (!answer.applied) {
        var errors = {}, shownHere = {};
        el.querySelectorAll("[id^='fp-']").forEach(function (c) { shownHere[c.id.slice(3)] = true; });
        (answer.issues || []).forEach(function (i) {
          var at = shownHere[i.field] ? i.field : "";
          errors[at] = errors[at] ? errors[at] + " " + i.message : i.message;
        });
        if (answer.error || !Object.keys(errors).length) { errors[""] = answer.error || "That did not work."; }
        refuse(errors, step);
        return;
      }
      var message = done();
      close();
      ed.apply(answer.text, select);
      draw();
      ed.toast(message);
    }, function () {
      P.pending = false;
      refuse({ "": "Stepper is not answering. Is it still running?" }, step);
    });
  }
  function close() { P.action = null; P.editing = null; P.from = {}; P.draft = null; P.errors = {}; P.query = ""; }
  function open(action, editing, from) {
    P.action = action; P.editing = editing; P.from = from; P.draft = null; P.errors = {};
    draw();
  }
  function setOpen(yes) {
    if (P.open && P.action) { P.draft = read(); }
    P.open = yes;
    try { window.localStorage.setItem(OPEN, yes ? "open" : "closed"); } catch (e) { /* lasts this page only */ }
    draw();
  }

  /* On a narrow screen the panel sits under the text: bring what it opened into view. */
  function near() {
    if (el.getBoundingClientRect().top > window.innerHeight - 96) { el.scrollIntoView({ block: "start" }); }
  }

  /* ---- events ---- */
  el.addEventListener("click", function (e) {
    var t = e.target;
    if (t.closest("[aria-disabled='true']")) { return; }
    if (t.closest("#fp-toggle") || !P.open) { setOpen(!P.open); $("fp-toggle").focus(); return; }
    var pick = t.closest("[data-action]");
    if (pick) { open(byName[pick.getAttribute("data-action")], null, {}); $("fp-title").focus(); return; }
    if (t.closest("#fp-back")) { P.action = null; P.editing = null; P.draft = null; P.errors = {}; draw(); $("fp-search").focus(); return; }
    if (t.closest("#fp-remove")) {
      var i = P.editing;
      send("remove", i, null, function () { S.pos = i; return "Step " + (i + 1) + " removed. Undo brings it back."; }, null);
    }
  });
  el.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
  el.addEventListener("input", function (e) {
    if (e.target.id === "fp-search") { P.query = e.target.value; $("fp-list").innerHTML = list(); return; }
    if (e.target.hasAttribute("aria-invalid")) {
      e.target.removeAttribute("aria-invalid");
      var error = e.target.closest(".fp-field").querySelector(".fp-error");
      if (error) { error.remove(); }
    }
  });
  el.addEventListener("change", function (e) {
    if (e.target.id === "fp-where") { S.pos = +e.target.value; ed.outline(); }
  });
  ed.on("pick", function (i) {
    var s = steps()[i], a = s && byName[s.action];
    if (a) { open(a, i, copy(s)); if (P.open) { near(); } } else if (P.editing !== null) { close(); draw(); }
  });
  ed.on("gap", function () {
    if (P.editing !== null) { close(); }
    if (P.action) { P.draft = read(); }
    if (P.open) { draw(); } else { setOpen(true); }
    near();
  });
  ed.on("change", function () {
    if (!S.bad && P.editing !== null && JSON.stringify(steps()[P.editing]) !== JSON.stringify(P.from)) {
      close();                                    // the step under the form is not the one it was opened with
      draw();
      return;
    }
    var where = $("fp-where");
    if (where && !S.bad) { where.innerHTML = places(); }
    lock();
  });

  S.pos = steps().length;
  ed.outline();
  draw();
})();
