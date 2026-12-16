// Shows the messages of the page ("Saved: ...", "Deleted: ...") as a pop-up. Used by the ERP pages and the Masters / Administration pages.
// A plain success closes by itself; a warning or an error stays until OK. Without this script the messages stay on the page as they are.
(function () {
  var found = [].slice.call(document.querySelectorAll("[data-message], ul.messagelist > li"));
  if (!found.length || !window.HTMLDialogElement) return;
  var KINDS = { success: "✓", warning: "!", error: "✕", info: "i" };
  var RANK = ["info", "success", "warning", "error"];

  function kindOf(el) {
    var names = (el.dataset.message || el.className).replace("danger", "error").split(" ");
    return ["error", "warning", "success"].filter(function (k) { return names.indexOf(k) >= 0; })[0] || "info";
  }
  function titleOf(kind, text) {
    if (kind === "error") return "Could not complete";
    if (kind === "warning") return "Please check";
    if (kind === "info") return "Information";
    if (/^Saved:/.test(text)) return "Successfully saved";
    if (/^Deleted:|\bdeleted\b/i.test(text)) return "Successfully deleted";
    if (/\buploaded\b/i.test(text)) return "Successfully uploaded";
    if (/\bsubmitted\b/i.test(text)) return "Successfully submitted";
    if (/\b(saved|added|changed|updated|marked|created)\b/i.test(text)) return "Successfully saved";
    return "Success";
  }
  function make(tag, cls, text) {
    var el = document.createElement(tag);
    el.className = cls;
    if (text) el.textContent = text;
    return el;
  }

  var items = found.map(function (el) { return { el: el, kind: kindOf(el), text: el.textContent.trim() }; });
  var worst = items.reduce(function (a, b) { return RANK.indexOf(b.kind) > RANK.indexOf(a) ? b.kind : a; }, "info");
  var box = make("dialog", "erp-popup " + worst);
  box.setAttribute("aria-labelledby", "erpPopupTitle");
  var icon = make("div", "erp-popup-icon", KINDS[worst]);
  icon.setAttribute("aria-hidden", "true");
  var title = make("h2", "erp-popup-title", titleOf(items[0].kind, items[0].text));
  title.id = "erpPopupTitle";
  box.append(icon, title);
  items.forEach(function (item) {
    var line = make("p", "erp-popup-text" + (item.kind === "success" || item.kind === "info" ? "" : " strong"));
    [].forEach.call(item.el.childNodes, function (n) { line.append(n.cloneNode(true)); });
    if (line.firstChild && line.firstChild.nodeType === 3) line.firstChild.data = line.firstChild.data.replace(/^\s*(Saved|Deleted): /, "");
    box.append(line);
    (item.el.closest(".alert") || item.el.closest("ul.messagelist") || item.el).style.display = "none";
  });
  var ok = make("button", "erp-popup-ok", "OK");
  ok.type = "button";
  ok.autofocus = true;
  box.append(ok);
  document.body.append(box);

  var timer;
  function start() { if (worst === "success" || worst === "info") timer = setTimeout(function () { box.close(); }, 4000); }
  ok.addEventListener("click", function () { box.close(); });
  box.addEventListener("click", function (e) { if (e.target === box) box.close(); });      // outside the box
  box.addEventListener("mouseenter", function () { clearTimeout(timer); });
  box.addEventListener("mouseleave", start);
  box.addEventListener("close", function () { clearTimeout(timer); box.remove(); });
  box.showModal();
  start();
})();
