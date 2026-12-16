import datetime
"""Run:  python manage.py test"""
import re
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase

from core import roles
from core.models import UserProfile
from sales.models import SalesCategory, SalesRecord


class SalesRecordTests(TestCase):
    def setUp(self):
        self.users = {}
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("accounts", roles.ACCOUNTS), ("hr", roles.HR)):
            self.users[name] = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=self.users[name], role=role)
        self.client.force_login(self.users["admin"])
        self.data = dict(date="2026-12-15", name="Ravi", invoice="A-1", phone_number="9876543210", count="", kgs="100.5",
                         rate="210.25", cgst_percent="2.5", sgst_percent="2.5", payment_terms_status="Unpaid", category="PSF")

    def test_owner_and_admin_can_do_everything(self):
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.assertContains(self.client.get("/"), "Group dashboard")
            self.assertRedirects(self.client.post("/sales-record/new/", dict(self.data, total_amount="1")), "/sales-record/")
            r = SalesRecord.objects.get()
            self.assertEqual((r.basic_amount, r.cgst, r.sgst, r.total_amount),
                             (D("21130.13"), D("528.25"), D("528.25"), D("22186.63")))
            self.client.post(f"/sales-record/{r.pk}/edit/", dict(self.data, kgs="10", rate="100", count="2/42"))
            self.client.post(f"/sales-record/{r.pk}/paid/")
            r.refresh_from_db()
            self.assertEqual((r.total_amount, r.count, r.payment_terms_status), (D("1050.00"), "2/42", "Paid"))
            for q in ("", "?q=Ravi&category=PSF&payment=Paid&date_from=2026-12-01", "?date_to=bad", "?date_to=2026-13-45",
                      "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get("/sales-record/" + q).status_code, 200, q)
            self.client.post(f"/sales-record/{r.pk}/delete/")
            self.assertEqual(SalesRecord.objects.count(), 0)

    def test_everything_except_count_is_mandatory(self):
        bad = [(n, "") for n in self.data if n != "count"] + [("phone_number", "12345"), ("kgs", "0"), ("rate", "-5")]
        for name, value in bad:
            page = self.client.post("/sales-record/new/", dict(self.data, **{name: value}))
            self.assertIn(name, page.context["form"].errors)
        self.assertEqual(SalesRecord.objects.count(), 0)

    def test_added_category_is_offered_next_time(self):
        self.assertEqual(self.client.post("/sales-category/add/", {"name": " Open  End "}).json()["name"], "Open End")
        self.client.post("/sales-category/add/", {"name": "open end"})
        self.assertEqual(self.client.post("/sales-category/add/", {"name": " "}).status_code, 400)
        self.assertEqual(sorted(SalesCategory.objects.values_list("name", flat=True)),
                         ["Open End", "PSF", "Solar", "VSF", "Wastage"])
        self.assertContains(self.client.get("/sales-record/new/"), ">Open End</option>")

    def test_other_roles(self):
        self.client.post("/sales-record/new/", self.data)
        pk = SalesRecord.objects.get().pk
        self.client.force_login(self.users["accounts"])
        self.assertEqual(self.client.post(f"/sales-record/{pk}/delete/").status_code, 403)
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/sales-record/").status_code, 403)

    def test_old_bookmarks_lead_to_the_new_page(self):
        self.assertRedirects(self.client.get("/d/so/new/"), "/sales-record/new/")
        for url in ("/d/so/", "/d/so/3/", "/d/invoice/", "/r/party/", "/reports/"):
            self.assertRedirects(self.client.get(url), "/")

    def test_every_menu_link_opens_for_owner_and_admin(self):
        from django.contrib.auth.models import Permission
        perms = Permission.objects.filter(content_type__app_label__in=["auth", "core"])
        menus = []
        for name in ("owner", "admin"):
            User.objects.filter(username=name).update(is_staff=True)
            self.users[name].user_permissions.set(perms)
            self.client.force_login(self.users[name])
            ctx = self.client.get("/sales-record/").context
            links = [t[1] for t in ctx["top_menu"]] + [i[1] for _, items in ctx["menu"] for i in items if i[1]]
            self.assertEqual(len(links), len(set(links)))
            for url in links:
                self.assertEqual(self.client.get(url).status_code, 200, url)
            menus.append(links)
        self.assertEqual(menus[0], menus[1])
        self.assertEqual([i[0] for i in dict(ctx["menu"])["Sales"]], ["Sales Record"])
        self.assertEqual([(i[0], i[2]) for i in dict(ctx["menu"])["Accounts"]],
                         [("Daily expenses", False), ("Outstanding & ageing", False), ("Receivable", True),
                          ("Payable", True), ("Payment / Receipt", False)])
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.get("/page/quality-tests/").status_code, 403)


class DoublingTests(TestCase):
    def setUp(self):
        from core.models import Unit
        self.units = [Unit.objects.create(code=f"U{i}", name=f"Unit {i}") for i in (1, 2, 3)]
        self.users = {}
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("stores", roles.STORES)):
            self.users[name] = User.objects.create_user(name, "", "x")
            p = UserProfile.objects.create(user=self.users[name], role=role)
            p.units.set(self.units[:1])
        self.data = dict(date="2026-12-15", name="Lakshmi Doubling", dc_no="DC-1", unit="U2", issued_kgs="1000", count="2/42",
                         received_kgs="", job_charge="9.50", remarks="")

    def test_pending_and_payment_are_calculated(self):
        from doubling.models import DoublingRecord
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            form = self.client.get("/doubling/new/")
            self.assertNotIn("pending_kgs", form.context["form"].fields)
            self.assertNotIn("payment", form.context["form"].fields)
            for n in "123":
                self.assertContains(form, f'<option value="U{n}">{n}</option>')
            self.client.post("/doubling/new/", dict(self.data, payment="5", pending_kgs="5"))
            r = DoublingRecord.objects.get()
            self.assertEqual((r.pending_kgs, r.payment), (D("1000"), D("0")))
            self.client.post(f"/doubling/{r.pk}/edit/", dict(self.data, received_kgs="950.5"))
            r.refresh_from_db()
            self.assertEqual((r.pending_kgs, r.payment), (D("49.5"), D("9029.75")))
            for q in ("", "?q=DC-1&unit=U2&pending=yes&date_from=2026-12-01", "?date_to=2026-13-45", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get("/doubling/" + q).status_code, 200, q)
            self.client.post(f"/doubling/{r.pk}/delete/")
            self.assertEqual(DoublingRecord.objects.count(), 0)

    def test_wrong_entries_are_refused(self):
        self.client.force_login(self.users["admin"])
        for name, value in (("name", ""), ("dc_no", ""), ("unit", ""), ("issued_kgs", "0"), ("job_charge", ""), ("received_kgs", "1001")):
            page = self.client.post("/doubling/new/", dict(self.data, **{name: value}))
            self.assertIn(name, page.context["form"].errors)

    def test_conversion(self):
        from conversion.models import ConversionRecord
        data = dict(self.data, name="Palani", bales="20", received_bags="")
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            fields = self.client.get("/conversion/new/").context["form"].fields
            self.assertEqual(list(fields), ["date", "name", "dc_no", "unit", "bales", "issued_kgs", "count", "received_kgs",
                                            "received_bags", "job_charge", "remarks"])
            for field, value in (("bales", ""), ("bales", "0"), ("received_kgs", "1001"), ("received_bags", "-1")):
                page = self.client.post("/conversion/new/", dict(data, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            self.client.post("/conversion/new/", data)
            r = ConversionRecord.objects.get()
            self.assertEqual((r.bales, r.received_bags, r.pending_kgs, r.payment), (20, 0, D("1000"), D("0")))
            self.client.post(f"/conversion/{r.pk}/edit/", dict(data, received_kgs="900", received_bags="18"))
            r.refresh_from_db()
            self.assertEqual((r.received_bags, r.pending_kgs, r.payment), (18, D("100"), D("8550.00")))
            for q in ("", "?q=Palani&unit=U2&pending=yes", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get("/conversion/" + q).status_code, 200, q)
            self.assertEqual(dict(self.client.get("/conversion/").context["totals"])["bales"], 20)
            self.client.post(f"/conversion/{r.pk}/delete/")
            self.assertEqual(ConversionRecord.objects.count(), 0)

    def test_packaging_pending_follows_received_bags(self):
        from conversion.models import ConversionRecord, PackagingMaterial
        conv = dict(self.data, name="Palani", bales="20", received_kgs="100", received_bags="1")
        url = "/packaging-materials/"

        def pending():
            return [(r.packaging_material, r.quantity, r.pending) for r in self.client.get(url).context["page"]]

        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.client.post("/conversion/new/", conv)
            self.client.post("/conversion/new/", dict(conv, name="Somebody else", received_bags="9"))
            entry = dict(conversion_name=" palani ", date="2026-12-15", packaging_material="Cone", quantity="100")
            self.client.post(url + "new/", entry)
            self.assertEqual(pending(), [("Cone", 100, 60)])                # the example: 100 - 1 bag x 40
            rec = ConversionRecord.objects.get(name="Palani")
            self.client.post(f"/conversion/{rec.pk}/edit/", dict(conv, received_bags="2"))
            self.assertEqual(pending(), [("Cone", 100, 20)])                # follows the bag count
            self.client.post(url + "new/", dict(entry, packaging_material="Cone Cover"))
            self.client.post(url + "new/", dict(entry, packaging_material="Sack", quantity="10"))
            self.assertEqual(pending(), [("Sack", 10, 8), ("Cone Cover", 100, 20), ("Cone", 100, 20)])
            self.client.post(f"/conversion/{rec.pk}/edit/", dict(conv, received_bags="3"))
            self.client.post(url + "new/", dict(entry, date="2026-12-16"))  # second lot: bags are deducted only once
            self.assertEqual([p for p in pending() if p[0] == "Cone"], [("Cone", 100, 80), ("Cone", 100, 0)])
            self.client.post(f"/conversion/{rec.pk}/edit/", dict(conv, received_bags="6"))
            self.assertEqual([p[2] for p in pending() if p[0] == "Cone"], [-40, 0])
            self.assertEqual(self.client.get(url + "new/").context["balances"]["palani"], {"Cone": -40, "Cone Cover": -140, "Sack": 4})
            for q in ("?q=PALANI&material=Sack&date_from=2026-12-01", "?date_to=2026-13-45", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(url + q).status_code, 200, q)
            for field in entry:
                page = self.client.post(url + "new/", dict(entry, **{field: ""}))
                self.assertEqual(list(page.context["form"].errors), [field])
            for p in PackagingMaterial.objects.all():
                self.assertEqual(self.client.get(f"{url}{p.pk}/edit/").status_code, 200)
                self.client.post(f"{url}{p.pk}/delete/")
            self.assertEqual(PackagingMaterial.objects.count(), 0)
            ConversionRecord.objects.all().delete()

    def test_wastage_above_norms_raises_an_alert(self):
        from doubling.models import DoublingRecord, DoublingWastage, WastageName
        WastageName.objects.create(name="Hard waste")
        url = "/doubling-wastage/"
        entry = dict(name=" lakshmi  doubling", dc_no="dc-1", date="2026-12-15", wastage_name="Hard waste", received_kgs="7")

        def alerts():
            found = self.client.get("/alerts/menu/").context["alerts"]
            self.assertEqual(self.client.get("/alerts/").context["alerts"], found)
            return [a[2] for a in found]

        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.client.post("/doubling/new/", dict(self.data, received_kgs="1000"))
            self.client.post("/doubling/new/", dict(self.data, dc_no="DC-2", received_kgs="500"))
            self.assertContains(self.client.get(url), "Norms: 0.7%")
            self.assertNotContains(self.client.post(url + "new/", entry, follow=True), "above")
            self.assertEqual(alerts(), [])                                  # 1000 x 0.7% = 7, equal is fine
            page = self.client.post(url + "new/", dict(entry, received_kgs="0.01"), follow=True)
            self.assertContains(page, "Above norms")
            self.assertEqual(alerts(), ["lakshmi  doubling, DC dc-1: wastage 7.01 kgs is above the 0.7% norm. Allowed 7 kgs "
                                        "(1000 kgs received), excess 0.01 kgs."])
            link = self.client.get("/alerts/").context["alerts"][0][3]
            self.assertEqual(len(self.client.get(link).context["page"]), 2)
            rec = DoublingRecord.objects.get(dc_no="DC-1")
            rec.issued_kgs = rec.received_kgs = D("1100")
            rec.save()
            self.assertEqual(alerts(), [])                                  # follows the Received Kgs
            # without a DC No. the party's total wastage is compared with its total received: 1600 x 0.7% = 11.2
            self.client.post(url + "new/", dict(entry, dc_no="", received_kgs="4.19"))
            self.assertEqual(alerts(), [])
            self.client.post(url + "new/", dict(entry, dc_no="", received_kgs="0.01"))
            self.assertEqual(len(alerts()), 1)
            DoublingWastage.objects.all().delete()
            self.client.post(url + "new/", dict(entry, name="Nobody", dc_no="X"))
            self.assertIn("no Received Kgs found", alerts()[0])
            DoublingWastage.objects.all().delete()
            DoublingRecord.objects.all().delete()
        self.client.logout()
        self.assertEqual(self.client.get("/alerts/menu/").status_code, 302)

    def test_conversion_wastage_norm_is_3_percent(self):
        from conversion.models import ConversionRecord, ConversionWastage
        from doubling.models import WastageName
        WastageName.objects.create(name="Hard waste")
        url = "/conversion-wastage/"
        entry = dict(name="Palani", dc_no="DC-1", date="2026-12-15", wastage_name="Hard waste", received_kgs="30")
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            # the same name and DC in doubling must not count here
            self.client.post("/doubling/new/", dict(self.data, name="Palani", received_kgs="1000"))
            self.client.post("/conversion/new/", dict(self.data, name="Palani", bales="20", received_kgs="1000"))
            self.assertContains(self.client.get(url), "Norms: 3%")
            self.client.post(url + "new/", entry)
            self.assertEqual(self.client.get("/alerts/menu/").context["alerts"], [])        # 1000 x 3% = 30
            page = self.client.post(url + "new/", dict(entry, received_kgs="1"), follow=True)
            self.assertContains(page, "Above norms")
            self.assertEqual(self.client.get("/alerts/").context["alerts"], [(
                "serious", "Conversion Wastage", "Palani, DC DC-1: wastage 31 kgs is above the 3% norm. Allowed 30 kgs "
                "(1000 kgs received), excess 1 kgs.", "/conversion-wastage/?q=DC-1")])
            ConversionWastage.objects.all().delete()
            ConversionRecord.objects.all().delete()

    def test_purchase_order(self):
        from purchase.models import PurchaseOrder
        url = "/purchase-orders/"
        data = dict(unit="U2", date="2026-12-15", supplier="Sri Mills", item="Cotton bale", description="", quantity="10.5", bag="", rate="99.99",
                    gst_percent="5", category="Material payable", invoice_number="P-1", remarks="")
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            for kind, value in (("supplier", "Sri Mills"), ("item", "Cotton bale"), ("category", "Dyes")):
                self.assertEqual(self.client.post(f"{url}add/{kind}/", {"name": value}).json()["id"], value)
            form = self.client.get(url + "new/")
            self.assertNotIn("total_payment", form.context["form"].fields)
            self.assertEqual([str(c[1]) for c in form.context["form"].fields["unit"].choices][1:], ["1", "2", "3"])
            self.assertEqual([c[1] for c in form.context["form"].fields["category"].choices][1:],
                             ["Material payable", "Packaging material", "Dyes"])
            optional = ("description", "remarks", "bag")
            for field, value in [(f, "") for f in data if f not in optional] + [("quantity", "0"), ("gst_percent", "-1"), ("bag", "-1"), ("bag", "1.5")]:
                page = self.client.post(url + "new/", dict(data, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            pack = dict(data, category="Packaging material")
            for bad in ("", "Box"):
                page = self.client.post(url + "new/", dict(pack, packaging_material=bad))
                self.assertEqual(list(page.context["form"].errors), ["packaging_material"])
            self.client.post(url + "new/", dict(pack, packaging_material="Cone Cover"))
            po = PurchaseOrder.objects.get()
            self.assertEqual(po.packaging_material, "Cone Cover")
            self.assertContains(self.client.get(url), "Cone Cover")
            self.client.post(f"{url}{po.pk}/edit/", dict(data, packaging_material="Cone Cover"))     # another category has none
            po.refresh_from_db()
            self.assertEqual(po.packaging_material, "")
            po.delete()
            self.client.post(url + "new/", dict(data, total_payment="1"))
            po = PurchaseOrder.objects.get()
            self.assertEqual(po.total_payment, D("1102.40"))        # 1049.90 + 5% (52.495 -> 52.50)
            self.client.post(f"{url}{po.pk}/edit/", dict(data, quantity="10", bag="25", rate="100", gst_percent="0"))
            po.refresh_from_db()
            self.assertEqual((po.bag, self.client.get(url).context["totals"]["bag"]), (25, 25))
            self.assertEqual(po.total_payment, D("1000"))
            for q in ("?q=sri&unit=U2&category=Material payable&date_from=2026-12-01", "?date_to=bad", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(url + q).status_code, 200, q)
            self.assertContains(self.client.get(url), "1,000.00")
            self.client.post(f"{url}{po.pk}/delete/")
            self.assertEqual(PurchaseOrder.objects.count(), 0)
        self.assertRedirects(self.client.get("/page/purchase-orders/"), url)

    def test_production_wastage_norm(self):
        from spinning.models import ProductionEntry, WastageCategory, WastageEntry, YarnCount
        for model, name in ((WastageCategory, "Hard"), (YarnCount, "40s")):
            model.objects.create(name=name)
        made = dict(date="2026-12-15", unit="U2", count="40s", spinning_kgs="0", autoconer_kgs="600", bags="0")
        waste = dict(date="2026-12-15", unit="U2", department="Carding", category="Hard", kgs="20")

        def alerts():
            return [a[1:] for a in self.client.get("/alerts/menu/").context["alerts"]]

        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            for change in ({}, {"autoconer_kgs": "400"}, {"unit": "U1"}, {"date": "2026-12-14"}):       # 1000 kgs on the 15th in unit 2
                self.client.post("/production-entries/new/", dict(made, **change))
            self.client.post("/wastage-entries/new/", waste)
            page = self.client.post("/wastage-entries/new/", dict(waste, kgs="10"), follow=True)
            self.assertContains(page, "Norms: 3%")
            self.assertNotContains(page, "Above norms")                                                 # 30 = 1000 x 3%
            self.assertEqual(alerts(), [])
            page = self.client.post("/wastage-entries/new/", dict(waste, kgs="1"), follow=True)
            self.assertContains(page, "Above norms")
            self.assertEqual(alerts(), [("Production wastage", "15-12-2026, unit 2: wastage 31 kgs is above the 3% norm. Allowed 30 kgs "
                                         "(1000 Autoconer kgs), excess 1 kgs.",
                                         "/wastage-entries/?date_from=2026-12-15&date_to=2026-12-15&unit=U2")])
            self.assertEqual(self.client.get(alerts()[0][2]).context["total"], D("31"))
            self.client.post("/production-entries/new/", dict(made, autoconer_kgs="100"))               # follows production
            self.assertEqual(alerts(), [])
            self.client.post("/wastage-entries/new/", dict(waste, unit="U3"))
            self.assertIn("no Autoconer Kgs found", alerts()[0][1])
            WastageEntry.objects.all().delete()
            ProductionEntry.objects.all().delete()

    def test_transfers(self):
        from stock_transfer.models import Transfer
        url = "/transfers/"
        data = dict(date="2026-12-15", from_unit="U1", to_unit="U3", category="Bale stock", quantity="12.5", reason="")
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post(url + "category/add/", {"name": "Cones"}).json()["id"], "Cones")
            fields = self.client.get(url + "new/").context["form"].fields
            self.assertEqual([f for f in fields if f != "packaging_material"], list(data))
            for unit in ("from_unit", "to_unit"):
                self.assertEqual([c[1] for c in fields[unit].choices][1:], ["1", "2", "3"])
            self.assertEqual([c[1] for c in fields["category"].choices][1:],
                             ["Bale stock", "Single yarn stock", "Packaging material stock", "Double yarn stock", "Cones"])
            for field, value in [(f, "") for f in data if f != "reason"] + [("quantity", "0"), ("to_unit", "U1")]:
                page = self.client.post(url + "new/", dict(data, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            pack = dict(data, category="Packaging material stock")
            self.assertEqual(list(self.client.post(url + "new/", pack).context["form"].errors), ["packaging_material"])
            self.client.post(url + "new/", dict(pack, packaging_material="Sack"))
            self.assertEqual(Transfer.objects.get().packaging_material, "Sack")
            self.assertContains(self.client.get(url), "Sack")
            Transfer.objects.all().delete()
            self.client.post(url + "new/", dict(data, packaging_material="Sack"))
            self.assertEqual(Transfer.objects.get().packaging_material, "")
            self.client.post(url + "new/", dict(data, from_unit="U2", to_unit="U1", category="Cones", reason="Short there"))
            self.assertEqual(self.client.get(url).context["total"], D("25"))
            self.assertEqual(self.client.get(url + "?from_unit=U2&to_unit=U1&category=Cones&q=short").context["total"], D("12.5"))
            for q in ("?date_to=bad", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(url + q).status_code, 200, q)
            for t in Transfer.objects.all():
                self.assertEqual(self.client.get(f"{url}{t.pk}/edit/").status_code, 200)
                self.client.post(f"{url}{t.pk}/delete/")
            self.assertEqual(Transfer.objects.count(), 0)

    def test_every_page_can_be_downloaded(self):
        from core.menu import HEADING, MENU, TOP
        from django.urls import reverse
        pages = [reverse(e[2]) for e in TOP + [e for _, entries in MENU for e in entries] if e[2] and e[2] != HEADING]
        for who in ("owner", "admin"):
            user = self.users[who]
            self.client.force_login(user)
            for url in pages:
                if url.startswith("/admin/") and not user.is_staff:
                    continue
                page = self.client.get(url)
                for fmt, kind in (("xlsx", "spreadsheetml"), ("pdf", "pdf"), ("csv", "csv")):
                    self.assertContains(page, f"export={fmt}", msg_prefix=url)
                    self.assertIn(kind, self.client.get(f"{url}?export={fmt}")["Content-Type"], url)
                self.assertContains(page, "window.print()", msg_prefix=url)

    def test_inventory_follows_the_other_pages(self):
        from core.models import Unit
        from purchase.models import Item, PurchaseOrder, Supplier
        from spinning.models import ProductionEntry, WastageCategory, WastageEntry, YarnCount
        from stock_transfer.models import Transfer
        for n in (2, 3):
            Unit.objects.get_or_create(code=f"U{n}", defaults={"name": f"Unit {n}"})
        Supplier.objects.create(name="S"), Item.objects.create(name="I")
        YarnCount.objects.create(name="40s"), WastageCategory.objects.create(name="Hard")
        day = datetime.date(2026, 12, 10)
        for unit, category, qty in (("U1", "Material payable", 100), ("U1", "Material payable", 50),
                                    ("U2", "Material payable", 7), ("U1", "Packaging material", 5000)):
            PurchaseOrder.objects.create(unit_id=unit, date=day, supplier_id="S", item_id="I", quantity=qty, rate=1,
                                         gst_percent=0, category_id=category, invoice_number="1",
                                         packaging_material="Cone" if category == "Packaging material" else "")
        ProductionEntry.objects.create(date=day, unit_id="U1", count_id="40s", spinning_kgs=1, autoconer_kgs=1, bags=3)
        WastageEntry.objects.create(date=day, unit_id="U2", department_id="Carding", category_id="Hard", kgs="4.5")
        Transfer.objects.create(date=datetime.date(2026, 12, 11), from_unit_id="U1", to_unit_id="U3", category_id="Bale stock", quantity=30)
        Transfer.objects.create(date=datetime.date(2026, 12, 11), from_unit_id="U1", to_unit_id="U3", category_id="Double yarn stock", quantity=9)
        for material, qty in (("Cone", 500), ("Sack", 2), ("", 7)):
            Transfer.objects.create(date=datetime.date(2026, 12, 12), from_unit_id="U1", to_unit_id="U3", quantity=qty,
                                    category_id="Packaging material stock", packaging_material=material)
        ProductionEntry.objects.create(date=datetime.date(2026, 12, 12), unit_id="U3", count_id="40s", spinning_kgs=1, autoconer_kgs=1, bags=1)

        def figures(q=""):
            return {u: [s[k].value for k in ("bale", "Cone", "Cone Cover", "Sack", "wastage")]
                    for u, s, _ in self.client.get("/inventory/" + q).context["rows"]}
        for who in ("owner", "admin"):
            self.client.force_login(self.users[who])
            self.assertEqual(figures("?as_of=2026-12-31"), {"1": [120, 4380, 0, -2, 0], "2": [7, 0, 0, 0, D("4.5")], "3": [30, 460, 0, 1, 0]})
            self.assertEqual(figures("?as_of=2026-12-10")["1"], [150, 4880, 0, 0, 0])
            self.assertEqual(figures("?as_of=2026-12-09")["1"], [0, 0, 0, 0, 0])
            detail = "/inventory/transfers/?as_of=2026-12-31&unit={}&item={}&way={}"
            for unit, item, way, qty in (("U3", "Cone", "in", 500), ("U1", "Sack", "out", 2), ("U1", "Bale stock", "out", 30), ("U1", "Cone", "in", 0)):
                self.assertEqual(self.client.get(detail.format(unit, item, way)).context["total"], qty)
            self.assertContains(self.client.get("/inventory/?as_of=2026-12-31"), "unit=U3&amp;item=Cone")
            for bad in (("U9", "Cone", "in"), ("U1", "Box", "in"), ("U1", "Cone", "up")):
                self.assertEqual(self.client.get(detail.format(*bad)).status_code, 404)
            for q in ("?export=xlsx", "?export=pdf", "?as_of=rubbish", "?as_of=2026-13-45"):
                self.assertEqual(self.client.get("/inventory/" + q).status_code, 200, q)

    def test_wastage_entries(self):
        from core.models import Department
        from spinning.models import WastageEntry
        Department.objects.create(code="QC", name="Quality")     # Masters departments are not offered here
        url = "/wastage-entries/"
        data = dict(date="2026-12-15", unit="U1", department="Carding", category="Hard waste", kgs="12.5")
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post(url + "category/add/", {"name": "Hard waste"}).json()["id"], "Hard waste")
            self.assertEqual(self.client.post(url + "department/add/", {"name": "Carding"}).json()["id"], "Carding")
            new = self.client.post(url + "department/add/", {"name": "Reeling"}).json()
            choices = self.client.get(url + "new/").context["form"].fields["department"].choices
            self.assertEqual([c[1] for c in choices][1:],
                             ["Blowroom", "Carding", "Drawing", "Simplex", "Spinning", "Autoconer", "Sweeping", "Reeling"])
            self.assertEqual(self.client.post(url + "department/add/", {"name": " "}).status_code, 400)
            self.assertEqual(list(self.client.get(url + "new/").context["form"].fields), list(data))
            for field, value in [(f, "") for f in data] + [("kgs", "0")]:
                page = self.client.post(url + "new/", dict(data, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            self.client.post(url + "new/", data)
            self.client.post(url + "new/", dict(data, department=new["id"], unit="U2"))
            page = self.client.get(url)
            self.assertEqual(page.context["total"], D("25"))
            self.assertContains(page, "<td>Reeling</td>")
            self.assertEqual(self.client.get(url + "?department=Carding&unit=U1&category=Hard waste").context["total"], D("12.5"))
            for q in ("?date_to=bad", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(url + q).status_code, 200, q)
            for w in WastageEntry.objects.all():
                self.assertEqual(self.client.get(f"{url}{w.pk}/edit/").status_code, 200)
                self.client.post(f"{url}{w.pk}/delete/")
            self.assertEqual(WastageEntry.objects.count(), 0)
        self.assertEqual(Department.objects.count(), 1)

    def test_production_entries(self):
        from django.utils import timezone
        from spinning.models import ProductionEntry
        url, today = "/production-entries/", timezone.localdate()
        data = dict(date=today.isoformat(), unit="U1", count="40s", spinning_kgs="1050.5", autoconer_kgs="1000", bags="20")
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post(url + "count/add/", {"name": "40s"}).json()["id"], "40s")
            form = self.client.get(url + "new/").context["form"]
            self.assertEqual(list(form.fields), list(data))
            self.assertEqual([str(c[1]) for c in form.fields["unit"].choices][1:], ["1", "2", "3"])
            for field, value in [(f, "") for f in data] + [("spinning_kgs", "-1"), ("bags", "-1")]:
                page = self.client.post(url + "new/", dict(data, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            page = self.client.post(url + "new/", dict(data, spinning_kgs="0", autoconer_kgs="0", bags="0"))
            self.assertContains(page, "All three cannot be 0")
            page = self.client.post(url + "new/", data, follow=True)
            self.assertContains(page, "20 bags.")
            self.client.post(url + "new/", dict(data, unit="U2", date="2020-01-01", bags="1"))
            self.assertEqual(self.client.get(url).context["totals"]["bags"], 21)
            self.assertNotContains(self.client.get(url), "Cone Cover")
            for q in (f"?unit=U1&count=40s&date_from={today}", "?date_to=bad", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(url + q).status_code, 200, q)
            c = self.client.get("/").context
            self.assertEqual(c["production"], dict(today=D("1000"), month=D("1000"), spun=D("1050.5")))
            self.assertEqual((len(c["trend"]), c["trend"][-1], c["trend"][0][1]), (30, [f"{today:%d/%m}", 1000.0], 0))
            for p in ProductionEntry.objects.all():
                self.assertEqual(self.client.get(f"{url}{p.pk}/edit/").status_code, 200)
                self.client.post(f"{url}{p.pk}/delete/")
            self.assertEqual(ProductionEntry.objects.count(), 0)

    def test_wastage(self):
        from conversion.models import ConversionWastage
        from doubling.models import DoublingWastage
        self._wastage("/doubling-wastage/", DoublingWastage, ConversionWastage)
        self._wastage("/conversion-wastage/", ConversionWastage, DoublingWastage)

    def _wastage(self, base, model, other):
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post("/doubling-wastage/name/add/", {"name": "Hard waste"}).json()["id"], "Hard waste")
            self.assertContains(self.client.get(base + "new/"), ">Hard waste</option>", count=1)
            data = dict(name="Lakshmi", dc_no="", date="2026-12-15", wastage_name="Hard waste", received_kgs="12.5")
            for field in ("name", "date", "wastage_name", "received_kgs"):
                page = self.client.post(base + "new/", dict(data, **{field: ""}))
                self.assertEqual(list(page.context["form"].errors), [field])
            self.assertRedirects(self.client.post(base + "new/", data), base)
            w = model.objects.get()
            self.assertEqual(other.objects.count(), 0)
            self.client.post(f"{base}{w.pk}/edit/", dict(data, dc_no="DC-1", received_kgs="20"))
            for q in ("", "?q=DC-1&wastage=Hard waste&date_from=2026-12-01", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(base + q).status_code, 200, q)
            self.assertEqual(self.client.get(base + "?q=DC-1").context["total"], D("20"))
            self.client.post(f"{base}{w.pk}/delete/")
            self.assertEqual(model.objects.count(), 0)

    def test_users_see_only_their_units(self):
        self.client.force_login(self.users["admin"])
        self.client.post("/doubling/new/", self.data)
        self.assertContains(self.client.get("/doubling/"), "Lakshmi Doubling")     # also shows the "Saved" message once
        self.client.force_login(self.users["stores"])
        page = self.client.get("/doubling/")
        self.assertEqual(page.context["page"].paginator.count, 0)
        self.assertNotContains(page, "Lakshmi Doubling")
        self.assertIn("unit", self.client.post("/doubling/new/", self.data).context["form"].errors)


class AccountsTests(SalesRecordTests):
    """Daily expenses, Receivable and Payable for both the owner and the administrator."""

    def setUp(self):
        super().setUp()
        from core.models import Unit
        from expenses.models import ExpenseCategory
        self.unit = Unit.objects.create(code="U1", name="Unit 1")
        self.exp = dict(unit=self.unit.pk, date="2026-12-10", department="", description="Lorry", amount="1200",
                        category=ExpenseCategory.objects.get(name="Spares", active=True).pk, payment_mode="CASH",
                        payment_status="UNPAID", payment_ref="", payee="KPN", bill_no="", remarks="", _action="submit")

    def test_expense_and_payable(self):
        from expenses.models import Expense
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.client.post("/d/expense/new/", self.exp)
            for url in ("/d/expense/", "/d/expense/new/"):
                self.assertContains(self.client.get(url), "Party name")
                self.assertNotContains(self.client.get(url), "Payee")
            small = Expense.objects.get()
            self.assertEqual(small.status, "POSTED")
            self.client.post("/d/expense/new/", dict(self.exp, amount="9000", payee=" kpn "))
            big = Expense.objects.get(amount=9000)
            self.assertEqual(big.status, "SUBMITTED")       # above the 5,000 approval limit
            self.client.post(f"/d/expense/{big.pk}/do/approve/")
            for url in ("/d/expense/", "/d/expense/?export=xlsx", "/d/expense/?q=Lorry&payment_status=UNPAID",
                        f"/d/expense/{big.pk}/", f"/d/expense/{big.pk}/print/", f"/d/expense/{big.pk}/edit/",
                        "/accounts-report/payable/?export=pdf", "/accounts-report/payable/?as_of=bad", "/r/expcat/", "/r/expcat/new/"):
                self.assertEqual(self.client.get(url).status_code, 200, url)
            page = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]
            self.assertEqual(page["summary"], [("Total payable (Rs)", D("10200"), "1 party · 2 bills")])
            self.client.post(f"/d/expense/{small.pk}/do/paid/")
            data = self.client.get("/accounts-report/payable/").context["data"]
            self.assertEqual((data["summary"][0][1], data["rows"][0][8:]), (D("9000"), [date(2026, 12, 10), D("9000")]))
            self.client.post(f"/d/expense/{big.pk}/do/reverse/", {"reason": "wrong"})
            self.assertEqual(self.client.get("/accounts-report/payable/").context["data"]["rows"], [])
            for e in Expense.objects.all():
                self.client.post(f"/d/expense/{e.pk}/do/delete/")
            self.assertEqual(Expense.objects.count(), 0)

    def test_only_unpaid_expenses_are_payable(self):
        from expenses.models import Expense
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            for status in ("PAID", "CHEQUE", "UNPAID"):
                self.client.post("/d/expense/new/", dict(self.exp, payee=status, payment_status=status))
            rows = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]["rows"]
            self.assertEqual([r[1] for r in rows], ["UNPAID"])
            Expense.objects.all().delete()

    def test_add_expense_category(self):
        from expenses.models import Expense, ExpenseCategory
        url = "/expense-category/add/"
        before = ExpenseCategory.objects.count()
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            self.assertContains(self.client.get("/d/expense/new/"), f'data-add-url="{url}"')
            new = self.client.post(url, {"name": f" Tea  {name}"}).json()
            self.assertEqual(new["name"], f"Tea {name}")
            self.assertEqual(self.client.post(url, {"name": f"tea {name}"}).json(), new)
            self.assertEqual(self.client.post(url, {"name": "spares"}).json()["id"], self.exp["category"])
            self.assertEqual(self.client.post(url, {"name": " "}).status_code, 400)
            ExpenseCategory.objects.filter(pk=new["id"]).update(active=False)
            self.client.post(url, {"name": f"Tea {name}"})                      # offered again
            self.client.post("/d/expense/new/", dict(self.exp, category=new["id"]))
            self.assertEqual(Expense.objects.get().category_id, new["id"])
            Expense.objects.all().delete()
        self.assertEqual(ExpenseCategory.objects.count(), before + 2)
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.post(url, {"name": "x"}).status_code, 403)

    def test_payable_role_follows_expense_category(self):
        from expenses.models import Expense, ExpenseCategory
        roles_ = ["Material payable", "Conversion", "Doubling", "Spares", "Others"]
        self.assertEqual([c[1] for c in self.client.get("/d/expense/new/").context["form"].fields["category"].choices][1:], roles_)
        tea = self.client.post("/expense-category/add/", {"name": "Tea"}).json()["id"]
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            cats = [ExpenseCategory.objects.get(name=r, active=True).pk for r in roles_] + [tea]
            for i, cat in enumerate(cats):
                self.client.post("/d/expense/new/", dict(self.exp, category=cat, amount=str(i + 1)))
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]
            self.assertEqual(data["columns"][2:7], roles_)
            self.assertEqual([[k for k in range(2, 7) if r[k]] for r in data["rows"]], [[2], [3], [4], [5], [6], [6]])
            Expense.objects.all().delete()

    def test_doubling_payment_is_payable(self):
        data = dict(date="2026-12-12", name="Lakshmi", dc_no="DC-1", unit="U1", issued_kgs="1000", count="", received_kgs="0",
                    job_charge="9.50", remarks="")
        url = "/accounts-report/payable/?as_of=2026-12-15"
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            from doubling.models import DoublingRecord
            from expenses.models import Expense
            self.client.post("/doubling/new/", data)
            self.assertEqual(self.client.get(url).context["data"]["rows"], [])       # nothing received yet
            pk = DoublingRecord.objects.get().pk
            self.client.post(f"/doubling/{pk}/edit/", dict(data, received_kgs="950.5"))
            self.client.post("/d/expense/new/", dict(self.exp, payee="lakshmi"))     # same party, other column
            d = self.client.get(url).context["data"]
            self.assertEqual([(r[1], r[4], r[5], r[7]) for r in d["rows"]],
                             [("lakshmi", "", D("1200"), "5 days"), ("", D("9029.75"), "", "3 days")])
            self.assertEqual(d["columns"][4:6], ["Doubling", "Spares"])
            self.assertEqual(d["summary"], [("Total payable (Rs)", D("10229.75"), "1 party · 2 bills")])
            self.assertEqual(self.client.get(url + "&export=xlsx").status_code, 200)
            DoublingRecord.objects.all().delete()
            Expense.objects.all().delete()

    def test_receivable_follows_sales_records(self):
        for inv, kgs in (("A-1", "10"), ("A-2", "20")):
            self.client.post("/sales-record/new/", dict(self.data, invoice=inv, kgs=kgs, rate="100"))
        data = self.client.get("/accounts-report/receivable/?as_of=2026-12-20").context["data"]
        self.assertEqual([r[6] for r in data["rows"]], [D("1050.00"), D("3150.00")])
        self.assertEqual(data["rows"][0][7], "5 days")
        self.client.post(f"/sales-record/{SalesRecord.objects.get(invoice='A-1').pk}/paid/")
        data = self.client.get("/accounts-report/receivable/?as_of=2026-12-20").context["data"]
        self.assertEqual(data["summary"][0][1], D("2100.00"))
        self.assertEqual(self.client.get("/accounts-report/receivable/?export=xlsx").status_code, 200)
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.get("/accounts-report/receivable/").status_code, 403)

    def test_dashboard_figures(self):
        from django.utils import timezone
        today = timezone.localdate().isoformat()
        self.client.post("/sales-record/new/", dict(self.data, date=today, kgs="10", rate="100"))                   # 1050
        self.client.post("/sales-record/new/", dict(self.data, date="2020-01-01", invoice="OLD", kgs="10", rate="100"))
        self.client.post("/payment-receipt/new/", dict(name="Ravi", date=today, mode="Cash", entry_type="Receipt", amount="50"))
        self.client.post("/d/expense/new/", dict(self.exp, date=today))
        job = dict(date=today, name="X", dc_no="1", unit="U1", issued_kgs="100", count="", received_kgs="60", job_charge="1", remarks="")
        self.client.post("/doubling/new/", job)
        self.client.post("/conversion/new/", dict(job, bales="1", received_bags="0"))
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            c = self.client.get("/").context
            self.assertEqual([p[2] for p in c["party_stock"]], [D("40"), D("40")])
            links = re.findall(r'<a class="(?:tile|card)[^"]*"([^>]*)>', self.client.get("/").content.decode())
            self.assertEqual(len(links), 15)
            for link in links:      # every card leads to a page
                self.assertEqual(self.client.get(link.split('"')[1].replace("&amp;", "&")).status_code, 200, link)
            self.assertEqual(c["sales"], dict(today=D("1050"), count=1, kgs=D("10"), month=D("1050"), year=D("1050")))
            self.assertEqual(c["expenses"], dict(today=D("1200"), month=D("1200")))
            self.assertEqual(c["receivable"], dict(total=D("2050"), parties=1, bills=2))
        self.client.force_login(self.users["hr"])
        page = self.client.get("/")
        self.assertNotContains(page, "Revenue")
        self.assertNotContains(page, "receivables")

    def test_receipt_comes_off_the_first_bill(self):
        from expenses.models import PaymentReceipt
        new = "/payment-receipt/new/"
        entry = dict(name="Ravi", date="2026-12-15", mode="Cash", entry_type="Receipt", amount="400")

        def names():
            return [c[0] for c in self.client.get(new).context["form"].fields["name"].choices]

        def rows():
            data = self.client.get("/accounts-report/receivable/?as_of=2026-12-20").context["data"]
            return [(r[3], r[4], r[5], r[6]) for r in data["rows"]]

        for user in ("owner", "admin"):
            self.client.force_login(self.users[user])
            self.assertEqual(names(), [""])
            for inv, kgs, name in (("A-1", "10", "Ravi"), ("A-2", "20", "ravi")):     # 1050 and 2100
                self.client.post("/sales-record/new/", dict(self.data, name=name, invoice=inv, kgs=kgs, rate="100"))
            self.assertEqual(names(), ["", "Ravi"])
            for field, value in (("name", "Nobody"), ("name", ""), ("date", ""), ("mode", ""), ("entry_type", ""),
                                 ("amount", "0"), ("amount", "")):
                page = self.client.post(new, dict(entry, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            self.assertContains(self.client.post(new, entry, follow=True), "Balance to receive: Rs 2,750.00.")
            self.assertEqual(rows(), [("A-1", D("1050"), D("400"), D("650")), ("A-2", D("2100"), "", D("2750"))])
            rec = PaymentReceipt.objects.get()
            balances = self.client.get(f"/payment-receipt/{rec.pk}/edit/").context["balances"]
            self.assertEqual(D(balances["Ravi"]["Receipt"]["first"]), D("1050"))        # without the entry being edited
            self.client.post(f"/payment-receipt/{rec.pk}/edit/", dict(entry, amount="1250"))
            self.assertEqual(rows(), [("A-2", D("2100"), D("200"), D("1900"))])         # the rest goes to the next bill
            self.client.post(f"/sales-record/{SalesRecord.objects.get(invoice='A-1').pk}/paid/")
            self.assertEqual(rows(), [("A-2", D("2100"), D("200"), D("1900"))])         # its 1050 does not move to A-2
            page = self.client.post(new, dict(entry, amount="2000"), follow=True)
            self.assertContains(page, "Rs 100.00 is more than the bills")
            self.assertEqual(rows(), [])
            for q in ("", "?q=ravi&mode=Cash&type=Receipt&date_from=2026-12-01", "?date_to=bad", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get("/payment-receipt/" + q).status_code, 200, q)
            for p in PaymentReceipt.objects.all():
                self.client.post(f"/payment-receipt/{p.pk}/delete/")
            self.assertEqual(PaymentReceipt.objects.count(), 0)
            SalesRecord.objects.all().delete()
        self.assertRedirects(self.client.get("/page/cash-bank-book/"), "/payment-receipt/")
        self.client.force_login(self.users["hr"])
        for url in ("/payment-receipt/", new):
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_payment_comes_off_the_first_bill(self):
        from doubling.models import DoublingRecord
        from expenses.models import Expense, PartyName, PaymentReceipt
        new = "/payment-receipt/new/"
        entry = dict(name="KPN", date="2026-12-15", mode="Bank Transfer", entry_type="Payment", amount="500")
        dbl = dict(date="2026-12-12", name="kpn", dc_no="DC-1", unit="U1", issued_kgs="100", count="", received_kgs="100",
                   job_charge="10", remarks="")

        def rows():
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-20").context["data"]
            return [tuple(r[i] or "" for i in (4, 5, 9)) for r in data["rows"]], data["summary"][0][1]

        def add(name):
            return self.client.post("/payment-receipt/name/add/", {"name": name})

        for user in ("owner", "admin"):
            self.client.force_login(self.users[user])
            self.client.post("/d/expense/new/", self.exp)                       # 1200 on the 10th
            self.client.post("/doubling/new/", dbl)                             # 1000 on the 12th
            self.assertEqual(rows(), ([("", D("1200"), D("1200")), (D("1000"), "", D("1000"))], D("2200")))
            self.client.post(new, entry)
            self.assertEqual(rows(), ([("", D("700"), D("1200")), (D("1000"), "", D("1000"))], D("1700")))
            self.client.post(new, dict(entry, mode="Cash", amount="900"))
            self.assertEqual(rows(), ([(D("800"), "", D("1000"))], D("800")))
            exp = Expense.objects.get()
            self.client.post(f"/d/expense/{exp.pk}/do/paid/")
            exp.refresh_from_db()
            self.assertEqual((exp.payment_status, exp.adjusted_amount), ("PAID", D("1200")))
            self.assertEqual(rows(), ([(D("800"), "", D("1000"))], D("800")))
            self.assertEqual(add(" kPN ").json()["name"], "KPN")                # already in the list
            self.assertEqual(PartyName.objects.count(), 0)
            self.assertEqual(add("New Party").json()["name"], "New Party")
            self.assertEqual(add(" ").status_code, 400)
            page = self.client.post(new, dict(entry, name="New Party", entry_type="Receipt"), follow=True)
            self.assertContains(page, "added to Payable")
            self.assertContains(self.client.post(new, dict(entry, amount="9000"), follow=True), "added to Receivable")
            for model in (PaymentReceipt, PartyName, DoublingRecord, Expense):
                model.objects.all().delete()

    def test_excess_receipt_goes_to_payable(self):
        from expenses.models import PaymentReceipt
        new = "/payment-receipt/new/"
        entry = dict(name="Ravi", date="2026-12-15", mode="Cash", entry_type="Receipt", amount="1000")
        sale = dict(self.data, kgs="10", rate="100")                            # 1050

        def due(page, col):
            rows = self.client.get(f"/accounts-report/{page}/?as_of=2026-12-20").context["data"]["rows"]
            return [r[col] for r in rows]

        for user in ("owner", "admin"):
            self.client.force_login(self.users[user])
            self.client.post("/sales-record/new/", dict(sale, invoice="A-1"))
            self.client.post(new, entry)
            self.assertEqual((due("receivable", 6), due("payable", 6)), ([D("50")], []))
            page = self.client.post(new, dict(entry, date="2026-12-16", amount="350"), follow=True)
            self.assertContains(page, "Rs 300.00 is more than the bills, so it is added to Payable.")
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-20").context["data"]
            self.assertEqual((data["rows"][0][1], data["rows"][0][6], data["rows"][0][7]), ("Ravi", D("300"), "4 days"))
            last = PaymentReceipt.objects.get(amount=350)
            self.assertEqual(data["cell_links"][0], {6: f"/payment-receipt/{last.pk}/edit/"})
            self.client.post(new, dict(entry, entry_type="Payment", amount="100"))          # paid back in part
            self.assertEqual((due("receivable", 6), due("payable", 6)), ([], [D("200")]))
            self.client.post("/sales-record/new/", dict(sale, invoice="A-2", date="2026-12-17"))  # the next bill uses the rest
            self.assertEqual((due("receivable", 6), due("payable", 6)), ([D("850")], []))
            PaymentReceipt.objects.all().delete()
            SalesRecord.objects.all().delete()

    def test_payment_to_a_new_name_goes_to_receivable(self):
        from doubling.models import DoublingRecord
        from expenses.models import PartyName, PaymentReceipt
        new = "/payment-receipt/new/"
        entry = dict(name="New Party", date="2026-12-10", mode="Cash", entry_type="Payment", amount="5000")
        dbl = dict(date="2026-12-12", name="new party", dc_no="DC-1", unit="U1", issued_kgs="100", count="", received_kgs="100",
                   job_charge="10", remarks="")

        def rows(page):
            return self.client.get(f"/accounts-report/{page}/?as_of=2026-12-15").context["data"]["rows"]

        for user in ("owner", "admin"):
            self.client.force_login(self.users[user])
            self.client.post("/payment-receipt/name/add/", {"name": "New Party"})
            page = self.client.post(new, entry, follow=True)
            self.assertContains(page, "Rs 5,000.00 is more than the bills, so it is added to Receivable.")
            self.assertEqual([r[1:7] for r in rows("receivable")],
                             [["New Party", date(2026, 12, 10), "Excess payment 10-12-2026", D("5000"), "", D("5000")]])
            self.assertEqual(rows("payable"), [])
            self.assertEqual(self.client.get("/accounts-report/receivable/?export=xlsx").status_code, 200)
            self.client.post("/doubling/new/", dbl)                                     # 1000, uses the excess
            self.assertEqual(([r[6] for r in rows("receivable")], rows("payable")), ([D("4000")], []))
            self.client.post(new, dict(entry, date="2026-12-13", entry_type="Receipt", amount="4100"))      # given back, 100 extra
            self.assertEqual((rows("receivable"), [r[6] for r in rows("payable")]), ([], [D("100")]))
            for model in (PaymentReceipt, PartyName, DoublingRecord):
                model.objects.all().delete()

    def test_receipt_from_a_new_name_goes_to_payable(self):
        from expenses.models import PartyName, PaymentReceipt
        for user in ("owner", "admin"):
            self.client.force_login(self.users[user])
            self.client.post("/payment-receipt/name/add/", {"name": "New Party"})
            self.client.post("/payment-receipt/new/", dict(name="New Party", date="2026-12-15", mode="Cash",
                                                           entry_type="Receipt", amount="5000"))
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]
            rec = PaymentReceipt.objects.get()
            self.assertEqual([(r[1], r[6], r[7]) for r in data["rows"]], [("New Party", D("5000"), "Today")])
            self.assertEqual(data["cell_links"], [{6: f"/payment-receipt/{rec.pk}/edit/"}])
            self.assertEqual(self.client.get("/accounts-report/receivable/").context["data"]["rows"], [])
            rec.delete()
            PartyName.objects.all().delete()

    def test_excess_payment_goes_to_receivable(self):
        from expenses.models import Expense, PaymentReceipt
        for user in ("owner", "admin"):
            self.client.force_login(self.users[user])
            self.client.post("/d/expense/new/", self.exp)                       # KPN, 1200 unpaid
            page = self.client.post("/payment-receipt/new/", dict(name="KPN", date="2026-12-15", mode="Cash",
                                                                  entry_type="Payment", amount="1500"), follow=True)
            self.assertContains(page, "Rs 300.00 is more than the bills, so it is added to Receivable.")
            due = {p: self.client.get(f"/accounts-report/{p}/?as_of=2026-12-15").context["data"]["rows"] for p in ("payable", "receivable")}
            self.assertEqual(due["payable"], [])
            self.assertEqual([(r[1], r[6]) for r in due["receivable"]], [("KPN", D("300"))])
            PaymentReceipt.objects.all().delete()
            Expense.objects.all().delete()
