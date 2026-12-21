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

// The same pop-up from script. ERPPopup.confirm(title, text) gives a promise of true / false (OK / Cancel);
// ERPPopup.ask(title, text, fields, okLabel) shows boxes to fill and gives their values ({name: value}) or null;
// ERPPopup.show(kind, title, text) shows a message ("success" closes by itself, like the page messages).
window.ERPPopup = (function () {
  var ICONS = { success: "✓", warning: "!", error: "✕", info: "i" }, seq = 0;
  function make(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  }
  function open(kind, title, text, buttons, fields) {
    return new Promise(function (resolve) {
      var id = "erpPopupTitle" + (++seq), box = make("dialog", "erp-popup " + kind), result = null, timer, inputs = [];
      box.setAttribute("aria-labelledby", id);
      var icon = make("div", "erp-popup-icon", ICONS[kind]);
      icon.setAttribute("aria-hidden", "true");
      var h = make("h2", "erp-popup-title", title);
      h.id = id;
      box.append(icon, h);
      if (text) box.append(make("p", "erp-popup-text" + (kind === "error" ? " strong" : ""), text));
      var form = make("form", "erp-popup-form");
      form.method = "dialog";
      (fields || []).forEach(function (f) {
        var fid = id + "_" + f.name, label = make("label", "erp-popup-label", f.label);
        label.htmlFor = fid;
        var input = make(f.multiline ? "textarea" : "input", "erp-popup-input");
        input.id = fid;
        input.name = f.name;
        input.required = true;
        input.value = f.value || "";
        if (f.maxlength) input.maxLength = f.maxlength;
        if (f.multiline) input.rows = 3;
        if (f.placeholder) input.placeholder = f.placeholder;
        inputs.push(input);
        form.append(label, input);
      });
      var error = make("p", "erp-popup-error");
      error.setAttribute("role", "alert");
      var row = make("div", "erp-popup-actions");
      buttons.forEach(function (b) {
        var btn = make("button", b.cls, b.label);
        btn.type = b.value ? "submit" : "button";
        if (!b.value) btn.addEventListener("click", function () { box.close(); });
        row.append(btn);
      });
      form.append(error, row);
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var empty = inputs.filter(function (i) { return !i.value.trim(); })[0];
        if (empty) { error.textContent = "Fill in " + empty.previousSibling.textContent.toLowerCase() + "."; empty.focus(); return; }
        result = {};
        inputs.forEach(function (i) { result[i.name] = i.value.trim(); });
        box.close();
      });
      box.append(form);
      document.body.append(box);
      box.addEventListener("click", function (e) { if (e.target === box) box.close(); });
      box.addEventListener("close", function () { clearTimeout(timer); box.remove(); resolve(result); });
      box.showModal();
      (inputs[0] || row.querySelector("button")).focus();
      if (kind === "success") timer = setTimeout(function () { box.close(); }, 4000);
    });
  }
  return {
    ask: function (title, text, fields, okLabel, danger) {
      return open("warning", title, text, [
        { label: "Cancel", cls: "erp-popup-cancel", value: false },
        { label: okLabel || "OK", cls: "erp-popup-ok" + (danger ? " danger" : ""), value: true }], fields);
    },
    confirm: function (title, text, okLabel) {
      return this.ask(title, text, [], okLabel || "Delete", true).then(function (r) { return !!r; });
    },
    show: function (kind, title, text) {
      return open(kind, title, text, [{ label: "OK", cls: "erp-popup-ok", value: true }]);
    }
  };
})();
