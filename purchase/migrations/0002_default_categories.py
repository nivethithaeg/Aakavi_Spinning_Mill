from django.db import migrations


def create(apps, schema_editor):
    for name in ("Material payable", "Packaging material"):
        apps.get_model("purchase", "PurchaseCategory").objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [("purchase", "0001_initial")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
