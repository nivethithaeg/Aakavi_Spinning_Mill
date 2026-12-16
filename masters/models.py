from decimal import Decimal

from django.db import models

from core.models import Department, Unit


class UOM(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=40)

    class Meta:
        ordering = ["code"]
        verbose_name = "Unit of measure"

    def __str__(self):
        return self.code


class ItemType(models.TextChoices):
    FIBRE = "FIBRE", "Raw fibre"
    SINGLE_YARN = "SINGLE_YARN", "Single yarn"
    DOUBLE_YARN = "DOUBLE_YARN", "Double yarn"
    WIP = "WIP", "Work in progress"
    WASTE = "WASTE", "Wastage"
    PACKING = "PACKING", "Packing material"
    STORES = "STORES", "Stores / spares"


YARN_TYPES = (ItemType.SINGLE_YARN, ItemType.DOUBLE_YARN)


class YarnCount(models.Model):
    code = models.CharField(max_length=20, unique=True, help_text="e.g. 40s, 2/42, 2/60")
    ne = models.DecimalField("Ne", max_digits=7, decimal_places=2, null=True, blank=True)
    ply = models.PositiveSmallIntegerField(default=1)
    construction = models.CharField(max_length=60, blank=True, help_text="e.g. Combed compact, Carded, TFO")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.code


class Item(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    item_type = models.CharField(max_length=20, choices=ItemType.choices, db_index=True)
    uom = models.ForeignKey(UOM, on_delete=models.PROTECT)
    package_uom = models.CharField(max_length=20, blank=True, help_text="Package name: cone, bale, bag, carton")
    kg_per_package = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True,
                                         help_text="Conversion factor package -> kg, where applicable")
    shade = models.CharField(max_length=60, blank=True)
    quality_grade = models.CharField(max_length=40, blank=True)
    hsn = models.CharField("HSN", max_length=12, blank=True)
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=Decimal("5"))
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0,
                                        help_text="Low-stock alert when a unit's available stock falls to this level")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["item_type", "name"]

    def __str__(self):
        return f"{self.name}"

    @property
    def uses_count(self):
        return self.item_type in YARN_TYPES


class Party(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    is_supplier = models.BooleanField(default=False)
    is_customer = models.BooleanField(default=False)
    is_doubler = models.BooleanField("Doubling job worker", default=False)
    is_converter = models.BooleanField("Conversion unit", default=False)
    is_transporter = models.BooleanField(default=False)
    gstin = models.CharField("GSTIN", max_length=20, blank=True)
    address = models.TextField(blank=True)
    contact_person = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    credit_days = models.PositiveIntegerField(default=30)
    default_job_rate = models.DecimalField("Default job rate / kg", max_digits=10, decimal_places=2, default=0)
    opening_balance = models.DecimalField(max_digits=14, decimal_places=2, default=0,
                                          help_text="Positive = party owes us (debit); negative = we owe party")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Parties"

    def __str__(self):
        return self.name

    @property
    def roles_display(self):
        r = []
        for flag, label in [("is_supplier", "Supplier"), ("is_customer", "Customer"), ("is_doubler", "Doubling"),
                            ("is_converter", "Conversion"), ("is_transporter", "Transporter")]:
            if getattr(self, flag):
                r.append(label)
        return ", ".join(r)


class Shift(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=40)
    start_time = models.TimeField()
    end_time = models.TimeField()
    hours = models.DecimalField(max_digits=4, decimal_places=2, default=8)

    class Meta:
        ordering = ["start_time"]

    def __str__(self):
        return self.name


class Machine(models.Model):
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="machines")
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    make_model = models.CharField(max_length=120, blank=True)
    spindles = models.PositiveIntegerField(null=True, blank=True)
    target_kg_per_shift = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    installed_on = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["unit", "department__stage_order", "code"]
        unique_together = [("unit", "code")]

    def __str__(self):
        return f"{self.unit.code}-{self.code} {self.name}"


class WasteCategory(models.Model):
    CLASS_CHOICES = [
        ("HARD", "Hard waste"), ("SOFT", "Soft waste"), ("REUSABLE", "Reusable waste"),
        ("SALEABLE", "Saleable waste"), ("REJECTED", "Rejected material"), ("OTHER", "Other waste"),
    ]
    name = models.CharField(max_length=80, unique=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT,
                                   help_text="Stage where this waste arises")
    waste_class = models.CharField(max_length=20, choices=CLASS_CHOICES)
    stock_item = models.ForeignKey(Item, null=True, blank=True, on_delete=models.PROTECT,
                                   limit_choices_to={"item_type": ItemType.WASTE},
                                   help_text="Waste stock item credited when this waste is stored")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Waste categories"

    def __str__(self):
        return self.name


class ExpenseCategory(models.Model):
    GROUP_CHOICES = [
        ("LABOUR", "Labour"), ("UTILITIES", "Utilities"), ("RAW_STORES", "Raw material & stores"),
        ("REPAIRS", "Repairs & maintenance"), ("TRANSPORT", "Transport & logistics"),
        ("ADMIN", "Factory & administration"), ("OTHER", "Other"),
    ]
    group = models.CharField(max_length=20, choices=GROUP_CHOICES)
    name = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["group", "name"]
        unique_together = [("group", "name")]
        verbose_name_plural = "Expense categories"

    def __str__(self):
        return f"{self.get_group_display()} - {self.name}"


class QualityParameter(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=60)
    unit_label = models.CharField(max_length=20, blank=True)
    min_value = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    max_value = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.name


class LeaveType(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=50)
    annual_quota = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    paid = models.BooleanField(default=True)

    def __str__(self):
        return self.name
