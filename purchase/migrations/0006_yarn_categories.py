from django.db import migrations


def add(apps, schema_editor):
    """The categories that put a purchase into Inventory's single / double yarn stock."""
    Category = apps.get_model("purchase", "PurchaseCategory")
    for name in ("Single yarn stock", "Double yarn stock"):
        if not Category.objects.filter(name__iexact=name).exists():
            Category.objects.create(name=name)


class Migration(migrations.Migration):
    dependencies = [("purchase", "0005_count")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
