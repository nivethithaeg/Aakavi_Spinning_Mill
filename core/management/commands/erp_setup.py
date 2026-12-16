"""Load base configuration: settings, approval rules, UOMs, departments,
waste/expense categories, shifts, leave types and quality parameters.
Safe to run repeatedly (get_or_create)."""
import datetime
from decimal import Decimal

from django.core.management.base import BaseCommand

from core.models import ApprovalRule, Config, Department

APPROVALS = {
    # doc_key: (requires_approval, threshold)
    "expense": (True, None),          # governed by Config expense_approval_limit
    "opening": (True, None),
    "issue": (False, None),
    "adjustment": (True, None),
    "physical": (True, None),
    "qstatus": (True, None),
    "transfer": (False, None),
    "transfer_receipt": (False, None),
    "transfer_resolution": (True, None),
    "production": (True, None),
    "wastage": (True, None),
    "doubling_dispatch": (False, None),
    "doubling_receipt": (False, None),
    "conversion_dispatch": (False, None),
    "conversion_ack": (False, None),
    "conversion_return": (True, None),
    "po": (True, Decimal("50000")),
    "grn": (False, None),
    "purchase_return": (True, None),
    "so": (False, None),
    "invoice": (False, None),
    "sales_return": (True, None),
    "voucher": (True, Decimal("25000")),
}

DEPARTMENTS = [
    ("MIX", "Mixing / bale opening", True, 5, None), ("BR", "Blowroom", True, 10, Decimal("4.0")),
    ("CD", "Carding", True, 20, Decimal("6.0")), ("CB", "Comber", True, 30, Decimal("16.0")),
    ("DF", "Draw frame", True, 40, Decimal("0.5")), ("SX", "Simplex / speed frame", True, 50, Decimal("0.5")),
    ("RF", "Ring frame", True, 60, Decimal("2.0")), ("PN", "Pneumafil", True, 65, None),
    ("WD", "Winding", True, 70, Decimal("1.0")), ("TFO", "Doubling / TFO", True, 75, Decimal("1.0")),
    ("PK", "Packing", True, 80, Decimal("0.2")), ("MNT", "Maintenance", False, 100, None),
    ("QC", "Quality", False, 101, None), ("STR", "Stores", False, 102, None), ("ADM", "Administration", False, 103, None),
    ("SEC", "Security", False, 104, None),
]


class Command(BaseCommand):
    help = "Create base configuration and master data defaults"

    def handle(self, *args, **opts):
        from masters.models import UOM, ExpenseCategory, Item, ItemType, LeaveType, QualityParameter, Shift, WasteCategory

        Config.ensure_defaults()
        for k, (req, th) in APPROVALS.items():
            ApprovalRule.objects.get_or_create(doc_key=k, defaults={"requires_approval": req, "threshold": th})
        for code, name in [("KG", "Kilogram"), ("NOS", "Numbers"), ("BALE", "Bale"), ("CONE", "Cone"), ("CTN", "Carton"),
                           ("ROLL", "Roll"), ("MTR", "Metre"), ("LTR", "Litre")]:
            UOM.objects.get_or_create(code=code, defaults={"name": name})
        for code, name, prod, order, th in DEPARTMENTS:
            Department.objects.get_or_create(code=code, defaults=dict(name=name, is_production=prod, stage_order=order,
                                                                      wastage_threshold_pct=th))
        for code, name, s, e in [("A", "Shift A", "06:00", "14:00"), ("B", "Shift B", "14:00", "22:00"),
                                 ("C", "Shift C", "22:00", "06:00"), ("G", "General", "09:00", "17:30")]:
            Shift.objects.get_or_create(code=code, defaults=dict(name=name, start_time=datetime.time.fromisoformat(s),
                                                                 end_time=datetime.time.fromisoformat(e),
                                                                 hours=Decimal("8") if code != "G" else Decimal("8.5")))
        groups = {
            "LABOUR": ["Salary", "Wages", "Overtime", "Advance", "Contract labour"],
            "UTILITIES": ["Electricity", "Generator fuel", "Water", "Internet / phone"],
            "RAW_STORES": ["Fibre", "Cones", "Cartons", "Spares", "Consumables"],
            "REPAIRS": ["Machine parts", "Electrical repairs", "Mechanical repairs", "Civil repairs"],
            "TRANSPORT": ["Freight", "Lorry hire", "Loading / unloading"],
            "ADMIN": ["Canteen", "Cleaning", "Office", "Security", "Compliance / statutory"],
            "OTHER": ["Miscellaneous"],
        }
        for g, names in groups.items():
            for n in names:
                ExpenseCategory.objects.get_or_create(group=g, name=n)
        kg = UOM.objects.get(code="KG")
        waste_items = {}
        for code, name in [("W-HARD", "Hard waste"), ("W-SOFT", "Soft waste (reusable)"), ("W-SALE", "Saleable waste"),
                           ("W-REJ", "Rejected material")]:
            waste_items[code], _ = Item.objects.get_or_create(code=code, defaults=dict(name=name, item_type=ItemType.WASTE, uom=kg, gst_rate=5))
        dept = {d.code: d for d in Department.objects.all()}
        for name, dcode, cls, wi in [
            ("Blowroom droppings", "BR", "SALEABLE", "W-SALE"), ("Card flat strips", "CD", "SOFT", "W-SOFT"),
            ("Licker-in droppings", "CD", "SALEABLE", "W-SALE"), ("Comber noil", "CB", "SALEABLE", "W-SALE"),
            ("Draw frame sliver waste", "DF", "SOFT", "W-SOFT"), ("Roving waste", "SX", "SOFT", "W-SOFT"),
            ("Pneumafil waste", "PN", "SOFT", "W-SOFT"), ("Ring frame hard waste", "RF", "HARD", "W-HARD"),
            ("Winding hard waste", "WD", "HARD", "W-HARD"), ("Doubling waste", "TFO", "HARD", "W-HARD"),
            ("Packing rejection", "PK", "REJECTED", "W-REJ"), ("Sweeping / other", None, "OTHER", None),
        ]:
            WasteCategory.objects.get_or_create(name=name, defaults=dict(department=dept.get(dcode), waste_class=cls,
                                                                         stock_item=waste_items.get(wi)))
        for code, name, q in [("CL", "Casual leave", 12), ("SL", "Sick leave", 7), ("EL", "Earned leave", 15), ("LOP", "Loss of pay", 0)]:
            LeaveType.objects.get_or_create(code=code, defaults=dict(name=name, annual_quota=q, paid=code != "LOP"))
        for code, name, unit, mn, mx in [("csp", "CSP", "", 2200, None), ("u_pct", "U%", "%", None, 12),
                                         ("cv_pct", "CV%", "%", None, 15), ("ipi", "IPI", "/km", None, 150),
                                         ("hairiness", "Hairiness", "H", None, 6), ("count_cv", "Count CV%", "%", None, 2)]:
            QualityParameter.objects.get_or_create(code=code, defaults=dict(name=name, unit_label=unit, min_value=mn, max_value=mx))
        self.stdout.write(self.style.SUCCESS("Base configuration loaded."))
