// Costing > Profit & Loss: the unit tabs, and the boxes to try other figures in. Nothing typed on the page is saved.
(function () {
  var data = JSON.parse(document.getElementById("plTries").textContent);
  function all(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }
  function rs(v, places) {
    if (v === null || !isFinite(v)) return "–";
    var p = places === undefined ? 2 : places, text = Math.abs(v).toLocaleString("en-IN", {minimumFractionDigits: p, maximumFractionDigits: p});
    return (v < 0 && /[1-9]/.test(text) ? "−₹" : "₹") + text;
  }
  function val(box, name) { var i = box.querySelector('[data-i="' + name + '"]'), v = i ? parseFloat(i.value) : NaN; return isNaN(v) ? null : v; }
  function put(box, attr, name, text) { var e = box.querySelector("[" + attr + '="' + name + '"]'); if (e) e.textContent = text; return e; }
  function tone(e, v) { if (e) { e.classList.toggle("good", v !== null && v >= 0); e.classList.toggle("bad", v !== null && v < 0); } }

  all("[data-tab]").forEach(function (b) {
    b.addEventListener("click", function () {
      all("[data-tab]").forEach(function (o) { o.setAttribute("aria-pressed", String(o === b)); });
      all("[data-panel]").forEach(function (p) { p.style.display = p.dataset.panel === b.dataset.tab ? "" : "none"; });
    });
  });

  // an EB bill for an own unit: the cost of electricity is shared like the other costs of the unit
  all("[data-bill]").forEach(function (box) {
    var unit = data.units[box.dataset.bill], panel = box.closest("[data-panel]"), modes = all("[data-mode]", box);
    function show() {
      var final = modes[1].getAttribute("aria-pressed") === "true", bill = val(box, "amount"), units = val(box, "units"),
          power = final && bill !== null ? bill : unit.provisional, known = power !== null && unit.power !== null, sum = 0, whole = known && unit.counts.length > 0;
      put(panel, "data-b", "rate", bill !== null && units ? rs(bill / units) + "/unit" : "–");
      put(panel, "data-b", "final", rs(bill, 0));
      put(panel, "data-b", "variance", bill === null || unit.provisional === null ? "–" : rs(bill - unit.provisional, 0));
      unit.counts.forEach(function (c, i) {
        var card = panel.querySelector('[data-count="' + i + '"]');
        if (!known) { whole = false; return; }
        var more = (power - unit.power) * c.share, cost = c.cost + more, profit = c.known ? c.value - cost : null;
        put(card, "data-k", "cost", rs(cost / c.kgs) + "/kg"); put(card, "data-k", "shared", rs((unit.shared * c.share + more) / c.kgs) + "/kg");
        put(card, "data-k", "per", profit === null ? "–" : rs(profit / c.kgs) + "/kg"); put(card, "data-k", "profit", rs(profit, 0));
        if (profit !== null && c.value) tone(put(card, "data-k", "margin", (profit / c.value * 100).toFixed(1).replace("-", "−") + "% margin"), profit);
        if (profit === null) whole = false; else sum += profit;
      });
      put(panel, "data-b", "profit", whole ? rs(sum, 0) : "–");
    }
    modes.forEach(function (m) { m.addEventListener("click", function () { modes.forEach(function (o) { o.setAttribute("aria-pressed", String(o === m)); }); show(); }); });
    box.addEventListener("input", function () { modes[0].setAttribute("aria-pressed", "false"); modes[1].setAttribute("aria-pressed", "true"); show(); });
  });

  // a conversion unit: every box of its card
  all("[data-conversion]").forEach(function (box) {
    var unit = data.conversions[box.dataset.conversion];
    box.addEventListener("input", function () {
      var fibreRate = val(box, "fibre"), revenue = 0, cost = 0, known = true, opening = 0, closing = 0;
      all("[data-c]", box).forEach(function (card, i) {
        function n(name) { return val(card, name) || 0; }
        var c = unit.counts[i], received = n("received"), fibre = fibreRate === null ? (n("issued") ? null : 0) : n("issued") * fibreRate,
            charge = received * c.charge, doubling = received * c.doubling, packing = received * unit.packing,
            total = (fibre || 0) + charge + doubling + packing + n("transport"), sales = n("sold") * n("price"), waste = n("wasteKgs") * n("wasteRate"),
            ok = fibre !== null, before = ok ? sales - total : null, profit = ok ? before + waste : null, listed = val(card, "listed");
        function per(v) { return v === null || !received ? "–" : rs(v / received) + "/kg"; }
        put(card, "data-o", "price", val(card, "price") === null ? "–" : rs(n("price")) + "/kg");
        put(card, "data-o", "perCost", per(ok ? total : null)); put(card, "data-o", "perProfit", per(profit));
        put(card, "data-o", "fibreNote", ok && received ? rs(fibre / received) + " a kg received" : "");
        [["fibre", fibre], ["charge", charge], ["doubling", doubling], ["packing", packing], ["transport", n("transport")], ["cost", total], ["sales", sales], ["waste", waste]]
          .forEach(function (x) { put(card, "data-o", x[0], rs(x[1])); });
        tone(put(card, "data-o", "beforeWaste", rs(before)), before); tone(put(card, "data-o", "profit", rs(profit)), profit);
        put(card, "data-o", "listProfit", ok && listed !== null ? rs(received * listed - total) : "–");
        revenue += sales + waste; cost += total; known = known && ok;
      });
      all("[data-s]", box).forEach(function (row) {
        function worth(side) {
          var kgs = val(row, side + "Kgs"), rate = val(row, side + "Rate");
          if (kgs > 0 && rate === null) known = false;
          return kgs > 0 ? kgs * (rate || 0) : 0;
        }
        var a = worth("open"), b = worth("close");
        put(row, "data-o", "open", rs(a, 0)); put(row, "data-o", "close", rs(b, 0)); put(row, "data-o", "change", rs(b - a, 0));
        opening += a; closing += b;
      });
      var before = known ? revenue - cost : null, profit = known ? before + closing - opening : null;
      [["revenue", revenue], ["closing", closing], ["cost", cost], ["opening", opening], ["before", before], ["change", closing - opening]].forEach(function (x) { put(box, "data-t", x[0], rs(x[1])); });
      tone(put(box, "data-t", "profit", rs(profit)), profit);
      tone(put(box, "data-t", "badge", profit === null ? "Not complete" : (profit < 0 ? "Loss " : "Profit ") + rs(profit, 0) + (revenue ? " · " + (profit / revenue * 100).toFixed(1).replace("-", "−") + "%" : "")), profit);
    });
  });
})();
