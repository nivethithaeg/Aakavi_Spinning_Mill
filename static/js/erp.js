// Line formset: add a row by cloning the empty form template.
document.addEventListener("click", function (e) {
  const btn = e.target.closest("[data-add-row]");
  if (!btn) return;
  const prefix = btn.dataset.addRow;
  const total = document.getElementById("id_" + prefix + "-TOTAL_FORMS");
  const tpl = document.getElementById(prefix + "-empty");
  const body = document.getElementById(prefix + "-body");
  const idx = parseInt(total.value, 10);
  const html = tpl.innerHTML.replace(/__prefix__/g, idx);
  const tmp = document.createElement("tbody");
  tmp.innerHTML = html.trim();
  body.appendChild(tmp.firstElementChild);
  total.value = idx + 1;
});

// Before a form is sent. Deleting an entry or saving an edit asks the reason in a pop-up (popup.js) and sends it as
// "change_reason" (core.middleware.ReasonRequiredMiddleware refuses them without one); data-confirm asks OK / Cancel.
function erpFormKind(form) {
  if ((form.method || "").toLowerCase() !== "post") return null;
  var path = new URL(form.getAttribute("action") || location.href, location.href).pathname;
  if (/\/(delete|do\/delete)\/$/.test(path)) return "delete";
  if (/\/\d+\/edit\/$/.test(path)) return "edit";
  return null;
}
document.addEventListener("submit", function (e) {
  var form = e.target, msg = form.dataset.confirm, kind = erpFormKind(form);
  if ((!msg && !kind) || form.dataset.confirmed) return;
  e.preventDefault();
  var submitter = e.submitter;
  function go(reason) {
    if (reason == null || reason === false) return;
    if (kind) {
      var input = form.querySelector('input[name="change_reason"]') || form.appendChild(Object.assign(document.createElement("input"), { type: "hidden", name: "change_reason" }));
      input.value = reason;
    }
    form.dataset.confirmed = "1";
    form.requestSubmit ? form.requestSubmit(submitter || undefined) : form.submit();
    delete form.dataset.confirmed;
  }
  if (!window.ERPPopup) {
    if (!kind) return go(window.confirm(msg) || null);
    return go(window.prompt((msg ? msg + "\n" : "") + "Reason for this " + (kind === "edit" ? "change" : "delete") + ":") || null);
  }
  if (!kind) {
    var del = /^delete\b/i.test(msg);
    return ERPPopup.confirm(del ? "Delete?" : "Please confirm", msg, del ? "Delete" : "OK").then(function (yes) { go(yes ? "" : null); });
  }
  var reason = [{ name: "reason", label: "Reason", multiline: true, maxlength: 500,
                  placeholder: kind === "edit" ? "Why is this entry being changed?" : "Why is this entry being deleted?" }];
  var ask = kind === "edit"
    ? ERPPopup.ask("Save changes?", "Enter the reason for this change.", reason, "Save")
    : ERPPopup.ask("Delete?", (msg || "Delete this entry?") + " Enter the reason.", reason, "Delete", true);
  ask.then(function (v) { go(v ? v.reason : null); });
});

// Minimal accessible SVG charts: single series, thin marks, hover tooltip.
window.ERPChart = {
  fmt(v) {
    return Math.abs(v) >= 100000 ? (v / 1000).toFixed(0) + "K" : Math.abs(v) >= 1000 ? (v / 1000).toFixed(1) + "K" : String(Math.round(v * 10) / 10);
  },
  ticks(max) {
    if (max <= 0) return [0];
    const step = Math.pow(10, Math.floor(Math.log10(max)));
    const nice = [1, 2, 2.5, 5, 10].map(m => m * step).find(s => max / s <= 5) || step * 10;
    const out = [];
    for (let v = 0; v <= max + 1e-9; v += nice) out.push(v);
    if (out[out.length - 1] < max) out.push(out[out.length - 1] + nice);
    return out;
  },
  render(el, points, opts) {
    opts = opts || {};
    const kind = opts.kind || "line";
    const W = el.clientWidth || 600, H = el.clientHeight || 220;
    const m = { l: 44, r: 10, t: opts.labels ? 20 : 10, b: 24 };    // labels: the value on top of each bar
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const vals = points.map(p => p[1]).filter(v => v != null);      // null: no value (no bar, "no entry" on hover)
    const ticks = this.ticks(Math.max(...vals, opts.max || 0, 0));    // opts.max: one scale for side-by-side charts
    const max = ticks[ticks.length - 1] || 1;
    const n = points.length;
    const x = i => kind === "bar" ? m.l + (i + 0.5) * iw / n : m.l + (n === 1 ? iw / 2 : i * iw / (n - 1));
    const y = v => m.t + ih - (v / max) * ih;
    const ns = "http://www.w3.org/2000/svg";
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${opts.label || "chart"}">`;
    s += '<g class="grid">' + ticks.map(t => `<line x1="${m.l}" x2="${W - m.r}" y1="${y(t)}" y2="${y(t)}"/>`).join("") + "</g>";
    s += '<g class="axis">' + ticks.map(t => `<text x="${m.l - 6}" y="${y(t) + 3}" text-anchor="end">${this.fmt(t)}</text>`).join("");
    const every = Math.ceil(n / 8);
    points.forEach((p, i) => { if (i % every === 0 || i === n - 1) s += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${opts.xfmt ? opts.xfmt(p[0]) : p[0]}</text>`; });
    s += "</g>";
    if (kind === "bar") {
      const bw = Math.max(2, Math.min(24, iw / n - 2));
      points.forEach((p, i) => {
        if (p[1] == null) return;
        const h = Math.max(0, y(0) - y(p[1])), r = Math.min(4, h, bw / 2);
        const x0 = x(i) - bw / 2, y0 = y(p[1]);
        s += `<path class="bar" d="M${x0},${y(0)} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${y(0)} Z"/>`;
        if (opts.labels) s += `<text class="cap" x="${x(i)}" y="${y0 - 6}" text-anchor="middle">${opts.decimals ? p[1].toFixed(opts.decimals) : Math.round(p[1]).toLocaleString("en-IN")}</text>`;
      });
    } else {
      const d = points.map((p, i) => (i ? "L" : "M") + x(i) + "," + y(p[1])).join(" ");
      s += `<path class="area" d="${d} L${x(n - 1)},${y(0)} L${x(0)},${y(0)} Z"/><path class="line" d="${d}"/>`;
    }
    s += `<line class="xhair" y1="${m.t}" y2="${m.t + ih}" x1="-10" x2="-10" visibility="hidden"/><circle class="dot" r="4" cx="-10" cy="-10" visibility="hidden"/>`;
    s += `<rect x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent" class="hit"/></svg>`;
    el.innerHTML = s + '<div class="chart-tip"></div>';
    const svg = el.querySelector("svg"), tip = el.querySelector(".chart-tip");
    const xh = svg.querySelector(".xhair"), dot = svg.querySelector(".dot");
    svg.querySelector(".hit").addEventListener("mousemove", ev => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * W / r.width;
      let i = kind === "bar" ? Math.floor((px - m.l) / (iw / n)) : Math.round((px - m.l) / (iw / Math.max(1, n - 1)));
      i = Math.max(0, Math.min(n - 1, i));
      const p = points[i];
      xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
      if (kind !== "bar") { dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(p[1])); dot.setAttribute("visibility", "visible"); }
      tip.style.display = "block";
      tip.style.left = (x(i) / W * r.width) + "px";
      tip.style.top = (y(p[1] == null ? 0 : p[1]) / H * r.height) + "px";
      tip.textContent = p[1] == null ? `${p[0]} · no entry` : `${p[0]} · ${p[1].toLocaleString("en-IN")} ${opts.unit || ""}`;
    });
    svg.querySelector(".hit").addEventListener("mouseleave", () => {
      tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden");
    });
  }
};

// Notification bell: load alerts in the background so pages stay fast.
(function () {
  var bell = document.getElementById("alertBell");
  if (!bell) return;
  fetch(bell.dataset.url, { credentials: "same-origin" })
    .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
    .then(function (html) {
      var menu = document.getElementById("alertMenu");
      menu.innerHTML = html;
      var head = menu.querySelector("[data-count]");
      var n = head ? parseInt(head.dataset.count, 10) : 0;
      var badge = document.getElementById("alertCount");
      if (n > 0) { badge.textContent = n > 99 ? "99+" : n; badge.classList.remove("d-none"); }
    })
    .catch(function () {
      document.getElementById("alertMenu").innerHTML = '<div class="p-3 small text-muted">Could not load alerts.</div>';
    });
})();

// Expense form: choosing "Cheque" as the payment mode sets the payment status to "Cheque".
(function () {
  var mode = document.getElementById("id_payment_mode"), st = document.getElementById("id_payment_status");
  if (!mode || !st) return;
  mode.addEventListener("change", function () {
    if (mode.value === "CHEQUE") st.value = "CHEQUE";
    else if (st.value === "CHEQUE") st.value = "PAID";
  });
})();

// Sales Record form: live amounts (the server recalculates on save).
(function () {
  if (!document.getElementById("so_basic")) return;
  var el = function (id) { return document.getElementById(id); };
  var num = function (id) { return parseFloat(el(id).value) || 0; };
  var money = function (v) { return Math.round((v + 1e-9) * 100) / 100; };
  var show = function (id, v) {
    el(id).value = v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };
  function calc() {
    var basic = money(num("id_kgs") * num("id_rate"));
    var cgst = money(basic * num("id_cgst_percent") / 100), sgst = money(basic * num("id_sgst_percent") / 100);
    show("so_basic", basic); show("so_total", basic + cgst + sgst);
  }
  ["id_kgs", "id_rate", "id_cgst_percent", "id_sgst_percent"].forEach(function (id) { el(id).addEventListener("input", calc); });
  // CGST and SGST are normally equal, so fill SGST when it is still empty.
  el("id_cgst_percent").addEventListener("change", function () {
    if (!el("id_sgst_percent").value) { el("id_sgst_percent").value = this.value; calc(); }
  });
  calc();
})();

// Dropdowns with "+ Add" (templates/core/_select_add.html): saves the new name and selects it.
document.querySelectorAll("[data-add-url]").forEach(function (box) {
  var part = function (name) { return box.querySelector('[data-add="' + name + '"]'); };
  var select = box.querySelector("select");
  part("open").addEventListener("click", function () {
    part("box").classList.toggle("d-none");
    part("name").focus();
  });
  function add() {
    var body = new FormData();
    body.append("name", part("name").value);
    body.append("csrfmiddlewaretoken", document.querySelector("main [name=csrfmiddlewaretoken]").value);
    part("error").textContent = "";
    fetch(box.dataset.addUrl, { method: "POST", body: body, credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (d) { return r.ok ? d : Promise.reject(d); }); })
      .then(function (d) {
        if (![].some.call(select.options, function (o) { return o.value === String(d.id); })) select.add(new Option(d.name, d.id));
        select.value = d.id;
        select.dispatchEvent(new Event("change", { bubbles: true }));
        part("name").value = "";
        part("box").classList.add("d-none");
      })
      .catch(function (d) { part("error").textContent = (d && d.error) || "Could not add it. Try again."; });
  }
  part("save").addEventListener("click", add);
  // Edit (rename) and Delete beside the dropdown, for owner / admin. Both ask a reason.
  function chosen(what) {
    var opt = select.options[select.selectedIndex];
    part("error").textContent = "";
    if (!opt || !opt.value) { part("error").textContent = "Choose the one to " + what + " first."; return null; }
    return opt;
  }
  function send(fields) {
    var body = new FormData();
    Object.keys(fields).forEach(function (k) { body.append(k, fields[k]); });
    body.append("csrfmiddlewaretoken", document.querySelector("main [name=csrfmiddlewaretoken]").value);
    return fetch(box.dataset.addUrl, { method: "POST", body: body, credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (d) { return r.ok ? d : Promise.reject(d); }); });
  }
  function failed(d) { ERPPopup.show("error", "Could not complete", (d && d.error) || "Could not complete it. Try again."); }
  var REASON = { name: "change_reason", label: "Reason", multiline: true, maxlength: 500 };
  var del = part("delete");
  if (del) del.addEventListener("click", function () {
    var opt = chosen("delete");
    if (!opt) return;
    ERPPopup.ask("Delete?", 'Delete "' + opt.text + '" from this list? Enter the reason.', [REASON], "Delete", true).then(function (v) {
      if (!v) return;
      send({ delete: "1", value: opt.value, change_reason: v.change_reason }).then(function (d) {
        opt.remove();
        select.value = "";
        select.dispatchEvent(new Event("change", { bubbles: true }));
        ERPPopup.show("success", "Successfully deleted", d.hidden
          ? '"' + opt.text + '" is removed from the list. Old entries that use it still show it.'
          : '"' + opt.text + '" was removed from the list.');
      }).catch(failed);
    });
  });
  var ren = part("rename");
  if (ren) ren.addEventListener("click", function () {
    var opt = chosen("rename");
    if (!opt) return;
    var oldText = opt.text;
    ERPPopup.ask("Rename?", 'Change "' + opt.text + '". Saved entries that use it change too.',
      [{ name: "new_name", label: "New name", value: opt.text, maxlength: 80 }, REASON], "Save").then(function (v) {
      if (!v) return;
      send({ rename: "1", value: opt.value, new_name: v.new_name, change_reason: v.change_reason }).then(function (d) {
        opt.value = d.id;
        opt.text = d.name;
        select.value = d.id;
        select.dispatchEvent(new Event("change", { bubbles: true }));
        ERPPopup.show("success", "Successfully saved", '"' + oldText + '" is now "' + d.name + '".');
      }).catch(failed);
    });
  });
  part("name").addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); add(); } });
});

// Payment / Receipt form: the amount appears once Receipt or Payment is chosen, with the party's balance below it.
(function () {
  var box = document.getElementById("payAmount");
  if (!box) return;
  var name = document.getElementById("id_name"), hint = document.getElementById("payHint");
  var balances = JSON.parse(document.getElementById("payBalances").textContent);
  var rs = function (v) { return "Rs " + Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  function show() {
    var on = document.querySelector("[name=entry_type]:checked");
    box.classList.toggle("d-none", !on);
    if (!on) return;
    document.getElementById("payLabel").textContent = on.value + " amount";
    var b = (balances[name.value] || {})[on.value];
    hint.textContent = !name.value ? "" : b
      ? "Balance to " + (on.value === "Receipt" ? "receive" : "pay") + ": " + rs(b.total) + ". First bill " + b.bill + ": " + rs(b.first)
      : "No bill pending for this name. The amount will be " + (on.value === "Receipt" ? "added to Payable." : "added to Receivable.");
  }
  document.querySelectorAll("[name=entry_type]").forEach(function (r) {
    r.addEventListener("change", function () { show(); document.getElementById("id_amount").focus(); });
  });
  name.addEventListener("change", show);
  show();
})();

// Purchase order and Transfer forms: Cone, Cone Cover and Sack appear under Category while the packaging category is chosen.
(function () {
  var box = document.getElementById("packagingBox"), category = document.getElementById("id_category");
  if (!box || !category) return;
  function show() {
    var on = category.value === box.dataset.category;
    box.classList.toggle("d-none", !on);
    box.disabled = !on;
    box.querySelectorAll("input").forEach(function (r) { r.required = on; });
  }
  category.addEventListener("change", show);
  show();
})();

// Inventory stock: a click on "Transfer in / out" shows those transfers in a pop-up.
(function () {
  var modal = document.getElementById("stockDetail");
  if (!modal) return;
  var content = modal.querySelector(".modal-content");
  document.addEventListener("click", function (e) {
    var button = e.target.closest(".stock-detail");
    if (!button) return;
    content.innerHTML = '<div class="p-4 text-muted">Loading…</div>';
    bootstrap.Modal.getOrCreateInstance(modal).show();
    fetch(button.dataset.url, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
      .then(function (html) { content.innerHTML = html; })
      .catch(function () { content.innerHTML = '<div class="p-4 text-danger">Could not load the details. Close this and try again.</div>'; });
  });
})();

// Calendars: no future dates. Every date / date-time picker gets max = today,
// including rows added later. A field marked data-allow-future (due / expected dates) is left alone.
(function () {
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function today() { var d = new Date(); return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function cap(root) {
    var t = today();
    (root.querySelectorAll ? root : document).querySelectorAll('input[type="date"], input[type="datetime-local"]').forEach(function (el) {
      if (el.hasAttribute("data-allow-future")) return;
      el.max = el.type === "date" ? t : t + "T23:59";
    });
  }
  cap(document);
  new MutationObserver(function (list) {
    list.forEach(function (m) { m.addedNodes.forEach(function (n) { if (n.nodeType === 1) cap(n.parentNode || n); }); });
  }).observe(document.body, { childList: true, subtree: true });
})();

// Two heading rows (e.g. Issued / Received): the second row sticks just below the first one while the table scrolls.
(function () {
  function place() {
    document.querySelectorAll("table.table > thead").forEach(function (head) {
      if (head.rows.length > 1) head.closest("table").style.setProperty("--head-row", head.rows[0].getBoundingClientRect().height + "px");
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", place); else place();
  window.addEventListener("resize", place);
})();

// Type-to-search box (input[data-suggest] = id of a JSON list of names): as letters are typed, the names that contain
// them are listed below, those starting with them first. Picking one (click, or arrows and Enter) sends the form.
(function () {
  function esc(s) { return s.replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
  function init(input) {
    var src = document.getElementById(input.dataset.suggest);
    if (!src) return;
    var names = JSON.parse(src.textContent), list = document.createElement("ul"), active = -1, shown = [];
    list.className = "suggest-list";
    list.hidden = true;
    input.parentNode.appendChild(list);
    function close() { list.hidden = true; active = -1; }
    function pick(name) { input.value = name; close(); input.form.requestSubmit ? input.form.requestSubmit() : input.form.submit(); }
    function mark(i) {
      active = i;
      [].forEach.call(list.children, function (li, k) { li.classList.toggle("active", k === i); if (k === i) li.scrollIntoView({block: "nearest"}); });
    }
    function show() {
      var q = input.value.trim().toLowerCase();
      if (!q) return close();
      shown = names.filter(function (n) { return n.toLowerCase().indexOf(q) >= 0; })
        .sort(function (a, b) { return (b.toLowerCase().indexOf(q) === 0) - (a.toLowerCase().indexOf(q) === 0); }).slice(0, 50);
      list.innerHTML = shown.length ? shown.map(function (n) {
        var i = n.toLowerCase().indexOf(q);
        return "<li>" + esc(n.slice(0, i)) + "<mark>" + esc(n.slice(i, i + q.length)) + "</mark>" + esc(n.slice(i + q.length)) + "</li>";
      }).join("") : '<li class="none">No matching name</li>';
      list.hidden = false;
      active = -1;
    }
    input.addEventListener("input", show);
    input.addEventListener("blur", function () { setTimeout(close, 150); });
    input.addEventListener("keydown", function (e) {
      if (list.hidden || !shown.length) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        mark((active + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length);
      } else if (e.key === "Enter" && active >= 0) {
        e.preventDefault();
        pick(shown[active]);
      } else if (e.key === "Escape") close();
    });
    list.addEventListener("mousedown", function (e) {
      var li = e.target.closest("li");
      e.preventDefault();
      if (li && !li.classList.contains("none")) pick(shown[[].indexOf.call(list.children, li)]);
    });
  }
  document.querySelectorAll("input[data-suggest]").forEach(init);
})();

// Cash: ask where, at HO or at the Mill. "Cash at" shows (and must be chosen) only while the mode is Cash
(function () {
  document.querySelectorAll("select[name=cash_at]").forEach(function (at) {
    var mode = at.form && (at.form.elements["mode"] || at.form.elements["payment_mode"]);
    if (!mode) return;
    var box = at.parentElement, label = box.querySelector("label");
    if (label && !label.querySelector(".text-danger")) label.insertAdjacentHTML("beforeend", ' <span class="text-danger">*</span>');
    function sync() {
      var isCash = (mode.value || "").toLowerCase() === "cash";
      box.hidden = !isCash;
      at.required = isCash;
      if (!isCash) at.value = "";
    }
    mode.addEventListener("change", sync);
    sync();
  });
})();
