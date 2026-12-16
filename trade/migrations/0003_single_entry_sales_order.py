from decimal import Decimal

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

POSITIVE = [django.core.validators.MinValueValidator(Decimal("0.01"))]
PERCENT = [django.core.validators.MinValueValidator(Decimal("0")), django.core.validators.MaxValueValidator(Decimal("50"))]


def refuse_if_orders_exist(apps, schema_editor):
    """The old multi-line layout cannot be converted, so never drop it while it holds data."""
    if apps.get_model("trade", "SalesOrder").objects.exists():
        raise RuntimeError("Old sales orders exist. Export and remove them before running this migration.")


def add(name, field):
    return migrations.AddField("salesorder", name, field, preserve_default=False)


def money(label=None):
    args = [label] if label else []
    return models.DecimalField(*args, decimal_places=2, default=0, editable=False, max_digits=16)


class Migration(migrations.Migration):

    dependencies = [("masters", "0001_initial"), ("trade", "0002_invoice_category")]

    operations = [
        migrations.RunPython(refuse_if_orders_exist, migrations.RunPython.noop),
        migrations.CreateModel(
            name="SalesCategory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60, unique=True)),
                ("active", models.BooleanField(default=True)),
            ],
            options={"ordering": ["name"], "verbose_name_plural": "Sales categories"},
        ),
        migrations.DeleteModel(name="SalesOrderLine"),
        migrations.RemoveField("salesorder", "party"),
        migrations.RemoveField("salesorder", "customer_po"),
        migrations.RemoveField("salesorder", "delivery_date"),
        add("customer_name", models.CharField("Name", default="", max_length=150)),
        add("invoice_no", models.CharField("Invoice No.", default="", max_length=40)),
        add("phone", models.CharField("Phone number", default="", max_length=20, validators=[
            django.core.validators.RegexValidator(
                r"^\+?(?:[ -]?\d){10,13}$", "Enter a valid phone number (10 digits, country code optional).")])),
        migrations.AddField("salesorder", "count", models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="masters.yarncount")),
        add("kgs", models.DecimalField("Kgs", decimal_places=3, default=0, max_digits=14, validators=POSITIVE)),
        add("rate", models.DecimalField("Rate / kg", decimal_places=2, default=0, max_digits=12, validators=POSITIVE)),
        add("cgst_pct", models.DecimalField("CGST %", decimal_places=2, default=0, max_digits=5, validators=PERCENT)),
        add("sgst_pct", models.DecimalField("SGST %", decimal_places=2, default=0, max_digits=5, validators=PERCENT)),
        migrations.AddField("salesorder", "basic_amount", money()),
        migrations.AddField("salesorder", "cgst_amount", money("CGST")),
        migrations.AddField("salesorder", "sgst_amount", money("SGST")),
        migrations.AddField("salesorder", "total_amount", money()),
        add("payment_status", models.CharField("Payment terms status", choices=[("PAID", "Paid"), ("UNPAID", "Unpaid")],
                                               default="UNPAID", max_length=10)),
        migrations.AddField("salesorder", "paid_on", models.DateField(blank=True, editable=False, null=True)),
        add("category", models.ForeignKey(default=1, on_delete=django.db.models.deletion.PROTECT, to="trade.salescategory")),
    ]
