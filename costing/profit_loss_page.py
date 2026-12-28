"""The pages of costing.profit_loss, for the administrator only: the Profit & Loss of a month, and its typed figures."""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.cached import cached
from core.exports import export
from core.models import Config, has_perm
from core.views import need
from doubling.views import unit_no

from spinning.models import YarnCount

from .models import ProfitLossEntry, ProfitLossLock
from .profit_loss import (CONVERSION_PACKING, EXPENSES, INCOME, LIST_PRICE, PACKING_RATE, SECTIONS, STANDARD, STOCK, TRANSPORT, WASTE_SALE,
                          conversion_count, eb_key, figures, month_end, month_of, next_month, norm_key, pack, parse_month, post_differences,
                          standing, unpack)
from .views import my_units

CENT = Decimal("0.01")
LIMIT = Decimal("1e12")


def _get(request, module_level="view"):
    need(request, "profit_loss", module_level)
    today = timezone.localdate()
    units = tuple(my_units(request).values_list("code", flat=True))
    return today, units, parse_month(request.POST.get("month") or request.GET.get("month"), today)


def _figures(month, today, units, provisional=False):
    lock = ProfitLossLock.objects.filter(month=month).first()
    if lock:
        return unpack(lock.locked_figures)
    return cached("profit_loss", (month, units, provisional), lambda: figures(month, today, units, provisional))


def _rows(f):
    """The page as rows for Excel, PDF and CSV."""
    def r(v):
        return "" if v is None else round(v, 2)
    whole, out = f["whole"], []
    for side, name in (("expenses", "Expenses"), ("income", "Income")):
        for s in whole[side]:
            out += [[name, s["title"], x["head"], r(x["kgs"]), r(x["rate"]), r(x["amount"]), r(x["per_kg"])] for x in s["lines"] if x["amount"] is not None]
            out.append([name, s["title"], "Total", r(s["kgs"]), "", r(s["total"]), ""])
    label = "Profit / loss" if whole["with_stock"] else "Profit / loss before stock"
    out.append(["Whole mill", label, "", r(whole["kgs"]), "", r(whole["profit"]), r(whole["per_kg"])])
    for u in f["units"] + f["conversions"]:
        out.append([u["name"], "Value of production" if u["own"] else "Sales + waste sale", "", r(u["kgs"]), "", r(u["value"]), ""])
        out += [[u["name"], "Cost", x["head"], "", "", r(x["amount"]), r(x["per_kg"])] for x in u["lines"] if x["amount"] is not None]
        if not u["own"]:
            out += [[u["name"], "Count", c["name"], r(c["received"]), r(c["price"]), r(c["profit"]), r(c["profit_per_kg"])] for c in u["counts"]]
            out += [[u["name"], f"{side.capitalize()} stock", x["head"], r(x[side]["kgs"]), r(x[side]["rate"]), r(x[side]["amount"]), ""]
                    for side in ("opening", "closing") for x in u["stock"] if x[side]["kgs"] or x[side]["amount"]]
            out.append([u["name"], "Closing stock less opening stock", "", "", "", r(u["stock_change"]), ""])
        out.append([u["name"], "Profit / loss", f"not known: {', '.join(u['missing'])}" if u["missing"] else "", "", "", r(u["profit"]), r(u["per_kg"])])
    for u in f["units"]:
        out += [[u["name"], "Count", c["name"], r(c["kgs"]), r(c["price"]), r(c["profit"]), r(c["per"]["profit"])] for c in u["counts"]]
    return out


def profit_loss(request):
    today, units, month = _get(request)
    lock = ProfitLossLock.objects.filter(month=month).first()
    provisional = request.GET.get("power") == "provisional" and not lock
    f = _figures(month, today, units, provisional)
    if request.GET.get("export"):
        return export(request.GET["export"], "Profit and Loss", ["View", "Section", "Particulars", "Kgs", "Rate", "Amount Rs", "Rs/kg"], _rows(f),
                      subtitle=f"{f['first']:%d-%m-%Y} to {f['last']:%d-%m-%Y}")
    cards = f["units"] + f["conversions"]
    chosen = request.GET.get("unit")
    if chosen not in [c["id"] for c in cards]:
        chosen = next((c["id"] for c in cards if c["kgs"]), cards[0]["id"] if cards else "")

    def n(v):
        return None if v is None else float(v)
    tries = {
        "units": {u["id"]: {"units": n(u["power"]["units"]), "provisional": n(u["power"]["provisional"]), "power": n(u["power"]["amount"]), "shared": n(u["shared"]),
                            "counts": [{"kgs": n(c["kgs"]), "share": n(c["share"]) / 100, "cost": n(c["cost"]), "value": n(c["value"]), "known": c["profit"] is not None}
                                       for c in u["counts"]]} for u in f["units"]},
        "conversions": {u["id"]: {"packing": n(u["packing_rate"]), "counts": [{"charge": n(c["charge_rate"]) or 0, "doubling": n(c["doubling_rate"])} for c in u["counts"]]}
                        for u in f["conversions"]}}
    return render(request, "costing/profit_loss.html", {
        "lock": lock, "can_lock": month < month_of(today), "tries": tries,
        "title": "Profit & Loss", "f": f, "w": f["whole"], "cards": cards, "chosen": chosen, "month": month, "running": f["last"] < month_end(month),
        "before": month_of(month.replace(day=1) - timedelta(days=1)), "after": next_month(month) if month < month_of(today) else None,
        "this_month": month_of(today), "provisional": provisional, "can_edit": has_perm(request.user, "profit_loss", "edit"),
        "billed": any(u["power"]["billed"] for u in f["units"]),
        "sides": [("Expenses", f["whole"]["expenses"], f["whole"]["spent"], "opening"), ("Income", f["whole"]["income"], f["whole"]["earned"], "closing")]})


# ---------------------------------------------------------------- the typed figures
ALL, AMOUNT = ("kgs", "rate", "amount"), ("amount",)
BOXES = {"production": ("kgs",), "target": ("kgs",), "bill": ("kgs", "amount"), "opening": ALL, "closing": ALL, "purchase": ALL, "sales": ALL, "eb": ALL,
         "conv_open": ALL, "conv_close": ALL, "conv_other": ALL}       # the other sections: only an amount


def _boxes(section, head=""):
    if section == "conv_other":
        return {PACKING_RATE: ("rate",), LIST_PRICE: ("rate",), TRANSPORT: AMOUNT}.get(head.split(" – ")[0], ALL)
    return BOXES.get(section, AMOUNT)


def _groups(month, units, f, locked=False):
    """[{section, party, title, note, rows: [(head, label, saved entry, what the ERP has)], add}]"""
    saved = {}
    for e in ProfitLossEntry.objects.filter(month=month):
        saved.setdefault((e.section, e.party.casefold()), {})[e.head] = e
    # a line added last month is offered again
    used = {}
    for e in ProfitLossEntry.objects.filter(month=month_of(month - timedelta(days=1)), section__in=[k for k in SECTIONS if k not in ("opening", "closing")]):
        used.setdefault(e.section, []).append(e.head)
    found = {(s["key"], x["head"]): x for s in f["whole"]["expenses"] + f["whole"]["income"] for x in s["lines"] if x["source"] != "typed"}
    power = {u["id"]: u["power"] for u in f["units"]}

    def group(section, title, heads, note="", party="", labels=None, hints=None, add=True):
        typed = saved.get((section, party.casefold()), {})
        rows = []
        for h in dict.fromkeys([*heads, *used.get(section, ()), *typed]):
            e, hint = typed.get(h), (hints or {}).get(h) or found.get((section, h)) or {}
            value = {} if e is None else {"kgs": e.kgs, "rate": e.rate, "amount": e.amount}
            if e and None not in value.values() and (e.kgs * e.rate).quantize(CENT, ROUND_HALF_UP) == e.amount:
                value["amount"] = None      # it follows from kgs x rate, also after one of them is changed
            rows.append({"head": h, "label": (labels or {}).get(h, h), "boxes": [
                (b, "" if value.get(b) is None else f"{value[b].normalize():f}", hint.get(b)) for b in _boxes(section, h)]})
        columns = [b for b in ALL if any(b == x[0] for r in rows for x in r["boxes"])]
        for r in rows:
            have = {b: (v, h) for b, v, h in r["boxes"]}
            r["cells"] = [(b, *have.get(b, (None, None))) for b in columns]
        return {"section": section, "party": party, "title": title, "note": note, "rows": rows, "columns": columns, "add": add}

    names = {u: f"Unit {unit_no(u)}" for u in units}
    out = [
        group("bill", "EB bill", units, "Until the bill is entered, power is EB units × the power rate.", labels=names, add=False,
              hints={u: {"kgs": power[u]["units"], "amount": power[u]["provisional"]} for u in units}),
    ]
    if locked:
        out[0]["note"] = "The month is locked. A bill entered now goes into the running month as a difference."
        out[0]["no"] = 0
        return out
    out += [
        group("opening", "Opening stock", STOCK, "Leave empty to use last month's closing stock."),
        group("closing", "Closing stock", STOCK),
    ]
    out += [group(key, title, heads) for key, (title, heads) in {**EXPENSES, **INCOME}.items() if key not in ("opening", "closing", "purchase", "sales")]
    out += [group("purchase", *EXPENSES["purchase"], "Only for a month whose purchase orders are not in the ERP.", add=False),
            group("sales", *INCOME["sales"], "Only for a month whose sales are not in the ERP.", add=False),
            group("production", "Production", units, "Only for a month whose production entries are not in the ERP.", labels=names, add=False,
                  hints={u["id"]: {"kgs": u["kgs"] or None} for u in f["units"]})]
    out += [group("target", f"{names[u['id']]}: target production", [c["name"] for c in u["counts"]], "Target kgs of the month, by count.", u["id"])
            for u in f["units"]]
    for c in f["conversions"]:
        def auto(side):
            return {x["head"]: {"kgs": x[side]["auto_kgs"], "rate": x[side]["auto_rate"]} for x in c["stock"]}
        labels, lost = [conversion_count(n) for n in c["numbers"]], {x["name"]: x["lost"] for x in c["counts"]}
        heads = [x["head"] for x in c["stock"]]
        out += [group("conv_open", f"{c['name']}: opening stock", heads, "Worked out from the entries, at cost. Type only what is different.", c["name"], hints=auto("opening")),
                group("conv_close", f"{c['name']}: closing stock", heads, "Worked out from the entries, at cost (not the selling price). Type only what is different.",
                      c["name"], hints=auto("closing")),
                group("conv_other", f"{c['name']}: other figures", [f"{h} – {x}" for x in labels for h in (TRANSPORT, WASTE_SALE, LIST_PRICE)] + [PACKING_RATE],
                      "Transportation is a total amount. The waste sale kgs are the wastage, unless typed.", c["name"], add=False,
                      hints={PACKING_RATE: {"rate": CONVERSION_PACKING}, **{f"{WASTE_SALE} – {x}": {"kgs": lost.get(x) or None} for x in labels}})]
    for i, g in enumerate(out):
        g["no"] = i
    return out


def _number(text, label, errors, places):
    text = (text or "").strip().replace(",", "")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal("-1")
    if not value.is_finite() or not 0 <= value < LIMIT:
        errors.append(f"{label}: enter a number, 0 or more.")
        return None
    return value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def _save(request, month, parties, units, locked=False):
    """Saves the posted rows; an emptied row is removed. Returns the errors, and then nothing is saved."""
    data, errors, rows = request.POST, [], {}
    known = {"bill"} if locked else {*SECTIONS, "bill", "production", "target", "conv_open", "conv_close", "conv_other"}
    for no in data.getlist("row"):
        section, party = data.get(f"section_{no}", ""), data.get(f"party_{no}", "")
        head = " ".join(data.get(f"head_{no}", "").split())
        if section not in known or party not in (parties if section.startswith("conv_") else units if section == "target" else ("",)):
            continue
        label = f"{party + ', ' if party else ''}{head or 'New line'}"
        kgs, rate, amount = (_number(data.get(f"{b}_{no}"), label, errors, p) for b, p in (("kgs", 3), ("rate", 4), ("amount", 2)))
        if (kgs, rate, amount) == (None, None, None):
            if head:
                rows.setdefault((section, party, head), None)
            continue
        if not head or len(head) > 120:
            errors.append("Type a name (up to 120 letters) for every new line that has a figure.")
            continue
        if amount is None and kgs is not None and rate is not None:
            amount = (kgs * rate).quantize(CENT, ROUND_HALF_UP)
        if amount is None and section not in ("production", "target") and not section.startswith("conv_"):
            errors.append(f"{label}: enter the amount" + (", or both kgs and rate." if len(_boxes(section, head)) == 3 else "."))
            continue
        if rows.get((section, party, head)) is not None:
            errors.append(f"{label}: entered twice in {SECTIONS.get(section, (section,))[0]}.")
            continue
        rows[section, party, head] = {"kgs": kgs, "rate": rate, "amount": amount}
    if errors:
        return list(dict.fromkeys(errors))
    old = {(e.section, e.party, e.head): e for e in ProfitLossEntry.objects.filter(month=month)}
    with transaction.atomic():
        for key, values in rows.items():
            e = old.get(key)
            if values is None:
                if e:
                    e.delete()
            elif e is None:
                ProfitLossEntry.objects.create(month=month, section=key[0], party=key[1], head=key[2], **values)
            elif {k: getattr(e, k) for k in values} != values:
                for k, v in values.items():
                    setattr(e, k, v)
                e.save()
    return []


# ---------------------------------------------------------------- figures of every month
def _standing(units):
    """[(name of the box, label, value, used when empty)]"""
    now, saved = standing(), dict(Config.objects.values_list("key", "value"))
    rows = [(key, label, saved.get(key, ""), default) for key, label, default in STANDARD.values()]
    rows += [(eb_key(u), f"EB service number, unit {unit_no(u)}", now["service"].get(u, ""), None) for u in units]
    return rows + [(norm_key(pk), f"Standard units/kg of {name}", saved.get(norm_key(pk), ""), None) for pk, name in YarnCount.objects.values_list("pk", "name")]


def _save_standing(request, units):
    errors, values = [], []
    for key, label, old, _ in _standing(units):
        if key not in request.POST:
            continue
        text = " ".join(request.POST[key].split())
        if key.startswith("eb_service_"):
            text = text[:30]
        else:
            value = _number(text, label, errors, 4)
            text = "" if value is None else f"{value.normalize():f}"
        if text != old:
            values.append((key, text, label))
    if not errors:
        for key, text, label in values:
            Config.objects.update_or_create(key=key, defaults={"value": text, "description": label[:250]})
    return errors


def profit_loss_entry(request):
    today, units, month = _get(request, "edit")
    lock = ProfitLossLock.objects.filter(month=month).first()
    f = _figures(month, today, units)
    back = f"{reverse('profit_loss')}?month={month:%Y-%m}"
    errors = []
    if request.method == "POST":
        with transaction.atomic():
            errors = _save(request, month, {c["name"] for c in f["conversions"]}, units, bool(lock))
            if not errors and not lock:
                errors = _save_standing(request, units)
            if errors:
                transaction.set_rollback(True)
            elif lock:
                post_differences(month, lock, today)
        if not errors:
            messages.success(request, f"Saved: Profit & Loss figures of {month:%B %Y}.")
            return redirect(back)
    groups = _groups(month, units, f, bool(lock))
    number, posted = 0, request.POST
    for g in groups:
        for r in g["rows"]:
            r["no"], number = number, number + 1
            if errors:      # what was typed stays on the page
                r["cells"] = [(b, posted.get(f"{b}_{r['no']}", v) if v is not None else None, h) for b, v, h in r["cells"]]
    # new lines typed before an error: their numbers start with n
    extra = [{"section": posted.get(f"section_{no}", ""), "party": posted.get(f"party_{no}", ""), "head": posted.get(f"head_{no}", ""),
              "values": {b: posted.get(f"{b}_{no}", "") for b in ALL}} for no in posted.getlist("row") if no.startswith("n")] if errors else []
    return render(request, "costing/profit_loss_entry.html", {
        "title": f"Profit & Loss figures · {month:%B %Y}", "month": month, "back": back, "errors": errors, "groups": groups, "extra": extra, "lock": lock,
        "standing": [] if lock else [(k, label, posted.get(k, v) if errors else v, d) for k, label, v, d in _standing(units)],
        "labels": {"kgs": "Kgs / units", "rate": "Rate", "amount": "Amount Rs"}})


@require_POST
def profit_loss_lock(request):
    """Locks a finished month as it is now, or opens it again."""
    today, units, month = _get(request, "approve")
    lock, name = ProfitLossLock.objects.filter(month=month).first(), f"{month:%B %Y}"
    if request.POST.get("action") == "unlock":
        if ProfitLossLock.objects.filter(month__gt=month).exists():
            messages.error(request, f"{name} stays locked: open the later locked months first, their opening stock comes from it.")
        elif lock:
            with transaction.atomic():
                lock.delete()
                for e in ProfitLossEntry.objects.filter(section="adjust", head__endswith=f", {month:%m-%Y}"):
                    e.delete()          # the bill counts in its own month again
            messages.success(request, f"{name} is open again.")
    elif month >= month_of(today):
        messages.error(request, "Only a finished month can be locked.")
    elif not lock:
        ProfitLossLock.objects.create(month=month, locked_figures=pack(figures(month, today, units)))
        messages.success(request, f"{name} is locked. Its figures do not change any more; an EB bill entered later goes into the running month as a difference.")
    return redirect(f"{reverse('profit_loss')}?month={month:%Y-%m}")
