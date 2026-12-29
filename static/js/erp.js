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
  // Bars of several series side by side in each group (a month or a day). series: [{name, slot (its colour), values}]
  groups(el, labels, series, opts) {
    const W = el.clientWidth || 600, H = el.clientHeight || 220, m = { l: 44, r: 10, t: opts.values ? 20 : 10, b: 24 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b, n = labels.length, step = iw / n;
    const ticks = this.ticks(Math.max(0, ...series.flatMap(s => s.values.map(v => v || 0)))), max = ticks[ticks.length - 1] || 1;
    const y = v => m.t + ih - (v / max) * ih, gap = 2;
    const bw = Math.max(1.5, Math.min(opts.values ? 46 : 24, (step * (opts.values ? .7 : .8) - gap * (series.length - 1)) / series.length));
    const left = i => m.l + (i + .5) * step - (bw * series.length + gap * (series.length - 1)) / 2;
    const text = v => v == null ? "no sales" : `${v.toLocaleString("en-IN")} ${opts.unit || ""}`;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img"><g class="grid">` + ticks.map(t => `<line x1="${m.l}" x2="${W - m.r}" y1="${y(t)}" y2="${y(t)}"/>`).join("");
    s += '</g><rect class="band" y="' + m.t + `" width="${step}" height="${ih}" visibility="hidden"/><g class="axis">`;
    s += ticks.map(t => `<text x="${m.l - 6}" y="${y(t) + 3}" text-anchor="end">${this.fmt(t)}</text>`).join("");
    const every = Math.ceil(n / Math.max(2, Math.floor(iw / 62)));
    labels.forEach((l, i) => { if ((n - 1 - i) % every === 0) s += `<text x="${m.l + (i + .5) * step}" y="${H - 6}" text-anchor="middle">${l}</text>`; });
    s += "</g>";
    labels.forEach((_, i) => series.forEach((one, k) => {
      const v = one.values[i];
      if (!v) return;
      const h = Math.max(1, y(0) - y(v)), r = Math.min(4, h, bw / 2), x0 = left(i) + k * (bw + gap), y0 = y(0) - h;
      s += `<path class="bar u${one.slot}" d="M${x0},${y(0)} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${y(0)} Z"/>`;
      if (opts.values && bw >= 30) s += `<text class="cap" x="${x0 + bw / 2}" y="${y0 - 5}" text-anchor="middle">${v.toLocaleString("en-IN")}</text>`;
    }));
    s += `<rect x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent" class="hit"/></svg>`;
    el.innerHTML = s + '<div class="chart-tip chart-tip-list"></div>';
    const svg = el.querySelector("svg"), tip = el.querySelector(".chart-tip"), band = svg.querySelector(".band"), hit = svg.querySelector(".hit");
    svg.setAttribute("aria-label", (opts.label || "chart") + ": " + labels.map((l, i) =>
      `${l}: ` + series.map(one => `${one.name} ${text(one.values[i])}`).join(", ")).join("; "));
    const show = ev => {
      const box = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - box.left - m.l) / step)));
      band.setAttribute("x", m.l + i * step); band.setAttribute("visibility", "visible");
      tip.textContent = "";
      const head = tip.appendChild(document.createElement("div"));
      head.textContent = labels[i];
      series.forEach(one => {
        const row = tip.appendChild(document.createElement("div"));
        row.appendChild(document.createElement("i")).className = "u" + one.slot;
        row.appendChild(document.createTextNode(`${one.name}: ${text(one.values[i])}`));
      });
      tip.style.display = "block";
      const half = tip.offsetWidth / 2;
      tip.style.left = Math.max(half, Math.min(W - half, m.l + (i + .5) * step)) + "px";
      tip.style.top = m.t + "px";
    };
    hit.addEventListener("pointermove", show);
    hit.addEventListener("pointerdown", show);
    hit.addEventListener("pointerleave", () => { tip.style.display = "none"; band.setAttribute("visibility", "hidden"); });
    if (!el.dataset.drawn) { el.dataset.drawn = "1"; ERPMotion.draw(el); }
  },
  // The production graph of the dashboard: an area or bars, days without an entry left out, the peaks and the last entry marked.
  // The scale of the area starts near the lowest day so that the changes show; bars always start at 0.
  trend(el, labels, values, opts) {
    const W = el.clientWidth || 600, H = el.clientHeight || 260, m = { l: 44, r: 12, t: 16, b: 24 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b, n = labels.length, bars = opts.kind === "bar";
    const known = values.map((v, i) => [i, v]).filter(p => p[1] != null), only = known.map(p => p[1]);
    let ticks = this.ticks(Math.max(0, ...only));
    if (!bars && known.length > 1) {
      const lo = Math.min(...only), hi = Math.max(...only);
      let step = this.ticks(hi - lo)[1];
      if ((hi - lo) / step < 3) step /= 2;
      if (step && lo - step > 0) { ticks = []; for (let t = Math.floor((lo - step * .2) / step) * step; t < hi + step; t += step) ticks.push(t); }
    }
    const min = ticks[0], max = ticks[ticks.length - 1] || 1;
    const x = i => bars ? m.l + (i + .5) * iw / n : m.l + (n === 1 ? iw / 2 : i * iw / (n - 1));
    const y = v => m.t + ih - (v - min) / (max - min || 1) * ih, floor = m.t + ih;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img"><defs>`
      + `<linearGradient id="trendLine" gradientUnits="userSpaceOnUse" x1="${m.l}" x2="${W - m.r}" y1="0" y2="0"><stop offset="0" class="g1"/><stop offset=".55" class="g2"/><stop offset="1" class="g3"/></linearGradient>`
      + '<linearGradient id="trendFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" class="f1"/><stop offset="1" class="f2"/></linearGradient></defs><g class="grid">';
    s += ticks.map(t => `<line x1="${m.l}" x2="${W - m.r}" y1="${y(t)}" y2="${y(t)}"/>`).join("") + '</g><g class="axis">';
    s += ticks.map(t => `<text x="${m.l - 8}" y="${y(t) + 3}" text-anchor="end">${this.fmt(t)}</text>`).join("");
    const every = Math.ceil(n / Math.max(2, Math.floor(iw / 70)));
    labels.forEach((l, i) => { if ((n - 1 - i) % every === 0) s += `<text x="${x(i)}" y="${H - 5}" text-anchor="${!bars && i === n - 1 && n > 1 ? "end" : "middle"}">${l}</text>`; });
    s += "</g>";
    if (!known.length) s += `<text class="none" x="${m.l + iw / 2}" y="${m.t + ih / 2}" text-anchor="middle">No production entered on these dates</text>`;
    else if (bars) {
      const bw = Math.max(1.5, Math.min(22, iw / n * .7));
      known.forEach(([i, v]) => {
        const h = Math.max(0, floor - y(v)), r = Math.min(3, h, bw / 2), x0 = x(i) - bw / 2, y0 = floor - h;
        s += `<path class="bar" d="M${x0},${floor} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${floor} Z"/>`;
      });
    } else {
      const d = known.map(([i, v], k) => (k ? "L" : "M") + x(i) + "," + y(v)).join(" "), last = known[known.length - 1];
      s += `<path class="area" d="${d} L${x(last[0])},${floor} L${x(known[0][0])},${floor} Z"/><path class="line" d="${d}"/>`;
      known.filter((p, k) => k && k < known.length - 1 && p[1] > known[k - 1][1] && p[1] >= known[k + 1][1])
        .sort((a, b) => b[1] - a[1]).slice(0, 5).forEach(([i, v]) => { s += `<circle class="peak" r="3.5" cx="${x(i)}" cy="${y(v)}"/>`; });
      s += `<circle class="last" r="3.5" cx="${x(last[0])}" cy="${y(last[1])}"/>`;
    }
    s += `<line class="xhair" y1="${m.t}" y2="${floor}" x1="-10" x2="-10" visibility="hidden"/><rect x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent" class="hit"/></svg>`;
    el.innerHTML = s + '<div class="chart-tip"></div>';
    const svg = el.querySelector("svg"), tip = el.querySelector(".chart-tip"), xh = svg.querySelector(".xhair"), hit = svg.querySelector(".hit");
    const say = i => `${labels[i]} · ${values[i] == null ? "no entry" : values[i].toLocaleString("en-IN") + " " + opts.unit}`;
    svg.setAttribute("aria-label", `${opts.label}: ` + (known.length ? known.map(p => say(p[0])).join(", ") : "no entries"));
    const show = ev => {
      const px = ev.clientX - svg.getBoundingClientRect().left - m.l;
      const i = Math.max(0, Math.min(n - 1, bars ? Math.floor(px / (iw / n)) : Math.round(px / (iw / Math.max(1, n - 1)))));
      xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
      tip.textContent = say(i); tip.style.display = "block";
      const half = tip.offsetWidth / 2;
      tip.style.left = Math.max(half, Math.min(W - half, x(i))) + "px";
      tip.style.top = Math.max(38, values[i] == null ? floor : y(values[i])) + "px";
    };
    hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show);
    hit.addEventListener("pointerleave", () => { tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); });
    if (!el.dataset.drawn) { el.dataset.drawn = "1"; ERPMotion.draw(el); }
  },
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
    } else if (opts.gaps) {     // days without a value are left out: the line joins the days that have one
      const known = points.map((p, i) => [i, p[1]]).filter(p => p[1] != null);
      if (known.length) s += `<path class="line" d="${known.map((p, k) => (k ? "L" : "M") + x(p[0]) + "," + y(p[1])).join(" ")}"/>`;
      known.forEach(p => {
        s += `<circle class="dot" r="4" cx="${x(p[0])}" cy="${y(p[1])}"/>`;
        if (opts.labels) s += `<text class="cap" x="${x(p[0])}" y="${y(p[1]) - 9}" text-anchor="${p[0] === n - 1 ? "end" : p[0] ? "middle" : "start"}">${p[1].toFixed(opts.decimals || 0)}</text>`;
      });
      if (opts.target) s += `<line class="target" x1="${m.l}" x2="${W - m.r}" y1="${y(opts.target)}" y2="${y(opts.target)}"/>`;
      if (!known.length) s += `<text class="none" x="${m.l + iw / 2}" y="${m.t + ih / 2}" text-anchor="middle">${opts.empty || "No entries"}</text>`;
    } else {
      const d = points.map((p, i) => (i ? "L" : "M") + x(i) + "," + y(p[1])).join(" ");
      s += `<path class="area" d="${d} L${x(n - 1)},${y(0)} L${x(0)},${y(0)} Z"/><path class="line" d="${d}"/>`;
    }
    s += `<line class="xhair" y1="${m.t}" y2="${m.t + ih}" x1="-10" x2="-10" visibility="hidden"/><circle class="dot at" r="4" cx="-10" cy="-10" visibility="hidden"/>`;
    s += `<rect x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent" class="hit"/></svg>`;
    el.innerHTML = s + '<div class="chart-tip"></div>';
    const svg = el.querySelector("svg"), tip = el.querySelector(".chart-tip");
    const xh = svg.querySelector(".xhair"), dot = svg.querySelector(".dot.at");
    svg.querySelector(".hit").addEventListener("mousemove", ev => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * W / r.width;
      let i = kind === "bar" ? Math.floor((px - m.l) / (iw / n)) : Math.round((px - m.l) / (iw / Math.max(1, n - 1)));
      i = Math.max(0, Math.min(n - 1, i));
      const p = points[i];
      xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
      if (kind !== "bar") dot.setAttribute("visibility", "hidden");
      if (kind !== "bar" && !(opts.gaps && p[1] == null)) { dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(p[1])); dot.setAttribute("visibility", "visible"); }
      tip.style.display = "block";
      tip.style.left = (x(i) / W * r.width) + "px";
      tip.style.top = (y(p[1] == null ? 0 : p[1]) / H * r.height) + "px";
      tip.textContent = p[1] == null ? `${p[0]} · no entry` : `${p[0]} · ${p[1].toLocaleString("en-IN")} ${opts.unit || ""}`;
    });
    svg.querySelector(".hit").addEventListener("mouseleave", () => {
      tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden");
    });
    if (!el.dataset.drawn) { el.dataset.drawn = "1"; ERPMotion.draw(el); }     // draws in once; a redraw on resize does not
  }
};

// Motion on every page: blocks rise in turn, table rows fade in, charts draw in.
// Figures are never animated: a print or screenshot taken at any moment shows the real amounts.
// Nothing moves when the system is set to reduce motion, and printing shows the finished page.
window.ERPMotion = {
  still: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  // run play() when el is on screen: now if it is, else once it is scrolled into view (hidden until then)
  whenSeen(el, play) {
    const r = el.getBoundingClientRect();
    if (!("IntersectionObserver" in window) || (r.top < innerHeight && r.bottom > 0)) return play();
    el.classList.add("motion-wait");
    const io = new IntersectionObserver(es => {
      if (!es.some(e => e.isIntersecting)) return;
      io.disconnect(); el.classList.remove("motion-wait"); play();
    }, {threshold: .15});
    io.observe(el);
  },
  draw(el) {
    if (this.still) return;
    this.whenSeen(el, () => {
      const line = el.querySelector(".line");
      if (line) el.style.setProperty("--len", Math.ceil(line.getTotalLength()));
      el.querySelectorAll(".bar").forEach((b, i) => b.style.setProperty("--i", Math.min(i, 30)));
      el.querySelectorAll(".cap").forEach((c, i) => c.style.setProperty("--i", Math.min(i, 30)));
      el.classList.remove("drawing"); void el.offsetWidth; el.classList.add("drawing");
      clearTimeout(el._drawn); el._drawn = setTimeout(() => el.classList.remove("drawing"), 2600);
    });
  },
  run() {
    if (this.still) return;
    const main = document.querySelector(".erp-main");
    if (!main) return;
    const blocks = [];
    Array.prototype.forEach.call(main.children, el => {
      if (el.matches("script, style, template, input[type=hidden]")) return;
      // a row of tiles or cards: each column rises on its own
      if (el.matches(".row, .dash-kpis, .stock-cards, .dash-alerts")) {
        Array.prototype.forEach.call(el.children, col => blocks.push(col.matches(".tile, .card, .dash-alert") ? col : (col.querySelector(":scope > .tile, :scope > .card") || col)));
      } else blocks.push(el);
    });
    main.querySelectorAll(".table tbody").forEach(body => {
      Array.prototype.slice.call(body.rows, 0, 25).forEach((tr, n) => { tr.classList.add("motion-row"); tr.style.setProperty("--r", n); });
    });
    main.querySelectorAll(".dash-rows").forEach(list => Array.prototype.forEach.call(list.children, (row, n) => row.style.setProperty("--r", Math.min(n, 12))));
    // blocks on screen rise in turn now; the rest wait until they are scrolled to, then rise in turn
    const show = (list) => list.forEach((el, n) => {
      el.classList.remove("motion-wait"); el.style.setProperty("--i", Math.min(n, 14)); el.classList.add("motion-in");
    });
    if (!("IntersectionObserver" in window)) return show(blocks);
    blocks.forEach(el => el.classList.add("motion-wait"));
    const io = new IntersectionObserver(es => {
      const seen = es.filter(e => e.isIntersecting).map(e => e.target);
      seen.forEach(el => io.unobserve(el));
      show(seen);
    }, {threshold: 0, rootMargin: "0px 0px -30px 0px"});
    blocks.forEach(el => io.observe(el));
  }
};

// Phone screens: filters fold behind a "Filters" button, and list tables read as cards
// (each cell gets its column heading as data-label; the CSS turns rows into cards below 576px).
(function () {
  document.querySelectorAll("form.filters").forEach(function (form, n) {
    if (form.previousElementSibling && form.previousElementSibling.classList.contains("filter-toggle")) return;
    var used = [].filter.call(form.querySelectorAll("input[name], select[name]"), function (el) {
      return el.type !== "hidden" && el.name !== "page" && el.value;
    }).length;
    form.id = form.id || "filters" + n;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-sm filter-toggle no-print";
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", form.id);
    btn.innerHTML = '<i class="bi bi-funnel"></i> Filters' + (used ? ' <span class="badge">' + used + "</span>" : "") +
      ' <i class="bi bi-chevron-down chev"></i>';
    btn.addEventListener("click", function () {
      var open = form.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    form.parentNode.insertBefore(btn, form);
  });

  document.querySelectorAll(".table-responsive > table, .table-scroll > table").forEach(function (table) {
    var head = table.tHead;
    if (!head || !head.rows.length || head.rows.length > 3 || table.classList.contains("no-cards")) return;
    // a table to type in: its rows become small forms (phone-form), also the rows added later
    var typed = !!table.querySelector("tbody input:not([type=hidden]):not([type=file]), tbody select, tbody textarea");
    // one label per column; a two-row heading gives "Group · Column"
    var grid = [];
    [].forEach.call(head.rows, function (row, r) {
      grid[r] = grid[r] || [];
      var c = 0;
      [].forEach.call(row.cells, function (th) {
        while (grid[r][c] !== undefined) c++;
        var own = th.cloneNode(true);
        if (typed) own.querySelectorAll("div, .text-danger").forEach(function (e) { e.remove(); });      // only the name of the column
        var text = own.textContent.replace(/\s+/g, " ").trim();
        for (var i = 0; i < (th.rowSpan || 1); i++)
          for (var k = 0; k < (th.colSpan || 1); k++) { grid[r + i] = grid[r + i] || []; grid[r + i][c + k] = text; }
        c += th.colSpan || 1;
      });
    });
    var labels = (grid[0] || []).map(function (_, c) {
      var parts = [];
      grid.forEach(function (row) { if (row[c] && parts.indexOf(row[c]) < 0) parts.push(row[c]); });
      return parts.join(" · ");
    });
    if (labels.length < 3) return;
    table.classList.add("phone-cards");
    if (typed) table.classList.add("phone-form");
    function label(body) {
      [].forEach.call(body.rows, function (tr) {
        var col = 0;
        [].forEach.call(tr.cells, function (td) {
          if (td.colSpan > 1 && tr.cells.length === 1) td.classList.add("c-wide");
          else if (tr.classList.contains("total") && /^total\b/i.test(td.textContent.trim())) td.classList.add("c-title");
          else if (labels[col]) td.setAttribute("data-label", labels[col]);
          if (!typed && !td.textContent.trim() && !td.querySelector("a, button, img, i, input, form")) td.classList.add("c-empty");
          col += td.colSpan || 1;
        });
      });
    }
    [].forEach.call(table.tBodies, function (body) {
      label(body);
      if (typed) new MutationObserver(function () { label(body); }).observe(body, { childList: true });
    });
  });
})();
ERPMotion.run();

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
  function say(text, good) {
    part("error").textContent = text;
    part("error").classList.toggle("text-danger", !good);
    part("error").classList.toggle("text-success", !!good);
  }
  function add() {
    if (!part("name").value.trim()) return say("Type the name first.");
    var body = new FormData();
    body.append("name", part("name").value);
    body.append("csrfmiddlewaretoken", document.querySelector("main [name=csrfmiddlewaretoken]").value);
    say("");
    fetch(box.dataset.addUrl, { method: "POST", body: body, credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (d) { return r.ok ? d : Promise.reject(d); }); })
      .then(function (d) {
        if (![].some.call(select.options, function (o) { return o.value === String(d.id); })) select.add(new Option(d.name, d.id));
        select.value = d.id;
        select.dispatchEvent(new Event("change", { bubbles: true }));
        part("name").value = "";
        part("box").classList.add("d-none");
        say(d.existing ? '"' + d.name + '" is already in the list. Selected.' : '"' + d.name + '" added and selected.', true);
      })
      .catch(function (d) { say((d && d.error) || "Could not add it. Try again."); });
  }
  part("save").addEventListener("click", add);
  // Edit (rename) and Delete beside the dropdown, for owner / admin. Both ask a reason.
  function chosen(what) {
    var opt = select.options[select.selectedIndex];
    say("");
    if (!opt || !opt.value) { say("Choose the one to " + what + " first."); return null; }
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
      : "No bill pending for this name. The amount is " + (on.value === "Receipt" ? "an advance received, shown on Payable." : "an advance paid, shown on Receivable.");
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
      if (head.rows.length > 1) head.closest("table").style.setProperty("--head-row", parseFloat(getComputedStyle(head.rows[0]).height) + "px");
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

// More motion: loading bar when leaving the page, ripple on click, form fields in turn, a shake on fields with an
// error, and a soft colour change when switching light / dark. All of it is skipped when the system asks for less motion.
(function () {
  if (ERPMotion.still) return;
  var main = document.querySelector(".erp-main");

  // loading bar at the top while the next page loads (not for downloads, new tabs or in-page links)
  var bar = document.createElement("div");
  bar.id = "erpProgress"; bar.setAttribute("aria-hidden", "true");
  document.body.appendChild(bar);
  function going() { bar.classList.remove("done"); bar.classList.add("go"); if (main) main.classList.add("leaving"); }
  function reset() { bar.classList.remove("go"); if (main) main.classList.remove("leaving"); }
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || a.target === "_blank" || a.hasAttribute("download") || /export=|^(mailto|tel|javascript):/.test(href)) return;
    if (a.origin !== location.origin || a.closest("[data-bs-toggle]")) return;
    going();
  });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    setTimeout(function () {       // after the confirm / reason pop-ups have had their say
      if (e.defaultPrevented || form.target === "_blank" || new FormData(form).has("export")) return;
      going();
    }, 0);
  });
  window.addEventListener("pageshow", reset);       // back button: the page comes back from the cache
  // table rows that open a record on click
  document.addEventListener("click", function (e) {
    var tr = e.target.closest("tr[onclick]");
    if (tr && !e.target.closest("a, button, input, label, form")) going();
  });

  // ripple where the button was pressed
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest(".btn, .chip, .dash-seg a, .erp-sidebar .nav-link, .erp-sidebar .menu-group, .dropdown-item");
    if (!b || b.disabled) return;
    var r = b.getBoundingClientRect(), size = Math.max(r.width, r.height) * 2;
    var dot = document.createElement("span");
    dot.className = "ripple";
    dot.style.width = dot.style.height = size + "px";
    dot.style.left = (e.clientX - r.left - size / 2) + "px";
    dot.style.top = (e.clientY - r.top - size / 2) + "px";
    b.appendChild(dot);
    setTimeout(function () { dot.remove(); }, 650);
  });

  if (main) {
    // entry forms: fields appear one after another
    main.querySelectorAll("form").forEach(function (form) {
      var n = 0;
      form.querySelectorAll(".form-control, .form-select, .form-check").forEach(function (f) {
        var col = f.closest("[class*='col']");
        if (col && !col.classList.contains("motion-field") && n < 30) { col.classList.add("motion-field"); col.style.setProperty("--f", n++); }
      });
    });
    // fields with an error shake once
    main.querySelectorAll(".errorlist").forEach(function (list) {
      var box = list.parentElement && list.parentElement.querySelector(".form-control, .form-select");
      if (box) { box.classList.add("motion-shake", "is-invalid"); }
    });
  }

  // light / dark: colours change softly, the icon turns
  var toggle = document.getElementById("themeToggle");
  if (toggle) toggle.addEventListener("click", function () {
    var root = document.documentElement;
    root.classList.add("theme-fade"); toggle.classList.remove("spin"); void toggle.offsetWidth; toggle.classList.add("spin");
    clearTimeout(toggle._t); toggle._t = setTimeout(function () { root.classList.remove("theme-fade"); }, 450);
  }, true);
})();

// Report tables (Payables, Receivables ...): Due Days as ageing dots, and a party's rows light up together on hover.
document.querySelectorAll(".report-table").forEach(function (table) {
  var heads = Array.prototype.map.call(table.querySelectorAll("thead tr:first-child th"), function (th) { return th.textContent.trim().toLowerCase(); });
  var due = heads.findIndex(function (h) { return /^due (days|date)$|ageing/.test(h); });
  var group = 0;
  Array.prototype.forEach.call(table.tBodies[0] ? table.tBodies[0].rows : [], function (tr) {
    if (tr.classList.contains("total") || tr.classList.contains("section")) return;
    if (!tr.classList.contains("group-more")) group += 1;
    tr.dataset.g = group;
    var cell = due >= 0 && tr.cells[due];
    var days = cell && parseInt(cell.textContent, 10);
    if (cell && !isNaN(days) && !cell.querySelector(".age")) {
      var tone = days > 60 ? "late" : days > 30 ? "due" : "ok";
      cell.innerHTML = '<span class="age age-' + tone + '">' + cell.innerHTML + "</span>";
    }
  });
  table.addEventListener("mouseover", function (e) {
    var tr = e.target.closest("tr[data-g]");
    var g = tr ? tr.dataset.g : null;
    if (table._g === g) return;
    table._g = g;
    table.querySelectorAll("tr.g-hover").forEach(function (r) { r.classList.remove("g-hover"); });
    if (g) table.querySelectorAll('tr[data-g="' + g + '"]').forEach(function (r) { r.classList.add("g-hover"); });
  });
  table.addEventListener("mouseleave", function () { table._g = null; table.querySelectorAll("tr.g-hover").forEach(function (r) { r.classList.remove("g-hover"); }); });
});

// Sales Record: the Mode is needed only for a Paid sale.
(function () {
  var status = document.getElementById("id_payment_terms_status"), mode = document.getElementById("id_mode");
  if (!status || !mode) return;
  function sync() { mode.required = status.value === "Paid"; }
  status.addEventListener("change", sync);
  sync();
})();

// A number below its minimum: say so with the name of the field instead of the browser's general text.
document.addEventListener("invalid", function (e) {
  var el = e.target;
  if (!el.dataset || !el.dataset.minText) return;
  el.setCustomValidity("");
  if (el.validity.rangeUnderflow) el.setCustomValidity(el.dataset.minText);
}, true);
document.addEventListener("input", function (e) { if (e.target.dataset && e.target.dataset.minText) e.target.setCustomValidity(""); }, true);
