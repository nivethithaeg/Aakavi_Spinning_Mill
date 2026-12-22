"""Demo data for training / UAT: 3 units, masters, one user per role and a set of
posted transactions created through the normal workflow (so every figure is
ledger-based). All quantities are illustrative.

    python manage.py seed_demo            (password for all demo users: Aakavi@123)
"""
import datetime
import random
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core import roles, workflow
from core.models import Department, Store, Unit, UserProfile

PWD = "Aakavi@123"
D = Decimal


def run(doc, user):
    workflow.submit(doc, user)
    doc.refresh_from_db()
    if doc.status == "SUBMITTED":
        workflow.approve(doc, user)
    doc.refresh_from_db()
    return doc


class Command(BaseCommand):
    help = "Load demo masters, users and transactions"

    @transaction.atomic
    def handle(self, *args, **o):
        from conversion.models import ConversionAck, ConversionDispatch, ConversionReturn, ConversionWaste
        from expenses.models import Expense
        from hr.models import Attendance, Employee
        from inventory.models import OpeningStock, OpeningStockLine, StockIssue, StockIssueLine
        from jobwork.models import DoublingDispatch, DoublingReceipt
        from maintenance.models import Breakdown, PMSchedule
        from masters.models import UOM, ExpenseCategory, Item, ItemType, Machine, Party, Shift, WasteCategory, YarnCount
        from production.models import ProductionConsumption, ProductionEntry, WastageEntry
        from quality.models import QualityTest
        from trade.models import GoodsReceipt, GoodsReceiptLine, SalesInvoice, SalesInvoiceLine, Voucher
        from transfers.models import StockTransfer, StockTransferLine, TransferReceipt, TransferReceiptLine

        if Unit.objects.exists():
            self.stdout.write(self.style.WARNING("Data already present - seed_demo skipped."))
            return
        call_command("erp_setup")
        random.seed(7)
        today = timezone.localdate()

        units = []
        for i, name in enumerate(["Unit 1", "Unit 2", "Unit 3"], 1):
            u = Unit.objects.create(code=f"U{i}", name=f"AAKAVI {name}", legal_entity="AAKAVI Spinning Mills",
                                    address=f"Unit {i} premises")
            Store.objects.create(unit=u, code="MAIN", name="Main store")
            Store.objects.create(unit=u, code="YARN", name="Yarn godown")
            units.append(u)
        u1, u2, u3 = units

        # users
        # The owner is read-only: staff (to open Administration) with view permissions only, not a superuser.
        from django.contrib.auth.models import Permission
        owner = User.objects.create_user("owner", "", PWD, first_name="Owner", is_staff=True)
        owner.user_permissions.set(Permission.objects.filter(content_type__app_label__in=["auth", "core"],
                                                             codename__startswith="view_"))
        UserProfile.objects.update_or_create(user=owner, defaults={"role": roles.OWNER, "all_units": True, "allow_negative_stock": False})
        for uname, role, ulist, staff in [
            ("admin", roles.ADMIN, units, True), ("manager", roles.UNIT_MANAGER, [u1], False),
            ("manager2", roles.UNIT_MANAGER, [u2], False), ("accounts", roles.ACCOUNTS, units, False),
            ("stores1", roles.STORES, [u1], False), ("stores2", roles.STORES, [u2], False),
            ("prod1", roles.PRODUCTION, [u1], False), ("hr", roles.HR, units, False), ("lab1", roles.QUALITY, [u1], False),
            ("doubling_supervisor", roles.DOUBLING_SUPERVISOR, [u1], False),
        ]:
            usr = User.objects.create_user(uname, "", PWD, is_staff=staff)
            p, _ = UserProfile.objects.get_or_create(user=usr)
            p.role = role
            p.save()
            p.units.set(ulist)
            if role == roles.ADMIN:
                from django.contrib.auth.models import Permission
                usr.user_permissions.set(Permission.objects.filter(content_type__app_label__in=["auth", "core"]))

        kg = UOM.objects.get(code="KG")
        nos = UOM.objects.get(code="NOS")
        roll = UOM.objects.get(code="ROLL")
        counts = {}
        for c, ne, ply in [("40s", 40, 1), ("60s", 60, 1), ("2/42", 21, 2), ("2/50", 25, 2), ("2/57", 28.5, 2), ("2/60", 30, 2)]:
            counts[c] = YarnCount.objects.create(code=c, ne=D(str(ne)), ply=ply, construction="Combed compact")
        fibre = Item.objects.create(code="FIB-SHANKAR6", name="Cotton fibre - Shankar-6", item_type=ItemType.FIBRE, uom=kg,
                                    package_uom="bale", kg_per_package=D("170"), hsn="5201", gst_rate=5, reorder_level=20000)
        fibre2 = Item.objects.create(code="FIB-MCU5", name="Cotton fibre - MCU-5", item_type=ItemType.FIBRE, uom=kg,
                                     package_uom="bale", kg_per_package=D("170"), hsn="5201", gst_rate=5, reorder_level=10000)
        single = Item.objects.create(code="SY-CCM", name="Single yarn - combed compact", item_type=ItemType.SINGLE_YARN, uom=kg,
                                     package_uom="cone", kg_per_package=D("1.89"), hsn="5205", gst_rate=5)
        double = Item.objects.create(code="DY-CCM", name="Double yarn - combed compact TFO", item_type=ItemType.DOUBLE_YARN, uom=kg,
                                     package_uom="cone", kg_per_package=D("1.89"), hsn="5205", gst_rate=5)
        sliver = Item.objects.create(code="WIP-SLV", name="Carded sliver (WIP)", item_type=ItemType.WIP, uom=kg)
        pk = {}
        for code, name, u, rl in [("PK-CONE", "Paper cones", nos, 20000), ("PK-CTN", "Cartons", nos, 800), ("PK-PP", "PP bags", nos, 1000),
                                  ("PK-FILM", "Stretch film", roll, 20), ("PK-LBL", "Labels / cone plugs", nos, 5000),
                                  ("PK-STRAP", "Strapping", roll, 10), ("PK-PAL", "Pallets", nos, 30)]:
            pk[code] = Item.objects.create(code=code, name=name, item_type=ItemType.PACKING, uom=u, gst_rate=18, reorder_level=rl)

        sup = Party.objects.create(code="SUP01", name="Sri Murugan Cotton Traders", is_supplier=True, credit_days=30, phone="9000000001")
        sup2 = Party.objects.create(code="SUP02", name="Kovai Packaging Co.", is_supplier=True, credit_days=45)
        cust = Party.objects.create(code="CUS01", name="Tiruppur Knit Fabrics", is_customer=True, credit_days=30)
        cust2 = Party.objects.create(code="CUS02", name="Erode Weaving Mills", is_customer=True, credit_days=45)
        dbl = Party.objects.create(code="DBL01", name="Lakshmi Doubling Works", is_doubler=True, default_job_rate=D("9.50"))
        dbl2 = Party.objects.create(code="DBL02", name="Sakthi TFO Twisters", is_doubler=True, default_job_rate=D("10.00"))
        cnv = Party.objects.create(code="CNV01", name="Palani Conversion Spinners", is_converter=True, default_job_rate=D("38.00"))
        Party.objects.create(code="TRN01", name="KPN Transport", is_transporter=True)

        dept = {d.code: d for d in Department.objects.all()}
        shifts = list(Shift.objects.filter(code__in=["A", "B", "C"]).order_by("start_time"))
        machines = {}
        for u in units:
            machines[(u.pk, "BR")] = Machine.objects.create(unit=u, department=dept["BR"], code="BR1", name="Blowroom line 1", target_kg_per_shift=D("3200"))
            for n in range(1, 4):
                machines[(u.pk, f"RF{n}")] = Machine.objects.create(unit=u, department=dept["RF"], code=f"RF{n}", name=f"Ring frame {n}",
                                                                    spindles=1200, target_kg_per_shift=D("260"))
            machines[(u.pk, "WD1")] = Machine.objects.create(unit=u, department=dept["WD"], code="WD1", name="Autoconer 1", target_kg_per_shift=D("750"))
            PMSchedule.objects.create(machine=machines[(u.pk, "RF1")], task="Spindle oiling", frequency_days=30,
                                      last_done=today - datetime.timedelta(days=35))

        # employees
        names = ["Murugan", "Selvi", "Kannan", "Lakshmi", "Ravi", "Meena", "Arun", "Kavitha", "Senthil", "Priya", "Bala", "Devi"]
        emp_by_unit = {}
        n = 1
        for u in units:
            emp_by_unit[u.pk] = []
            for i, nm in enumerate(names):
                dcode = ["BR", "CD", "RF", "RF", "RF", "WD", "WD", "PK", "MNT", "QC", "STR", "SEC"][i]
                e = Employee.objects.create(code=f"E{n:04d}", name=f"{nm} {u.code}", joining_date=today - datetime.timedelta(days=400 + i),
                                            unit=u, department=dept[dcode], designation="Supervisor" if i == 0 else "Operator",
                                            shift=shifts[i % 3], device_id=f"{u.code}{n:04d}", wage_basis="DAILY" if i % 3 else "MONTHLY",
                                            basic=D("18000"), daily_rate=D("650"), ot_rate_per_hour=D("90"))
                Employee.objects.filter(pk=e.pk).update(status="ACTIVE")
                emp_by_unit[u.pk].append(e)
                n += 1

        # opening stock
        for u in units:
            op = OpeningStock.objects.create(unit=u, date=today - datetime.timedelta(days=20), created_by=owner, remarks="Opening balance")
            OpeningStockLine.objects.create(doc=op, item=fibre, lot="L-OP", qty=D("60000"), packages=353)
            OpeningStockLine.objects.create(doc=op, item=single, count=counts["2/42"], qty=D("1000"))
            OpeningStockLine.objects.create(doc=op, item=single, count=counts["2/50"], qty=D("500"))
            for code, q in [("PK-CONE", 30000), ("PK-CTN", 1500), ("PK-PP", 2000), ("PK-FILM", 40), ("PK-LBL", 8000), ("PK-STRAP", 25), ("PK-PAL", 60)]:
                OpeningStockLine.objects.create(doc=op, item=pk[code], qty=D(q))
            run(op, owner)

        # purchase
        grn = GoodsReceipt.objects.create(unit=u1, date=today - datetime.timedelta(days=10), party=sup, invoice_no="SMT/887",
                                          created_by=owner)
        GoodsReceiptLine.objects.create(doc=grn, item=fibre2, lot="L-MCU-01", qty=D("17000"), packages=100, rate=D("162"), gst_pct=5)
        run(grn, owner)

        # 14 days of production + wastage
        wc = {w.name: w for w in WasteCategory.objects.all()}
        for back in range(14, -1, -1):
            d = today - datetime.timedelta(days=back)
            for u in units:
                for s in shifts:
                    for rf in ("RF1", "RF2", "RF3"):
                        cnt = counts["2/42"] if rf != "RF3" else counts["2/50"]
                        kgp = D(random.randint(215, 275))
                        p = ProductionEntry.objects.create(unit=u, date=d, shift=s, department=dept["RF"], machine=machines[(u.pk, rf)],
                                                           output_item=single, count=cnt, lot=f"P{d:%m%d}", production_kg=kgp,
                                                           packages=int(kgp / D("1.89")), downtime_minutes=random.choice([0, 0, 15, 30]),
                                                           supervisor=emp_by_unit[u.pk][0], created_by=owner)
                        ProductionConsumption.objects.create(doc=p, item=fibre, lot="L-OP", qty=(kgp * D("1.16")).quantize(D("0.001")))
                        run(p, owner)
                for wname, wd, q in [("Blowroom droppings", "BR", 18), ("Card flat strips", "CD", 26), ("Ring frame hard waste", "RF", 9),
                                     ("Pneumafil waste", "PN", 14), ("Winding hard waste", "WD", 5)]:
                    w = WastageEntry.objects.create(unit=u, date=d, department=dept[wd], category=wc[wname],
                                                    qty=D(q + random.randint(0, 8)), created_by=owner)
                    run(w, owner)

        # packing issue
        iss = StockIssue.objects.create(unit=u1, kind="ISSUE", purpose="PACKING", department=dept["PK"], created_by=owner)
        StockIssueLine.objects.create(doc=iss, item=pk["PK-CONE"], qty=D("9000"))
        StockIssueLine.objects.create(doc=iss, item=pk["PK-CTN"], qty=D("760"))
        run(iss, owner)

        # sales
        for u, c in [(u1, cust), (u2, cust2)]:
            inv = SalesInvoice.objects.create(unit=u, party=c, date=today, vehicle_no="TN 38 AB 1234", created_by=owner)
            SalesInvoiceLine.objects.create(doc=inv, item=single, count=counts["2/42"], qty=D("500"), packages=264, rate=D("285"), gst_pct=5)
            run(inv, owner)
        # older invoices so each customer has more than one bill in Receivables
        for u, c, back, qty, rate in [(u2, cust2, 38, D("300"), D("290")), (u1, cust, 12, D("200"), D("288"))]:
            inv = SalesInvoice.objects.create(unit=u, party=c, date=today - datetime.timedelta(days=back),
                                              vehicle_no="TN 38 CD 5678", created_by=owner)
            SalesInvoiceLine.objects.create(doc=inv, item=single, count=counts["2/42"], qty=qty, packages=int(qty / D("1.89")),
                                            rate=rate, gst_pct=5)
            run(inv, owner)
        v = Voucher.objects.create(unit=u1, voucher_type="RECEIPT", party=cust, amount=D("50000"), mode="BANK", reference="UTR123", created_by=owner)
        run(v, owner)

        # doubling: 2000 kg issued, partial receipt 1950 + 20 waste -> 30 pending
        dd = DoublingDispatch.objects.create(unit=u1, date=today - datetime.timedelta(days=12), party=dbl, item=single, count=counts["2/42"],
                                             qty=D("2000"), packages=1058, expected_count=counts["2/42"], job_rate=D("9.50"),
                                             expected_return_date=today - datetime.timedelta(days=2), created_by=owner)
        run(dd, owner)
        dr = DoublingReceipt.objects.create(unit=u1, date=today - datetime.timedelta(days=4), dispatch=dd, item=double, count=counts["2/42"],
                                            received_kg=D("1950"), wastage_kg=D("20"), wastage_returned=True,
                                            waste_category=wc["Doubling waste"], party_challan_no="LDW-55", created_by=owner)
        run(dr, owner)
        dd2 = DoublingDispatch.objects.create(unit=u2, date=today - datetime.timedelta(days=3), party=dbl2, item=single, count=counts["2/50"],
                                              qty=D("800"), job_rate=D("10"), expected_return_date=today + datetime.timedelta(days=7), created_by=owner)
        run(dd2, owner)

        # conversion: 10,000 kg fibre -> 9,000 yarn + 700 waste -> 300 pending
        cd = ConversionDispatch.objects.create(unit=u3, date=today - datetime.timedelta(days=25), party=cnv, fibre_item=fibre, lot="L-OP",
                                               bale_count=59, gross_kg=D("10150"), net_kg=D("10000"), intended_item=single,
                                               intended_count=counts["40s"], conversion_rate=D("38"),
                                               expected_return_date=today - datetime.timedelta(days=5), created_by=owner)
        run(cd, owner)
        run(ConversionAck.objects.create(unit=u3, dispatch=cd, date=today - datetime.timedelta(days=24), received_kg=D("10000"),
                                         bales_received=59, created_by=owner), owner)
        cr = ConversionReturn.objects.create(unit=u3, dispatch=cd, date=today - datetime.timedelta(days=6), yarn_item=single,
                                             count=counts["40s"], lot="CNV-01", yarn_kg=D("9000"), created_by=owner)
        ConversionWaste.objects.create(doc=cr, category=wc["Comber noil"], qty=D("500"), disposition="RETURNED")
        ConversionWaste.objects.create(doc=cr, category=wc["Sweeping / other"], qty=D("200"), disposition="RETAINED")
        run(cr, owner)

        # inter-unit transfer: U1 -> U2 5,000 kg fibre, U2 acknowledges 4,980
        tr = StockTransfer.objects.create(unit=u1, to_unit=u2, date=today - datetime.timedelta(days=1), transporter="KPN Transport",
                                          vehicle_no="TN 33 X 4455", created_by=owner)
        StockTransferLine.objects.create(doc=tr, item=fibre2, lot="L-MCU-01", qty=D("5000"), packages=29)
        run(tr, owner)
        rec = TransferReceipt.objects.create(unit=u2, transfer=tr, date=today, damage_remarks="1 bale torn", created_by=owner)
        TransferReceiptLine.objects.create(doc=rec, item=fibre2, lot="L-MCU-01", qty=D("4980"), packages=29)
        run(rec, owner)
        tr2 = StockTransfer.objects.create(unit=u3, to_unit=u1, date=today, created_by=owner)
        StockTransferLine.objects.create(doc=tr2, item=single, count=counts["40s"], lot="CNV-01", qty=D("1000"))
        run(tr2, owner)

        # expenses
        cats = {c.name: c for c in ExpenseCategory.objects.all()}
        for u in units:
            for back, cat, desc, amt, mode in [(2, "Electricity", "EB bill", 3800, "BANK"), (1, "Canteen", "Canteen provisions", 2450, "CASH"),
                                              (0, "Lorry hire", "Yarn delivery", 4200, "CASH"), (0, "Machine parts", "Ring frame spindles", 18500, "BANK")]:
                e = Expense.objects.create(unit=u, date=today - datetime.timedelta(days=back), category=cats[cat], description=desc,
                                           amount=D(amt), payment_mode=mode, payee="Local vendor", created_by=owner)
                workflow.submit(e, owner)     # above-limit ones wait for approval

        # attendance for last 7 days
        for back in range(7, -1, -1):
            d = today - datetime.timedelta(days=back)
            for u in units:
                for e in emp_by_unit[u.pk]:
                    st = random.choices(["P", "P", "P", "P", "P", "P", "A", "L", "HD"])[0]
                    sh = e.shift
                    a = Attendance(employee=e, date=d, status=st, shift=sh, entered_by=owner, source="BIOMETRIC",
                                   approved=back > 0, approved_by=owner if back > 0 else None)
                    if st in ("P", "HD"):
                        a.in_time = (datetime.datetime.combine(d, sh.start_time) + datetime.timedelta(minutes=random.randint(-10, 25))).time()
                        if not (back == 0 and random.random() < 0.1):
                            hrs = 8 if st == "P" else 4
                            a.out_time = (datetime.datetime.combine(d, sh.start_time) + datetime.timedelta(hours=hrs, minutes=random.randint(0, 90))).time()
                        a.compute_from_punches(10)
                        if st == "HD":
                            a.status = "HD"
                    a.save()

        QualityTest.objects.create(unit=u1, item=single, count=counts["2/42"], lot=f"P{today:%m%d}", csp=D("2450"), u_pct=D("9.8"),
                                   cv_pct=D("12.4"), ipi=95, hairiness=D("5.1"), actual_count=D("41.8"), result="PASS", tested_by=owner)
        QualityTest.objects.create(unit=u1, item=single, count=counts["2/50"], lot=f"P{today:%m%d}", csp=D("2150"), u_pct=D("12.6"),
                                   cv_pct=D("15.8"), ipi=180, result="HOLD", remarks="High IPI - retest", tested_by=owner)
        Breakdown.objects.create(unit=u1, machine=machines[(u1.pk, "RF2")], start=timezone.now() - datetime.timedelta(hours=5),
                                 end=timezone.now() - datetime.timedelta(hours=3), problem="Drafting roller bearing failure",
                                 action_taken="Bearing replaced", spares_cost=D("2400"), labour_cost=D("500"), status="CLOSED", created_by=owner)

        self.stdout.write(self.style.SUCCESS(f"Demo data loaded. Users: owner, admin, manager, manager2, accounts, stores1, stores2, prod1, hr, lab1, doubling_supervisor - password {PWD}"))
