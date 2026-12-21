from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0001_initial"),
        ("sales", "0004_invoice_date_and_number"),
    ]

    operations = [
        migrations.AddField(
            model_name="salesrecord",
            name="unit",
            field=models.ForeignKey(db_column="unit", null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+",
                                    to="core.unit", to_field="code"),
        ),
    ]
