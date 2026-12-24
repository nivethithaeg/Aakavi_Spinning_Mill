// Phone layout for the Django admin pages (see admin-phone.css): a Filters button above the list,
// and each list cell gets its column heading as data-label so the rows can be shown as cards.
(function () {
  var filter = document.getElementById("changelist-filter");
  var list = document.getElementById("changelist");
  if (filter && list) {
    var used = [].filter.call(filter.querySelectorAll("ul"), function (ul) {
      var first = ul.querySelector("li"), sel = ul.querySelector("li.selected");
      return sel && sel !== first;
    }).length;
    filter.id = filter.id || "changelist-filter";
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "am-filter-toggle";
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", "changelist-filter");
    btn.innerHTML = "&#9881; Filter" + (used ? ' <span class="n">' + used + "</span>" : "") + ' <span class="chev">&#9662;</span>';
    btn.addEventListener("click", function () {
      var open = filter.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    list.insertBefore(btn, list.firstChild);
  }

  var table = document.getElementById("result_list");
  if (!table || !table.tHead) return;
  var labels = [];
  [].forEach.call(table.tHead.rows[0].cells, function (th) {
    var text = th.classList.contains("action-checkbox-column") ? "" : th.textContent.replace(/\s+/g, " ").trim();
    for (var k = 0; k < (th.colSpan || 1); k++) labels.push(text);
  });
  table.classList.add("am-cards");
  [].forEach.call(table.tBodies, function (body) {
    [].forEach.call(body.rows, function (tr) {
      var col = 0;
      [].forEach.call(tr.cells, function (cell) {
        if (labels[col]) cell.setAttribute("data-label", labels[col]);
        if (cell.querySelector("input:not([type=checkbox]):not([type=hidden]), select, textarea")) cell.classList.add("am-field");
        if (!cell.textContent.trim() && !cell.querySelector("a, img, input, select, textarea")) cell.classList.add("am-empty");
        col += cell.colSpan || 1;
      });
    });
  });
})();
