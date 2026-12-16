from django.db import migrations


def create(apps, schema_editor):
    SalesCategory = apps.get_model("trade", "SalesCategory")
    for name in ("Wastage", "PSF", "VSF", "Solar"):
        SalesCategory.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [("trade", "0003_single_entry_sales_order")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
