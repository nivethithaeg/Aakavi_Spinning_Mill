"""Wastage entries get their own list of departments, filled only with "+ Add"."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("spinning", "0002_wastage_entry")]

    operations = [
        migrations.CreateModel(
            name="WastageDepartment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60, unique=True)),
            ],
            options={"db_table": "Wastage Department", "ordering": ["name"]},
        ),
        migrations.RemoveField(model_name="wastageentry", name="department"),
        migrations.AddField(
            model_name="wastageentry",
            name="department",
            field=models.ForeignKey(db_column="department", on_delete=django.db.models.deletion.PROTECT, related_name="+",
                                    to="spinning.wastagedepartment", to_field="name"),
        ),
    ]
