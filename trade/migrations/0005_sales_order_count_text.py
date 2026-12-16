from django.db import migrations, models


def copy_count(apps, schema_editor):
    for so in apps.get_model("trade", "SalesOrder").objects.filter(count__isnull=False).select_related("count"):
        so.count_text = so.count.code
        so.save(update_fields=["count_text"])


class Migration(migrations.Migration):
    """Yarn count on a sales order is typed in instead of picked from the master list."""

    atomic = False  # PostgreSQL cannot alter a table in the transaction that updated its rows

    dependencies = [("trade", "0004_default_sales_categories")]

    operations = [
        migrations.AddField("salesorder", "count_text", models.CharField("Count", blank=True, default="", max_length=40),
                            preserve_default=False),
        migrations.RunPython(copy_count, migrations.RunPython.noop),
        migrations.RemoveField("salesorder", "count"),
        migrations.RenameField("salesorder", "count_text", "count"),
    ]
