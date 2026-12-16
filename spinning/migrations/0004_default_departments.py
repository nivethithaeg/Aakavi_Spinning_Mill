from django.db import migrations

DEPARTMENTS = ["Blowroom", "Carding", "Drawing", "Simplex", "Spinning", "Autoconer", "Sweeping"]


def create(apps, schema_editor):
    Department = apps.get_model("spinning", "WastageDepartment")
    for name in DEPARTMENTS:
        if not Department.objects.filter(name__iexact=name).exists():
            Department.objects.create(name=name)


class Migration(migrations.Migration):

    dependencies = [("spinning", "0003_wastage_department")]

    operations = [
        migrations.AlterModelOptions(name="wastagedepartment", options={"ordering": ["id"]}),
        migrations.RunPython(create, migrations.RunPython.noop),
    ]
