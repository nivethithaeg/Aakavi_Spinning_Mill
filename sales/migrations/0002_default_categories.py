from django.db import migrations


def create(apps, schema_editor):
    for name in ("Wastage", "PSF", "VSF", "Solar"):
        apps.get_model("sales", "SalesCategory").objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [("sales", "0001_initial")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
