from django.db import migrations


def add(apps, schema_editor):
    Head = apps.get_model("costing", "CostHead")
    for name in ("Labour salary", "Staff salary"):
        Head.objects.get_or_create(name=name)


class Migration(migrations.Migration):
    dependencies = [("costing", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
