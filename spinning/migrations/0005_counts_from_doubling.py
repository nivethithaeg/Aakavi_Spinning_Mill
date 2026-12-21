"""The counts typed in Doubling entries before Count became a dropdown go into the one count list."""
from django.db import migrations


def copy_counts(apps, schema_editor):
    YarnCount = apps.get_model("spinning", "YarnCount")
    DoublingRecord = apps.get_model("doubling", "DoublingRecord")
    known = {n.casefold() for n in YarnCount.objects.values_list("name", flat=True)}
    for field in ("count", "received_count"):
        for value in DoublingRecord.objects.values_list(field, flat=True).distinct():
            name = " ".join((value or "").split())[:60]
            if name and name.casefold() not in known:
                YarnCount.objects.create(name=name)
                known.add(name.casefold())


class Migration(migrations.Migration):
    dependencies = [
        ("spinning", "0004_default_departments"),
        ("doubling", "0006_issued_not_required"),
    ]
    operations = [migrations.RunPython(copy_counts, migrations.RunPython.noop)]
