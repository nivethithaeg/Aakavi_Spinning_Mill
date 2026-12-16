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

// Confirmation for destructive actions.
document.addEventListener("submit", function (e) {
  const msg = e.target.dataset.confirm;
  if (msg && !window.confirm(msg)) e.preventDefault();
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
    const m = { l: 44, r: 10, t: 10, b: 24 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const vals = points.map(p => p[1]);
    const ticks = this.ticks(Math.max(...vals, 0));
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
        const h = Math.max(0, y(0) - y(p[1])), r = Math.min(4, h, bw / 2);
        const x0 = x(i) - bw / 2, y0 = y(p[1]);
        s += `<path class="bar" d="M${x0},${y(0)} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${y(0)} Z"/>`;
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
      tip.style.top = (y(p[1]) / H * r.height) + "px";
      tip.textContent = `${p[0]} · ${p[1].toLocaleString("en-IN")} ${opts.unit || ""}`;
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
