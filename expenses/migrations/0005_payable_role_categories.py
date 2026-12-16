"""The categories of a daily expense are now the roles of the Payable page. Earlier ones are kept, but switched off."""
from django.db import migrations

ROLES = ["Material payable", "Conversion", "Doubling", "Spares", "Others"]


def forwards(apps, schema_editor):
    Category = apps.get_model("expenses", "ExpenseCategory")
    Category.objects.update(active=False)
    for name in ROLES:
        Category.objects.update_or_create(group="OTHER", name=name, defaults={"active": True})


class Migration(migrations.Migration):

    dependencies = [("expenses", "0004_party_name_label")]

    operations = [
        migrations.AlterModelOptions(name="expensecategory", options={"ordering": ["id"], "verbose_name_plural": "Expense categories"}),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
