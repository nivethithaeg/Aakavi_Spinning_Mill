"""Stock movements of yarn and bales, worked out live from the entries of the other pages. The Inventory page,
the dashboard, the alerts and the check of a new entry all add up these same movements.

Single yarn  in : Production entries, Conversion received, Purchase orders of "Single yarn stock"
             out: Doubling issued (by issued count), Sales
Double yarn  in : Doubling received (by received count, else the issued count), Purchase orders of "Double yarn stock"
             out: Sales
Bales        in : Purchase orders of "Material payable", Transfers in
             out: Production entries (Processing Kgs), Conversion issued, Transfers out

A sale does not say single or double: it comes off the yarn its unit has of that count. When the unit has both or
neither, a ply count such as 2/50 is double yarn and any other count single yarn. Sales of the category Wastage and old
sales without a unit are left out. Transfers of yarn move it by count; the old ones without a count are left out.
"""
import datetime
import re
from collections import namedtuple
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from conversion.models import ConversionRecord
from doubling.models import DoublingRecord
from purchase.models import PurchaseCategory, PurchaseOrder
from sales.models import SalesRecord
from spinning.models import ProductionEntry
from stock_transfer.models import Transfer, TransferCategory

from .grouping import name_key
from .models import Unit, audit, full_control, get_profile

ZERO = Decimal("0")
SINGLE, DOUBLE, BALE = "single", "double", "bale"
KINDS = {SINGLE: "Single yarn", DOUBLE: "Double yarn", BALE: "Bale"}
NO_COUNT = "No count"       # entries saved without a count
BALE_CATEGORY = "Material payable"
TRANSFERS = {"Bale stock": BALE, TransferCategory.SINGLE_YARN: SINGLE, TransferCategory.DOUBLE_YARN: DOUBLE}

# kgs and bags are signed: above 0 in, below 0 out. For bales `bags` is the number of bales.
Move = namedtuple("Move", "date unit kind count entry party ref kgs bags module url pk")


def is_ply(count):
    """2/50, 2/40s: two or more threads doubled."""
    found = re.match(r"\s*(\d+)\s*/", count or "")
    return bool(found) and int(found[1]) >= 2


def is_wastage_sale(sale):
    return "wastage" in (sale.category_id or "").casefold()


def _label(count):
    return " ".join((count or "").split()) or NO_COUNT


def _inward(o):
    """The movements of an entry, except a sale (its kind depends on the other movements)."""
    def move(kind, count, entry, party, ref, kgs, bags, module, url, unit=None):
        return Move(o.date, unit or o.unit_id, kind, _label(count) if kind != BALE else "", entry, party, ref,
                    Decimal(str(kgs or 0)), bags or 0, module, url, o.pk)

    if isinstance(o, ProductionEntry):
        found = [move(SINGLE, o.count_id, "Production", "", "", o.autoconer_kgs, o.bags, "production", "production_edit"),
                 move(BALE, "", "Used in production", "", "", -(o.processing_kgs or 0), 0, "production", "production_edit")]
    elif isinstance(o, ConversionRecord):
        found = [move(SINGLE, o.count, "Conversion received", o.name, f"DC {o.dc_no}", o.received_kgs, o.received_bags,
                      "conversion", "conversion_edit"),
                 move(BALE, "", "Issued to conversion", o.name, f"DC {o.dc_no}", -(o.issued_kgs or 0), -(o.bales or 0),
                      "conversion", "conversion_edit")]
    elif isinstance(o, DoublingRecord):
        found = [move(SINGLE, o.count, "Issued to doubling", o.name, f"DC {o.dc_no}", -(o.issued_kgs or 0), -(o.issued_bags or 0),
                      "doubling", "doubling_edit"),
                 move(DOUBLE, o.received_count or o.count, "Doubling received", o.name, f"DC {o.dc_no}", o.received_kgs,
                      o.received_bags, "doubling", "doubling_edit")]
    elif isinstance(o, PurchaseOrder):
        category = (o.category_id or "").casefold()
        kind = {PurchaseCategory.SINGLE_YARN.casefold(): SINGLE, PurchaseCategory.DOUBLE_YARN.casefold(): DOUBLE,
                BALE_CATEGORY.casefold(): BALE}.get(category)
        found = [move(kind, o.count, "Purchase", o.supplier_id, o.invoice_number, o.quantity, o.bag, "purchase",
                      "purchase_edit")] if kind else []
    elif isinstance(o, Transfer):
        kind = TRANSFERS.get(o.category_id)
        found = [move(kind, o.count, "Transfer in", "", f"from unit {_unit_no(o.from_unit_id)}", o.quantity, o.bags, "transfers",
                      "transfer_edit", o.to_unit_id),
                 move(kind, o.count, "Transfer out", "", f"to unit {_unit_no(o.to_unit_id)}", -o.quantity, -(o.bags or 0), "transfers",
                      "transfer_edit", o.from_unit_id)] if kind == BALE or (kind and o.count) else []
    else:
        found = []
    return [m for m in found if m.kgs or m.bags]


def _entries(model, units, as_of):
    qs = model.objects.order_by()
    if model is Transfer:
        qs = qs.filter(Q(from_unit__in=units) | Q(to_unit__in=units), category__in=TRANSFERS)
    else:
        qs = qs.filter(unit__in=units)
        if model is PurchaseOrder:
            yarn = Q()
            for c in PurchaseCategory.YARN:
                yarn |= Q(category__name__iexact=c)
            qs = qs.filter(yarn | Q(category=BALE_CATEGORY))
    return qs.filter(date__lte=as_of) if as_of else qs


def moves(units, as_of=None, skip=None, extra=None):
    """Every movement of the units (their codes), oldest first. `skip` leaves out one saved entry and `extra` adds one
    that is not saved yet: together they show the stock as it will be after an edit."""
    units = list(units)

    def rows(model):
        found = [o for o in _entries(model, units, as_of)
                 if not (skip is not None and type(skip) is model and skip.pk == o.pk)]
        return found + ([extra] if isinstance(extra, model) else [])

    out = [m for model in (ProductionEntry, ConversionRecord, DoublingRecord, PurchaseOrder, Transfer)
           for o in rows(model) for m in _inward(o) if m.unit in units]
    has = {(m.unit, m.kind, name_key(m.count)) for m in out if m.kgs > 0 or m.bags > 0}
    for s in rows(SalesRecord):
        if s.unit_id not in units or is_wastage_sale(s):
            continue
        count = _label(s.count)
        single, double = ((s.unit_id, kind, name_key(count)) in has for kind in (SINGLE, DOUBLE))
        kind = (DOUBLE if double else SINGLE) if single != double else DOUBLE if is_ply(count) else SINGLE
        out.append(Move(s.date, s.unit_id, kind, count, "Sale", s.name, s.invoice, -Decimal(str(s.kgs or 0)), -(s.bags or 0),
                        "sales", "sales_edit", s.pk))
    # on one day what came in is counted before what went out
    return sorted(out, key=lambda m: (m.date, m.kgs < 0, m.entry, m.pk or 0))


def balances(found):
    """{(unit, kind, count key): [count as written, kgs, bags]}"""
    out = {}
    for m in found:
        got = out.setdefault((m.unit, m.kind, name_key(m.count)), [m.count, ZERO, 0])
        got[1] += m.kgs
        got[2] += m.bags
    return out


# ------------------------------------------------------------------ checks before an entry is saved
def _kg(value):
    return f"{value:,.3f}".rstrip("0").rstrip(".")


def _unit_no(code):
    return code[1:] if code[:1] == "U" and code[1:].isdigit() else code


def _year(day):
    """The financial year (from 1 April) of a date: its first and last day."""
    first = day.year - (day.month < 4)
    return datetime.date(first, 4, 1), datetime.date(first + 1, 3, 31)


def _duplicate(rec, old, field, label, who="name", **match):
    """The same number already used in the unit in this financial year. An edit that leaves the number alone is fine."""
    number = (getattr(rec, field) or "").strip()
    if old and (getattr(old, field) or "").strip().casefold() == number.casefold() and old.unit_id == rec.unit_id \
            and _year(old.date) == _year(rec.date):
        return []
    used = type(rec).objects.filter(unit=rec.unit_id, date__range=_year(rec.date), **{f"{field}__iexact": number}, **match)
    other = used.exclude(pk=rec.pk).order_by("date").first()
    return [f"{label} {number} is already used in unit {_unit_no(rec.unit_id)} this financial year: {getattr(other, who)}, "
            f"{other.date:%d-%m-%Y}."] if other else []


def _same_invoice(rec, old=None):
    """A sales invoice number is used once in a financial year, whatever the unit."""
    number = (rec.invoice or "").strip()
    if old and (old.invoice or "").strip().casefold() == number.casefold() and _year(old.date) == _year(rec.date):
        return []
    other = SalesRecord.objects.filter(date__range=_year(rec.date), invoice__iexact=number).exclude(pk=rec.pk).order_by("date").first()
    if not other:
        return []
    where = f", unit {_unit_no(other.unit_id)}" if other.unit_id else ""
    return [f"Invoice Number {number} is already used: {other.name}, {other.date:%d-%m-%Y}{where}. Enter another number."]


def duplicates(rec, old=None):
    """The Invoice Number (Sales) or DC No. (Doubling, Conversion) already used by another entry."""
    if isinstance(rec, SalesRecord):
        return _same_invoice(rec, old)
    if isinstance(rec, (DoublingRecord, ConversionRecord)) and rec.issued_kgs:
        # a row with only received kgs may repeat the DC No. of its dispatch
        return _duplicate(rec, old, "dc_no", "DC No.", issued_kgs__gt=0)
    if isinstance(rec, PurchaseOrder):
        # a supplier's bill may have several items, a row each: only the same item and count twice is a repeat
        if old and (old.supplier_id, old.item_id, old.count) != (rec.supplier_id, rec.item_id, rec.count):
            old = None
        return _duplicate(rec, old, "invoice_number", "Invoice Number", who="supplier_id", supplier=rec.supplier_id, item=rec.item_id,
                          count=rec.count, packaging_material=rec.packaging_material)
    return []


def _units(rec):
    return {rec.from_unit_id, rec.to_unit_id} if isinstance(rec, Transfer) else {rec.unit_id}


def _short(before, after):
    """Every stock that goes below zero, or further below zero, from one state to the other."""
    found = []
    for key in sorted(set(before) | set(after)):
        count, kgs = after[key][:2] if key in after else (before[key][0], ZERO)
        had = before[key][1] if key in before else ZERO
        if kgs < 0 and kgs < had and count != NO_COUNT:
            found.append(f"Not enough stock in unit {_unit_no(key[0])}: {KINDS[key[1]]}{' ' + count if count else ''} has "
                         f"{_kg(had)} kgs and would become {_kg(kgs)} kgs.")
    return found


def _packing_short(rec, old):
    """A transfer of cones, cone covers or sacks above what the sending unit has."""
    if not isinstance(rec, Transfer) or not rec.packaging_material:
        return []
    from .inventory import stock_by_unit
    has = dict(stock_by_unit([rec.from_unit.pk], timezone.localdate())).get(rec.from_unit_id)
    if not has:
        return []
    left = has[rec.packaging_material].value
    if old and old.packaging_material == rec.packaging_material:
        left += old.quantity if old.from_unit_id == rec.from_unit_id else -old.quantity if old.to_unit_id == rec.from_unit_id else 0
        if old.from_unit_id == rec.from_unit_id and rec.quantity <= old.quantity:
            return []
    return [f"Not enough stock in unit {_unit_no(rec.from_unit_id)}: {rec.packaging_material} has {_kg(left)}, "
            f"the transfer takes {_kg(rec.quantity)}."] if rec.quantity > left else []


def after_delete(rec):
    """The stocks that go below zero when this entry is deleted. Call it before the delete."""
    units = _units(rec) - {None}
    return [t.replace("Not enough stock", "Stock below zero").replace("has", "had").replace("would become", "is now")
            for t in _short(balances(moves(units)), balances(moves(units, skip=rec)))]


def problems(rec):
    """What is wrong with an entry about to be saved (Sales, Doubling, Conversion, Purchase, Production, Transfer): a number
    used twice, or a stock that goes below zero."""
    old = type(rec).objects.filter(pk=rec.pk).first() if rec.pk else None
    found = duplicates(rec, old)
    leaves = not is_wastage_sale(rec) if isinstance(rec, SalesRecord) else isinstance(rec, DoublingRecord) and rec.issued_kgs
    if leaves and not (rec.count or "").strip() and not (old and not (old.count or "").strip()):
        return found + ["Choose the count. Without it the kgs cannot be taken off the right stock."]
    units = (_units(rec) | (_units(old) if old else set())) - {None}
    return found + _short(balances(moves(units)), balances(moves(units, skip=old, extra=rec))) + _packing_short(rec, old)


def may_override(user):
    return full_control(user) or get_profile(user).allow_negative_stock


def allowed(request, form):
    """Called with a valid form. Problems stop the save, unless the administrator (or a user with "allow negative
    stock") gives a reason; saved() then writes the reason into the Activity log. A sales invoice number used twice is
    never saved, by anyone."""
    form.override_note, form.repeated = "", ""
    if isinstance(form.instance, SalesRecord):
        # one sale is checked at a time, or a double click on Save would pass the check twice
        list(Unit.objects.select_for_update(no_key=True).order_by("pk").values_list("pk", flat=True))
    found = problems(form.instance)
    if isinstance(form.instance, SalesRecord):
        rec = form.instance
        repeated = duplicates(rec, SalesRecord.objects.filter(pk=rec.pk).first() if rec.pk else None)
        if repeated:
            form.repeated = repeated[0]         # shown in an alert box too (sales/form.html)
            form.add_error("invoice", form.repeated)
            return False
    if not found:
        return True
    reason = " ".join(request.POST.get("override_reason", "").split())
    if may_override(request.user) and reason:
        form.override_note = f"{reason} ({' '.join(found)})"
        return True
    for text in found:
        form.add_error(None, text)
    form.ask_override = may_override(request.user)
    if not form.ask_override:
        form.add_error(None, "Correct the entry, or ask the administrator to save it.")
    return False


def saved(request, form, rec):
    if form.override_note:
        audit(request.user, "OVERRIDE", rec, note=form.override_note)


def shortages(units, as_of=None):
    """[(unit, kind, count, kgs, bags)] below zero."""
    return [(unit, kind, count, kgs, bags) for (unit, kind, _), (count, kgs, bags)
            in sorted(balances(moves(units, as_of or timezone.localdate())).items()) if kgs < 0 or bags < 0]
