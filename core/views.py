from decimal import Decimal

from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import models, transaction
from django.db.models import Q
from django.forms import inlineformset_factory
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import workflow
from .exports import export
from .grouping import by_name, grouped_page, name_key, only_name
from .forms import LineFormSet, formfield_callback, line_formset, model_form, prepare, style
from . import roles
from .models import Attachment, AuditLog, DocStatus, Unit, audit, full_control, get_profile, has_perm, user_unit_ids
from .registry import DOCS, RECORDS, attr, build


# ------------------------------------------------------------------ helpers
def scope_ids(request):
    ids = user_unit_ids(request.user)
    sel = request.session.get("unit")
    if sel and sel in ids:
        return [sel]
    return ids


def need(request, module, level="view"):
    if not has_perm(request.user, module, level):
        raise PermissionDenied(f"You do not have {level} access to {module}.")


def history(obj):
    """The audit rows of this record only. A number can be used again (after the data was moved to another database, say),
    so what was logged before the record was added belongs to an older, deleted one."""
    rows = AuditLog.objects.filter(model=obj._meta.label, object_id=str(obj.pk))
    added = rows.filter(action="CREATE").order_by("-timestamp").values_list("timestamp", flat=True).first()
    return (rows.filter(timestamp__gte=added) if added else rows).select_related("user")[:100]


def _clean_name(text):
    return " ".join((text or "").split())


def _option_check(request):
    """Rename / delete of a dropdown value: owner or admin, with a reason. Returns an error response or None."""
    if not full_control(request.user):
        return JsonResponse({"error": "Only the owner or administrator can change or delete this."}, status=403)
    if not request.POST.get("change_reason", "").strip():
        return JsonResponse({"error": "Enter the reason."}, status=400)
    return None


def delete_option(request, model, field="name"):
    """Delete beside a dropdown. A value no entry uses is deleted; one that saved entries use is hidden from the
    dropdown (models with `active` are switched off), so the old entries keep it. Owner / admin only, with a reason."""
    from .models import HiddenOption
    error = _option_check(request)
    if error:
        return error
    value = request.POST.get("value", "")
    obj = model.objects.filter(**{field: value}).first()
    if obj is None:
        return JsonResponse({"error": "This one cannot be deleted here."}, status=404)
    label = str(obj)
    try:
        with transaction.atomic():
            obj.delete()
        return JsonResponse({"deleted": value, "hidden": False, "name": label})
    except models.ProtectedError:
        pass
    reason = request.POST["change_reason"].strip()
    if any(f.name == "active" for f in model._meta.fields):
        obj.active = False
        obj.save()
    else:
        HiddenOption.objects.update_or_create(model=model._meta.label, value=getattr(obj, field) if field != "pk" else obj.pk,
                                              defaults={"reason": reason, "hidden_by": request.user, "hidden_at": timezone.now()})
        audit(request.user, "HIDE", obj, note=reason)
    return JsonResponse({"deleted": value, "hidden": True, "name": label})


def rename_option(request, model, field="name"):
    """Edit beside a dropdown: renames the chosen value. Entries that store the name are changed with it."""
    from .models import HiddenOption
    error = _option_check(request)
    if error:
        return error
    obj = model.objects.filter(**{field: request.POST.get("value", "")}).first()
    if obj is None:
        return JsonResponse({"error": "This one cannot be changed here."}, status=404)
    new = _clean_name(request.POST.get("new_name"))
    limit = model._meta.get_field("name").max_length
    if not new or len(new) > limit:
        return JsonResponse({"error": f"Enter the new name (up to {limit} characters)."}, status=400)
    if model.objects.filter(name__iexact=new).exclude(pk=obj.pk).exists():
        return JsonResponse({"error": f"\"{new}\" is already in the list."}, status=400)
    old = obj.name
    with transaction.atomic():
        obj.name = new
        obj.save()
        if field == "name":       # entries keep the name itself (to_field="name"): change them too
            for rel in model._meta.get_fields(include_hidden=True):
                if rel.one_to_many and rel.auto_created and rel.field.target_field.name == "name":
                    rel.related_model._base_manager.filter(**{rel.field.attname: old}).update(**{rel.field.attname: new})
            HiddenOption.objects.filter(model=model._meta.label, value=old).update(value=new)
    value = obj.pk if field == "pk" else obj.name
    return JsonResponse({"id": value, "old": request.POST.get("value"), "name": str(obj)})


def add_option(request, model):
    """"+ Add" beside a dropdown: creates the name, or returns the matching one if it already exists (shown again if
    it was hidden). With delete=1 / rename=1 in the POST it deletes / renames the chosen value instead."""
    from .models import HiddenOption
    if request.POST.get("delete"):
        return delete_option(request, model)
    if request.POST.get("rename"):
        return rename_option(request, model)
    name = _clean_name(request.POST.get("name", ""))
    if not name or len(name) > 60:
        return JsonResponse({"error": "Enter a name (up to 60 characters)."}, status=400)
    obj = model.objects.filter(name__iexact=name).first() or model.objects.create(name=name)
    HiddenOption.objects.filter(model=model._meta.label, value=obj.name).delete()
    return JsonResponse({"id": obj.name, "name": obj.name})


def get_dt(key):
    build()
    if key not in DOCS:
        raise Http404("Unknown document type")
    return DOCS[key]


def get_rt(key):
    build()
    if key not in RECORDS:
        raise Http404("Unknown record type")
    return RECORDS[key]


def _fmt(v):
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if v is None:
        return ""
    return v


def apply_filters(request, qs, model, filters, search, date_field, skip=()):
    """`skip`: filters left out, whatever the page asks for (the counts beside a filter are worked out without it)."""
    g = request.GET
    widgets = []
    for name in filters:
        try:
            f = model._meta.get_field(name)
        except Exception:
            continue
        val = "" if name in skip else g.get(name, "")
        if f.choices:
            opts = [(str(k), v) for k, v in f.choices]
        elif isinstance(f, models.BooleanField):
            opts = [("1", "Yes"), ("0", "No")]
        elif isinstance(f, models.ForeignKey):
            rq = f.related_model.objects.all()
            if hasattr(f.related_model, "active"):
                rq = rq.filter(active=True)
            lc = f.get_limit_choices_to()
            if lc:
                rq = rq.filter(**lc) if isinstance(lc, dict) else rq.filter(lc)
            opts = [(str(o.pk), str(o)) for o in rq[:500]]
        else:
            continue
        if val != "":
            if isinstance(f, models.BooleanField):
                qs = qs.filter(**{name: val == "1"})
            else:
                qs = qs.filter(**{name: val})
        widgets.append({"name": name, "label": f.verbose_name.capitalize(), "options": opts, "value": val})
    if g.get("status") and hasattr(model, "DOC_KEY"):
        qs = qs.filter(status=g["status"])
    if date_field:
        if g.get("date_from"):
            qs = qs.filter(**{f"{date_field}__gte": g["date_from"]})
        if g.get("date_to"):
            qs = qs.filter(**{f"{date_field}__lte": g["date_to"]})
    q = g.get("q", "").strip()
    if q and search:
        cond = Q()
        for s in search:
            cond |= Q(**{f"{s}__icontains": q})
        qs = qs.filter(cond)
    return qs, widgets


def _amount_totals(request, qs, model, columns):
    """Owner and Admin see a total under each amount column: the sum of every entry the filters keep, not one page."""
    user = request.user
    if not (user.is_superuser or get_profile(user).role in (roles.OWNER, roles.ADMIN)):
        return None
    totals, any_total = [], False
    for label, field in columns:
        is_amount = isinstance(field, str) and "amount" in label.lower()
        if is_amount:
            try:
                is_amount = isinstance(model._meta.get_field(field), models.DecimalField)
            except Exception:
                is_amount = False
        if is_amount:
            totals.append(sum((getattr(o, field) or 0 for o in qs), Decimal(0)) if isinstance(qs, list)
                          else qs.aggregate(s=models.Sum(field))["s"] or Decimal(0))
            any_total = True
        else:
            totals.append(None)
    return totals if any_total else None


def _export_or_none(request, title, cols, objs):
    fmt = request.GET.get("export")
    if fmt:
        rows = [[_fmt(attr(o, c[1]) if isinstance(c[1], str) else c[1](o)) for c in cols] for o in objs]
        return export(fmt, title, [c[0] for c in cols], rows)
    return None


def _expense_cards(request, qs, with_amounts):
    """Daily expenses: a card and a quick filter for all vouchers and for each payment status. `qs`: the vouchers the
    other filters keep. Amounts are for those who see the total of the list."""
    names = dict(qs.model.PAY_STATUS_CHOICES)
    vouchers = [dict(status=st, amount=a, mode=mode, party=payee, unit=unit) for st, a, mode, payee, unit in
                qs.order_by("unit__code", "payee").values_list("payment_status", "amount", "payment_mode", "payee", "unit__code")]
    modes, chosen, link = dict(qs.model.MODE_CHOICES), request.GET.get("payment_status", ""), request.GET.copy()
    for k in ("page", "payment_status", "export"):
        link.pop(k, None)

    def listed(values, most=3):
        values = list(dict.fromkeys(values))
        if len(values) > most:
            return ", ".join(values[:most]) + f" +{len(values) - most} more"
        return " & ".join([", ".join(values[:-1]), values[-1]] if len(values) > 1 else values)

    cards = []
    for key, label, tone, icon in (("", "Total vouchers", "indigo", "bi-receipt"), ("PAID", names["PAID"], "teal", "bi-check-circle"),
                                   ("CHEQUE", names["CHEQUE"], "amber", "bi-cash-stack"), ("UNPAID", names["UNPAID"], "red", "bi-clipboard-x")):
        found = [v for v in vouchers if not key or v["status"] == key]
        n = len(found)
        sub = f"{n} {'entry' if n == 1 else 'entries'}"
        if found:
            sub += {"": " across " + listed([v["unit"] for v in found]), "PAID": " via " + listed([modes[v["mode"]] for v in found]),
                    "CHEQUE": " by cheque, yet to clear",
                    "UNPAID": f" to pay ({listed([' '.join(v['party'].split()) for v in found], 2)})"}[key]
        query = link.copy()
        if key:
            query["payment_status"] = key
        cards.append(dict(label=label, chip=label if key else "All", tone=tone, icon=icon, count=n, sub=sub, on=key == chosen,
                          link=query.urlencode(), amount=sum(v["amount"] for v in found) if with_amounts else None))
    shown = [v for v in vouchers if not chosen or v["status"] == chosen]
    return {"cards": cards, "parties": len({name_key(v["party"]) for v in shown}), "with_amounts": with_amounts}


# ------------------------------------------------------------------ unit selector
@require_POST
def set_unit(request):
    v = request.POST.get("unit")
    request.session["unit"] = int(v) if v and v.isdigit() else None
    return HttpResponseRedirect(request.POST.get("next") or "/")


# ------------------------------------------------------------------ documents
def doc_list(request, key):
    dt = get_dt(key)
    need(request, dt.module)
    qs = dt.model.objects.filter(dt.model.unit_scope_q(scope_ids(request))).select_related("unit", *dt.related)
    qs, widgets = apply_filters(request, qs, dt.model, dt.filters, dt.search, "date")
    one = bool(dt.group_by and request.GET.get("name"))
    qs = by_name(only_name(qs, dt.group_by[1], request), dt.group_by[1], oldest_first=one) if dt.group_by \
        else qs.order_by("-date", "-id")
    resp = _export_or_none(request, dt.plural, dt.columns, qs[:20000])
    if resp:
        return resp
    # grouped by a name: S.No and the name come first (shown once a name), the other columns follow
    columns = [c for c in dt.columns if not dt.group_by or c[0] != dt.group_by[0]]
    page = grouped_page(qs, dt.group_by[1], request.GET.get("page"), oldest_first=one) if dt.group_by else \
        Paginator(qs, 50).get_page(request.GET.get("page"))
    rows = [(o, [_fmt(attr(o, c[1]) if isinstance(c[1], str) else c[1](o)) for c in columns],
             workflow.can_edit(request.user, o), workflow.can_delete(request.user, o)) for o in page]
    for o in page if dt.group_by else ():
        o.group_name = getattr(o, dt.group_by[1])
    totals, extra = _amount_totals(request, qs, dt.model, columns), {}
    if key == "expense":
        every, _ = apply_filters(request, dt.model.objects.filter(dt.model.unit_scope_q(scope_ids(request))), dt.model, dt.filters,
                                 dt.search, "date", skip=("payment_status",))
        options, partial = request.name_options, getattr(request, "name_partial", False)
        extra = _expense_cards(request, only_name(every, "payee", request), totals is not None)
        extra["total"] = next((t for t in totals or () if t is not None), None)
        request.name_options, request.name_partial = options, partial
    return render(request, "expenses/expense_list.html" if key == "expense" else "core/list.html", {
        "dt": dt, "title": dt.plural, "columns": [c[0] for c in columns],
        "colspan": len(columns) + (2 if dt.group_by else 0) + (1 if full_control(request.user) else 0), "rows": rows, "page": page,
        "group_label": dt.group_by[0] if dt.group_by else "", "totals": totals,
        "bill_col": next((i for i, c in enumerate(columns) if c[0] == "Bill"), -1),
        "filters": widgets, "statuses": DocStatus.choices, "is_doc": True, "row_actions": full_control(request.user),
        "can_create": has_perm(request.user, dt.module, "edit"),
        "create_url": reverse("doc_create", args=[key]), **extra,
    })


def _line_fs_class(dt, extra):
    return line_formset(dt.model, dt.line_model, dt.line_fields, extra=extra)


def _names(dt, form):
    """Daily expenses: the party name is chosen from the one name list of every page."""
    if dt.key == "expense" and "payee" in form.fields:
        from .names import name_dropdown
        name_dropdown(form, "payee")
    return form


def doc_form(request, key, pk=None):
    dt = get_dt(key)
    need(request, dt.module, "edit")
    obj = None
    if pk:
        obj = get_object_or_404(dt.model, pk=pk)
        workflow._check_unit(obj, request.user)
        if not workflow.can_edit(request.user, obj):
            messages.error(request, "Only draft documents can be edited. Reverse it and use 'Copy for correction'.")
            return redirect(obj.get_absolute_url())
        if not obj.is_editable:
            try:
                obj.before_correct()
            except ValidationError as e:
                messages.error(request, " ".join(e.messages))
                return redirect(obj.get_absolute_url())
    correcting = bool(obj and not obj.is_editable)   # owner / admin editing a submitted or posted document
    Form = model_form(dt.model, dt.fields, request.user)
    lines_initial = []
    if request.method == "POST":
        form = _names(dt, prepare(Form(request.POST, request.FILES, instance=obj), request.user))
        fs = None
        if dt.line_fields:
            fs = _line_fs_class(dt, 0)(request.POST, instance=form.instance, prefix="lines")
            for f in fs.forms:
                prepare(f, request.user)
        if form.is_valid() and (fs is None or fs.is_valid()):
            with transaction.atomic():
                o = form.save(commit=False)
                if o.unit_id not in user_unit_ids(request.user):
                    raise PermissionDenied("No access to this unit.")
                if not o.pk:
                    o.created_by = request.user
                o.modified_by = request.user
                if getattr(o, "paid_on", None) and o.payment_status != "PAID":
                    o.paid_on = None
                o.save()
                if fs is not None:
                    fs.instance = o
                    fs.save()
            if correcting:
                messages.success(request, f"{o.doc_no} updated.")
            elif request.POST.get("_action") == "submit":
                try:
                    with transaction.atomic():
                        workflow.submit(o, request.user)
                    messages.success(request, f"{o.doc_no} submitted - status {o.get_status_display()}.")
                except (ValidationError, PermissionDenied) as e:
                    o.refresh_from_db()
                    msg = " ".join(e.messages) if isinstance(e, ValidationError) else str(e)
                    messages.error(request, f"{o.doc_no} saved as draft but could not be submitted: {msg}")
            else:
                messages.success(request, f"{o.doc_no} saved as draft.")
            return redirect(o.get_absolute_url())
    else:
        initial = {}
        for name in dt.fields:
            if name in request.GET:
                initial[name] = request.GET[name]
        if not obj:
            sel = request.session.get("unit")
            ids = user_unit_ids(request.user)
            initial.setdefault("unit", sel if sel in ids else (ids[0] if len(ids) == 1 else None))
            initial.setdefault("date", timezone.localdate())
            if dt.prefill:
                initial, lines_initial = dt.prefill(request, initial, lines_initial)
        form = _names(dt, prepare(Form(instance=obj, initial=initial), request.user))
        fs = None
        if dt.line_fields:
            extra = max(len(lines_initial), dt.line_extra if not obj else 1)
            fs = _line_fs_class(dt, extra)(instance=obj or dt.model(), prefix="lines", initial=lines_initial or None)
            for f in fs.forms:
                prepare(f, request.user)
    if fs is not None:
        prepare(fs.empty_form, request.user)
    return render(request, "core/doc_form.html", {"dt": dt, "form": form, "fs": fs, "obj": obj, "correcting": correcting,
                                                  "title": (f"Edit {obj.doc_no}" if obj else f"New {dt.title}")})


def _doc_actions(dt, obj, user):
    s = obj.status
    edit = workflow.can(user, obj, "edit")
    appr = workflow.can(user, obj, "approve")
    acts = []
    if s == DocStatus.DRAFT and edit:
        acts += [("submit", "Submit", "primary", False)]
    if s == DocStatus.SUBMITTED and appr:
        acts += [("approve", "Approve & post", "success", False), ("return", "Return to draft", "warning", True)]
    if s == DocStatus.APPROVED and appr:
        acts += [("post", "Post", "success", False), ("return", "Return to draft", "warning", True)]
    if s in (DocStatus.DRAFT, DocStatus.SUBMITTED, DocStatus.APPROVED) and (appr or (edit and s == DocStatus.DRAFT)):
        acts += [("cancel", "Cancel", "outline-danger", True)]
    if s == DocStatus.POSTED and appr:
        acts += [("reverse", "Reverse", "danger", True)]
        if dt.key == "po" and not obj.closed_at:
            acts += [("close", "Close order", "secondary", True)]
    if dt.key in ("expense", "so") and s not in (DocStatus.REVERSED, DocStatus.CANCELLED) and obj.payment_status != "PAID" \
            and workflow.can(user, obj, "approve" if s == DocStatus.POSTED else "edit"):
        acts += [("paid", "Mark as paid", "success", False)]
    if s in (DocStatus.REVERSED, DocStatus.CANCELLED) and edit:
        acts += [("clone", "Copy for correction", "outline-primary", False)]
    return acts


def doc_detail(request, key, pk):
    dt = get_dt(key)
    need(request, dt.module)
    obj = get_object_or_404(dt.model, pk=pk)
    workflow._check_unit(obj, request.user)
    moves = ledger = ()
    if not dt.model.CORRECTABLE:
        from inventory.models import StockMove
        from trade.models import LedgerEntry
        moves = StockMove.objects.filter(doc_key=dt.key, doc_id=obj.pk).select_related("item", "count", "unit", "party")
        ledger = LedgerEntry.objects.filter(doc_key=dt.key, doc_id=obj.pk).select_related("party")

    header = []
    for name in ["doc_no", "status"] + dt.fields:
        f = dt.model._meta.get_field(name)
        if f.choices:
            v = getattr(obj, f"get_{name}_display")()
        else:
            v = getattr(obj, name)
        header.append((f.verbose_name.capitalize(), _fmt(v), f))
    lines = []
    line_cols = []
    if dt.line_fields:
        lm = dt.line_model
        line_cols = [lm._meta.get_field(n).verbose_name.capitalize() for n in dt.line_fields]
        priced = hasattr(lm, "amount")
        if priced:
            line_cols += ["Amount", "Tax", "Total"]
        for l in obj.lines.all():
            row = []
            for n in dt.line_fields:
                f = lm._meta.get_field(n)
                row.append(_fmt(getattr(l, f"get_{n}_display")() if f.choices else getattr(l, n)))
            if priced:
                row += [l.amount, l.tax, l.total]
            if hasattr(l, "system_qty") and l.system_qty is not None:
                row[-1] = f"{row[-1]} (system {l.system_qty})"
            lines.append(row)
    ctx = {
        "dt": dt, "obj": obj, "header": header, "lines": lines, "line_cols": line_cols,
        "moves": moves, "ledger": ledger,
        "actions": _doc_actions(dt, obj, request.user),
        "links": dt.links(obj, request.user) if has_perm(request.user, dt.module, "edit") else [],
        "panels": obj.detail_panels(),
        "totals": obj.totals() if hasattr(obj, "totals") else None,
        "audit": history(obj),
        "attachments": Attachment.objects.filter(content_type=ContentType.objects.get_for_model(dt.model), object_id=obj.pk),
        "ct": ContentType.objects.get_for_model(dt.model).pk,
        "can_edit": workflow.can_edit(request.user, obj),
        "can_delete": workflow.can_delete(request.user, obj),
        "attach_kinds": Attachment.KIND_CHOICES,
        "can_deliver": key == "invoice" and obj.status == DocStatus.POSTED and not obj.delivered_on
                       and has_perm(request.user, "sales", "edit"),
    }
    return render(request, "core/doc_detail.html", ctx)


@require_POST
def doc_action(request, key, pk, action):
    dt = get_dt(key)
    obj = get_object_or_404(dt.model, pk=pk)
    reason = request.POST.get("reason", "").strip()
    user = request.user
    try:
        with transaction.atomic():
            if action == "submit":
                workflow.submit(obj, user)
            elif action == "approve":
                workflow.approve(obj, user)
            elif action == "post":
                workflow.post(obj, user)
            elif action == "return":
                workflow.return_to_draft(obj, user, reason)
            elif action == "cancel":
                workflow.cancel(obj, user, reason)
            elif action == "reverse":
                workflow.reverse(obj, user, reason)
            elif action == "delete":
                workflow.delete(obj, user)
                messages.success(request, f"{obj.doc_no} deleted.")
                return redirect("doc_list", key)
            elif action == "clone":
                new = workflow.clone_as_draft(obj, user)
                messages.success(request, f"Draft {new.doc_no} created as a correction of {obj.doc_no}.")
                return redirect(new.get_absolute_url())
            elif action == "close":
                workflow.require(user, obj, "approve")
                obj.closed_by, obj.closed_at, obj.close_reason = user, timezone.now(), reason or "Closed"
                obj.save()
                from .models import audit
                audit(user, "CLOSE_ORDER", obj, note=reason)
            elif action == "bill":
                if dt.key != "expense":
                    raise Http404
                workflow.require(user, obj, "edit")
                if obj.bill:
                    raise ValidationError("A bill is already attached. Add more files under Attachments.")
                f = request.FILES.get("bill")
                if not f:
                    raise ValidationError("Choose the bill file to upload.")
                ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
                if ext not in ("pdf", "jpg", "jpeg", "png", "webp", "heic"):
                    raise ValidationError("Bill must be a PDF or a photo (JPG / PNG).")
                if f.size > 10 * 1024 * 1024:
                    raise ValidationError("Bill file is larger than 10 MB.")
                obj.bill = f
                obj.save(update_fields=["bill"])
                from .models import audit
                audit(user, "BILL_UPLOADED", obj, note=obj.bill.name)
                messages.success(request, f"Bill uploaded for {obj.doc_no}.")
                return redirect(request.POST.get("next") or obj.get_absolute_url())
            elif action == "paid":
                if dt.key not in ("expense", "so") or obj.payment_status == "PAID":
                    raise Http404
                workflow.require(user, obj, "approve" if obj.status == DocStatus.POSTED else "edit")
                old = obj.get_payment_status_display()
                obj.payment_status, obj.paid_on = "PAID", timezone.localdate()
                obj.save(update_fields=["payment_status", "paid_on", "adjusted_amount"])
                from .models import audit
                audit(user, "MARK_PAID", obj, note=f"{old} -> Paid on {obj.paid_on}")
                messages.success(request, f"{obj.doc_no} marked as paid.")
                return redirect(obj.get_absolute_url())
            elif action == "deliver":
                workflow.require(user, obj, "edit")
                obj.delivered_on = request.POST.get("delivered_on") or timezone.localdate()
                obj.save(update_fields=["delivered_on"])
                from .models import audit
                audit(user, "DELIVERED", obj, note=str(obj.delivered_on))
            else:
                raise Http404
        obj.refresh_from_db()
        messages.success(request, f"{obj.doc_no}: {action} done - status {obj.get_status_display()}.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    except PermissionDenied as e:
        messages.error(request, str(e) or "Permission denied.")
    return redirect(obj.get_absolute_url())


def doc_print(request, key, pk):
    dt = get_dt(key)
    need(request, dt.module)
    obj = get_object_or_404(dt.model, pk=pk)
    workflow._check_unit(obj, request.user)
    return _render_print(request, dt, obj)


def _render_print(request, dt, obj):
    from .models import Config
    header = []
    for name in dt.fields:
        if name in ("remarks",):
            continue
        f = dt.model._meta.get_field(name)
        v = getattr(obj, f"get_{name}_display")() if f.choices else getattr(obj, name)
        if v not in (None, "", 0) and not isinstance(f, models.FileField):
            header.append((f.verbose_name.capitalize(), _fmt(v)))
    lines, cols = [], []
    if dt.line_fields:
        lm = dt.line_model
        cols = [lm._meta.get_field(n).verbose_name.capitalize() for n in dt.line_fields]
        priced = hasattr(lm, "amount")
        if priced:
            cols += ["Amount", "Tax", "Total"]
        for l in obj.lines.all():
            row = [_fmt(getattr(l, f"get_{n}_display")() if lm._meta.get_field(n).choices else getattr(l, n)) for n in dt.line_fields]
            if priced:
                row += [l.amount, l.tax, l.total]
            lines.append(row)
    return render(request, "core/print.html", {
        "dt": dt, "obj": obj, "header": header, "lines": lines, "cols": cols, "company": Config.get("company_name"),
        "totals": obj.totals() if hasattr(obj, "totals") else None, "panels": obj.detail_panels(),
    })


# ------------------------------------------------------------------ records / masters
def _rec_qs(request, rt):
    qs = rt.model.objects.all()
    if rt.unit_field:
        qs = qs.filter(**{f"{rt.unit_field}__in": scope_ids(request)})
    return qs


def _rec_check_unit(request, rt, obj):
    if rt.unit_field and not request.user.is_superuser:
        if not _rec_qs(request, rt).filter(pk=obj.pk).exists() and \
                not rt.model.objects.filter(pk=obj.pk, **{f"{rt.unit_field}__in": user_unit_ids(request.user)}).exists():
            raise PermissionDenied("No access to this unit.")


def _sensitive_hidden(request, rt, level):
    hidden = []
    for module, fields in rt.sensitive.items():
        if not has_perm(request.user, module, level):
            hidden += fields
    return hidden


def _rec_can_edit(request, rt, obj):
    return rt.editable(obj) and has_perm(request.user, rt.module, "approve" if rt.module == "masters" else "edit")


def _rec_can_delete(request, rt, obj):
    return rt.deletable and rt.editable(obj) and full_control(request.user) and has_perm(request.user, rt.module, "approve")


def rec_list(request, key):
    rt = get_rt(key)
    need(request, rt.module)
    qs = _rec_qs(request, rt)
    qs, widgets = apply_filters(request, qs, rt.model, rt.filters, rt.search, rt.date_field)
    if rt.order:
        qs = qs.order_by(*rt.order)
    resp = _export_or_none(request, rt.plural, rt.columns, qs[:20000])
    if resp:
        return resp
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    rows = [(o, [_fmt(attr(o, c[1]) if isinstance(c[1], str) else c[1](o)) for c in rt.columns],
             _rec_can_edit(request, rt, o), _rec_can_delete(request, rt, o)) for o in page]
    level = "approve" if rt.module == "masters" else "edit"
    return render(request, "core/list.html", {
        "dt": rt, "title": rt.plural, "columns": [c[0] for c in rt.columns], "rows": rows, "page": page,
        "totals": _amount_totals(request, qs, rt.model, rt.columns),
        "filters": widgets, "is_doc": False, "has_date": bool(rt.date_field), "row_actions": full_control(request.user),
        "can_create": rt.creatable and has_perm(request.user, rt.module, level if rt.module == "masters" else "edit"),
        "create_url": reverse("rec_create", args=[key]),
    })


def _inline_fs(rt, extra=3):
    if not rt.inlines:
        return None
    from django.apps import apps
    im = apps.get_model(rt.inlines)
    fields = [f.name for f in im._meta.fields if f.editable and not f.primary_key
              and not (isinstance(f, models.ForeignKey) and f.related_model is rt.model)]
    return inlineformset_factory(rt.model, im, formset=LineFormSet, fields=fields, extra=extra, can_delete=True,
                                 formfield_callback=formfield_callback)


def rec_form(request, key, pk=None):
    rt = get_rt(key)
    need(request, rt.module, "approve" if rt.module == "masters" else "edit")
    obj = None
    if pk:
        obj = get_object_or_404(rt.model, pk=pk)
        _rec_check_unit(request, rt, obj)
        if not rt.editable(obj):
            messages.error(request, "This record can no longer be edited.")
            return redirect("rec_detail", key, pk)
    elif not rt.creatable:
        raise PermissionDenied
    hidden = _sensitive_hidden(request, rt, "edit")
    Form = model_form(rt.model, rt.fields, request.user, exclude_sensitive=hidden)
    IFS = _inline_fs(rt)
    if request.method == "POST":
        form = prepare(Form(request.POST, request.FILES, instance=obj), request.user)
        ifs = IFS(request.POST, instance=form.instance, prefix="inl") if IFS else None
        if ifs:
            for f in ifs.forms:
                style(f)
        if form.is_valid() and (ifs is None or ifs.is_valid()):
            with transaction.atomic():
                o = form.save(commit=False)
                if not o.pk and rt.on_create:
                    rt.on_create(request, o)
                o.save()
                form.save_m2m()
                if ifs:
                    ifs.instance = o
                    ifs.save()
                if rt.unit_field and not request.user.is_superuser and not rt.model.objects.filter(
                        pk=o.pk, **{f"{rt.unit_field}__in": user_unit_ids(request.user)}).exists():
                    raise PermissionDenied("No access to this unit.")
            messages.success(request, f"{rt.title} saved.")
            return redirect("rec_detail", key, o.pk)
    else:
        initial = {k: v for k, v in request.GET.items() if k in rt.fields}
        if not obj and "unit" in rt.fields:
            sel = request.session.get("unit")
            if sel:
                initial.setdefault("unit", sel)
        form = prepare(Form(instance=obj, initial=initial), request.user)
        ifs = IFS(instance=obj or rt.model(), prefix="inl") if IFS else None
        if ifs:
            for f in ifs.forms:
                style(f)
    if ifs:
        style(ifs.empty_form)
    return render(request, "core/rec_form.html", {"rt": rt, "form": form, "ifs": ifs, "obj": obj,
                                                  "title": f"Edit {rt.title}" if obj else f"New {rt.title}"})


def rec_detail(request, key, pk):
    rt = get_rt(key)
    need(request, rt.module)
    obj = get_object_or_404(rt.model, pk=pk)
    _rec_check_unit(request, rt, obj)
    hidden = _sensitive_hidden(request, rt, "view")
    fields = []
    names = list(rt.fields)
    for extra in ("status", "approved_by", "last_working_day", "exit_reason", "created_by", "tested_by", "entered_by", "source"):
        if extra not in names and any(f.name == extra for f in rt.model._meta.fields):
            names.append(extra)
    for name in names:
        if name in hidden:
            continue
        f = rt.model._meta.get_field(name)
        v = getattr(obj, f"get_{name}_display")() if f.choices else getattr(obj, name)
        fields.append((f.verbose_name.capitalize(), _fmt(v), f))
    acts = [a for a in rt.actions if a.condition(obj) and has_perm(request.user, rt.module, a.level)]
    inl_rows, inl_cols = [], []
    if rt.inlines:
        from django.apps import apps
        im = apps.get_model(rt.inlines)
        fk = [f for f in im._meta.fields if isinstance(f, models.ForeignKey) and f.related_model is rt.model][0]
        cols = [f for f in im._meta.fields if f.editable and not f.primary_key and f is not fk]
        inl_cols = [f.verbose_name.capitalize() for f in cols]
        inl_rows = [[getattr(r, f.name) for f in cols] for r in im.objects.filter(**{fk.name: obj})]
    extra_panels = []
    if hasattr(obj, "out_of_spec"):
        issues = obj.out_of_spec()
        extra_panels.append(("Specification check", [("Result", "; ".join(issues) if issues else "Within configured limits")]))
    return render(request, "core/rec_detail.html", {
        "rt": rt, "obj": obj, "fields": fields, "actions": acts,
        "can_edit": _rec_can_edit(request, rt, obj), "can_delete": _rec_can_delete(request, rt, obj),
        "links": rt.links(obj, request.user), "inl_rows": inl_rows, "inl_cols": inl_cols, "panels": extra_panels,
        "audit": history(obj),
        "attachments": Attachment.objects.filter(content_type=ContentType.objects.get_for_model(rt.model), object_id=obj.pk),
        "ct": ContentType.objects.get_for_model(rt.model).pk, "attach_kinds": Attachment.KIND_CHOICES,
    })


@require_POST
def rec_action(request, key, pk, action):
    rt = get_rt(key)
    obj = get_object_or_404(rt.model, pk=pk)
    _rec_check_unit(request, rt, obj)
    if action == "delete":
        if not _rec_can_delete(request, rt, obj):
            raise PermissionDenied("You cannot delete this record.")
        name = str(obj)
        try:
            workflow.delete_object(obj)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            return redirect("rec_detail", key, pk)
        messages.success(request, f"{rt.title} {name} deleted.")
        return redirect("rec_list", key)
    act = next((a for a in rt.actions if a.code == action), None)
    if not act or not act.condition(obj):
        raise Http404
    need(request, rt.module, act.level)
    try:
        with transaction.atomic():
            msg = act.func(request, obj)
        messages.success(request, msg or "Done.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("rec_detail", key, pk)


# ------------------------------------------------------------------ attachments
@require_POST
def attach(request, ct, pk):
    ctype = get_object_or_404(ContentType, pk=ct)
    target = get_object_or_404(ctype.model_class(), pk=pk)
    module = getattr(target, "MODULE", None)
    if module is None:
        build()
        rt = next((r for r in RECORDS.values() if r.model is ctype.model_class()), None)
        module = rt.module if rt else "admin"
    need(request, module, "edit")
    f = request.FILES.get("file")
    if not f:
        messages.error(request, "Choose a file to upload.")
    else:
        Attachment.objects.create(content_type=ctype, object_id=pk, file=f, kind=request.POST.get("kind", "OTHER"),
                                  description=request.POST.get("description", ""), uploaded_by=request.user)
        messages.success(request, "Attachment uploaded.")
    return redirect(request.POST.get("next") or "/")


# ------------------------------------------------------------------ CSRF failure
def csrf_failure(request, reason=""):
    """A stale or double-submitted form: send the user back instead of a 403 page.

    On the sign-in page this happens after a double click (the first submit signs
    in and rotates the token) or a reload of an old page.
    """
    from django.conf import settings
    from django.views.csrf import csrf_failure as default_failure

    if request.path == settings.LOGIN_URL:
        if request.user.is_authenticated:
            from django.utils.http import url_has_allowed_host_and_scheme

            nxt = request.GET.get("next") or ""
            if not url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure()):
                nxt = settings.LOGIN_REDIRECT_URL
            return redirect(nxt)
        return redirect(settings.LOGIN_URL + "?expired=1")
    return default_failure(request, reason)
