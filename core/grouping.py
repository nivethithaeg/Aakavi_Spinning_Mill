"""Lists grouped by name, like the Payables page: the entries of one name follow each other (newest first), the name
and its S.No are shown on the first row of the group only, and a line marks where the next name starts.
"""
from django.core.paginator import Paginator
from django.db.models import F
from django.db.models.functions import Lower, Trim


def name_key(name):
    """Same name, whatever the capitals and spacing."""
    return " ".join(str(name or "").split()).casefold()


def name_options(names):
    """The names for the Name filter dropdown: one per name (whatever the capitals and spacing), A to Z."""
    seen = {}
    for n in names:
        n = " ".join(str(n or "").split())
        if n:
            seen.setdefault(n.casefold(), n)
    return [seen[k] for k in sorted(seen)]


def only_name(rows, field, request):
    """With ?name= (a name clicked in the list, or typed in the Name filter): only the entries of that name, whatever
    the capitals and spacing, or of every name containing it when it is part of a name. The names of `rows` are kept on the request for the Name dropdown of the filters."""
    request.name_options = name_options(getattr(o, field) for o in rows) if isinstance(rows, list) \
        else name_options(rows.values_list(field, flat=True).distinct())
    key = name_key(request.GET.get("name", ""))
    if not key:
        return rows
    match = matcher(key, request.name_options)
    request.name_partial = not any(name_key(n) == key for n in request.name_options)
    if isinstance(rows, list):
        return [o for o in rows if match(getattr(o, field))]
    return rows.filter(pk__in=[pk for pk, n in rows.values_list("pk", field) if match(n)])


def matcher(key, names):
    """The test for a name typed in the Name filter: that name, or, when no name is exactly it, every name containing it."""
    if any(name_key(n) == key for n in names):
        return lambda n: name_key(n) == key
    return lambda n: key in name_key(n)


def by_name(rows, field, date="date", oldest_first=False):
    """Entries ordered by name, then newest first (oldest first for the entries of one name). A queryset or a list."""
    sign = 1 if oldest_first else -1
    if isinstance(rows, list):
        rows = sorted(rows, key=lambda o: (sign * getattr(o, date).toordinal(), sign * (o.pk or 0)))
        return sorted(rows, key=lambda o: name_key(getattr(o, field)))
    return rows.order_by(Lower(Trim(F(field))), date if oldest_first else f"-{date}", "id" if oldest_first else "-id")


def grouped_page(rows, field, number, per_page=50, date="date", oldest_first=False):
    """A page of the entries ordered by name. Each entry gets `group_no` (S.No of its name) and `group_first`: the
    first entry of its name, or the first one on the page, shows the name."""
    rows = by_name(rows, field, date, oldest_first)
    names = [getattr(o, field) for o in rows] if isinstance(rows, list) else list(rows.values_list(field, flat=True))
    numbers, last, n = [], object(), 0
    for name in names:
        key = name_key(name)
        if key != last:
            n, last = n + 1, key
        numbers.append(n)
    page = Paginator(rows, per_page).get_page(number)
    start = page.start_index() - 1 if names else 0
    page.object_list = list(page.object_list)
    for i, o in enumerate(page.object_list):
        o.group_no = numbers[start + i]
        o.group_first = i == 0 or numbers[start + i] != numbers[start + i - 1]
    return page
