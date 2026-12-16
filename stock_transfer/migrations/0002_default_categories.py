from django.db import migrations


def create(apps, schema_editor):
    for name in ("Bale stock", "Single yarn stock", "Packaging material stock", "Double yarn stock"):
        apps.get_model("stock_transfer", "TransferCategory").objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [("stock_transfer", "0001_initial")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
