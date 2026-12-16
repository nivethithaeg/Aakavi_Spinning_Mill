from django.db import migrations

CATEGORIES = [('LABOUR', 'Salary'),
 ('LABOUR', 'Wages'),
 ('LABOUR', 'Overtime'),
 ('LABOUR', 'Advance'),
 ('LABOUR', 'Contract labour'),
 ('UTILITIES', 'Electricity'),
 ('UTILITIES', 'Generator fuel'),
 ('UTILITIES', 'Water'),
 ('UTILITIES', 'Internet / phone'),
 ('RAW_STORES', 'Fibre'),
 ('RAW_STORES', 'Cones'),
 ('RAW_STORES', 'Cartons'),
 ('RAW_STORES', 'Spares'),
 ('RAW_STORES', 'Consumables'),
 ('REPAIRS', 'Machine parts'),
 ('REPAIRS', 'Electrical repairs'),
 ('REPAIRS', 'Mechanical repairs'),
 ('REPAIRS', 'Civil repairs'),
 ('TRANSPORT', 'Freight'),
 ('TRANSPORT', 'Lorry hire'),
 ('TRANSPORT', 'Loading / unloading'),
 ('ADMIN', 'Canteen'),
 ('ADMIN', 'Cleaning'),
 ('ADMIN', 'Office'),
 ('ADMIN', 'Security'),
 ('ADMIN', 'Compliance / statutory'),
 ('OTHER', 'Miscellaneous')]


def create(apps, schema_editor):
    for group, name in CATEGORIES:
        apps.get_model("expenses", "ExpenseCategory").objects.get_or_create(group=group, name=name)


class Migration(migrations.Migration):

    dependencies = [("expenses", "0001_initial")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
