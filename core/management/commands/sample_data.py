"""Sample entries for every page, for looking at the screens on this computer.

    python manage.py sample_data

Only adds: nothing already entered is changed or deleted. It runs once, only on the local SQLite database, and first
copies that database to backups/. To take the sample entries out again, stop the server and put that copy back as db.sqlite3.
Every entry passes the checks of its page (model checks, numbers used twice, stock below zero).
"""
import random
import sqlite3
from contextlib import closing
from datetime import datetime, time, timedelta
from decimal import Decimal as D
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
from core import roles, stock, workflow
from core.models import ApprovalRule, Config, Department, Unit, UserProfile
from costing.models import CostAmount, CostHead, CostSheet
from costing.per_kg import RATE_KEY, target_key
from daily_attendance.models import LabourSalary, MillStaff, OfficeStaff, TotalSpindles
from daily_quality.models import DEPARTMENTS as QUALITY_DEPARTMENTS
from daily_quality.models import QualityEntry
from doubling.models import DoublingRecord, DoublingWastage, WastageName
from electricity.models import ElectricityEntry
from expenses.models import CashTransfer, CurrentBalance, Expense, ExpenseCategory, PartyName, PaymentReceipt
from machine_maintenance.models import MaintenanceEntry, MaintenanceLine
from purchase.models import Item, PurchaseCategory, PurchaseOrder, Supplier
from sales.models import PendingOrder, SalesCategory, SalesRecord
from spinning.models import ProductionEntry, WastageCategory, WastageDepartment, WastageEntry, YarnCount
from stock_transfer.models import Transfer, TransferCategory

UNITS = ["U1", "U2", "U3"]
MARK = "DC-S01"         # the first sample DC: there once the command has run
STOCKED = (SalesRecord, DoublingRecord, ConversionRecord, PurchaseOrder, ProductionEntry, Transfer)
CUSTOMERS = {"Tiruppur Knits": "9787766554", "Kongu Garments": "9500123456", "Erode Handlooms": "9363344556",
             "Lakshmi Textiles": "9840011122", "Salem Fabrics": "9442233445"}


def add(model, **values):
    """Saves one entry after the checks its page makes."""
    rec = model(**values)
    try:
        rec.full_clean()
    except ValidationError as e:
        raise CommandError(f"{model.__name__} {values}: {e}")
    found = stock.problems(rec) if model in STOCKED else []
    if found:
        raise CommandError(f"{model.__name__} {values}: {' '.join(found)}")
    rec.save()
    return rec


class Command(BaseCommand):
    help = "Add sample entries to every page of the local database"

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError("Only for the local SQLite database: this one is on a server.")
        if DoublingRecord.objects.filter(dc_no=MARK).exists():
            self.stdout.write("The sample data is already here: nothing was added.")
            return
        owner = get_user_model().objects.filter(is_superuser=True, is_active=True).order_by("pk").first()
        if not owner or Unit.objects.filter(code__in=UNITS).count() != 3:
            raise CommandError("Needs a superuser and the units U1, U2 and U3.")
        self.stdout.write(f"Backup: {self.backup()}")
        random.seed(28)
        self.owner, self.today = owner, timezone.localdate()
        with transaction.atomic():
            for step in (self.lists, self.purchases, self.production, self.job_work, self.transfers, self.sales, self.money,
                         self.expenses, self.attendance, self.costing, self.quality, self.maintenance, self.administration):
                step()
        self.stdout.write(self.style.SUCCESS("Sample data added."))

    def backup(self):
        folder = Path(settings.BASE_DIR) / "backups"
        folder.mkdir(exist_ok=True)
        to = folder / f"before_sample_{timezone.localtime():%Y%m%d_%H%M%S}.sqlite3"
        connection.ensure_connection()
        with closing(sqlite3.connect(to)) as copy:
            connection.connection.backup(copy)
        return to

    def ago(self, days):
        return self.today - timedelta(days=days)

    def lists(self):
        for model, names in ((YarnCount, ["20s", "30s", "40s", "2/40", "2/60"]), (Supplier, ["Sri Murugan Cotton", "KPR Fibres", "Annai Packaging", "Vel Traders"]),
                             (Item, ["Cotton bale", "PSF bale", "Cones", "Cone covers", "Sacks", "Single yarn", "Double yarn"]),
                             (PurchaseCategory, ["Material payable", *PurchaseCategory.YARN, PurchaseCategory.PACKAGING]),
                             (SalesCategory, ["PSF", "VSF", "Wastage"]), (WastageCategory, ["Hard", "Soft", "Sweep"]),
                             (WastageDepartment, ["Blowroom", "Carding", "Drawing", "Simplex", "Spinning", "Autoconer"]),
                             (TransferCategory, ["Bale stock", *TransferCategory.YARN, TransferCategory.PACKAGING]),
                             (WastageName, ["Hard waste", "Soft waste", "Bonda"]), (PartyName, ["Vetri Transport", "Sri Balaji Stores"]),
                             (CostHead, ["Office staff", "Mill staff", "Labour salary", "Maintenance", "Administration"])):
            for name in names:
                model.objects.get_or_create(name=name)
        for order, (code, name) in enumerate((("BR", "Blowroom"), ("CD", "Carding"), ("SP", "Spinning"), ("AC", "Autoconer"), ("OFF", "Office")), 1):
            Department.objects.get_or_create(code=code, defaults={"name": name, "stage_order": order, "is_production": code != "OFF"})

    def purchases(self):
        rows = [("U3", 30, "KPR Fibres", "PSF bale", 20400, 120, "164"), ("U1", 26, "Sri Murugan Cotton", "Cotton bale", 20400, 120, "171.50"),
                ("U2", 22, "Vel Traders", "Cotton bale", 20400, 120, "170"), ("U3", 9, "KPR Fibres", "PSF bale", 23800, 140, "166"),
                ("U1", 4, "Sri Murugan Cotton", "Cotton bale", 8500, 50, "173"), ("U2", 1, "Vel Traders", "PSF bale", 6800, 40, "165")]
        for n, (unit, back, supplier, item, kgs, bales, rate) in enumerate(rows, 1):
            add(PurchaseOrder, unit_id=unit, date=self.ago(back), supplier_id=supplier, item_id=item, description=f"{bales} bales",
                quantity=D(kgs), bag=bales, rate=D(rate), gst_percent=D(5), category_id="Material payable", invoice_number=f"S-B{n:02}")
        n = 0
        for unit in UNITS:
            for item, material, qty, rate in (("Cones", "Cone", 24000, "2.40"), ("Cone covers", "Cone Cover", 24000, "0.65"), ("Sacks", "Sack", 2500, "14.50")):
                n += 1
                add(PurchaseOrder, unit_id=unit, date=self.ago(20 - n), supplier_id="Annai Packaging", item_id=item, quantity=D(qty), rate=D(rate),
                    gst_percent=D(12), category_id=PurchaseCategory.PACKAGING, packaging_material=material, invoice_number=f"S-P{n:02}")
        for n, (unit, back, count, kgs, bags, rate, double) in enumerate((("U1", 16, "40s", 1500, 30, "262", False), ("U2", 12, "30s", 1000, 20, "238", False),
                                                                          ("U1", 8, "2/60", 1200, 24, "334", True), ("U3", 5, "2/40", 900, 18, "296", True)), 1):
            add(PurchaseOrder, unit_id=unit, date=self.ago(back), supplier_id="Vel Traders", item_id="Double yarn" if double else "Single yarn", quantity=D(kgs),
                bag=bags, rate=D(rate), gst_percent=D(5), category_id=PurchaseCategory.DOUBLE_YARN if double else PurchaseCategory.SINGLE_YARN,
                count=count, invoice_number=f"S-Y{n:02}")

    def production(self):
        counts = {"U1": ["30s", "2/60"], "U2": ["20s", "2/40"], "U3": ["40s", "30s"]}
        for back in range(6, -1, -1):
            day = self.ago(back)
            for unit in UNITS:
                if ProductionEntry.objects.filter(unit_id=unit, date=day).exists():
                    continue
                for count in counts[unit]:
                    yarn = random.randint(620, 780)
                    spun = round(yarn * 1.03)
                    add(ProductionEntry, unit_id=unit, date=day, count_id=count, processing_kgs=D(round(yarn * 1.14)), spinning_kgs=D(spun),
                        autoconer_kgs=D(yarn), bags=round(yarn / 50), remarks="Power cut, 40 minutes" if (back, unit) == (2, "U2") else "")
                for department, category in random.sample([("Blowroom", "Soft"), ("Carding", "Soft"), ("Spinning", "Hard"), ("Autoconer", "Hard"), ("Drawing", "Sweep")], 2):
                    add(WastageEntry, unit_id=unit, date=day, department_id=department, category_id=category,
                        kgs=D(random.randint(24, 30) if (back, unit) == (3, "U3") else random.randint(8, 17)))

    def job_work(self):
        rows = [("Lakshmi Doubling", "U1", 24, "2/60", 900, 18, 885, 18), ("Palani Doubling Works", "U2", 18, "2/40", 1200, 24, 1180, 24),
                ("Sakthi Twisters", "U3", 13, "2/60", 1500, 30, 900, 18), ("Lakshmi Doubling", "U1", 7, "2/60", 800, 16, 400, 8),
                ("Palani Doubling Works", "U2", 3, "2/60", 1000, 20, 0, 0), ("Sakthi Twisters", "U3", 1, "2/40", 750, 15, 0, 0)]
        for n, (name, unit, back, count, kgs, bags, got, got_bags) in enumerate(rows, 1):
            add(DoublingRecord, name=name, unit_id=unit, date=self.ago(back), dc_no=f"DC-S{n:02}", count=count, issued_kgs=D(kgs), issued_bags=bags,
                received_kgs=D(got), received_bags=got_bags, received_count=count if got else "", job_charge=D("9.50"))
        rows = [("Annur Spinners", "U3", 21, "40s", 12, 2040, 1790, 36), ("Karur Conversion", "U1", 15, "30s", 15, 2550, 2230, 45),
                ("Annur Spinners", "U2", 8, "20s", 10, 1700, 900, 18), ("Karur Conversion", "U3", 2, "40s", 14, 2380, 0, 0)]
        for n, (name, unit, back, count, bales, kgs, got, bags) in enumerate(rows, 1):
            add(ConversionRecord, name=name, unit_id=unit, date=self.ago(back), dc_no=f"CV-S{n:02}", count=count, bales=bales, issued_kgs=D(kgs),
                received_kgs=D(got), received_bags=bags, job_charge=D(38), remarks="Balance due next week" if 0 < got < kgs * .7 else "")
        for model, rows in ((DoublingWastage, [("Lakshmi Doubling", "DC-S01", "U1", 20, "Hard waste", 7), ("Palani Doubling Works", "DC-S02", "U2", 14, "Hard waste", 9),
                                               ("Sakthi Twisters", "DC-S03", "U3", 9, "Bonda", 6), ("Lakshmi Doubling", "DC-S04", "U1", 2, "Soft waste", 4)]),
                            (ConversionWastage, [("Annur Spinners", "CV-S01", "U3", 17, "Soft waste", 34), ("Karur Conversion", "CV-S02", "U1", 11, "Soft waste", 42),
                                                 ("Karur Conversion", "CV-S02", "U1", 10, "Hard waste", 12), ("Annur Spinners", "CV-S03", "U2", 4, "Bonda", 15)])):
            for name, dc, unit, back, waste, kgs in rows:
                add(model, name=name, dc_no=dc, unit_id=unit, date=self.ago(back), wastage_name_id=waste, received_kgs=D(kgs))
        for name in ("Annur Spinners", "Karur Conversion"):
            for back, material, qty in ((32, "Cone", 5000), (32, "Cone Cover", 5000), (32, "Sack", 130), (6, "Cone", 1200), (6, "Sack", 30)):
                add(PackagingMaterial, conversion_name=name, date=self.ago(back), packaging_material=material, quantity=qty)

    def transfers(self):
        rows = [(12, "U1", "U2", "Bale stock", "", 1700, "", 0), (9, "U2", "U3", TransferCategory.SINGLE_YARN, "", 600, "20s", 12),
                (6, "U1", "U3", TransferCategory.DOUBLE_YARN, "", 400, "2/60", 8), (5, "U1", "U2", TransferCategory.PACKAGING, "Cone", 4000, "", 0),
                (3, "U3", "U1", TransferCategory.SINGLE_YARN, "", 500, "40s", 10), (1, "U2", "U1", TransferCategory.PACKAGING, "Sack", 200, "", 0)]
        for back, sent, to, category, material, qty, count, bags in rows:
            add(Transfer, date=self.ago(back), from_unit_id=sent, to_unit_id=to, category_id=category, packaging_material=material, quantity=D(qty),
                count=count, bags=bags, reason="Balance stock")

    def sales(self):
        rows = [(25, "U1", "Tiruppur Knits", "30s", 900, 252, "Bank Transfer"), (22, "U2", "Salem Fabrics", "20s", 1000, 236, ""), (19, "U3", "Kongu Garments", "40s", 750, 278, "Bank Transfer"),
                (16, "U1", "Erode Handlooms", "40s", 800, 276, ""), (13, "U2", "Lakshmi Textiles", "2/40", 600, 312, "Cash"), (11, "U3", "Tiruppur Knits", "30s", 900, 254, ""),
                (9, "U1", "Kongu Garments", "20s", 700, 238, "Bank Transfer"), (7, "U2", "Erode Handlooms", "40s", 850, 279, ""), (5, "U3", "Salem Fabrics", "20s", 650, 240, "Bank Transfer"),
                (4, "U1", "Lakshmi Textiles", "2/60", 500, 352, ""), (3, "U2", "Tiruppur Knits", "30s", 800, 255, "Bank Transfer"), (2, "U3", "Kongu Garments", "2/60", 300, 354, ""),
                (1, "U1", "Salem Fabrics", "30s", 950, 256, "Bank Transfer"), (0, "U2", "Tiruppur Knits", "20s", 700, 241, ""), (0, "U1", "Erode Handlooms", "40s", 600, 280, "Cash")]
        for n, (back, unit, name, count, kgs, rate, mode) in enumerate(rows, 1):
            add(SalesRecord, date=self.ago(back), unit_id=unit, name=name, invoice=f"INV-S{n:02}", phone_number=CUSTOMERS[name], count=count, kgs=D(kgs), bags=round(kgs / 50),
                rate=D(rate), cgst_percent=D("2.5"), sgst_percent=D("2.5"), payment_terms_status="Paid" if mode else "Unpaid", mode=mode,
                cash_at="HO" if mode == "Cash" else "", category_id="PSF" if n % 3 else "VSF")
        add(SalesRecord, date=self.ago(6), unit_id="U1", name="Salem Fabrics", invoice="INV-S16", phone_number=CUSTOMERS["Salem Fabrics"], kgs=D(320), bags=8, rate=D(42),
            cgst_percent=D("2.5"), sgst_percent=D("2.5"), payment_terms_status="Paid", mode="Cash", cash_at="Mill", category_id="Wastage")
        for back, name, count, kgs in ((14, "Kongu Garments", "2/40", 1000), (9, "Tiruppur Knits", "30s", 1500), (6, "Salem Fabrics", "40s", 800),
                                       (4, "Erode Handlooms", "2/60", 600), (2, "Lakshmi Textiles", "20s", 1200), (0, "Tiruppur Knits", "2/40", 750)):
            add(PendingOrder, requested_date=self.ago(back), name=name, count=count, kgs=D(kgs), bags=round(kgs / 50))

    def money(self):
        rows = [(24, "Sri Murugan Cotton", "Payment", "Bank Transfer", 2000000), (18, "KPR Fibres", "Payment", "Bank Transfer", 2500000), (14, "Vel Traders", "Payment", "Bank Transfer", 1500000),
                (10, "Annai Packaging", "Payment", "Bank Transfer", 90000), (8, "Lakshmi Doubling", "Payment", "Cash", 8000), (6, "Palani Doubling Works", "Payment", "Bank Transfer", 15000),
                (12, "Salem Fabrics", "Receipt", "Bank Transfer", 125000), (5, "Erode Handlooms", "Receipt", "Bank Transfer", 180000), (2, "Tiruppur Knits", "Receipt", "Cash", 60000),
                (1, "KPR Fibres", "Payment", "Bank Transfer", 750000), (0, "Kongu Garments", "Receipt", "Bank Transfer", 95000)]
        for back, name, kind, mode, amount in rows:
            add(PaymentReceipt, date=self.ago(back), name=name, entry_type=kind, mode=mode, amount=D(amount), cash_at="HO" if mode == "Cash" else "")
        if not CurrentBalance.objects.exists():
            saved = CurrentBalance.objects.create(bank_transfer=D(9500000), cash_ho=D(240000), cash_mill=D(85000), entered_by=self.owner)
            # as if entered 30 days ago, so that the entries since then show on the page
            CurrentBalance.objects.filter(pk=saved.pk).update(entered_at=timezone.make_aware(datetime.combine(self.ago(30), time(9))))
        for back, sent, to, amount in ((20, "HO", "Mill", 50000), (9, "HO", "Mill", 40000), (3, "Mill", "HO", 15000)):
            add(CashTransfer, date=self.ago(back), from_place=sent, to_place=to, amount=D(amount), entered_by=self.owner)

    def expenses(self):
        category = {c.name: c for c in ExpenseCategory.objects.filter(active=True)}
        spares, others = category.get("Spares"), category.get("Others")
        if not spares or not others:
            raise CommandError("Needs the expense categories Spares and Others.")
        department, unit = {d.code: d for d in Department.objects.all()}, {u.code: u for u in Unit.objects.all()}
        rows = [(12, "U1", spares, "SP", "Ring travellers", 4200, "UPI", "PAID", "Sri Balaji Stores"), (9, "U2", others, "OFF", "Printer paper and ink", 2650, "CASH", "PAID", "Sri Balaji Stores"),
                (7, "U3", others, "OFF", "Lorry to Tiruppur", 6800, "BANK", "PAID", "Vetri Transport"), (6, "U1", spares, "CD", "Card clothing", 18400, "CHEQUE", "CHEQUE", "Velan Engineering"),
                (5, "U2", spares, "AC", "Splicer parts", 9300, "BANK", "UNPAID", "Velan Engineering"), (4, "U3", others, "OFF", "Tea and snacks", 1850, "CASH", "PAID", "Staff"),
                (3, "U1", others, "OFF", "Lorry to Erode", 5400, "UPI", "UNPAID", "Vetri Transport"), (2, "U2", spares, "SP", "Spindle oil", 3900, "UPI", "PAID", "Sri Balaji Stores"),
                (1, "U3", spares, "BR", "V belts", 2750, "CASH", "PAID", "Velan Engineering"), (0, "U1", others, "OFF", "Diesel for generator", 4600, "CASH", "PAID", "Vetri Transport"),
                (0, "U2", spares, "AC", "Bearings", 12500, "BANK", "UNPAID", "Velan Engineering"), (0, "U3", others, "OFF", "Courier", 480, "CASH", "PAID", "Staff")]
        for n, (back, code, cat, dept, text, amount, mode, status, payee) in enumerate(rows, 1):
            rec = add(Expense, unit=unit[code], date=self.ago(back), category=cat, department=department[dept], description=text, amount=D(amount), payment_mode=mode,
                      payment_status=status, payee=payee, bill_no=f"S-{n:02}", cash_at="Mill" if mode == "CASH" else "", created_by=self.owner)
            if n == len(rows):
                continue                # one stays a draft
            workflow.submit(rec, self.owner)
            rec.refresh_from_db()
            if rec.status == "SUBMITTED" and back:      # today's stays waiting for approval
                workflow.approve(rec, self.owner)

    def attendance(self):
        if not TotalSpindles.objects.exists():
            add(TotalSpindles, spindles=14400)
        for day in (self.ago(27), self.ago(1)):
            for name, salary, unit in (("Ramesh", 32000, None), ("Kavitha", 24000, "U1"), ("Suresh", 23500, "U2"), ("Priya", 22000, "U3")):
                add(OfficeStaff, date=day, name=name, salary=D(salary), unit_id=unit)
            for name, salary, unit in (("Murugan", 21000, "U1"), ("Selvi", 16500, "U1"), ("Kannan", 20500, "U2"), ("Meena", 16000, "U2"), ("Senthil", 21500, "U3"), ("Devi", 16500, "U3")):
                add(MillStaff, date=day, name=name, salary=D(salary), unit_id=unit)
        for back in range(13, -1, -1):
            if not LabourSalary.objects.filter(date=self.ago(back)).exists():
                add(LabourSalary, date=self.ago(back), **{f"unit_{n}": D(random.randrange(20000, 26000, 250)) for n in (1, 2, 3)})
        for back in range(35, -1, -1):
            day = self.ago(back)
            if not ElectricityEntry.objects.filter(date=day).exists():
                made = {u: sum(ProductionEntry.objects.filter(date=day, unit_id=u).values_list("autoconer_kgs", flat=True)) or D(1250) for u in UNITS}
                add(ElectricityEntry, date=day, **{f"unit_{u[1:]}": (made[u] * D(random.randint(295, 345)) / 100).quantize(D(1)) for u in UNITS})

    def costing(self):
        for back in range(6, -1, -1):
            day = self.ago(back)
            labour = LabourSalary.objects.get(date=day)
            for unit in UNITS:
                if CostSheet.objects.filter(date=day, unit_id=unit).exists():
                    continue
                sheet = add(CostSheet, date=day, unit_id=unit, spindles=4800, target_kgs=D(1500))
                for head, amount in (("Office staff", 1900), ("Mill staff", 1450), ("Labour salary", getattr(labour, f"unit_{unit[1:]}")),
                                     ("Maintenance", random.randrange(2500, 4500, 100)), ("Administration", 2200)):
                    add(CostAmount, sheet=sheet, head_id=head, amount=D(amount))

    def quality(self):
        hanks = {"Carding": ("0.1200", "3.4"), "Drawing": ("0.1300", "2.1"), "Simplex": ("0.8500", "4.6"), "Spinning": ("38.5000", "11.8"), "Autoconer": ("38.2000", "12.4")}
        for back in range(9, -1, -1):
            for unit in UNITS:
                for department in QUALITY_DEPARTMENTS:
                    hank, cv = hanks[department]
                    add(QualityEntry, date=self.ago(back), unit_id=unit, department=department, average_hank=(D(hank) * random.randint(97, 103) / 100).quantize(D("0.0001")),
                        average_cv=(D(cv) * random.randint(90, 112) / 100).quantize(D("0.01")), remarks="Recheck sliver" if (back, unit, department) == (1, "U2", "Drawing") else "")

    def maintenance(self):
        jobs = [("Carding", "C-4", "Problem", "Flat strip not lifting"), ("Spinning", "RF-7", "Problem", "Drafting roller noise"), ("Autoconer", "AC-2", "Work", "Splicer cleaning"),
                ("Blowroom", "BR-1", "Work", "Belt tension set"), ("Simplex", "SX-2", "Work", "Flyer oiling"), ("Drawing", "D-3", "Problem", "Coiler jam"),
                ("Spinning", "RF-3", "Work", "Spindle oiling"), ("Carding", "C-2", "Work", "Wire grinding")]
        for back in range(9, -1, -1):
            for i, unit in enumerate(UNITS):
                department, machine, kind, text = jobs[(back * 3 + i) % len(jobs)]
                entry = add(MaintenanceEntry, date=self.ago(back), unit_id=unit, department=department)
                add(MaintenanceLine, entry=entry, machine_no=machine, category=kind, remarks=text, status="Pending" if back < 2 and i != 1 else "Completed")

    def administration(self):
        Config.ensure_defaults()
        for key, value, text in ((RATE_KEY, "8.50", "Power rate, Rs a unit"), *((target_key(u), "3.20", f"EB units a kg, target of {u}") for u in UNITS)):
            Config.objects.get_or_create(key=key, defaults={"value": value, "description": text})
        ApprovalRule.objects.get_or_create(doc_key="expense", defaults={"requires_approval": True, "threshold": D(5000)})
        users = get_user_model()
        for name, first, role, units in (("sample_admin", "Anitha", roles.ADMIN, UNITS), ("sample_accounts", "Bala", roles.ACCOUNTS, UNITS), ("sample_unit1", "Kumar", roles.UNIT_MANAGER, ["U1"]),
                                         ("sample_production", "Ravi", roles.PRODUCTION, ["U2"]), ("sample_quality", "Nandhini", roles.QUALITY, ["U3"])):
            if users.objects.filter(username=name).exists():
                continue
            user = users(username=name, first_name=first)
            user.set_unusable_password()        # only to fill the Logins page: nobody can sign in with it
            user.save()
            profile, _ = UserProfile.objects.update_or_create(user=user, defaults={"role": role})
            profile.units.set(Unit.objects.filter(code__in=units))
