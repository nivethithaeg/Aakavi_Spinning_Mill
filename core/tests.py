import datetime
"""Run:  python manage.py test"""
import re
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import Client, TestCase
from django.utils import timezone

from core import roles
from core.models import UserProfile
from sales.models import SalesCategory, SalesRecord


class ReasonClient(Client):
    """Edits and deletes need a reason (core.middleware.ReasonRequiredMiddleware); the page asks it in a pop-up. Entries
    are also saved without enough stock (core.stock.allowed), as the administrator may with a reason."""

    def post(self, path, data=None, *args, **kwargs):
        if (data is None or isinstance(data, dict)) and re.search(r"/(edit|delete|do/delete)/$", path):
            data = {"change_reason": "test", **(data or {})}
        if data is None or isinstance(data, dict):
            data = {"override_reason": "test", **(data or {})}
        return super().post(path, data, *args, **kwargs)


class SalesRecordTests(TestCase):
    client_class = ReasonClient

    def setUp(self):
        from spinning.models import YarnCount
        YarnCount.objects.get_or_create(name="2/42")     # Count is chosen from the count list
        self.users = {}
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("accounts", roles.ACCOUNTS), ("hr", roles.HR)):
            self.users[name] = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=self.users[name], role=role)
        from core.models import Unit
        self.unit = Unit.objects.create(code="U1", name="Unit 1")
        for user in self.users.values():
            user.profile.units.add(self.unit)
        self.client.force_login(self.users["admin"])
        self.data = dict(date="2026-12-15", unit="U1", name="Ravi", invoice="A-1", phone_number="9876543210", count="", kgs="100.5",
                         rate="210.25", cgst_percent="2.5", sgst_percent="2.5", payment_terms_status="Unpaid", mode="Cash", cash_at="HO", category="PSF")

    def test_phone_number_of_a_known_name(self):
        """The new entry form fills the phone number of a name from its latest Sales Record with one."""
        self.client.post("/sales-record/new/", self.data)
        self.client.post("/sales-record/new/", dict(self.data, date="2026-12-16", invoice="A-2", phone_number="9000000001"))
        self.client.post("/sales-record/new/", dict(self.data, date="2026-12-17", invoice="A-3", phone_number=""))
        self.client.post("/names/add/", {"name": "Ravi Kumar"})
        self.client.post("/sales-record/new/", dict(self.data, name="Ravi Kumar", invoice="B-1", phone_number="9111111111"))
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            page = self.client.get("/sales-record/new/")
            self.assertEqual(page.context["phones"], {"ravi": "9000000001", "ravi kumar": "9111111111"})
            self.assertContains(page, 'id="name-phones"')

    def test_owner_is_read_only(self):
        self.client.force_login(self.users["owner"])
        self.assertEqual(self.client.get("/sales-record/").status_code, 200)
        self.assertEqual(self.client.get("/sales-record/new/").status_code, 403)
        self.assertEqual(self.client.post("/sales-record/new/", dict(self.data, total_amount="1")).status_code, 403)
        self.assertFalse(SalesRecord.objects.exists())

    def test_owner_and_admin_can_do_everything(self):
        for name in ("admin",):  # the owner is read-only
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
            for q in ("", "?q=Ravi&unit=U1&category=PSF&payment=Paid&date_from=2026-12-01", "?date_to=bad", "?date_to=2026-13-45",
                      "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get("/sales-record/" + q).status_code, 200, q)
            self.client.post(f"/sales-record/{r.pk}/delete/")
            self.assertEqual(SalesRecord.objects.count(), 0)

    def test_everything_except_count_is_mandatory(self):
        self.data["payment_terms_status"] = "Paid"          # an unpaid sale needs no mode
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

    def test_added_item_can_be_renamed_and_deleted_with_a_reason(self):
        from core.models import AuditLog, HiddenOption
        url = "/sales-category/add/"
        self.client.post(url, {"name": "Open End"})
        page = self.client.get("/sales-record/new/")
        self.assertContains(page, 'data-add="delete"')
        self.assertContains(page, 'data-add="rename"')
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            self.client.post(url, {"name": "Temp"})
            self.assertEqual(self.client.post(url, {"delete": "1", "value": "Temp"}).status_code, 400)      # no reason
            self.assertEqual(self.client.post(url, {"delete": "1", "value": "Temp", "change_reason": "typo"}).json()["hidden"], False)
            self.assertFalse(SalesCategory.objects.filter(name="Temp").exists())
        self.client.post("/sales-record/new/", self.data)                      # PSF now in use
        r = self.client.post(url, {"rename": "1", "value": "PSF", "new_name": "P.S.F", "change_reason": "spelling"}).json()
        self.assertEqual(r["name"], "P.S.F")
        self.assertEqual(SalesRecord.objects.get().category_id, "P.S.F")
        self.assertEqual(self.client.post(url, {"rename": "1", "value": "P.S.F", "new_name": "vsf", "change_reason": "x"}).status_code, 400)
        self.assertTrue(self.client.post(url, {"delete": "1", "value": "P.S.F", "change_reason": "not sold now"}).json()["hidden"])
        self.assertTrue(SalesCategory.objects.filter(name="P.S.F").exists())
        self.assertNotContains(self.client.get("/sales-record/new/"), ">P.S.F</option>")
        rec = SalesRecord.objects.get()
        self.assertContains(self.client.get(f"/sales-record/{rec.pk}/edit/"), ">P.S.F</option>")   # old entry keeps it
        self.assertEqual(HiddenOption.objects.get().reason, "not sold now")
        self.client.post(url, {"name": "p.s.f"})                                # added again: back in the list
        self.assertContains(self.client.get("/sales-record/new/"), ">P.S.F</option>")
        self.assertEqual(self.client.post(url, {"delete": "1", "value": "Nope", "change_reason": "x"}).status_code, 404)
        self.client.force_login(self.users["accounts"])
        self.assertEqual(self.client.post(url, {"delete": "1", "value": "VSF", "change_reason": "x"}).status_code, 403)

    def test_edit_and_delete_need_a_reason(self):
        from core.models import AuditLog
        self.client.post("/sales-record/new/", self.data)
        rec = SalesRecord.objects.get()
        raw = Client()
        raw.force_login(self.users["admin"])
        raw.post(f"/sales-record/{rec.pk}/edit/", dict(self.data, kgs="10"))
        raw.post(f"/sales-record/{rec.pk}/delete/")
        rec.refresh_from_db()
        self.assertEqual(rec.kgs, D("100.5"))                                  # nothing changed without a reason
        raw.post(f"/sales-record/{rec.pk}/edit/", dict(self.data, kgs="10", change_reason="wrong weight"))
        rec.refresh_from_db()
        self.assertEqual(rec.kgs, D("10"))
        self.assertEqual(AuditLog.objects.filter(action="UPDATE", model="sales.SalesRecord").first().note, "wrong weight")
        raw.post(f"/sales-record/{rec.pk}/delete/", {"change_reason": "duplicate"})
        self.assertFalse(SalesRecord.objects.exists())
        self.assertEqual(AuditLog.objects.filter(action="DELETE", model="sales.SalesRecord").first().note, "duplicate")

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
            # The read-only owner has view permissions only, as set up by seed_demo.
            self.users[name].user_permissions.set(perms.filter(codename__startswith="view_") if name == "owner" else perms)
            self.client.force_login(self.users[name])
            ctx = self.client.get("/sales-record/").context
            links = [t[1] for t in ctx["top_menu"]] + [i[1] for _, items in ctx["menu"] for i in items if i[1]]
            self.assertEqual("/costing/profit-loss/" in links, name == "admin")        # the administrator only
            self.assertEqual(len(links), len(set(links)))
            for url in links:
                self.assertEqual(self.client.get(url).status_code, 200, url)
            menus.append([url for url in links if url != "/costing/profit-loss/"])
        self.assertEqual(menus[0], menus[1])
        self.assertEqual([i[0] for i in dict(ctx["menu"])["Sales"]], ["Sales Record", "Pending orders"])
        self.assertEqual([(i[0], i[2]) for i in dict(ctx["menu"])["Accounts"]],
                         [("Daily expenses", False), ("Outstanding & ageing", False), ("Receivable", True),
                          ("Payable", True), ("Payment / Receipt", False), ("Current balance", False)])
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.get("/page/data-import/").status_code, 403)        # a page not built yet, no access


class DoublingTests(TestCase):
    client_class = ReasonClient

    def setUp(self):
        from core.models import Unit
        from spinning.models import YarnCount
        YarnCount.objects.get_or_create(name="2/42")     # Count is chosen from the count list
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
        for name in ("admin",):  # the owner is read-only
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
        for name, value in (("name", ""), ("dc_no", ""), ("unit", ""), ("job_charge", ""), ("issued_kgs", "-1")):
            page = self.client.post("/doubling/new/", dict(self.data, **{name: value}))
            self.assertIn(name, page.context["form"].errors)
        # Issued and Received are not required, and more may come back than was issued
        from doubling.models import DoublingRecord
        self.client.post("/doubling/new/", dict(self.data, unit="U1", issued_kgs="", received_kgs=""))
        self.client.post("/doubling/new/", dict(self.data, unit="U1", issued_kgs="10", received_kgs="50"))
        self.assertEqual(sorted(DoublingRecord.objects.values_list("issued_kgs", "received_kgs", "pending_kgs")),
                         [(0, 0, 0), (10, 50, -40)])

    def test_conversion(self):
        from conversion.models import ConversionRecord
        data = dict(self.data, name="Palani", bales="20", received_bags="")
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            fields = self.client.get("/conversion/new/").context["form"].fields
            self.assertEqual(list(fields), ["date", "name", "dc_no", "unit", "bales", "issued_kgs", "count", "received_kgs",
                                            "received_bags", "job_charge", "remarks"])
            for field, value in (("bales", "-1"), ("issued_kgs", "-1"), ("received_kgs", "-1"), ("received_bags", "-1")):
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
            # Due Days: days since the dispatch, up to the To date, while kgs are pending
            due = lambda q="": dict(self.client.get("/conversion/" + q).context["rows"][0][1])["due_days"]
            self.assertEqual(due(f"?date_to={r.date + datetime.timedelta(days=5):%Y-%m-%d}"), "5 days")
            self.assertEqual(due(f"?date_to={r.date:%Y-%m-%d}"), "Today")
            self.client.post(f"/conversion/{r.pk}/edit/", dict(data, received_kgs="1000", received_bags="20"))
            self.assertEqual(due(), "")                                                        # all received
            self.client.post(f"/conversion/{r.pk}/delete/")
            self.assertEqual(ConversionRecord.objects.count(), 0)
            # more may be received than was issued: pending goes below 0
            self.client.post("/conversion/new/", dict(data, bales="1", issued_kgs="300", received_kgs="600"))
            r = ConversionRecord.objects.get()
            self.assertEqual((r.issued_kgs, r.received_kgs, r.pending_kgs), (300, 600, -300))
            r.delete()
            # bales and issued kgs are not required, also when yarn was received
            self.assertFalse(fields["bales"].required or fields["issued_kgs"].required)
            self.client.post("/conversion/new/", dict(data, bales="", issued_kgs="", received_kgs="100"))
            r = ConversionRecord.objects.get()
            self.assertEqual((r.bales, r.issued_kgs, r.received_kgs, r.pending_kgs, r.payment), (0, 0, D("100"), D("-100"), D("950")))
            for url in ("/conversion/", f"/conversion/{r.pk}/edit/", "/inventory/", "/costing/profit-loss/?month=2026-12"):
                self.assertEqual(self.client.get(url).status_code, 200, url)
            r.delete()

    def test_packaging_pending_follows_received_bags(self):
        from conversion.models import ConversionRecord, PackagingMaterial
        conv = dict(self.data, name="Palani", bales="20", received_kgs="100", received_bags="1")
        url = "/packaging-materials/"

        def pending():
            return [(r.packaging_material, r.quantity, r.pending) for r in self.client.get(url).context["page"]]

        for name in ("admin",):  # the owner is read-only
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
        entry = dict(name=" lakshmi  doubling", dc_no="dc-1", date="2026-12-15", unit="U1", wastage_name="Hard waste", received_kgs="7")

        def alerts():
            found = self.client.get("/alerts/menu/").context["alerts"]
            self.assertEqual(self.client.get("/alerts/").context["alerts"], found)
            return [a[2] for a in found if a[1] != "Stock below zero"]      # no production is entered here

        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            self.client.post("/doubling/new/", dict(self.data, received_kgs="1000"))
            self.client.post("/doubling/new/", dict(self.data, dc_no="DC-2", received_kgs="500"))
            self.assertContains(self.client.get(url), "Norms: 0.7%")
            # all the entries of a name together, against all its Received Kgs: 1500 x 0.7% = 10.5
            self.assertNotContains(self.client.post(url + "new/", entry, follow=True), "above")
            self.client.post(url + "new/", dict(entry, dc_no="DC-2", received_kgs="3.5"))
            self.assertEqual(alerts(), [])                                  # 7 + 3.5 = 10.5, equal is fine
            page = self.client.post(url + "new/", dict(entry, dc_no="", received_kgs="0.01"), follow=True)
            self.assertContains(page, "Above norms")
            self.assertEqual(alerts(), ["Lakshmi Doubling: wastage 10.51 kgs is above the 0.7% norm. Allowed 10.5 kgs "
                                        "(1500 kgs received), excess 0.01 kgs."])
            link = self.client.get("/alerts/").context["alerts"][0][3]
            self.assertEqual(len(self.client.get(link).context["page"]), 3)    # the 3 wastage entries of the name
            rec = DoublingRecord.objects.get(dc_no="DC-1")
            rec.issued_kgs = rec.received_kgs = D("1100")
            rec.save()
            self.assertEqual(alerts(), [])                                  # follows the Received Kgs: 1600 x 0.7% = 11.2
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
        entry = dict(name="Palani", dc_no="DC-1", date="2026-12-15", unit="U1", wastage_name="Hard waste", received_kgs="30")
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            # the same name and DC in doubling must not count here
            self.client.post("/doubling/new/", dict(self.data, name="Palani", received_kgs="1000"))
            self.client.post("/conversion/new/", dict(self.data, name="Palani", bales="20", received_kgs="1000"))
            self.assertContains(self.client.get(url), "Norms: 3%")
            self.client.post(url + "new/", entry)
            self.assertEqual([a for a in self.client.get("/alerts/menu/").context["alerts"] if a[1] != "Stock below zero"], [])        # 1000 x 3% = 30
            page = self.client.post(url + "new/", dict(entry, received_kgs="1"), follow=True)
            self.assertContains(page, "Above norms")
            self.assertEqual([a for a in self.client.get("/alerts/").context["alerts"] if a[1] != "Stock below zero"], [(
                "serious", "Conversion Wastage", "Palani: wastage 31 kgs is above the 3% norm. Allowed 30 kgs "
                "(1000 kgs received), excess 1 kgs.", "/conversion-wastage/?q=Palani")])
            ConversionWastage.objects.all().delete()
            ConversionRecord.objects.all().delete()

    def test_purchase_order(self):
        from purchase.models import PurchaseOrder
        url = "/purchase-orders/"
        data = dict(unit="U2", date="2026-12-15", supplier="Sri Mills", item="Cotton bale", description="", quantity="10.5", bag="", rate="99.99",
                    gst_percent="5", category="Material payable", invoice_number="P-1", remarks="")
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            for kind, value in (("supplier", "Sri Mills"), ("item", "Cotton bale"), ("category", "Dyes")):
                self.assertEqual(self.client.post(f"{url}add/{kind}/", {"name": value}).json()["id"], value)
            form = self.client.get(url + "new/")
            self.assertNotIn("total_payment", form.context["form"].fields)
            self.assertEqual([str(c[1]) for c in form.context["form"].fields["unit"].choices][1:], ["1", "2", "3"])
            self.assertEqual([c[1] for c in form.context["form"].fields["category"].choices][1:],
                             ["Material payable", "Packaging material", "Single yarn stock", "Double yarn stock", "Dyes"])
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

        for name in ("admin",):  # the owner is read-only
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

    def test_maintenance(self):
        from django.utils import timezone

        from machine_maintenance.models import MaintenanceEntry
        url, yesterday = "/maintenance/", timezone.localdate() - datetime.timedelta(days=1)
        head = dict(date=yesterday.isoformat(), unit="U2", department="Carding", **{
            "lines-TOTAL_FORMS": "2", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000"})
        machines = {"lines-0-machine_no": "C-04", "lines-0-category": "Problem", "lines-0-status": "Pending",
                    "lines-1-status": "Pending"}
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            page = self.client.get(url + "new/")
            fields = page.context["form"].fields
            self.assertEqual([c[1] for c in fields["unit"].choices][1:], ["1", "2", "3"])
            self.assertEqual([c[1] for c in fields["department"].choices][1:],
                             ["Blowroom", "Carding", "Drawing", "Simplex", "Spinning", "Autoconer"])
            line = page.context["lines"].empty_form.fields
            self.assertEqual([c[1] for c in line["category"].choices][1:], ["Problem", "Work"])
            self.assertEqual([c[1] for c in line["status"].choices], ["Pending", "Completed"])
            empty = {"lines-0-status": "Pending", "lines-1-status": "Pending"}                     # as a browser sends them
            self.assertContains(self.client.post(url + "new/", dict(head, **empty)), "Add at least one machine.")
            self.client.post(url + "new/", dict(head, **machines))
            self.client.post(url + "new/", dict(head, unit="U1", department="Simplex", **machines))
            self.client.post(url + "new/", dict(head, date="2026-01-01", **machines))                 # not yesterday
            units = self.client.get(url).context["units"]
            self.assertEqual([(u["no"], [(o.machine_no, o.entry.department) for o in u["rows"]]) for u in units],
                             [("1", [("C-04", "Simplex")]), ("2", [("C-04", "Carding")]), ("3", [])])
            self.assertContains(self.client.get(url), "Maintenance report")
            self.assertEqual(len(self.client.get(url + "?date=2026-01-01").context["units"][1]["rows"]), 1)
            MaintenanceEntry.objects.all().delete()

    def test_quality(self):
        from django.utils import timezone

        from daily_quality.models import QualityEntry
        url, yesterday = "/quality/", timezone.localdate() - datetime.timedelta(days=1)
        data = dict(date=yesterday.isoformat(), unit="U3", department="Simplex", average_hank="1.2", average_cv="3.45", remarks="")
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            fields = self.client.get(url + "new/").context["form"].fields
            self.assertEqual(list(fields), list(data))
            self.assertEqual([c[1] for c in fields["unit"].choices][1:], ["1", "2", "3"])
            self.assertEqual([c[1] for c in fields["department"].choices][1:],
                             ["Carding", "Drawing", "Simplex", "Spinning", "Autoconer"])
            for field, value in [(f, "") for f in data if f != "remarks"] + [("average_hank", "0"), ("average_cv", "101")]:
                self.assertEqual(list(self.client.post(url + "new/", dict(data, **{field: value})).context["form"].errors), [field])
            self.client.post(url + "new/", data)
            self.client.post(url + "new/", dict(data, unit="U1", department="Carding"))
            self.client.post(url + "new/", dict(data, date="2026-01-01"))                                # not yesterday
            page = self.client.get(url)
            self.assertContains(page, "Quality report")
            self.assertEqual([(u["no"], [o.department for o in u["rows"]]) for u in page.context["units"]],
                             [("1", ["Carding"]), ("2", []), ("3", ["Simplex"])])
            QualityEntry.objects.all().delete()

    def test_transfers(self):
        from stock_transfer.models import Transfer
        url = "/transfers/"
        data = dict(date="2026-12-15", from_unit="U1", to_unit="U3", category="Bale stock", count="", quantity="12.5", bags="", reason="")
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post(url + "category/add/", {"name": "Cones"}).json()["id"], "Cones")
            fields = self.client.get(url + "new/").context["form"].fields
            self.assertEqual([f for f in fields if f != "packaging_material"], list(data))
            for unit in ("from_unit", "to_unit"):
                self.assertEqual([c[1] for c in fields[unit].choices][1:], ["1", "2", "3"])
            self.assertEqual([c[1] for c in fields["category"].choices][1:],
                             ["Bale stock", "Single yarn stock", "Packaging material stock", "Double yarn stock", "Cones"])
            for field, value in [(f, "") for f in data if f not in ("reason", "count", "bags")] + [("quantity", "0"), ("to_unit", "U1")]:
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
                if (url.startswith("/admin/") and not user.is_staff) or (url == "/costing/profit-loss/" and who == "owner"):
                    continue
                page = self.client.get(url)
                for fmt, kind in (("xlsx", "spreadsheetml"), ("pdf", "pdf"), ("csv", "csv")):
                    self.assertContains(page, f"export={fmt}", msg_prefix=url)
                    self.assertIn(kind, self.client.get(f"{url}?export={fmt}")["Content-Type"], url)
                self.assertContains(page, "window.print()", msg_prefix=url)

    def test_masters_show_the_history(self):
        from conversion.models import ConversionRecord, ConversionWastage, PackagingMaterial
        from core.menu import MENU
        from doubling.models import DoublingRecord, DoublingWastage, WastageName
        from purchase.models import Item, PurchaseCategory, PurchaseOrder, Supplier
        from spinning.models import ProductionEntry, YarnCount
        from stock_transfer.models import Transfer
        self.assertEqual([e[0] for e in dict(MENU)["Masters"]], ["Customer", "Supplier", "Count", "Packaging material",
                                                                 "Fibre", "Doubling", "Conversion unit"])
        u1, u2, u3 = self.units
        day = date(2026, 12, 10)
        Supplier.objects.create(name="Sri Mills"), Item.objects.create(name="MCU-5"), Item.objects.create(name="Cone box")
        YarnCount.objects.get_or_create(name="2/42"), WastageName.objects.create(name="Hard")
        PurchaseCategory.objects.get_or_create(name="Material payable"), PurchaseCategory.objects.get_or_create(name="Packaging material")
        buy = dict(date=day, supplier_id="Sri Mills", rate=D("10"), gst_percent=D("0"), invoice_number="P")
        PurchaseOrder.objects.create(unit=u2, item_id="MCU-5", quantity=D("5"), category_id="Material payable", **buy)
        PurchaseOrder.objects.create(unit=u1, item_id="Cone box", quantity=D("80"), category_id="Packaging material",
                                     packaging_material="Cone", **buy)
        PackagingMaterial.objects.create(conversion_name="Sun", date=day, packaging_material="Cone", quantity=40)
        Transfer.objects.create(date=day, from_unit=u2, to_unit=u3, category_id="Packaging material stock",
                                packaging_material="Cone", quantity=D("7"))
        job = dict(date=day, dc_no="1", issued_kgs=D("100"), received_kgs=D("90"), job_charge=D("2"), count="2/42")
        DoublingRecord.objects.create(name="Lakshmi", unit=u1, **job)
        DoublingRecord.objects.create(name=" lakshmi ", unit=u2, **dict(job, date=date(2026, 12, 12), count=""))
        ConversionRecord.objects.create(name="Sun", unit=u2, bales=3, received_bags=4, **job)
        for model, name in ((DoublingWastage, "Lakshmi"), (ConversionWastage, "Sun")):
            model.objects.create(name=name, date=day, wastage_name_id="Hard", received_kgs=D("1"))
        ProductionEntry.objects.create(date=day, unit=u1, count_id="2/42", spinning_kgs=D("50"), autoconer_kgs=D("49"), bags=1)
        SalesRecord.objects.create(date=day, name="Ravi", invoice="A-1", phone_number="9876543210", count="2/42", kgs=D("10"),
                                   rate=D("100"), cgst_percent=D("0"), sgst_percent=D("0"), payment_terms_status="Paid", category_id="PSF")

        def totals(key, query=""):
            page = self.client.get(f"/masters/{key}/{query}")
            self.assertEqual(page.status_code, 200, key)
            return page.context["page"].paginator.count, [t[0] for t in page.context["totals"] if t[0] != ""]
        for who in ("owner", "admin"):
            self.client.force_login(self.users[who])
            self.assertEqual(totals("customer"), (1, [D("10"), 0, D("1000")]))      # Kgs, Bags, Total Amount
            self.assertEqual(totals("supplier"), (2, [D("850")]))
            self.assertEqual(totals("count"), (4, [D("50"), D("49"), D("200"), D("180"), D("10")]))
            self.assertEqual(totals("packaging-material"), (3, [D("80"), 40, D("7")]))
            self.assertEqual(totals("fibre"), (1, [D("5"), D("50")]))
            self.assertEqual(totals("doubling"), (3, [D("200"), D("180"), D("19"), D("1"), D("360")]))
            self.assertEqual(totals("conversion-unit"), (2, [3, D("100"), D("90"), 4, D("9"), D("1"), D("180")]))
            self.assertEqual(totals("doubling", "?name=LAKSHMI&date_from=2026-12-11")[0], 1)     # same name, other spelling
            self.assertEqual(totals("doubling", "?unit=U2")[0], 1)
            self.assertEqual(totals("supplier", "?name=Nobody")[0], 0)
            self.assertEqual(totals("customer", "?date_to=2026-13-45")[0], 1)
            self.assertContains(self.client.get("/masters/packaging-material/"), "2 → 3")
            self.assertEqual(self.client.get("/masters/other/").status_code, 404)
        self.client.force_login(self.users["stores"])       # unit 1 only
        self.assertEqual(totals("supplier")[0], 1)
        self.assertEqual(totals("packaging-material")[0], 2)
        User.objects.create_user("prod", "", "x")
        UserProfile.objects.create(user=User.objects.get(username="prod"), role=roles.PRODUCTION).units.set(self.units)
        self.client.force_login(User.objects.get(username="prod"))
        self.assertEqual(self.client.get("/masters/customer/").status_code, 403)
        self.assertEqual(totals("count")[0], 1)     # without the sales and job-work entries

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
                    for u, s, *_ in self.client.get("/inventory/" + q).context["rows"]}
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
        # single yarn by count from production; wastage split three ways, entries without a unit left out
        from conversion.models import ConversionWastage
        from doubling.models import DoublingWastage, WastageName
        WastageName.objects.create(name="Hard")
        DoublingWastage.objects.create(name="L", date=day, unit_id="U2", wastage_name_id="Hard", received_kgs="2")
        ConversionWastage.objects.create(name="S", date=day, unit_id="U2", wastage_name_id="Hard", received_kgs="3")
        ConversionWastage.objects.create(name="S", date=day, wastage_name_id="Hard", received_kgs="50")
        ProductionEntry.objects.create(date=day, unit_id="U1", count_id="40s", spinning_kgs=1, autoconer_kgs=2, bags=4)
        rows = {u: s for u, s, *_ in self.client.get("/inventory/?as_of=2026-12-31").context["rows"]}
        self.assertEqual(rows["1"]["yarn"], [("40s", D("3"), 7)])
        self.assertEqual(rows["1"]["yarn_bags"], 7)
        # double yarn: received bags of doubling, by received count (the count when that is empty)
        from doubling.models import DoublingRecord
        for count, received_count, kgs, bags in (("40s", "2/40s", 90, 3), ("40s", "", 50, 2), ("40s", "2/40s", 10, 1), ("40s", "2/40s", 0, 0)):
            DoublingRecord.objects.create(date=day, name="D", dc_no="1", unit_id="U1", issued_kgs=100, count=count,
                                          received_count=received_count, received_kgs=kgs, received_bags=bags, job_charge=1)
        rows = {u: s for u, s, *_ in self.client.get("/inventory/?as_of=2026-12-31").context["rows"]}
        self.assertEqual(rows["1"]["double"], [("2/40s", D("100"), 4), ("40s", D("50"), 2)])
        self.assertEqual((rows["1"]["double_bags"], rows["2"]["double"]), (6, []))
        self.assertEqual([rows["2"][k].value for k in ("wastage_production", "wastage_doubling", "wastage_conversion", "wastage")],
                         [D("4.5"), 2, 3, D("9.5")])

    def test_wastage_entries(self):
        from core.models import Department
        from spinning.models import WastageEntry
        Department.objects.create(code="QC", name="Quality")     # Masters departments are not offered here
        url = "/wastage-entries/"
        data = dict(date="2026-12-15", unit="U1", department="Carding", category="Hard waste", kgs="12.5")
        for name in ("admin",):  # the owner is read-only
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
        data = dict(date=today.isoformat(), unit="U1", count="40s", processing_kgs="1200.5", spinning_kgs="1050.5", autoconer_kgs="1000", bags="20", remarks="")
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post(url + "count/add/", {"name": "40s"}).json()["id"], "40s")
            form = self.client.get(url + "new/").context["form"]
            self.assertEqual(list(form.fields), list(data))
            self.assertEqual([str(c[1]) for c in form.fields["unit"].choices][1:], ["1", "2", "3"])
            for field, value in [(f, "") for f in data if f not in ("processing_kgs", "remarks")] + [("processing_kgs", "-1"), ("spinning_kgs", "-1"), ("bags", "-1")]:
                page = self.client.post(url + "new/", dict(data, **{field: value}))
                self.assertEqual(list(page.context["form"].errors), [field])
            page = self.client.post(url + "new/", dict(data, processing_kgs="", spinning_kgs="0", autoconer_kgs="0", bags="0"))
            self.assertContains(page, "All of them cannot be 0")
            page = self.client.post(url + "new/", data, follow=True)
            self.assertContains(page, "20 bags.")
            self.client.post(url + "new/", dict(data, unit="U2", date="2020-01-01", bags="1", processing_kgs=""))      # may be empty
            self.assertEqual(self.client.get(url).context["totals"]["processing"], D("1200.5"))
            self.assertEqual(self.client.get(url).context["totals"]["bags"], 21)
            self.assertNotContains(self.client.get(url), "Cone Cover")
            for q in (f"?unit=U1&count=40s&date_from={today}", "?date_to=bad", "?export=xlsx", "?export=pdf"):
                self.assertEqual(self.client.get(url + q).status_code, 200, q)
            c = self.client.get("/").context
            self.assertEqual({k: c["production"][k] for k in ("today", "month", "spun")},
                             dict(today=D("1000"), month=D("1000"), spun=D("1050.5")))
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
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post("/doubling-wastage/name/add/", {"name": "Hard waste"}).json()["id"], "Hard waste")
            self.assertContains(self.client.get(base + "new/"), ">Hard waste</option>", count=1)
            data = dict(name="Lakshmi", dc_no="", date="2026-12-15", unit="U1", wastage_name="Hard waste", received_kgs="12.5")
            for field in ("name", "date", "unit", "wastage_name"):          # Received Kgs is not needed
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
        self.exp = dict(unit=self.unit.pk, date="2026-12-10", department="", description="Lorry", amount="1200",
                        category=ExpenseCategory.objects.get(name="Spares", active=True).pk, payment_mode="CASH", cash_at="HO",
                        payment_status="UNPAID", payment_ref="", payee="KPN", bill_no="", remarks="", _action="submit")

    def test_expense_and_payable(self):
        from expenses.models import Expense
        for name in ("admin",):  # the owner is read-only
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
            self.assertEqual((data["summary"][0][1], [data["rows"][0][2], data["rows"][0][-1]]), (D("9000"), [date(2026, 12, 10), D("9000")]))
            self.client.post(f"/d/expense/{big.pk}/do/reverse/", {"reason": "wrong"})
            self.assertEqual(self.client.get("/accounts-report/payable/").context["data"]["rows"], [])
            for e in Expense.objects.all():
                self.client.post(f"/d/expense/{e.pk}/do/delete/")
            self.assertEqual(Expense.objects.count(), 0)

    def test_only_unpaid_expenses_are_payable(self):
        from expenses.models import Expense
        for name in ("admin",):  # the owner is read-only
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
        for name in ("admin",):  # the owner is read-only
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
        self.assertEqual(ExpenseCategory.objects.count(), before + 1)
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.post(url, {"name": "x"}).status_code, 403)

    def test_payable_role_follows_expense_category(self):
        from expenses.models import Expense, ExpenseCategory
        roles_ = ["Material payable", "Conversion", "Doubling", "Spares", "Others"]
        self.assertEqual([c[1] for c in self.client.get("/d/expense/new/").context["form"].fields["category"].choices][1:], roles_)
        tea = self.client.post("/expense-category/add/", {"name": "Tea"}).json()["id"]
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            cats = [ExpenseCategory.objects.get(name=r, active=True).pk for r in roles_] + [tea]
            for i, cat in enumerate(cats):
                self.client.post("/d/expense/new/", dict(self.exp, category=cat, amount=str(i + 1)))
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]
            self.assertEqual(data["columns"][4:12], [roles_[0], "Packaging material", "Single yarn stock", "Double yarn stock",
                                                     *roles_[1:]])   # Purchase categories too
            self.assertEqual([[k for k in range(4, 12) if r[k]] for r in data["rows"]], [[4], [8], [9], [10], [11], [11]])
            self.assertEqual([r[0] for r in data["rows"]], [1, 2, 3, 4, 5, ""])     # rows by role, the party again in each
            self.assertEqual([(i, label.split(" ·")[0]) for i, label in data["sections"]], list(enumerate(roles_)))   # a heading a role
            tables = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]["tables"]
            self.assertEqual([(t["title"], t["total"], len(t["rows"])) for t in tables],      # a table of its own for each role
                             [("Material payable", 1, 1), ("Conversion", 2, 1), ("Doubling", 3, 1), ("Spares", 4, 1), ("Others", 11, 2)])
            one = self.client.get("/accounts-report/payable/?as_of=2026-12-15&type=Spares").context["data"]     # the Type filter
            self.assertEqual(([t["title"] for t in one["tables"]], one["summary"][0][1]), (["Spares"], 4))
            # Due Days: the bills older than 15 / 30 days on the date of the list
            due = lambda q: self.client.get(f"/accounts-report/payable/?{q}").context["data"]["summary"][0][1]
            self.assertEqual((due("as_of=2026-12-15&due=15"), due("as_of=2027-01-31&due=30")), (0, due("as_of=2027-01-31")))
            self.assertEqual({f["name"]: f["label"] for f in self.client.get("/accounts-report/receivable/?due=30").context["filters"]}["due"],
                             "Due Date")
            # From / To: the bills dated in the period (these are dated 10-12-2026)
            self.assertEqual(len(self.client.get("/accounts-report/payable/?date_from=2026-12-10&date_to=2026-12-15").context["data"]["rows"]), 6)
            self.assertEqual(self.client.get("/accounts-report/payable/?date_from=2026-12-11&date_to=2026-12-15").context["data"]["rows"], [])
            self.assertEqual(self.client.get("/accounts-report/payable/?date_to=2026-12-09").context["data"]["rows"], [])
            st = self.client.get("/accounts-report/payable/party/?as_of=2026-12-15&name=" + self.exp["payee"]).context["data"]
            self.assertEqual([(t["title"], t["total"]) for t in st["tables"]],          # the statement too: a table a role
                             [("Material payable", 1), ("Conversion", 2), ("Doubling", 3), ("Spares", 4), ("Others", 11)])
            Expense.objects.all().delete()

    def test_doubling_payment_is_payable(self):
        data = dict(date="2026-12-12", name="Lakshmi", dc_no="DC-1", unit="U1", issued_kgs="1000", count="", received_kgs="0",
                    job_charge="9.50", remarks="")
        url = "/accounts-report/payable/?as_of=2026-12-15"
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            from doubling.models import DoublingRecord
            from expenses.models import Expense
            self.client.post("/doubling/new/", data)
            self.assertEqual(self.client.get(url).context["data"]["rows"], [])       # nothing received yet
            pk = DoublingRecord.objects.get().pk
            self.client.post(f"/doubling/{pk}/edit/", dict(data, received_kgs="950.5"))
            self.client.post("/d/expense/new/", dict(self.exp, payee="lakshmi"))     # same party, other column
            d = self.client.get(url).context["data"]
            self.assertEqual([(r[1], r[9], r[10], r[3]) for r in d["rows"]],
                             [("Lakshmi", D("9029.75"), "", "3 days"), ("Lakshmi", "", D("1200"), "5 days")])   # Doubling before Spares
            self.assertEqual(d["columns"][9:11], ["Doubling", "Spares"])
            self.assertEqual(d["summary"], [("Total payable (Rs)", D("10229.75"), "1 party · 2 bills")])
            self.assertEqual(self.client.get(url + "&export=xlsx").status_code, 200)
            DoublingRecord.objects.all().delete()
            Expense.objects.all().delete()

    def test_receivable_follows_sales_records(self):
        for inv, kgs in (("A-1", "10"), ("A-2", "20")):
            self.client.post("/sales-record/new/", dict(self.data, invoice=inv, kgs=kgs, rate="100"))
        data = self.client.get("/accounts-report/receivable/?as_of=2026-12-20").context["data"]
        self.assertEqual([r[7] for r in data["rows"]], [D("1050.00"), D("3150.00")])
        self.assertEqual(data["rows"][0][3], "5 days")
        # the Category filter: the bills of one sales category
        category = SalesRecord.objects.get(invoice="A-1").category_id
        other = SalesCategory.objects.exclude(name=category).first() or SalesCategory.objects.create(name="Other")
        on = lambda c: len(self.client.get(f"/accounts-report/receivable/?as_of=2026-12-20&category={c}").context["data"]["rows"])
        self.assertEqual((on(category), on(other.name)), (2, 0))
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
        self.client.post("/payment-receipt/new/", dict(name="Ravi", date=today, mode="Cash", cash_at="HO", entry_type="Receipt", amount="50"))
        self.client.post("/d/expense/new/", dict(self.exp, date=today))
        from core.models import Unit
        from purchase.models import Item, PurchaseCategory, PurchaseOrder, Supplier
        from spinning.models import ProductionEntry, YarnCount
        u2 = Unit.objects.create(code="U2", name="Unit 2")
        for user in self.users.values():
            user.profile.units.add(u2)
        YarnCount.objects.create(name="40s"), Supplier.objects.create(name="S"), Item.objects.create(name="I")
        PurchaseCategory.objects.get_or_create(name="Material payable")
        ProductionEntry.objects.create(date=timezone.localdate(), unit=u2, count_id="40s", spinning_kgs=30, autoconer_kgs=25, bags=1)
        ProductionEntry.objects.create(date=date(2020, 1, 1), unit=u2, count_id="40s", spinning_kgs=8, autoconer_kgs=7, bags=1)
        for day in (timezone.localdate(), date(2020, 1, 1)):
            PurchaseOrder.objects.create(date=day, unit=u2, supplier_id="S", item_id="I", category_id="Material payable",
                                         quantity=5, rate=10, gst_percent=0, invoice_number="P")
        job = dict(date=today, name="X", dc_no="1", unit="U1", issued_kgs="100", count="", received_kgs="60", job_charge="1", remarks="")
        self.client.post("/doubling/new/", job)
        self.client.post("/conversion/new/", dict(job, bales="1", received_bags="0"))
        for name in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[name])
            c = self.client.get("/").context
            self.assertEqual([p[2] for p in c["party_stock"]], [D("40"), D("40")])
            links = re.findall(r'<a class="(?:tile|card|hero-link)[^"]*"([^>]*)>', self.client.get("/").content.decode())
            self.assertEqual(len(links), 23)        # wastage in three tiles: production, doubling, conversion
            for link in links:      # every card leads to a page
                self.assertEqual(self.client.get(link.split('"')[1].replace("&amp;", "&")).status_code, 200, link)
            made = c["production"]
            self.assertEqual((made["total"], made["upto"]), (D("32"), timezone.localdate()))     # 25 today and 7 in 2020
            self.assertEqual(c["day"], timezone.localdate() - datetime.timedelta(days=1))     # yesterday by default
            self.assertEqual(made["units"], [("Unit 1", None), ("Unit 2", None)])
            on_day = self.client.get(f"/?day={timezone.localdate():%Y-%m-%d}")
            self.assertEqual(on_day.context["production"]["units"], [("Unit 1", None), ("Unit 2", D("25"))])
            self.assertContains(on_day, "<b>Total</b><b>25</b>")
            self.assertEqual(self.client.get("/?day=2020-01-01").context["production"]["day"], D("7"))
            old = self.client.get("/?day=2020-01-01").context          # the whole dashboard follows the date picked
            self.assertEqual((old["today"], old["production"]["total"], old["on"]), (date(2020, 1, 1), D("7"), "on 01-01-2020"))
            self.assertEqual([p[2] for p in old["party_stock"]], [0, 0])      # the job work was given today, not in 2020
            self.assertEqual({x["key"]: x["points"] for x in c["unit_charts"]},
                             {"production": [["Unit 1", 0.0], ["Unit 2", 25.0]], "purchase": [["Unit 1", 0.0], ["Unit 2", 50.0]],
                              "sales": [["Unit 1", 1050.0], ["Unit 2", 0.0]]})
            self.assertEqual(c["sales"], dict(today=D("1050"), count=1, kgs=D("10"), month=D("1050"), year=D("1050")))
            self.assertEqual(c["expenses"], dict(today=D("1200"), month=D("1200")))
            self.assertEqual(c["receivable"], dict(total=D("2050"), parties=1, bills=2))
            # From / To: production, sales and expenses of the dates; the charts over them
            span = self.client.get(f"/?date_from=2020-01-01&date_to={today}")
            r = span.context
            self.assertEqual((r["start"], r["today"], r["span"]), (date(2020, 1, 1), timezone.localdate(), True))
            self.assertEqual(r["production"]["units"], [("Unit 1", None), ("Unit 2", D("32"))])
            self.assertEqual((r["sales"]["today"], r["sales"]["count"]), (D("2100"), 2))
            self.assertEqual(r["expenses"]["today"], D("1200"))
            self.assertEqual(r["trend"][0][1] + r["trend"][-1][1], 32.0)
            self.assertEqual({x["key"]: x["points"] for x in r["unit_charts"]}["production"], [["Unit 1", 0.0], ["Unit 2", 32.0]])
            self.assertContains(span, 'name="date_from" value="2020-01-01"')
            self.assertEqual(self.client.get(f"/?date_from={today}&date_to=2020-01-01").context["start"], date(2020, 1, 1))  # swapped
            self.assertEqual(self.client.get("/?date_from=2020-01-01&date_to=2020-01-01").context["production"]["day"], D("7"))
        self.client.force_login(self.users["hr"])
        page = self.client.get("/")
        self.assertNotContains(page, "Revenue")
        self.assertEqual([x["key"] for x in page.context["unit_charts"]], ["production"])
        self.assertNotContains(page, "receivables")

    def test_receipt_comes_off_the_first_bill(self):
        from expenses.models import PaymentReceipt
        new = "/payment-receipt/new/"
        entry = dict(name="Ravi", date="2026-12-15", mode="Cash", cash_at="HO", entry_type="Receipt", amount="400")

        def names():
            return [c[0] for c in self.client.get(new).context["form"].fields["name"].choices]

        def rows():
            data = self.client.get("/accounts-report/receivable/?as_of=2026-12-20").context["data"]
            return [(r[4], r[5], r[6], r[7]) for r in data["rows"]]

        for user in ("admin",):  # the owner is read-only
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
            found = [tuple(r[i] or "" for i in (9, 10, 12)) for r in data["rows"]]
            return sorted(found, key=lambda t: t[0] != ""), data["summary"][0][1]      # Spares, then Doubling, each by date

        def add(name):
            return self.client.post("/payment-receipt/name/add/", {"name": name})

        for user in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[user])
            self.client.post("/d/expense/new/", self.exp)                       # 1200 on the 10th
            self.client.post("/doubling/new/", dbl)                             # 1000 on the 12th
            self.assertEqual(rows(), ([("", D("1200"), D("1200")), (D("1000"), "", D("1000"))], D("2200")))
            self.client.post(new, entry)
            self.assertEqual(rows(), ([("", D("700"), D("700")), (D("1000"), "", D("1000"))], D("1700")))
            self.client.post(new, dict(entry, mode="Cash", cash_at="HO", amount="900"))
            self.assertEqual(rows(), ([(D("800"), "", D("800"))], D("800")))
            exp = Expense.objects.get()
            self.client.post(f"/d/expense/{exp.pk}/do/paid/")
            exp.refresh_from_db()
            self.assertEqual((exp.payment_status, exp.adjusted_amount), ("PAID", D("1200")))
            self.assertEqual(rows(), ([(D("800"), "", D("800"))], D("800")))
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
        entry = dict(name="Ravi", date="2026-12-15", mode="Cash", cash_at="HO", entry_type="Receipt", amount="1000")
        sale = dict(self.data, kgs="10", rate="100")                            # 1050

        def due(page, col):
            rows = self.client.get(f"/accounts-report/{page}/?as_of=2026-12-20").context["data"]["rows"]
            return [r[col] for r in rows]

        for user in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[user])
            self.client.post("/sales-record/new/", dict(sale, invoice="A-1"))
            self.client.post(new, entry)
            self.assertEqual((due("receivable", 7), due("payable", 11)), ([D("50")], []))
            page = self.client.post(new, dict(entry, date="2026-12-16", amount="350"), follow=True)
            self.assertContains(page, "Rs 300.00 is more than the bills, so it is added to Payable.")
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-20").context["data"]
            self.assertEqual((data["rows"][0][1], data["rows"][0][11], data["rows"][0][3]), ("Ravi", D("300"), "4 days"))
            last = PaymentReceipt.objects.get(amount=350)
            self.assertEqual(data["cell_links"][0][11], f"/payment-receipt/{last.pk}/edit/")
            self.assertIn("/accounts-report/payable/party/?name=", data["cell_links"][0][1])       # the name opens its statement
            self.client.post(new, dict(entry, entry_type="Payment", amount="100"))          # paid back in part
            self.assertEqual((due("receivable", 7), due("payable", 11)), ([], [D("200")]))
            self.client.post("/sales-record/new/", dict(sale, invoice="A-2", date="2026-12-17"))  # the next bill uses the rest
            self.assertEqual((due("receivable", 7), due("payable", 11)), ([D("850")], []))
            PaymentReceipt.objects.all().delete()
            SalesRecord.objects.all().delete()

    def test_payment_to_a_new_name_goes_to_receivable(self):
        from doubling.models import DoublingRecord
        from expenses.models import PartyName, PaymentReceipt
        new = "/payment-receipt/new/"
        entry = dict(name="New Party", date="2026-12-10", mode="Cash", cash_at="HO", entry_type="Payment", amount="5000")
        dbl = dict(date="2026-12-12", name="new party", dc_no="DC-1", unit="U1", issued_kgs="100", count="", received_kgs="100",
                   job_charge="10", remarks="")

        def rows(page):
            return self.client.get(f"/accounts-report/{page}/?as_of=2026-12-15").context["data"]["rows"]

        for user in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[user])
            self.client.post("/payment-receipt/name/add/", {"name": "New Party"})
            page = self.client.post(new, entry, follow=True)
            self.assertContains(page, "Rs 5,000.00 is more than the bills, so it is added to Receivable.")
            self.assertEqual([r[1:3] + r[4:8] for r in rows("receivable")],
                             [["New Party", date(2026, 12, 10), "Excess payment 10-12-2026", D("5000"), "", D("5000")]])
            self.assertEqual(rows("payable"), [])
            self.assertEqual(self.client.get("/accounts-report/receivable/?export=xlsx").status_code, 200)
            self.client.post("/doubling/new/", dbl)                                     # 1000, uses the excess
            self.assertEqual(([r[7] for r in rows("receivable")], rows("payable")), ([D("4000")], []))
            self.client.post(new, dict(entry, date="2026-12-13", entry_type="Receipt", amount="4100"))      # given back, 100 extra
            self.assertEqual((rows("receivable"), [r[11] for r in rows("payable")]), ([], [D("100")]))
            for model in (PaymentReceipt, PartyName, DoublingRecord):
                model.objects.all().delete()

    def test_receipt_from_a_new_name_goes_to_payable(self):
        from expenses.models import PartyName, PaymentReceipt
        for user in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[user])
            self.client.post("/payment-receipt/name/add/", {"name": "New Party"})
            self.client.post("/payment-receipt/new/", dict(name="New Party", date="2026-12-15", mode="Cash", cash_at="HO",
                                                           entry_type="Receipt", amount="5000"))
            data = self.client.get("/accounts-report/payable/?as_of=2026-12-15").context["data"]
            rec = PaymentReceipt.objects.get()
            self.assertEqual([(r[1], r[11], r[3]) for r in data["rows"]], [("New Party", D("5000"), "Today")])
            self.assertEqual([c[11] for c in data["cell_links"]], [f"/payment-receipt/{rec.pk}/edit/"])
            self.assertEqual(self.client.get("/accounts-report/receivable/").context["data"]["rows"], [])
            rec.delete()
            PartyName.objects.all().delete()

    def test_excess_payment_goes_to_receivable(self):
        from expenses.models import Expense, PaymentReceipt
        for user in ("admin",):  # the owner is read-only
            self.client.force_login(self.users[user])
            self.client.post("/d/expense/new/", self.exp)                       # KPN, 1200 unpaid
            page = self.client.post("/payment-receipt/new/", dict(name="KPN", date="2026-12-15", mode="Cash", cash_at="HO",
                                                                  entry_type="Payment", amount="1500"), follow=True)
            self.assertContains(page, "Rs 300.00 is more than the bills, so it is added to Receivable.")
            due = {p: self.client.get(f"/accounts-report/{p}/?as_of=2026-12-15").context["data"]["rows"] for p in ("payable", "receivable")}
            self.assertEqual(due["payable"], [])
            self.assertEqual([(r[1], r[7]) for r in due["receivable"]], [("KPN", D("300"))])
            PaymentReceipt.objects.all().delete()
            Expense.objects.all().delete()


class ActivityLogTests(TestCase):
    client_class = ReasonClient

    def setUp(self):
        self.users = {}
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("accounts", roles.ACCOUNTS)):
            self.users[name] = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=self.users[name], role=role)

    def test_only_owner_and_admin_open_it(self):
        for name, status in (("owner", 200), ("admin", 200), ("accounts", 403)):
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.get("/activity-log/").status_code, status, name)
            menu = [label for label, *_ in self.client.get("/").context["top_menu"]]
            self.assertEqual("Activity log" in menu, status == 200, name)

    def test_log_in_out_and_edits_are_listed(self):
        self.client.post("/accounts/login/", {"username": "accounts", "password": "wrong"})
        self.client.post("/accounts/login/", {"username": "accounts", "password": "x"})
        self.client.post("/accounts/logout/")
        SalesCategory.objects.create(name="Activity test")
        self.client.force_login(self.users["owner"])
        rows = self.client.get("/activity-log/?action=login").context["page"].object_list
        # newest first; force_login of the owner is a log in too
        self.assertEqual([r["action"] for r in rows], ["Logged in", "Logged out", "Logged in", "Failed log in"])
        self.assertEqual([r["user"] for r in rows[:3]], ["owner", "accounts", "accounts"])
        self.assertEqual(rows[3]["item"], "User name typed: accounts")
        self.assertEqual(self.client.get("/activity-log/?action=CREATE&q=Activity+test").context["page"].paginator.count, 1)
        self.assertEqual(self.client.get("/activity-log/?export=csv").status_code, 200)


class LoginsPageTests(TestCase):
    """Administration > Logins: the administrator changes another login's username and password; the owner only looks."""
    client_class = ReasonClient

    def setUp(self):
        self.users = {}
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("accounts", roles.ACCOUNTS)):
            self.users[name] = User.objects.create_user(name, "", "Old-pass-123")
            UserProfile.objects.create(user=self.users[name], role=role)

    def test_who_opens_it(self):
        acc = self.users["accounts"].pk
        for name, view, edit in (("admin", 200, 200), ("owner", 200, 403), ("accounts", 403, 403)):
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.get("/logins/").status_code, view, name)
            self.assertEqual(self.client.get(f"/logins/{acc}/").status_code, edit, name)
            menu = dict(self.client.get("/").context["menu"]) if view == 200 else {}
            self.assertEqual("Logins" in [label for label, *_ in menu.get("Administration", [])], view == 200, name)
        self.assertNotContains(self.client.get("/"), "/logins/")     # accounts: no menu entry
        self.client.force_login(self.users["owner"])
        self.assertNotContains(self.client.get("/logins/"), f"/logins/{acc}/")     # read-only: no Change buttons
        self.assertEqual(self.client.post(f"/logins/{acc}/", {"username": "x"}).status_code, 403)
        self.assertEqual(User.objects.get(pk=acc).username, "accounts")

    def test_admin_changes_username_and_password(self):
        from core.models import AuditLog
        target = self.users["accounts"]
        self.client.force_login(self.users["admin"])
        url = f"/logins/{target.pk}/"
        for data, field in (({"username": "owner"}, "username"),                        # taken
                            ({"username": "bad name!"}, "username"),
                            ({"username": "acc", "password1": "New-pass-456", "password2": "Other-789"}, "password2"),
                            ({"username": "acc", "password1": "short", "password2": "short"}, "password1")):
            page = self.client.post(url, data)
            self.assertEqual(page.status_code, 200)
            self.assertIn(field, page.context["form"].errors, data)
        self.assertRedirects(self.client.post(url, {"username": "acc2", "password1": "New-pass-456", "password2": "New-pass-456"}), f"/logins/?changed={target.pk}")
        target.refresh_from_db()
        self.assertEqual(target.username, "acc2")
        self.assertTrue(target.check_password("New-pass-456"))
        logs = AuditLog.objects.filter(model="auth.User", object_id=str(target.pk))
        self.assertTrue(any(log.changes.get("username") == ["accounts", "acc2"] for log in logs))
        self.assertTrue(any(log.changes.get("password") == ["", "changed"] for log in logs))
        self.assertFalse(any("New-pass-456" in str(log.changes) + log.note for log in logs))     # never the password
        # username only: the password stays
        self.client.post(url, {"username": "acc3", "password1": "", "password2": ""})
        target.refresh_from_db()
        self.assertEqual(target.username, "acc3")
        self.assertTrue(target.check_password("New-pass-456"))
        c = Client()
        self.assertTrue(c.login(username="acc3", password="New-pass-456"))
        # the administrator's own password: still signed in afterwards
        me = self.users["admin"]
        self.client.post(f"/logins/{me.pk}/", {"username": "admin", "password1": "Mine-pass-789", "password2": "Mine-pass-789"})
        self.assertEqual(self.client.get("/logins/").status_code, 200)


class GroupedListTests(TestCase):
    """Lists are grouped by name like Payables: S.No and the name on the first entry of each name only."""

    def test_sales_record_grouped_by_name(self):
        from core.grouping import grouped_page
        cat, _ = SalesCategory.objects.get_or_create(name="PSF")
        for day, name in ((10, "Ravi"), (12, "aman"), (11, " Ravi "), (9, "Aman"), (13, "Kumar")):
            SalesRecord.objects.create(date=date(2026, 12, day), name=name, invoice=f"I{day}", kgs=1, rate=1,
                                       cgst_percent=0, sgst_percent=0, payment_terms_status="Unpaid", category=cat)
        page = grouped_page(SalesRecord.objects.all(), "name", 1)
        self.assertEqual([(o.date.day, o.group_no, o.group_first) for o in page],
                         [(12, 1, True), (9, 1, False), (13, 2, True), (11, 3, True), (10, 3, False)])
        # the Name filter: a name typed whole gives that name; a part of a name gives every name containing it
        from django.test import RequestFactory

        from core.grouping import only_name

        def named(text):
            request = RequestFactory().get("/", {"name": text})
            return sorted({o.name.strip() for o in only_name(SalesRecord.objects.all(), "name", request)}), request
        self.assertEqual(named("ravi")[0], ["Ravi"])
        self.assertEqual(named("a")[0], ["Aman", "Kumar", "Ravi", "aman"])
        self.assertEqual(named("man")[0], ["Aman", "aman"])
        self.assertEqual(named("xyz")[0], [])
        self.assertEqual(named("a")[1].name_options, ["aman", "Kumar", "Ravi"])     # the names offered while typing
        page = grouped_page(SalesRecord.objects.all(), "name", 2, per_page=4)    # a group cut by the page shows its name again
        self.assertEqual([(o.group_no, o.group_first) for o in page], [(3, True)])


class CountListTests(TestCase):
    """Counts are made in Production and Doubling only; the other pages choose from that one list."""
    client_class = ReasonClient

    def setUp(self):
        from core.models import Unit
        from spinning.models import YarnCount
        YarnCount.objects.create(name="40s")
        self.unit = Unit.objects.create(code="U1", name="Unit 1")
        self.users = {}
        for name, role in (("admin", roles.ADMIN), ("stores", roles.STORES), ("accounts", roles.ACCOUNTS)):
            self.users[name] = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=self.users[name], role=role).units.add(self.unit)

    def test_counts_come_from_production_and_doubling(self):
        from conversion.models import ConversionRecord
        from doubling.models import DoublingRecord
        from spinning.models import YarnCount
        self.client.force_login(self.users["admin"])
        dbl = dict(date="2026-12-15", name="L", dc_no="1", unit="U1", issued_kgs="100", count="40s", received_kgs="",
                   received_count="2/40s", job_charge="1", remarks="")
        page = self.client.post("/doubling/new/", dbl)
        self.assertEqual(page.status_code, 200)                                 # 2/40s is not in the list yet
        self.assertIn("received_count", page.context["form"].errors)
        self.assertContains(self.client.get("/doubling/new/"), "/doubling/count/add/")
        self.assertEqual(self.client.post("/doubling/count/add/", {"name": "2/40s"}).json(), {"id": "2/40s", "name": "2/40s"})
        self.assertEqual(self.client.post("/doubling/new/", dbl).status_code, 302)
        self.assertEqual(DoublingRecord.objects.get().received_count, "2/40s")
        # Sales and Conversion: the same list; "+ Add" and Delete in Conversion, not in Sales
        for url in ("/sales-record/new/", "/conversion/new/"):
            page = self.client.get(url)
            self.assertEqual([c for c, _ in page.context["form"].fields["count"].choices], ["", "2/40s", "40s"], url)
            (self.assertContains if "conversion" in url else self.assertNotContains)(page, "/conversion/count/add/")
        add = "/conversion/count/add/"
        self.assertEqual(self.client.post(add, {"name": "70s"}).json(), {"id": "70s", "name": "70s"})
        self.assertContains(self.client.get("/sales-record/new/"), "70s")
        self.assertEqual(self.client.post(add, {"delete": "1", "value": "70s"}).status_code, 400)                  # no reason
        self.assertEqual(self.client.post(add, {"delete": "1", "value": "70s", "change_reason": "x"}).json()["hidden"], False)
        self.assertFalse(YarnCount.objects.filter(name="70s").exists())
        conv = dict(dbl, bales="1", received_bags="")
        self.assertIn("count", self.client.post("/conversion/new/", dict(conv, count="99s")).context["form"].errors)
        self.assertEqual(self.client.post("/conversion/new/", dict(conv, count="2/40s")).status_code, 302)
        # an old entry keeps a count typed before the list
        ConversionRecord.objects.update(count="old 30s")
        rec = ConversionRecord.objects.get()
        self.assertIn(("old 30s", "old 30s"), self.client.get(f"/conversion/{rec.pk}/edit/").context["form"].fields["count"].choices)
        self.assertFalse(YarnCount.objects.filter(name="old 30s").exists())
        # only Production, Doubling and Conversion users add counts
        self.client.force_login(self.users["accounts"])
        for url in ("/doubling/count/add/", "/conversion/count/add/"):
            self.assertEqual(self.client.post(url, {"name": "80s"}).status_code, 403)


class ReceivableStatementTests(TestCase):
    """A name on Receivables opens all its entries, from the first one, with the running balance."""
    client_class = ReasonClient

    def test_statement_from_the_first_entry(self):
        from expenses.models import PaymentReceipt
        cat, _ = SalesCategory.objects.get_or_create(name="PSF")
        owner = User.objects.create_user("owner", "", "x")
        UserProfile.objects.create(user=owner, role=roles.OWNER)
        self.client.force_login(owner)
        sale = dict(name="RD", phone_number="1", kgs=1, cgst_percent=0, sgst_percent=0, category=cat)
        SalesRecord.objects.create(date=date(2026, 12, 1), invoice="1", rate=1000, payment_terms_status="Paid", **sale)
        SalesRecord.objects.create(date=date(2026, 12, 5), invoice="2", rate=500, payment_terms_status="Unpaid", **sale)
        SalesRecord.objects.create(date=date(2026, 12, 6), invoice="3", rate=300, payment_terms_status="Unpaid", **dict(sale, name=" rd "))
        SalesRecord.objects.create(date=date(2026, 12, 6), invoice="9", rate=7, payment_terms_status="Unpaid", **dict(sale, name="Other"))
        PaymentReceipt.objects.create(date=date(2026, 12, 7), name="RD", mode="Cash", cash_at="HO", entry_type="Receipt", amount=200)
        page = self.client.get("/accounts-report/receivable/?as_of=2026-12-31")
        self.assertContains(page, "/accounts-report/receivable/party/?name=RD&amp;as_of=2026-12-31")
        page = self.client.get("/accounts-report/receivable/party/?name=RD&as_of=2026-12-31")
        self.assertEqual([(r[2], r[3], r[6]) for r in page.context["data"]["rows"]],
                         [("Sale", "1", 1000), ("Sale marked as paid", "1", 0), ("Sale", "2", 500), ("Sale", "3", 800),
                          ("Receipt", "Cash", 600)])
        self.assertEqual([s[1] for s in page.context["data"]["summary"]], [600, 600])     # same as Receivables
        self.assertEqual(len(self.client.get("/accounts-report/receivable/party/?name=RD&as_of=2026-12-05")
                             .context["data"]["rows"]), 3)                                   # up to the date
        self.assertEqual(self.client.get("/accounts-report/receivable/party/?name=RD&export=xlsx").status_code, 200)
        # a name on both sides: a receipt above its sales is money we owe, on Payables and its statement alike
        PaymentReceipt.objects.create(date=date(2026, 12, 8), name="rd", mode="Cash", cash_at="HO", entry_type="Receipt", amount=1000)
        page = self.client.get("/accounts-report/payable/party/?name=RD&as_of=2026-12-31")
        self.assertEqual([s[1] for s in page.context["data"]["summary"]], [400, 400])
        self.assertEqual(self.client.get("/accounts-report/receivable/party/?name=RD&as_of=2026-12-31")
                         .context["data"]["rows"][-1][6], -400)
        self.assertContains(self.client.get("/accounts-report/payable/?as_of=2026-12-31"), "/accounts-report/payable/party/?name=")
        # in the lists a name opens all its entries, oldest first
        page = self.client.get("/sales-record/?name=rd")
        self.assertEqual([o.invoice for o in page.context["page"]], ["1", "2", "3"])
        self.assertContains(page, "All entries of <b>rd</b>")
        self.assertEqual([o.name for o in self.client.get("/payment-receipt/?name=RD").context["page"]], ["RD", "rd"])


class NameListTests(TestCase):
    """One name list for every page: a name added on any page is in the Name dropdown of all of them."""
    client_class = ReasonClient

    def setUp(self):
        from core.models import Unit
        self.unit = Unit.objects.create(code="U1", name="Unit 1")
        self.users = {}
        for name, role in (("admin", roles.ADMIN), ("hr", roles.HR)):
            self.users[name] = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=self.users[name], role=role).units.add(self.unit)

    def test_a_name_added_anywhere_is_offered_everywhere(self):
        from purchase.models import Supplier
        from sales.models import SalesRecord
        self.client.force_login(self.users["admin"])
        forms = {"/sales-record/new/": "name", "/purchase-orders/new/": "supplier", "/doubling/new/": "name",
                 "/conversion/new/": "name", "/doubling-wastage/new/": "name", "/conversion-wastage/new/": "name",
                 "/packaging-materials/new/": "conversion_name", "/payment-receipt/new/": "name", "/d/expense/new/": "payee"}

        def offered(url):
            return [c for c, _ in self.client.get(url).context["form"].fields[forms[url]].choices]

        self.assertEqual(self.client.post("/names/add/", {"name": "  Sri  Mills "}).json(), {"id": "Sri Mills", "name": "Sri Mills"})
        self.assertEqual(self.client.post("/names/add/", {"name": "sri mills"}).json()["name"], "Sri Mills")   # the same name
        for url in forms:
            self.assertIn("Sri Mills", offered(url), url)
            self.assertContains(self.client.get(url), "/add/")
        # used in an entry of one page: offered on the others too, in its spelling
        cat, _ = SalesCategory.objects.get_or_create(name="PSF")
        SalesRecord.objects.create(date=date(2026, 12, 1), name="Kumar Tex", invoice="1", phone_number="1", kgs=1, rate=1,
                                   cgst_percent=0, sgst_percent=0, payment_terms_status="Unpaid", category=cat)
        self.assertIn("Kumar Tex", offered("/purchase-orders/new/"))
        # Purchase: the supplier is made from the name when the order is saved
        self.assertFalse(Supplier.objects.filter(name="Sri Mills").exists())
        from purchase.views import FIELDS
        self.assertIn("supplier", FIELDS)
        # only users who edit a page with names may add one
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.post("/names/add/", {"name": "X"}).status_code, 403)


class PurchaseCategoryTests(TestCase):
    """A category added on the Purchase page has its own table on Payables and its own column on Inventory."""

    def test_new_category_on_payables_and_inventory(self):
        from core.models import Unit
        from expenses.models import PaymentReceipt
        from purchase.models import Item, PurchaseOrder, Supplier
        unit = Unit.objects.create(code="U1", name="Unit 1")
        admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=admin, role=roles.ADMIN).units.add(unit)
        self.client.force_login(admin)
        self.assertEqual(self.client.post("/purchase-orders/add/category/", {"name": "Cotton waste"}).json()["name"], "Cotton waste")
        Supplier.objects.create(name="Sri Mills"), Item.objects.create(name="Waste")
        buy = dict(unit=unit, supplier_id="Sri Mills", item_id="Waste", rate=10, gst_percent=0, invoice_number="P-1")
        PurchaseOrder.objects.create(date=date(2026, 12, 10), quantity=40, category_id="Cotton waste", **buy)
        PurchaseOrder.objects.create(date=date(2026, 12, 12), quantity=10, category_id="Cotton waste", **buy)
        PaymentReceipt.objects.create(date=date(2026, 12, 14), name="sri mills", mode="Cash", cash_at="HO", entry_type="Payment", amount=150)
        data = self.client.get("/accounts-report/payable/?as_of=2026-12-31").context["data"]
        self.assertEqual(data["columns"][4:9], ["Material payable", "Packaging material", "Single yarn stock", "Double yarn stock",
                                                "Cotton waste"])
        self.assertEqual([(t["title"], t["total"]) for t in data["tables"]], [("Cotton waste", 350)])   # 400 + 100 less 150 paid
        st = self.client.get("/accounts-report/payable/party/?as_of=2026-12-31&name=Sri+Mills").context["data"]
        self.assertEqual([[r[i] for i in (3, 4, 5)] for r in st["tables"][0]["rows"] for r in [[v for v, _ in r[1]]]],
                         [[400, 150, 250], [100, 0, 100]])                                       # oldest bill paid first
        page = self.client.get("/inventory/?as_of=2026-12-31")
        self.assertEqual(page.context["others"], ["Cotton waste"])
        self.assertEqual([[b.value for b in r[4]] for r in page.context["rows"]], [[50]])
        self.assertEqual([[b.value for b in r[4]] for r in self.client.get("/inventory/?as_of=2026-12-11").context["rows"]], [[40]])

    def test_double_yarn_purchase_in_inventory(self):
        from django.core.exceptions import ValidationError
        from core.models import Unit
        from purchase.models import Item, PurchaseCategory, PurchaseOrder, Supplier
        unit = Unit.objects.create(code="U1", name="Unit 1")
        admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=admin, role=roles.ADMIN).units.add(unit)
        self.client.force_login(admin)
        PurchaseCategory.objects.get_or_create(name="Double yarn stock")
        Supplier.objects.create(name="Sri Mills"), Item.objects.create(name="Yarn")
        buy = PurchaseOrder(unit=unit, supplier_id="Sri Mills", item_id="Yarn", rate=10, gst_percent=0, invoice_number="P-1",
                            date=date(2026, 12, 10), quantity=120, bag=6, category_id="Double yarn stock")
        with self.assertRaises(ValidationError):            # the count is needed for double yarn
            buy.full_clean()
        buy.count = "2/50"
        buy.full_clean()
        buy.save()
        page = self.client.get("/inventory/?as_of=2026-12-31")
        self.assertNotIn("Double yarn stock", page.context["others"])
        self.assertEqual([r[1]["double"] for r in page.context["rows"]], [[("2/50", 120, 6)]])

    def test_single_yarn_from_purchase_and_conversion(self):
        from django.core.exceptions import ValidationError
        from conversion.models import ConversionRecord
        from core.models import Unit
        from purchase.models import Item, PurchaseOrder, Supplier
        unit = Unit.objects.create(code="U1", name="Unit 1")
        admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=admin, role=roles.ADMIN).units.add(unit)
        self.client.force_login(admin)
        Supplier.objects.create(name="Sri Mills"), Item.objects.create(name="Yarn")
        buy = PurchaseOrder(unit=unit, supplier_id="Sri Mills", item_id="Yarn", rate=10, gst_percent=0, invoice_number="P-1",
                            date=date(2026, 12, 10), quantity=100, bag=4, category_id="Single yarn stock")
        with self.assertRaises(ValidationError):            # the count is needed for single yarn too
            buy.full_clean()
        buy.count = "40s"
        buy.save()
        ConversionRecord.objects.create(date=date(2026, 12, 11), name="Palani", dc_no="1", unit=unit, bales=2, issued_kgs=400,
                                        count="40s", received_kgs=380, received_bags=8, job_charge=0)
        ConversionRecord.objects.create(date=date(2026, 12, 12), name="Palani", dc_no="2", unit=unit, bales=1, issued_kgs=200,
                                        count="30s", received_kgs=0, received_bags=0, job_charge=0)       # nothing received yet: no stock
        stock = self.client.get("/inventory/?as_of=2026-12-31").context["rows"][0][1]
        self.assertEqual((stock["yarn"], stock["yarn_bags"]), ([("40s", 480, 12)], 12))
        self.assertNotIn("Single yarn stock", self.client.get("/inventory/").context["others"])


class SalesCountFilterTests(TestCase):
    def test_sales_filtered_by_count(self):
        from spinning.models import YarnCount
        admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=admin, role=roles.ADMIN)
        self.client.force_login(admin)
        YarnCount.objects.create(name="40s")
        cat, _ = SalesCategory.objects.get_or_create(name="PSF")
        for inv, count, kgs in (("1", "40s", 10), ("2", "2/40s", 20), ("3", "40s", 5)):
            SalesRecord.objects.create(date=date(2026, 12, 1), name="Ravi", invoice=inv, phone_number="1", count=count, kgs=kgs,
                                       rate=1, cgst_percent=0, sgst_percent=0, payment_terms_status="Unpaid", category=cat)
        page = self.client.get("/sales-record/")
        self.assertEqual(page.context["counts"], ["2/40s", "40s"])      # the count list and counts already in sales
        page = self.client.get("/sales-record/?count=40s")
        self.assertEqual(([o.invoice for o in page.context["page"]], page.context["totals"]["kgs"]), (["3", "1"], 15))


class DoublingWastageKgsTests(TestCase):
    def test_received_kgs_not_needed(self):
        from core.models import Unit
        from doubling.models import DoublingWastage, WastageName
        unit = Unit.objects.create(code="U1", name="Unit 1")
        admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=admin, role=roles.ADMIN).units.add(unit)
        self.client.force_login(admin)
        from conversion.models import ConversionWastage
        waste, _ = WastageName.objects.get_or_create(name="Hard waste")
        entry = dict(name="Lakshmi", dc_no="", date="2026-12-19", unit="U1", wastage_name=waste.name, received_kgs="")
        self.assertEqual(self.client.post("/doubling-wastage/new/", entry).status_code, 302)
        self.assertEqual(DoublingWastage.objects.get().received_kgs, 0)
        self.assertEqual(self.client.post("/conversion-wastage/new/", entry).status_code, 302)
        self.assertEqual(ConversionWastage.objects.get().received_kgs, 0)
        self.assertIn("received_kgs", self.client.post("/conversion-wastage/new/", dict(entry, received_kgs="-1")).context["form"].errors)


class WastageReducesPendingTests(TestCase):
    """Pending Kgs = Issued - Received - wastage, on doubling and on conversion."""
    client_class = ReasonClient

    def setUp(self):
        from core.models import Unit
        from doubling.models import WastageName
        from spinning.models import YarnCount
        YarnCount.objects.get_or_create(name="2/42"), WastageName.objects.get_or_create(name="Hard waste")
        units = [Unit.objects.create(code=f"U{i}", name=f"Unit {i}") for i in (1, 2)]
        admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=admin, role=roles.ADMIN).units.set(units)
        self.client.force_login(admin)

    def pages(self):
        from conversion.models import ConversionRecord, ConversionWastage
        from doubling.models import DoublingRecord, DoublingWastage
        return (("/doubling/", "/doubling-wastage/", DoublingRecord, DoublingWastage, {}),
                ("/conversion/", "/conversion-wastage/", ConversionRecord, ConversionWastage, {"bales": 1}))

    def job(self, model, dc, day, extra, unit="U1", issued="1000", received="900"):
        return model.objects.create(name="Lakshmi", dc_no=dc, date=date(2026, 12, day), unit_id=unit, issued_kgs=D(issued),
                                    received_kgs=D(received), count="2/42", job_charge=D("2"), **extra)

    def waste(self, url, kgs, dc="", unit="U1", name=" LAKSHMI ", edit=None):
        return self.client.post(f"{url}{edit}/edit/" if edit else f"{url}new/", dict(
            name=name, dc_no=dc, date="2026-12-20", unit=unit, wastage_name="Hard waste", received_kgs=kgs), follow=True)

    def test_wastage_page_reduces_pending(self):
        from core.models import AuditLog
        for list_url, url, Record, Wastage, extra in self.pages():
            with self.subTest(url):
                # newest first, so that the order is by date and not by entry
                b, a = self.job(Record, "B", 12, extra), self.job(Record, "A", 10, extra)
                other = self.job(Record, "A", 9, extra, unit="U2")

                def pending():
                    return [Record.objects.get(pk=r.pk).pending_kgs for r in (a, b, other)]
                Wastage.objects.create(name="Lakshmi", date=date(2026, 12, 1), unit_id="U1", wastage_name_id="Hard waste",
                                       received_kgs=D("1")).delete()
                self.assertEqual(pending(), [100, 100, 100])
                self.assertContains(self.waste(url, "30", "b"), "DC B: 30 kgs less, pending 70 kgs.")     # by DC No.
                w = Wastage.objects.get()
                self.assertEqual(pending(), [100, 70, 100])
                self.waste(url, "120", "", edit=w.pk)                       # no DC No.: oldest first, then the next
                self.assertEqual(pending(), [0, 80, 100])
                self.waste(url, "10", "not a DC", edit=w.pk)                # a DC No. no dispatch has: the same
                self.assertEqual(pending(), [90, 100, 100])
                self.waste(url, "10", "A", unit="U2", edit=w.pk)            # its own unit first
                self.assertEqual(pending(), [100, 100, 90])
                self.waste(url, "130", "A", edit=w.pk)                      # more than was pending is seen
                self.assertEqual(pending(), [-30, 100, 100])
                self.assertEqual(Record.objects.get(pk=a.pk).payment, 1800)      # payment stays on the received kgs

                totals = dict(self.client.get(list_url).context["totals"])
                self.assertEqual((totals["wastage_kgs"], totals["pending_kgs"]), (130, 170))
                self.assertEqual(self.client.get(list_url + "?export=xlsx").status_code, 200)

                self.client.post(f"{url}{w.pk}/delete/")
                self.assertEqual(pending(), [100, 100, 100])
                log = AuditLog.objects.filter(action="DELETE", model=Wastage._meta.label).latest("pk")
                self.client.post(f"/activity-log/{log.pk}/restore/")
                self.assertEqual(pending(), [-30, 100, 100])

    def test_total_of_a_name(self):
        """Three entries of a name: added up; the pending kgs show in brackets how the wastage was taken off."""
        for list_url, url, Record, Wastage, extra in self.pages():
            with self.subTest(url):
                for dc, day, name in (("A", 10, "Lakshmi"), ("B", 11, " lakshmi "), ("C", 12, "LAKSHMI")):
                    r = self.job(Record, dc, day, extra)
                    Record.objects.filter(pk=r.pk).update(name=name)
                Record.objects.create(name="Ravi", dc_no="D", date=date(2026, 12, 9), unit_id="U1", issued_kgs=D("50"),
                                      received_kgs=D("50"), job_charge=D("2"), **extra)
                self.waste(url, "20", "B")
                self.waste(url, "30", unit="U2")        # no dispatch from unit 2: matched by the name all the same
                for query in ("", "?name=lakshmi"):
                    page = self.client.get(list_url + query)
                    totals = [o.name_total for o, _ in page.context["rows"] if o.name_total]
                    self.assertEqual(len(totals), 1)        # Ravi has one entry and no wastage: no total row
                    cells = dict(totals[0]["cells"])
                    self.assertEqual((totals[0]["entries"], cells["issued_kgs"], cells["received_kgs"], cells["wastage_kgs"],
                                      cells["pending_kgs"], totals[0]["before"]), (3, 3000, 2700, 50, 250, 300))
                    self.assertContains(page, "(300 − 50 = 250)")

    def test_dispatch_entered_or_changed_after_the_wastage(self):
        for list_url, url, Record, Wastage, extra in self.pages():
            with self.subTest(url):
                self.assertContains(self.waste(url, "25", "A"), "no Pending Kgs was reduced")
                a = self.job(Record, "A", 10, extra)
                self.assertEqual((a.wastage_kgs, a.pending_kgs), (25, 75))
                a.received_kgs = D("975")
                a.save()
                a.refresh_from_db()
                self.assertEqual(a.pending_kgs, 0)
                a.name = "Somebody else"
                a.save()
                a.refresh_from_db()
                self.assertEqual((a.wastage_kgs, a.pending_kgs), (0, 25))


class ProfitLossTests(TestCase):
    client_class = ReasonClient
    URL = "/costing/profit-loss/"

    def setUp(self):
        from core.models import Config, Unit
        from costing.models import CostAmount, CostHead, CostSheet
        from doubling.models import DoublingRecord
        from electricity.models import ElectricityEntry
        from purchase.models import Item, PurchaseCategory, PurchaseOrder, Supplier
        from spinning.models import ProductionEntry, YarnCount
        self.units = [Unit.objects.create(code=f"U{i}", name=f"Unit {i}") for i in (1, 2, 3)]
        self.admin = User.objects.create_user("admin", "", "x")
        UserProfile.objects.create(user=self.admin, role=roles.ADMIN)
        self.client.force_login(self.admin)
        self.day, u3 = date(2026, 11, 10), self.units[2]
        Config.objects.create(key="power_rate", value="6")
        Supplier.objects.create(name="S"), Item.objects.create(name="PSF")
        PurchaseCategory.objects.get_or_create(name="Material payable")
        PurchaseOrder.objects.create(unit=u3, date=self.day, supplier_id="S", item_id="PSF", quantity=D("60000"), rate=D("140"), gst_percent=D("5"),
                                     category_id="Material payable", invoice_number="1")
        for name, used, kgs in (("2/57", "15600", "15000"), ("2/20", "31200", "30000")):
            YarnCount.objects.get_or_create(name=name)
            ProductionEntry.objects.create(date=self.day, unit=u3, count_id=name, processing_kgs=D(used), spinning_kgs=D(kgs), autoconer_kgs=D(kgs), bags=1)
        ElectricityEntry.objects.create(date=self.day, unit_1=0, unit_2=0, unit_3=D("120000"))
        sheet = CostSheet.objects.create(date=self.day, unit=u3)
        for head, amount in (("Labour salary", "1000000"), ("Food", "100000"), ("Overhead", "100000")):
            CostHead.objects.get_or_create(name=head)
            CostAmount.objects.create(sheet=sheet, head_id=head, amount=D(amount) * 7)
        # the Conversion cost page is not used: only these Daily expenses
        for text, amount in (("Labour wages", "1000000"), ("Canteen", "100000"), ("Repairs", "100000")):
            self.spend(text, amount, unit=u3)
        for count, charge in (("2/57", "29.64"), ("2/20", "10.40")):
            DoublingRecord.objects.create(name="D", dc_no=count, date=self.day, unit=u3, issued_kgs=D("100"), received_kgs=D("100"), count=count, job_charge=D(charge))
        self.sell("2/57", "100", "269"), self.sell("2/20", "100", "208")

    def sell(self, count, kgs, rate, category="PSF"):
        SalesCategory.objects.get_or_create(name=category)
        SalesRecord.objects.create(date=self.day, name="R", invoice=f"{count}{category}", phone_number="9876543210", unit=self.units[2], count=count, kgs=D(kgs),
                                   rate=D(rate), cgst_percent=D("2.5"), sgst_percent=D("2.5"), payment_terms_status="Unpaid", category_id=category)

    def spend(self, text, amount, category="Others", unit=None, status="POSTED"):
        from expenses.models import Expense, ExpenseCategory
        Expense.objects.create(unit=unit or self.units[1], date=self.day, category=ExpenseCategory.objects.get(name=category, active=True), description=text,
                               amount=D(amount), payee="P", status=status, doc_no=text)

    def figures(self, query=""):
        page = self.client.get(f"{self.URL}?month=2026-11{query}")
        self.assertEqual(page.status_code, 200)
        return page.context["f"]

    def enter(self, *rows):
        """(section, party, head, kgs, rate, amount) typed on the entry page"""
        data = {"month": "2026-11", "row": [str(i) for i in range(len(rows))]}
        for i, row in enumerate(rows):
            data.update({f"{k}_{i}": v for k, v in zip(("section", "party", "head", "kgs", "rate", "amount"), row)})
        return self.client.post(self.URL + "entry/", data)

    def test_administrator_only(self):
        for role, status in ((roles.OWNER, 403), (roles.ACCOUNTS, 403), (roles.ADMIN, 200)):
            user = User.objects.create_user(f"x{role}", "", "x")
            UserProfile.objects.create(user=user, role=role)
            self.client.force_login(user)
            for url in (self.URL, self.URL + "entry/", self.URL + "?export=xlsx"):
                self.assertEqual(self.client.get(url).status_code, status, (role, url))
            self.assertEqual("Profit &amp; Loss" in self.client.get("/").content.decode(), status == 200)

    def test_count_wise_shares_by_kgs_and_count(self):
        u = self.figures()["units"][2]
        fine, coarse = sorted(u["counts"], key=lambda c: -c["number"])
        self.assertEqual((fine["name"], fine["weight"], coarse["weight"]), ("2/57", 855000, 600000))
        # 10,00,000 + 1,00,000 + 1,00,000 + 1,20,000 units x 6 = 19,20,000 over 14,55,000
        self.assertEqual([round(c["per"]["shared"], 2) for c in (fine, coarse)], [D("75.22"), D("26.39")])
        self.assertEqual([round(c["per"]["units"], 2) for c in (fine, coarse)], [D("4.70"), D("1.65")])
        self.assertEqual([c["per"]["fibre"] for c in (fine, coarse)], [D("145.6"), D("145.6")])
        self.assertEqual([round(c["per"]["profit"], 2) for c in (fine, coarse)], [D("15.54"), D("22.61")])
        self.assertEqual(round(u["profit"], 2), round(fine["profit"] + coarse["profit"], 2))
        # 1,02,75,000 - fibre 65,52,000 - shared 19,20,000 - doubling 7,56,600 - packing 45,000 x 3
        self.assertEqual(round(u["profit"], 2), D("911400.00"))

    def test_bill_makes_power_final(self):
        self.assertEqual(self.figures()["whole"]["final"], False)
        self.enter(("bill", "", "U3", "120000", "", "744000"))
        f = self.figures()
        p = f["units"][2]["power"]
        self.assertEqual((p["provisional"], p["amount"], p["variance"], p["bill_rate"], f["whole"]["final"]), (720000, 744000, 24000, D("6.2"), True))
        eb = next(s for s in f["whole"]["expenses"] if s["key"] == "eb")["lines"]
        self.assertEqual(round(next(x["per_kg"] for x in eb if x["head"].endswith("Unit 3")), 2), D("16.53"))      # on 45,000 kg of its own
        self.assertEqual(self.figures("&power=provisional")["units"][2]["power"]["amount"], 720000)

    def test_whole_mill_with_stock_and_typed_figures(self):
        w = self.figures()["whole"]
        # sales 47,700; bales 84,00,000, power 7,20,000, workers 10,00,000, canteen and repairs 2,00,000, doubling 4,004
        self.assertEqual((w["with_stock"], w["earned"], w["spent"]), (False, 47700, 8400000 + 720000 + 1200000 + 4004))
        self.assertIn("Closing stock", w["missing"])
        self.enter(("closing", "", "PSF", "100", "150", ""), ("bank", "", "Bank interest", "", "", "500"), ("general", "", "My own line", "", "", "25"))
        w = self.figures()["whole"]
        self.assertEqual((w["with_stock"], w["closing"], w["spent"]), (False, 15000, 10324529))       # no opening stock: not counted
        self.enter(("opening", "", "PSF", "200", "150", ""))
        w = self.figures()["whole"]
        self.assertEqual((w["with_stock"], w["profit"]), (True, 47700 + 15000 - 10324529 - 30000))
        december = self.client.get(self.URL + "?month=2026-12").context["w"]
        self.assertEqual(december["opening"], 15000)          # the closing stock of November
        self.enter(("closing", "", "PSF", "", "", ""))      # emptied: removed
        self.assertEqual(self.figures()["whole"]["with_stock"], False)

    def test_daily_expenses_are_not_counted_twice(self):
        for category, text, amount in (("Others", "Canteen milk", "10"), ("Others", "Tea", "20"), ("Spares", "Belt", "30"), ("Doubling", "Bill", "40"),
                                       ("Others", "EB bill", "50"), ("Conversion", "Sun", "60"), ("Others", "Mill staff salary", "70"), ("Others", "Worker salary", "80")):
            self.spend(text, amount, category)
        self.spend("Staff salary not approved", "1000", status="DRAFT")
        w = self.figures()["whole"]
        lines = {(s["key"], x["head"]): x["amount"] for s in w["expenses"] for x in s["lines"]}
        self.assertEqual((lines["unit2", "Canteen"], lines["general", "Daily expenses – Others"], lines["general", "Machinery spares"], w["left_out"]), (10, 100020, 30, 150))
        self.assertEqual((lines["unit2", "Staff"], lines["unit2", "Worker expenses"], lines["unit13", "Worker expenses"]), (70, 80, 1000000))

    def test_wrong_entries_are_refused(self):
        from costing.models import ProfitLossEntry
        for row in (("bank", "", "Bank interest", "", "", "-1"), ("bank", "", "", "", "", "5"), ("closing", "", "PSF", "5", "", ""), ("bank", "", "Bank interest", "", "", "abc")):
            page = self.enter(("bank", "", "Bank charges", "", "", "5"), row)
            self.assertEqual((page.status_code, len(page.context["errors"])), (200, 1), row)
        self.enter(("nonsense", "", "x", "", "", "5"), ("conv_open", "Nobody", "x", "", "", "5"))
        self.assertEqual(ProfitLossEntry.objects.count(), 0)

    def test_conversion_unit(self):
        from conversion.models import ConversionRecord
        for name, kgs in (("Sun", "970"), ("Moon", "0")):
            ConversionRecord.objects.create(name=name, dc_no=name, date=self.day, unit=self.units[0], issued_kgs=D("1000"), received_kgs=D(kgs), count="42s(P)",
                                            job_charge=D("53.34"), bales=1)
        from doubling.models import DoublingRecord
        DoublingRecord.objects.create(name="D", dc_no="P", date=self.day, unit=self.units[0], issued_kgs=D("970"), received_kgs=D("970"), count="42s(P)",
                                      received_count="2/42(P)", job_charge=D("21.84"))
        self.sell("2/42(P)", "970", "198"), self.sell("2/60(P)", "1", "100")
        self.figures()
        self.enter(("conv_other", "Sun", "Transportation – 42s(P)", "", "", "50"), ("conv_other", "Sun", "Price-list rate – 42s(P)", "", "236", ""))
        f = self.figures()
        self.assertNotIn("Conversion charges", [x["head"] for s in f["whole"]["expenses"] for x in s["lines"]])
        sun = next(c for c in f["conversions"] if c["name"] == "Sun")
        self.assertEqual((sun["cost"], sun["sales"], sun["before_stock"]), (D("215642.10"), D("192060"), D("-23582.10")))
        self.assertEqual(f["unmatched"], ["2/60(P)"])
        count = sun["counts"][0]
        self.assertEqual((count["list_profit"], count["charge_per_count"], round(count["fibre_per_kg"], 2)), (D("13277.90"), D("1.27"), D("144.33")))
        stock = {x["head"]: x["closing"]["kgs"] for x in sun["stock"]}
        self.assertEqual(stock, {"Fibre at the conversion unit": 30, "Process stock": 0, "Single yarn (P) – 42s": 0, "Yarn at doubling (P)": 0, "Double yarn (P)": 0, "Waste stock": 0})
        self.assertEqual(sun["profit"], D("-23582.10") + 30 * 140)
        # wastage entered: the 30 kg leave the fibre and are waste, sold at the typed rate
        from conversion.models import ConversionWastage
        from doubling.models import WastageName
        WastageName.objects.create(name="Hard")
        ConversionWastage.objects.create(name="Sun", dc_no="Sun", date=self.day, unit=self.units[0], wastage_name_id="Hard", received_kgs=D("30"))
        self.enter(("conv_other", "Sun", "Waste sale – 42s(P)", "", "20", ""))
        sun = next(c for c in self.figures()["conversions"] if c["name"] == "Sun")
        self.assertEqual((sun["waste_sale"], sun["before_stock"], sun["opening"]), (600, D("-22982.10"), 0))
        self.assertEqual({x["head"]: x["closing"]["kgs"] for x in sun["stock"]}["Fibre at the conversion unit"], 0)
        # sold once: the waste is not in the closing stock as well
        self.assertEqual(({x["head"]: x["closing"]["kgs"] for x in sun["stock"]}["Waste stock"], sun["profit"]), (0, D("-22982.10")))
        # the same in a month that is not over yet
        from costing.profit_loss import figures
        running = next(c for c in figures(date(2026, 11, 1), self.day, ["U1"])["conversions"] if c["name"] == "Sun")
        self.assertEqual((self.day < date(2026, 11, 30), running["profit"]), (True, sun["profit"]))
        # a typed quantity is where the next month starts from
        self.enter(("conv_close", "Sun", "Process stock", "100", "150", ""), ("conv_close", "Sun", "Double yarn (P)", "10", "", ""))
        december = next(c for c in self.client.get(self.URL + "?month=2026-12").context["f"]["conversions"] if c["name"] == "Sun")
        stock = {x["head"]: x for x in december["stock"]}
        self.assertEqual([(stock[h]["opening"]["kgs"], stock[h]["closing"]["kgs"]) for h in ("Process stock", "Double yarn (P)")], [(100, 100), (10, 10)])
        self.assertEqual(stock["Process stock"]["opening"]["amount"], 15000)
        self.assertContains(self.client.get(self.URL + "entry/?month=2026-11"), "Sun: closing stock")

    def test_admin_pages_follow_the_theme(self):
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save()
        self.client.force_login(self.admin)
        page = self.client.get("/admin/auth/user/").content.decode()
        self.assertLess(page.index("js/admin-theme.js"), page.index("<body"))
        self.assertGreater(page.index("css/admin-dark.css"), page.index("css/dark_mode.css"))
        # the ERP menu, and Back: the list goes to the ERP, a user goes to the list
        self.assertContains(self.client.get("/admin/auth/user/"), 'class="am-back" href="/"')
        self.assertContains(self.client.get(f"/admin/auth/user/{self.admin.pk}/change/"), 'class="am-back" href="/admin/auth/user/"')
        self.assertIn('href="/costing/profit-loss/"', page)
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.client.logout()
        self.assertNotContains(self.client.get("/admin/login/"), "am-bar")

    def test_target_norm_and_standard_rates(self):
        from core.models import Config
        from spinning.models import YarnCount
        self.enter(("target", "U3", "2/57", "20000", "", ""), ("target", "U9", "2/57", "1", "", ""))
        fine = next(c for c in self.figures()["units"][2]["counts"] if c["name"] == "2/57")
        self.assertEqual((fine["target"], fine["reached"], fine["packing"]), (20000, 75, 45000))        # no packing bought: Rs 3 a kg
        pk = dict(YarnCount.objects.values_list("name", "pk"))
        self.client.post(self.URL + "entry/", {"month": "2026-11", f"count_norm_{pk['2/57']}": "5", "eb_service_U3": "1234"})
        f = self.figures()
        self.assertFalse(f["units"][2]["normed"])       # the other count has none yet
        self.assertIn("EB charges – Unit 3 (1234)", [x["head"] for s in f["whole"]["expenses"] for x in s["lines"]])
        Config.objects.create(key=f"count_norm_{pk['2/20']}", value="2.5")
        u = self.figures()["units"][2]
        self.assertEqual((u["normed"], [c["share"] for c in u["counts"]]), (True, [50, 50]))            # 15,000 x 5 = 30,000 x 2.5
        self.assertEqual(self.client.post(self.URL + "entry/", {"month": "2026-11", f"count_norm_{pk['2/57']}": "x"}).status_code, 200)

    def test_locked_month(self):
        from costing.models import ProfitLossEntry, ProfitLossLock
        from costing.profit_loss import pack
        this = timezone.localdate().strftime("%Y-%m")
        self.client.post(self.URL + "lock/", {"month": this})
        self.assertEqual(ProfitLossLock.objects.count(), 0)         # not finished yet
        before = self.figures()
        self.client.post(self.URL + "lock/", {"month": "2026-11"})
        self.sell("2/20", "500", "300", "Other")
        self.assertEqual(pack(self.figures()), pack(before))
        self.enter(("bank", "", "Bank charges", "", "", "9"), ("bill", "", "U3", "120000", "", "744000"))
        self.assertEqual(list(ProfitLossEntry.objects.order_by("id").values_list("month", "section", "amount")),
                         [(date(2026, 11, 1), "bill", 744000), (timezone.localdate().replace(day=1), "adjust", 24000)])
        self.assertEqual(self.figures()["units"][2]["power"]["amount"], 720000)
        now = self.client.get(f"{self.URL}?month={this}").context["w"]
        self.assertIn("EB difference of Unit 3, 11-2026", [x["head"] for s in now["expenses"] for x in s["lines"]])
        self.enter(("bill", "", "U3", "120000", "", "700000"))
        self.assertEqual(ProfitLossEntry.objects.get(section="adjust").amount, -20000)
        self.client.post(self.URL + "lock/", {"month": "2026-11", "action": "unlock"})
        self.assertEqual((ProfitLossEntry.objects.filter(section="adjust").count(), self.figures()["units"][2]["power"]["amount"]), (0, 700000))


class ConversionCostTests(TestCase):
    def test_sheet_per_unit(self):
        from core.models import Unit
        from costing.models import CostHead
        from spinning.models import ProductionEntry, YarnCount
        units = [Unit.objects.create(code=f"U{i}", name=f"Unit {i}") for i in (1, 2, 3)]
        for role in (roles.OWNER, roles.ADMIN):
            user = User.objects.create_user(role.lower(), "", "x")
            UserProfile.objects.create(user=user, role=role)
            self.client.force_login(user)
            self.assertContains(self.client.get("/"), "Conversion cost")
        for count, kgs in (("60s", 1500), ("40s", 500)):
            YarnCount.objects.get_or_create(name=count)
            ProductionEntry.objects.create(date=date(2026, 11, 1), unit=units[0], count_id=count, spinning_kgs=kgs,
                                           autoconer_kgs=kgs, bags=1)
        heads = {h.name: h.pk for h in CostHead.objects.all()}
        url = "/costing/conversion-cost/entry/?date=2026-11-01&unit=U1"
        self.assertEqual(self.client.post(url, {"spindles": "12096", "target_kgs": "2300", f"head_{heads['Labour salary']}": "50000",
                                                "head_first1": "120000", "new_name_1": "Power",
                                                "new_amount_1": "0"}).status_code, 302)
        page = self.client.get("/costing/conversion-cost/?date=2026-11-01")
        one = page.context["tables"][0]
        self.assertEqual([t["unit_no"] for t in page.context["tables"]], ["1", "2", "3"])     # a table a unit
        self.assertEqual((one["spindles"], one["actual"], one["target"], one["count"]), (12096, 2000, 2300, 55))  # (60x1500 + 40x500) / 2000
        self.assertEqual([(h, a, round(p, 2), round(q, 2)) for h, a, p, q, _ in one["rows"]],
                         [("Mill staff", 120000, 60, D("52.17")), ("Labour salary", 50000, 25, D("21.74")), ("Power", 0, 0, 0)])
        self.assertEqual((one["total"], round(one["cc_actual"], 2), round(one["cc_target"], 2)), (170000, D("1.55"), D("1.34")))
        self.assertEqual(page.context["tables"][1]["rows"], [])
        self.assertEqual(self.client.get(url.replace("11-01", "11-02")).context["spindles"], 12096)   # spindles carried forward
        self.assertEqual(self.client.get("/costing/conversion-cost/?date=2026-11-01&export=xlsx").status_code, 200)
        from costing.models import CostAmount, CostSheet
        # Staff salary, the old head: only on the day that has an amount of it
        names = lambda: [h.name for h, *_ in self.client.get(url).context["heads"]]
        self.assertEqual(names(), ["Office staff", "Mill staff", "Labour salary", "Power"])
        old = CostAmount.objects.create(sheet=CostSheet.objects.get(), head_id="Staff salary", amount=5)
        self.assertIn("Staff salary", names())
        old.delete()
        labour = CostAmount.objects.get(head_id="Labour salary")
        self.client.post(f"/costing/conversion-cost/amount/{labour.pk}/delete/")                        # no reason: kept
        self.assertTrue(CostAmount.objects.filter(pk=labour.pk).exists())
        self.client.post(f"/costing/conversion-cost/amount/{labour.pk}/delete/", {"change_reason": "wrong"})
        self.assertEqual(self.client.get("/costing/conversion-cost/?date=2026-11-01").context["tables"][0]["total"], 120000)
        self.client.post(f"/costing/conversion-cost/{CostSheet.objects.get().pk}/delete/", {"change_reason": "wrong"})
        self.assertFalse(CostSheet.objects.exists() or CostAmount.objects.exists())
        # Amount: the total = the total spindles x the Amount, for every unit; the Office staff starts with its salary per spindle
        from daily_attendance.models import OfficeStaff, TotalSpindles
        boxes = lambda at=url: {h.name: (h.key, value, rate) for h, value, rate in self.client.get(at).context["heads"]}
        self.assertEqual(boxes()["Office staff"][1:], ("", ""))
        TotalSpindles.objects.create(spindles=39000)
        OfficeStaff.objects.create(name="A", salary=30000, date=date(2026, 10, 31)), OfficeStaff.objects.create(name="B", salary=20000, date=date(2026, 10, 31))
        self.assertContains(self.client.get(url), "Salary per spindle of unit 1, from Daily attendance entry: 1.282")
        self.assertEqual(boxes()["Office staff"][2], "1.282051")
        amounts = lambda: {(a.sheet.unit_id, a.head_id): a.amount for a in CostAmount.objects.all()}
        # Mill staff and Labour salary: the unit's total salary x the Amount
        from daily_attendance.models import LabourSalary, MillStaff
        page = self.client.post(url, {"spindles": "12096", f"rate_{boxes()['Mill staff'][0]}": "2", f"rate_{boxes()['Labour salary'][0]}": "2"})
        self.assertEqual(page.context["errors"], [f"{n}: enter the {n} of unit 1 in Daily attendance entry, or only the Total Amt."
                                                  for n in ("Mill staff", "Labour salary")])
        for i, u in enumerate(units, 1):
            MillStaff.objects.create(name="Q", salary=10000 * i, unit=u, date=date(2026, 10, 31)), MillStaff.objects.create(name="R", salary=3000, unit=u, date=date(2026, 10, 31))
            MillStaff.objects.create(name="Q", salary=99, unit=u, date=date(2026, 10, 1)), MillStaff.objects.create(name="Q", salary=77, unit=u, date=date(2026, 11, 2))
        LabourSalary.objects.create(date=date(2026, 10, 30), unit_1=1, unit_2=2, unit_3=40000)
        LabourSalary.objects.create(date=date(2026, 11, 1), unit_1=20000, unit_2=30000)      # unit 3 not entered: its last one
        self.assertContains(self.client.get(url), "Total mill staff salary of unit 1 (31-10-2026): 13,000.00 × Amount")
        self.assertContains(self.client.get(url), "Total labour salary of unit 1 (01-11-2026): 20,000.00 × Amount")
        for unit, spindles in (("U1", "12096"), ("U2", "10000"), ("U3", "9000")):
            at = url.replace("U1", unit)
            key = {name: box[0] for name, box in boxes(at).items()}
            self.client.post(at, {"spindles": spindles, f"rate_{key['Office staff']}": "1.282051", f"rate_{key['Mill staff']}": "1.5",
                                  f"head_{key['Mill staff']}": "7", f"rate_{key['Labour salary']}": "2", "new_name_1": "Rent", "new_rate_1": "0.25"})
        got = amounts()
        self.assertEqual([got[u, "Office staff"] for u in ("U1", "U2", "U3")], [D("15507.69"), D("12820.51"), D("11538.46")])
        self.assertEqual([got["U1", name] for name in ("Mill staff", "Labour salary", "Rent")], [19500, 40000, 3024])
        self.assertEqual([got[u, name] for u in ("U2", "U3") for name in ("Mill staff", "Labour salary")], [34500, 60000, 49500, 80000])
        back = boxes()
        self.assertEqual((back["Mill staff"][2], back["Labour salary"][2], back["Rent"][2]), ("1.5", "2", "0.25"))    # shown again
        self.assertEqual((D(back["Office staff"][2]) * 12096).quantize(D("0.01")), D("15507.69"))
        page = self.client.post(url, {"spindles": "", f"rate_{back['Rent'][0]}": "2"})
        self.assertEqual(page.context["errors"], ["Rent: enter the Total spindles, or only the Total Amt."])
        self.assertEqual(amounts(), got)
        CostSheet.objects.all().delete()
        OfficeStaff.objects.create(name="A", salary=39000, date=date(2026, 11, 2))
        self.assertEqual([self.client.get(url.replace("11-01", d)).context["office"] for d in ("11-02", "11-09")], [1, 1])      # the last entry
        self.assertEqual(round(self.client.get(url).context["office"], 3), D("1.282"))
        # unit-wise: the staff of the unit and the staff of all the units
        OfficeStaff.objects.create(name="C", salary=78000, unit=units[1], date=date(2026, 11, 2))
        self.assertEqual([self.client.get(url.replace("11-01", "11-02").replace("U1", u)).context["office"] for u in ("U1", "U2", "U3")], [1, 3, 1])


class CostPerKgTests(TestCase):
    URL = "/costing/cost-per-kg/?date_from=2026-11-01&date_to=2026-11-02"

    def setUp(self):
        from core.models import Unit
        from costing.models import CostAmount, CostHead, CostSheet
        from electricity.models import ElectricityEntry
        from spinning.models import ProductionEntry, YarnCount
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("manager", roles.UNIT_MANAGER)):
            UserProfile.objects.create(user=User.objects.create_user(name, "", "x"), role=role)
        self.units = [Unit.objects.create(code=f"U{i}", name=f"Unit {i}") for i in (1, 2, 3)]
        self.login("admin")
        for count in ("50s", "2/50"):
            YarnCount.objects.get_or_create(name=count)
        for day, count, yarn, used, bags in ((1, "50s", 1000, 1100, 20), (1, "2/50", 1000, 1200, 20), (2, "50s", 500, None, 10)):
            ProductionEntry.objects.create(date=date(2026, 11, day), unit=self.units[0], count_id=count, processing_kgs=used,
                                           spinning_kgs=yarn + 50, autoconer_kgs=yarn, bags=bags)
        ElectricityEntry.objects.create(date=date(2026, 11, 1), unit_1=7000, unit_2=0, unit_3=0)      # the 2nd is not entered
        sheet = CostSheet.objects.create(date=date(2026, 11, 1), unit=self.units[0])
        for head, amount in (("Labour salary", 30000), ("Staff salary", 10000), ("Rent", 5000), ("Packing", 999)):
            CostHead.objects.get_or_create(name=head)
            CostAmount.objects.create(sheet=sheet, head_id=head, amount=amount)

    def login(self, name):
        self.client.force_login(User.objects.get(username=name))

    def buy(self, category, quantity, rate, material=""):
        from purchase.models import Item, PurchaseCategory, PurchaseOrder, Supplier
        Supplier.objects.get_or_create(name="S"), Item.objects.get_or_create(name="I"), PurchaseCategory.objects.get_or_create(name=category)
        PurchaseOrder.objects.create(unit=self.units[1], date=date(2026, 10, 1), supplier_id="S", item_id="I", quantity=quantity, rate=rate,
                                     gst_percent=5, category_id=category, packaging_material=material, invoice_number="1")

    def sell(self, day, count, rate, invoice, category="PSF"):
        SalesCategory.objects.get_or_create(name=category)
        SalesRecord.objects.create(date=day, unit=self.units[0], name="R", invoice=invoice, phone_number="9876543210", count=count,
                                   kgs=100, rate=rate, cgst_percent=0, sgst_percent=0, category_id=category, payment_terms_status="Unpaid", mode="")

    def counts(self, url=URL):
        return {c["name"]: c for c in self.client.get(url).context["f"]["counts"]}

    def test_cost_from_the_entries(self):
        from doubling.models import DoublingRecord
        one = self.counts()["50s"]
        self.assertEqual(one["missing"], ["Fibre", "Power"])        # nothing bought, no power rate
        self.assertEqual((one["parts"]["fibre"], one["parts"]["power"], one["margin"]), (None, None, None))
        self.buy("Material payable", 100, 100), self.buy("Material payable", 300, 120)      # average 115
        for material, rate in (("Cone", 5), ("Cone Cover", 1), ("Sack", 20)):
            self.buy("Packaging material", 1000, rate, material)
        self.sell(date(2026, 10, 5), "2/50", 200, "1"), self.sell(date(2026, 11, 2), "50s", 180, "2")
        self.sell(date(2026, 11, 2), "50s", 10, "3", "Wastage")
        url = "/costing/cost-per-kg/"
        self.assertRedirects(self.client.post(self.URL, {"power_rate": "8", "power_target_U1": "3.4"}), self.URL)
        self.assertEqual(self.counts()["2/50"]["missing"], ["Doubling"])
        DoublingRecord.objects.create(date=date(2026, 10, 9), name="L", dc_no="1", unit=self.units[1], issued_kgs=10, count="2/50",
                                      received_kgs=10, job_charge=12)
        got = self.counts()
        single, ply = got["50s"], got["2/50"]
        # power, labour and rent only over the 2000 kgs of the 1st; fibre only from the entry with Processing Kgs
        self.assertEqual({k: round(v, 2) for k, v in single["parts"].items()},
                         {"fibre": D("126.50"), "power": 28, "labour": 20, "doubling": 0, "packing": D("5.20"), "overhead": D("2.50")})
        self.assertEqual((round(single["cost"], 2), single["price"], round(single["margin"], 2), single["sold_on"]), (D("182.20"), 180, D("-2.20"), None))
        self.assertEqual((ply["parts"]["doubling"], round(ply["cost"], 2), ply["sold_on"]), (12, D("205.70"), date(2026, 10, 5)))
        page = self.client.get(self.URL)
        f = page.context["f"]
        self.assertEqual((f["kgs"], f["upk"], f["best"]["name"]), (2500, D("3.5"), "50s"))
        self.assertEqual(round(f["cost"], 2), D("191.60"))          # (182.20 x 1500 + 205.70 x 1000) / 2500
        self.assertEqual([(u["state"], u["unread"]) for u in f["units"]], [("watch", [date(2026, 11, 2)]), ("", []), ("", [])])
        self.assertContains(page, "EB units of unit 1: 02-11.")
        self.assertContains(page, "50s sold below cost")
        self.assertEqual(self.counts(self.URL + "&unit=U2"), {})
        # the graph: the 2nd has only fibre-less packing entered, and says so
        self.assertEqual(page.context["trend_cost"][-2:], [["01-11", 193.95], ["02-11", 5.2]])
        self.assertEqual((page.context["trend_power"][-2:], page.context["trend_target"]), ([["01-11", 3.5], ["02-11", None]], 3.4))
        self.assertEqual(page.context["trend_lacks"], ["Fibre", "Power", "Labour"])
        for kind in ("xlsx", "pdf", "csv"):
            self.assertEqual(self.client.get(self.URL + "&export=" + kind).status_code, 200)
        for query in ("", "?date_from=x&date_to=", "?date_from=2027-01-01&unit=zz", "?date_from=2026-11-05&date_to=2026-11-01"):
            self.assertEqual(self.client.get(url + query).status_code, 200, query)

    def test_power_amount_of_the_conversion_cost_page_is_used_first(self):
        from costing.models import CostAmount, CostHead, CostSheet
        CostHead.objects.get_or_create(name="Power")
        CostAmount.objects.create(sheet=CostSheet.objects.get(), head_id="Power", amount=50000)
        self.client.post(self.URL, {"power_rate": "8"})
        self.assertEqual(self.counts()["50s"]["parts"]["power"], 25)

    def test_who_may_see_and_change(self):
        from core.models import Config
        self.client.post(self.URL, {"power_rate": "8.6", "power_target_U1": "3.4"})
        self.client.post(self.URL, {"power_rate": "-1", "power_target_U1": "9"})        # wrong: nothing saved
        self.assertEqual(Config.get("power_rate"), "8.6")
        self.assertEqual(Config.get("power_target_U1"), "3.4")
        self.client.post(self.URL, {"power_rate": "8.6", "power_target_U1": ""})        # emptied
        self.assertIsNone(self.client.get(self.URL).context["f"]["units"][0]["target"])
        self.login("owner")
        self.assertContains(self.client.get("/"), "Cost &amp; Power per kg")
        self.assertNotContains(self.client.get(self.URL), ">Save<")
        self.assertEqual(self.client.post(self.URL, {"power_rate": "1"}).status_code, 403)
        self.login("manager")
        self.assertEqual(self.client.get(self.URL).status_code, 403)


class PendingOrderTests(TestCase):
    def setUp(self):
        from spinning.models import YarnCount
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("manager", roles.UNIT_MANAGER)):
            UserProfile.objects.create(user=User.objects.create_user(name, "", "x"), role=role)
        YarnCount.objects.get_or_create(name="50s"), YarnCount.objects.get_or_create(name="2/50")

    def login(self, name):
        self.client.force_login(User.objects.get(username=name))

    def test_pending_orders(self):
        from core.models import AuditLog
        from sales.models import PendingOrder
        url, order = "/pending-orders/", dict(requested_date="2026-12-20", name="Ravi", count="50s", kgs="500.5", bags="10")
        self.login("admin")
        self.assertContains(self.client.get(url), "New entry")
        self.assertRedirects(self.client.post(url + "new/", order), url)
        self.client.post(url + "new/", dict(order, requested_date="2099-01-05", name="Mani", count="2/50", kgs="100", bags="2"))
        self.client.post(url + "new/", dict(order, requested_date="2026-12-10", name="ravi ", kgs="50", bags="1"))
        for field, value in (("requested_date", ""), ("name", ""), ("count", ""), ("kgs", "0"), ("kgs", ""), ("bags", ""), ("bags", "-1")):
            page = self.client.post(url + "new/", dict(order, **{field: value}))
            self.assertEqual(list(page.context["form"].errors), [field], (field, value))
        page = self.client.get(url)
        self.assertEqual([(o.name, o.kgs) for o in page.context["page"]], [("Ravi", 50), ("Ravi", D("500.5")), ("Mani", 100)])
        self.assertEqual(page.context["totals"], {"kgs": D("650.5"), "bags": 13})
        self.assertEqual(self.client.get(url + "?name=Ravi&count=50s").context["totals"]["bags"], 11)
        for q, bags in (("date_from=2026-12-20", 12), ("date_to=2026-12-20", 11), ("date_from=2026-12-11&date_to=2026-12-20", 10),
                        ("date_from=bad&date_to=2026-02-31", 13), ("date_from=2099-02-01", None)):
            self.assertEqual(self.client.get(url + "?" + q).context["totals"]["bags"], bags, q)
        for kind in ("xlsx", "pdf", "csv"):
            self.assertEqual(self.client.get(url + "?export=" + kind).status_code, 200)
        rec = PendingOrder.objects.get(name="Mani")
        self.client.post(f"{url}{rec.pk}/edit/", dict(order, name="Mani", bags="7", change_reason="more"))
        rec.refresh_from_db()
        self.assertEqual((rec.bags, rec.count), (7, "50s"))
        self.client.post(f"{url}{rec.pk}/delete/", {"change_reason": "sent"})
        self.assertEqual(PendingOrder.objects.count(), 2)
        self.client.post(f"/activity-log/{AuditLog.objects.get(action='DELETE', model='sales.PendingOrder').pk}/restore/")
        self.assertEqual(PendingOrder.objects.count(), 3)
        self.login("owner")                 # sees everything, changes nothing
        self.assertNotContains(self.client.get(url), "New entry")
        self.assertEqual(self.client.get(url + "new/").status_code, 403)
        self.assertEqual(self.client.post(f"{url}{rec.pk}/delete/", {"change_reason": "x"}).status_code, 403)
        self.login("manager")
        self.assertEqual(self.client.get(url).status_code, 403)


class DailyAttendanceTests(TestCase):
    def test_total_spindles(self):
        from daily_attendance.models import TotalSpindles
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("manager", roles.UNIT_MANAGER)):
            UserProfile.objects.create(user=User.objects.create_user(name, "", "x"), role=role)
        login = lambda name: self.client.force_login(User.objects.get(username=name))
        url, now = "/daily-attendance/", lambda: list(TotalSpindles.objects.values_list("spindles", flat=True))
        login("admin")
        self.assertRedirects(self.client.get("/page/daily-attendance-entry/"), url)
        self.assertNotContains(self.client.get(url), 'id="spindlesEdit"')
        for bad in ("", "0", "-5", "x"):
            self.assertTrue(self.client.post(url, {"spindles": bad}).context["field"].errors, bad)
        self.assertRedirects(self.client.post(url, {"spindles": "25200"}), url)
        self.client.post(url, {"spindles": "1"})                                                 # there is one figure only
        self.assertEqual(now(), [25200])
        page, at = self.client.get(url), f"{url}spindles/{TotalSpindles.objects.get().pk}/"
        self.assertContains(page, 'value="25200"')
        for part in ('id="spindlesEdit"', 'id="spindlesDelete"'):
            self.assertContains(page, part)
        self.client.post(at + "edit/", {"spindles": "26000"})                                    # no reason: not saved
        self.assertEqual(now(), [25200])
        self.client.post(at + "edit/", {"spindles": "26000", "change_reason": "new frame"})
        self.assertEqual(now(), [26000])
        login("owner")
        page = self.client.get(url)
        self.assertContains(page, 'value="26000"')
        for part in ('id="spindlesEdit"', 'id="spindlesDelete"', 'id="spindlesSave"'):
            self.assertNotContains(page, part)
        self.assertEqual(self.client.post(at + "edit/", {"spindles": "1", "change_reason": "x"}).status_code, 403)
        self.assertEqual(self.client.post(at + "delete/", {"change_reason": "x"}).status_code, 403)
        login("manager")
        self.assertEqual(self.client.get(url).status_code, 403)
        login("admin")
        self.client.post(at + "delete/", {"change_reason": "wrong"})
        self.assertEqual(now(), [])


class OfficeStaffTests(TestCase):
    def test_salary_per_spindle(self):
        from core.models import AuditLog
        from core.models import Unit
        from daily_attendance.models import OfficeStaff
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN)):
            UserProfile.objects.create(user=User.objects.create_user(name, "", "x"), role=role)
        login = lambda name: self.client.force_login(User.objects.get(username=name))
        url, new = "/daily-attendance/", "/daily-attendance/staff/new/"
        rows = lambda: [(o.name, per and round(per, 3)) for o, per, *_ in self.client.get(url).context["tables"][0]["rows"]]
        login("admin")
        self.assertRedirects(self.client.post(new, {"date": "2026-12-20", "name": "Ravi", "salary": "20000"}), url)
        self.assertEqual(rows(), [("Ravi", None)])                       # no total spindles yet
        self.client.post(url, {"spindles": "25000"})
        self.client.post(new, {"date": "2026-12-20", "name": "Mani", "salary": "15000.50"})
        self.assertEqual(rows(), [("Ravi", D("0.8")), ("Mani", D("0.6"))])
        self.assertEqual(list(self.client.post(new, {"date": "", "name": "x", "salary": "1"}).context["form"].errors), ["date"])
        table = self.client.get(url).context["tables"][0]
        self.assertEqual((table["total"], table["total_per"]), (D("35000.50"), D("35000.50") / 25000))
        for data, field in (({"date": "2026-12-20", "name": "", "salary": "1"}, "name"), ({"date": "2026-12-20", "name": "x", "salary": "0"}, "salary"), ({"date": "2026-12-20", "name": "x", "salary": ""}, "salary")):
            self.assertEqual(list(self.client.post(new, data).context["form"].errors), [field])
        for kind in ("xlsx", "pdf", "csv"):
            self.assertEqual(self.client.get(url + "?export=" + kind).status_code, 200)
        at = f"{url}staff/{OfficeStaff.objects.get(name='Ravi').pk}/"
        self.client.post(at + "edit/", {"date": "2026-12-20", "name": "Ravi", "salary": "25000", "change_reason": "raise"})
        self.assertEqual(rows()[0], ("Ravi", 1))
        self.client.post(at + "delete/", {"change_reason": "left"})
        self.assertEqual(rows(), [("Mani", D("0.6"))])
        self.client.post(f"/activity-log/{AuditLog.objects.get(action='DELETE').pk}/restore/")
        self.assertEqual(len(rows()), 2)
        # the mill staff: a table of its own, without the salary per spindle
        mill, add = lambda: self.client.get(url).context["tables"][1], "/daily-attendance/mill-staff/new/"
        self.assertNotContains(self.client.get(add), "per spindle")
        Unit.objects.create(code="U1", name="Unit 1"), Unit.objects.create(code="U2", name="Unit 2")
        page = self.client.post(add, {"date": "2026-12-20", "name": "Kumar", "salary": "12000"})
        self.assertEqual(list(page.context["form"].errors), ["unit"])
        self.assertEqual([c[1] for c in page.context["form"].fields["unit"].choices][1:], ["1", "2"])
        self.client.post(add, {"date": "2026-12-20", "name": "Kumar", "unit": "U1", "salary": "12000"})
        self.client.post(add, {"date": "2026-12-20", "name": "Selvi", "unit": "U2", "salary": "11000"})
        self.assertEqual([o.unit_no for o, *_ in mill()["rows"]], ["1", "2"])
        for q, office, names, total in (("U2", 2, ["Selvi"], 11000), ("", 2, ["Kumar", "Selvi"], 23000), ("U9", 2, ["Kumar", "Selvi"], 23000)):
            first, second = self.client.get(url, {"unit": q}).context["tables"]             # the office staff has no unit
            self.assertEqual((len(first["rows"]), [o.name for o, *_ in second["rows"]], second["total"]), (office, names, total), q)
        self.assertNotIn("Kumar", self.client.get(url + "?unit=U2&export=csv").content.decode())
        self.assertEqual(([o.name for o, *_ in mill()["rows"]], mill()["total"], mill()["per_spindle"]), (["Kumar", "Selvi"], 23000, False))
        self.assertEqual(len(rows()), 2)
        self.assertContains(self.client.get(url), "Salary per spindle", count=1)
        self.assertIn("Mill staff,2,20-12-2026,Selvi,2,11000.00,\r\nMill staff,,,Total,,23000.00,", self.client.get(url + "?export=csv").content.decode())
        one = f"/daily-attendance/mill-staff/{mill()['rows'][0][0].pk}/"
        self.client.post(one + "edit/", {"date": "2026-12-20", "name": "Kumar", "unit": "U2", "salary": "13000", "change_reason": "raise"})
        self.assertEqual(mill()["total"], 24000)
        self.client.post(one + "delete/", {"change_reason": "left"})
        self.assertEqual(mill()["total"], 11000)
        # date-wise: newest first, a row from before the date was added last, and From / To for every table
        self.client.post(new, {"date": "2026-12-22", "name": "Ravi", "salary": "500"})
        OfficeStaff.objects.create(date=None, name="Old", salary=1)
        names = lambda q="": [o.name for o, *_ in self.client.get(url + q).context["tables"][0]["rows"]]
        self.assertEqual(names(), ["Ravi", "Ravi", "Mani", "Old"])
        self.assertEqual((names("?date_from=2026-12-21"), names("?date_to=2026-12-21"), names("?date_from=x")), (["Ravi"], ["Ravi", "Mani"], names()))
        self.assertEqual([c[1] for c in self.client.get(new).context["form"].fields["unit"].choices], ["All", "1", "2"])
        self.client.post(new, {"date": "2026-12-01", "name": "One", "unit": "U1", "salary": "7"})
        self.assertEqual([("One" in names("?unit=" + u), "Ravi" in names("?unit=" + u)) for u in ("U1", "U2")], [(True, True), (False, True)])
        self.assertContains(self.client.get(url), "<td>All</td>")
        page = self.client.get(url + "?date_from=2026-12-22&unit=U2")
        self.assertEqual((page.context["tables"][0]["total"], page.context["tables"][1]["rows"]), (500, []))
        self.assertEqual(self.client.get(url + "?export=xlsx").status_code, 200)
        login("owner")
        self.assertEqual(self.client.get(add).status_code, 403)
        self.assertNotContains(self.client.get(url), "New entry")
        self.assertEqual(self.client.get(new).status_code, 403)
        self.assertEqual(self.client.post(at + "delete/", {"change_reason": "x"}).status_code, 403)


class LabourSalaryTests(TestCase):
    def test_salary_of_the_units_on_a_date(self):
        from core.models import AuditLog
        from daily_attendance.models import LabourSalary
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("manager", roles.UNIT_MANAGER)):
            UserProfile.objects.create(user=User.objects.create_user(name, "", "x"), role=role)
        login = lambda name: self.client.force_login(User.objects.get(username=name))
        url, new = "/daily-attendance/", "/daily-attendance/labour-salary/new/"
        table = lambda q="": self.client.get(url + q).context["labour"]
        first = dict(date="2026-12-10", unit_1="50000", unit_2="40000.50", unit_3="30000")
        login("admin")
        self.assertContains(self.client.get(url), "No labour salary yet.")
        self.assertRedirects(self.client.post(new, first), url + "#labour-salary", fetch_redirect_response=False)
        self.client.post(new, dict(first, date="2026-12-12", unit_2="", unit_3=""))              # units left empty: 0
        page = self.client.get(url)
        for i in (1, 2, 3):
            self.assertContains(page, f"Total labour salary Unit {i}")
        self.assertEqual([(f"{o.date:%d}", o.unit_1, o.unit_2, o.unit_3) for o in table()["rows"]],
                         [("12", 50000, 0, 0), ("10", 50000, D("40000.50"), 30000)])
        self.assertEqual(table()["totals"], [100000, D("40000.50"), 30000])
        for q, count in (("?date_from=2026-12-11", 1), ("?date_to=2026-12-11", 1), ("?date_from=x", 2), ("?date_from=2027-01-01", 0)):
            self.assertEqual(len(table(q)["rows"]), count, q)
        for change, field in ((dict(date="2026-12-10"), "date"), (dict(date="2099-01-01"), "date"), (dict(date="2026-12-13", unit_1="-1"), "unit_1"),
                              (dict(date="2026-12-13", unit_1="", unit_2="0", unit_3=""), "__all__")):
            self.assertEqual(list(self.client.post(new, dict(first, **change)).context["form"].errors), [field], change)
        self.assertIn("Labour salary,2,10-12-2026,,2,40000.50,", self.client.get(url + "?export=csv").content.decode())
        for kind in ("xlsx", "pdf"):
            self.assertEqual(self.client.get(url + "?export=" + kind).status_code, 200)
        at = f"/daily-attendance/labour-salary/{LabourSalary.objects.get(date='2026-12-10').pk}/"
        self.client.post(at + "edit/", dict(first, unit_3="1"))                                   # no reason: not saved
        self.assertEqual(table()["totals"][2], 30000)
        self.client.post(at + "edit/", dict(first, unit_3="35000", change_reason="wrong"))
        self.assertEqual(table()["totals"][2], 35000)
        self.client.post(at + "delete/", {"change_reason": "wrong"})
        self.assertEqual(len(table()["rows"]), 1)
        self.client.post(f"/activity-log/{AuditLog.objects.get(action='DELETE').pk}/restore/")
        self.assertEqual(len(table()["rows"]), 2)
        login("owner")
        self.assertNotContains(self.client.get(url), "New entry")
        self.assertEqual(self.client.get(new).status_code, 403)
        self.assertEqual(self.client.post(at + "delete/", {"change_reason": "x"}).status_code, 403)
        login("manager")
        self.assertEqual(self.client.get(url).status_code, 403)


class ElectricityTests(TestCase):
    def setUp(self):
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("manager", roles.UNIT_MANAGER)):
            UserProfile.objects.create(user=User.objects.create_user(name, "", "x"), role=role)

    def login(self, name):
        self.client.force_login(User.objects.get(username=name))

    def test_units_of_a_date_add_up_till_date(self):
        from core.models import AuditLog
        from electricity.models import ElectricityEntry
        url, first = "/electricity/", dict(date="2026-12-10", unit_1="100", unit_2="200.5", unit_3="0")
        self.login("admin")
        self.assertContains(self.client.get(url), "Overall consumptions till date:")
        self.assertRedirects(self.client.post(url, first), url + "?date=2026-12-10")
        self.client.post(url, dict(date="2026-12-12", unit_1="10", unit_2="20", unit_3="30"))
        self.client.post(url, dict(date="2026-12-11", unit_1="1", unit_2="2", unit_3="3"))       # entered late: counts from its date
        rows = lambda: [(f"{e.date:%d}", e.total, e.till_date) for e in self.client.get(url).context["entries"]]
        self.assertEqual(rows(), [("12", 60, D("366.5")), ("11", 6, D("306.5")), ("10", D("300.5"), D("300.5"))])
        page = self.client.get(url + "?date_from=2026-12-11&date_to=2026-12-11")                 # From / To: the table, not the overall figures
        self.assertEqual([(e.total, e.till_date) for e in page.context["entries"]], [(6, D("306.5"))])
        self.assertEqual((page.context["sums"], len(page.context["saved"])), ([1, 2, 3, 6], 3))
        for query, count in (("date_from=2026-12-11", 2), ("date_to=2026-12-11", 2), ("date_from=x&date_to=", 3), ("date_from=2027-01-01", 0)):
            self.assertEqual(len(self.client.get(f"{url}?{query}").context["entries"]), count, query)
        self.assertEqual(len(self.client.get(url + "?export=csv&date_to=2026-12-10").content.decode("utf-8-sig").strip().splitlines()),
                         len(self.client.get(url + "?export=csv").content.decode("utf-8-sig").strip().splitlines()) - 2)
        for field, value in (("unit_2", ""), ("unit_3", "-1"), ("date", ""), ("date", "2099-01-01"), ("date", "2026-12-11")):
            page = self.client.post(url, dict(dict(first, date="2026-12-13"), **{field: value}))
            self.assertEqual(list(page.context["form"].errors), [field], (field, value))
        entry = ElectricityEntry.objects.get(date="2026-12-10")
        edit = f"/electricity/{entry.pk}/edit/"
        self.assertRedirects(self.client.get(edit), url + "?date=2026-12-10")
        self.client.post(edit, dict(first, unit_3="50"))                                          # no reason: not saved
        self.assertEqual(rows()[0][2], D("366.5"))
        self.client.post(edit, dict(first, unit_3="50", change_reason="wrong"))
        self.assertEqual(rows()[0][2], D("416.5"))
        for kind in ("xlsx", "pdf", "csv"):
            self.assertEqual(self.client.get(url + "?export=" + kind).status_code, 200)
        self.client.post(f"/electricity/{entry.pk}/delete/", {"change_reason": "wrong"})
        self.assertEqual(rows()[0][2], 66)
        self.client.post(f"/activity-log/{AuditLog.objects.get(action='DELETE', model='electricity.ElectricityEntry').pk}/restore/")
        self.assertEqual(rows()[0][2], D("416.5"))
        self.login("owner")                 # sees everything, changes nothing
        page = self.client.get(url + "?date=2026-12-12")
        self.assertNotContains(page, 'id="saveElectricity"')
        self.assertNotContains(page, "Delete Electricity")
        self.assertEqual(self.client.post(url, dict(first, date="2026-12-14")).status_code, 403)
        self.assertEqual(self.client.post(f"/electricity/{entry.pk}/delete/", {"change_reason": "x"}).status_code, 403)
        self.login("manager")
        self.assertEqual(self.client.get(url).status_code, 403)


class CurrentBalanceTests(TestCase):
    def setUp(self):
        self.users = {}
        for name, role in (("owner", roles.OWNER), ("admin", roles.ADMIN), ("accounts", roles.ACCOUNTS), ("hr", roles.HR)):
            self.users[name] = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=self.users[name], role=role)

    def test_admin_enters_once_others_only_view(self):
        from expenses.models import CurrentBalance
        url, data = "/current-balance/", {"bank_transfer": "150000.50", "cash_ho": "20000", "cash_mill": "5000", "cash": "1"}      # Cash is always HO + Mill
        for name in ("owner", "accounts"):                       # may see the page, not enter
            self.client.force_login(self.users[name])
            page = self.client.get(url)
            self.assertContains(page, "Only the administrator can enter")
            self.assertNotContains(page, 'id="saveBalance"')
            self.assertEqual(self.client.post(url, data).status_code, 403)
        self.client.force_login(self.users["hr"])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.users["admin"])
        self.assertContains(self.client.get(url), 'id="saveBalance"')
        for field in ("bank_transfer", "cash_ho", "cash_mill"):
            self.assertEqual(list(self.client.post(url, dict(data, **{field: ""})).context["form"].errors), [field])
        self.assertRedirects(self.client.post(url, data), url)
        self.assertEqual(self.client.post(url, dict(data, cash_ho="1")).status_code, 403)   # only once
        b = CurrentBalance.objects.get()
        self.assertEqual((b.bank_transfer, b.cash, b.entered_by), (D("150000.50"), D("25000"), self.users["admin"]))
        for name in ("owner", "admin"):
            self.client.force_login(self.users[name])
            page = self.client.get(url)
            self.assertContains(page, "It cannot be changed.")
            for value in ("150000.50", "20000.00", "5000.00", "25000.00"):
                self.assertContains(page, f'value="{value}"')
            self.assertNotContains(page, 'id="saveBalance"')

    def test_cash_transfer_between_ho_and_mill(self):
        from expenses.models import CashTransfer
        url, page_url = "/current-balance/transfer/", "/current-balance/"
        data = {"date": "2026-12-22", "from_place": "HO", "to_place": "Mill", "amount": "5000"}
        for name in ("owner", "hr"):                                # owner only views; HR has no accounts access
            self.client.force_login(self.users[name])
            self.assertEqual(self.client.post(url, data).status_code, 403)
        self.client.force_login(self.users["owner"])
        self.assertNotContains(self.client.get(page_url), 'id="transferBox"')
        self.client.force_login(self.users["accounts"])
        self.assertContains(self.client.get(page_url), 'id="transferBox"')
        self.assertContains(self.client.post(url, dict(data, to_place="HO")), "From and To must be different.")
        self.assertRedirects(self.client.post(url, data), page_url + "#transfers", fetch_redirect_response=False)
        t = CashTransfer.objects.get()
        self.assertEqual((t.from_place, t.to_place, t.amount, t.entered_by), ("HO", "Mill", D("5000"), self.users["accounts"]))
        why = {"change_reason": "entered twice"}
        self.assertEqual(self.client.post(f"/current-balance/transfer/{t.pk}/delete/", why).status_code, 403)
        self.client.force_login(self.users["owner"])
        self.assertContains(self.client.get(page_url), "5,000.00")             # history, read-only
        self.client.force_login(self.users["admin"])
        self.client.post(f"/current-balance/transfer/{t.pk}/delete/", why)
        self.assertFalse(CashTransfer.objects.exists())

    def test_balance_adds_receipts_and_paid_sales_and_takes_off_payments(self):
        from django.utils import timezone
        from expenses.models import CurrentBalance, PaymentReceipt
        from expenses.views import balance_breakdown
        today, old = timezone.localdate(), timezone.localdate() - datetime.timedelta(days=5)
        saved = CurrentBalance.objects.create(bank_transfer=D("1000"), cash=D("500"), entered_by=self.users["admin"])
        cat, _ = SalesCategory.objects.get_or_create(name="PSF")

        def sale(amount, mode, status=SalesRecord.PAID, day=today):
            return SalesRecord.objects.create(date=day, name="Ravi", invoice=f"I-{SalesRecord.objects.count()}",
                                              phone_number="9876543210", kgs=D("1"), rate=D(amount), cgst_percent=0,
                                              sgst_percent=0, payment_terms_status=status, mode=mode, category=cat)

        def entry(kind, mode, amount, day=today):
            PaymentReceipt.objects.create(name="Ravi", date=day, mode=mode, entry_type=kind, amount=D(amount))

        entry("Receipt", "Bank Transfer", "200")
        entry("Receipt", "Cash", "50")
        entry("Payment", "Cash", "120")
        entry("Payment", "Bank Transfer", "30")
        entry("Receipt", "Bank Transfer", "9999", day=old)           # before the balance was entered: not counted
        sale("300", "Bank Transfer")
        sale("40", "Cash")
        sale("700", "Cash", status=SalesRecord.UNPAID)                # unpaid: not counted
        sale("800", "Bank Transfer", day=old)                         # before the balance was entered: not counted
        part = sale("100", "Cash")                                    # 60 of it came in through a receipt first
        SalesRecord.objects.filter(pk=part.pk).update(adjusted_amount=D("60"))
        from core.models import DocStatus, Unit
        from expenses.models import Expense, ExpenseCategory
        unit = Unit.objects.create(code="U1", name="Unit 1")
        spares = ExpenseCategory.objects.create(name="Balance test")

        def expense(amount, mode, status="PAID", doc=DocStatus.POSTED, day=today, adjusted="0"):
            Expense.objects.create(unit=unit, date=day, category=spares, description="x", amount=D(amount), payee="KPN",
                                   payment_mode=mode, cash_at="HO" if mode == "CASH" else "", payment_status=status,
                                   status=doc, adjusted_amount=D(adjusted))

        expense("25", "CASH")
        expense("10", "BANK")
        expense("5", "UPI", doc=DocStatus.SUBMITTED)
        expense("4", "CARD")
        expense("6", "CHEQUE")
        expense("30", "CASH", adjusted="20")                          # 20 of it was paid through a Payment entry
        expense("500", "CASH", status="UNPAID")                       # still in Payable: not counted
        expense("600", "BANK", doc=DocStatus.CANCELLED)               # cancelled: not counted
        expense("700", "CASH", doc=DocStatus.DRAFT)                   # draft: not counted
        expense("800", "BANK", day=old)                               # before the balance was entered: not counted
        d = balance_breakdown(saved)
        self.assertEqual([r[2] for r in d["rows"]], [[1000, 500], [200, 50], [300, 80], [30, 120], [25, 35]])
        self.assertEqual(d["total"], [D("1445"), D("475")])      # 1000+200+300-30-25, 500+50+80-120-35
        self.client.force_login(self.users["owner"])
        page = self.client.get("/current-balance/")
        self.assertContains(page, "= Current balance")
        self.assertContains(page, "1,445.00")


class StockTests(TestCase):
    """Sales and yarn issued come off the stock; numbers used twice and stock below zero stop an entry."""

    def setUp(self):
        from core.models import Unit
        from doubling.models import DoublingRecord
        from purchase.models import Item, PurchaseOrder, Supplier
        from spinning.models import ProductionEntry, YarnCount
        self.unit = Unit.objects.create(code="U1", name="Unit 1")
        for name, role in (("admin", roles.ADMIN), ("owner", roles.OWNER), ("stores", roles.STORES)):
            user = User.objects.create_user(name, "", "x")
            UserProfile.objects.create(user=user, role=role).units.add(self.unit)
        self.login("admin")
        YarnCount.objects.get_or_create(name="50s"), YarnCount.objects.get_or_create(name="2/50")
        day = date(2026, 12, 10)
        ProductionEntry.objects.create(date=day, unit=self.unit, count_id="50s", spinning_kgs=111, autoconer_kgs=3700, bags=50)
        DoublingRecord.objects.create(date=day, unit=self.unit, name="Old", dc_no="OLD", received_kgs=500, received_bags=10,
                                      received_count="2/50", job_charge=1)
        Supplier.objects.create(name="S"), Item.objects.create(name="Bale")
        PurchaseOrder.objects.create(date=day, unit=self.unit, supplier_id="S", item_id="Bale", category_id="Material payable",
                                     quantity=1000, bag=10, rate=1, gst_percent=0, invoice_number="P")
        self.sale = dict(date="2026-12-15", unit="U1", name="Ravi", invoice="T-1", phone_number="9876543210", count="50s", kgs="40",
                         bags="1", rate="100", cgst_percent="2.5", sgst_percent="2.5", payment_terms_status="Unpaid", mode="",
                         cash_at="", category="PSF")
        self.job = dict(date="2026-12-15", name="Lakshmi", dc_no="DC-1", unit="U1", issued_kgs="10", issued_bags="1", count="50s",
                        received_kgs="9", received_bags="1", received_count="2/50", job_charge="1", remarks="")

    def login(self, name):
        self.client.force_login(User.objects.get(username=name))

    def stock(self, q=""):
        s = self.client.get("/inventory/" + q).context["rows"][0][1]
        return s["yarn"], s["double"], s["bale"].value

    def errors(self, url, data):
        page = self.client.post(url, data)
        self.assertEqual(page.status_code, 200)
        return " ".join(page.context["form"].non_field_errors())

    def test_sales_and_issues_come_off_the_stock(self):
        from doubling.models import DoublingRecord
        self.assertRedirects(self.client.post("/sales-record/new/", self.sale), "/sales-record/")
        self.assertEqual(self.stock(), ([("50s", 3660, 49)], [("2/50", 500, 10)], 1000))
        self.client.post("/doubling/new/", self.job)
        self.assertEqual(self.stock(), ([("50s", 3650, 48)], [("2/50", 509, 11)], 1000))
        self.client.post("/sales-record/new/", dict(self.sale, invoice="T-2", count="2/50", kgs="9", bags="1"))
        self.client.post("/sales-record/new/", dict(self.sale, invoice="T-3", category="Wastage", count="", kgs="5", bags=""))
        self.client.post("/conversion/new/", dict(date="2026-12-15", name="Palani", dc_no="C-1", unit="U1", bales="2", issued_kgs="300",
                                                  count="", received_kgs="", received_bags="", job_charge="1", remarks=""))
        self.assertEqual(self.stock(), ([("50s", 3650, 48)], [("2/50", 500, 10)], 700))
        self.assertEqual(self.stock("?as_of=2026-12-14"), ([("50s", 3700, 50)], [("2/50", 500, 10)], 1000))
        rows = {label: row for label, row in zip(["bale", "single", "double"], self.client.get("/").context["stock"])}
        self.assertEqual([rows[k][2:] for k in rows], [(700, 8), (3650, 48), (500, 10)])
        sale = SalesRecord.objects.get(invoice="T-1")
        self.client.post(f"/sales-record/{sale.pk}/edit/", dict(self.sale, kgs="50", change_reason="x"))
        self.assertEqual(self.stock()[0], [("50s", 3640, 48)])
        self.client.post(f"/sales-record/{sale.pk}/delete/", {"change_reason": "x"})
        DoublingRecord.objects.get(dc_no="DC-1").delete()
        self.assertEqual(self.stock()[0], [("50s", 3700, 50)])

    def test_no_stock_movement_page(self):
        for who in ("owner", "admin"):
            self.login(who)
            self.assertEqual(self.client.get("/stock-movement/").status_code, 404)
            self.assertNotContains(self.client.get("/inventory/"), "movement")

    def test_not_enough_stock(self):
        from core.models import AuditLog
        big = dict(self.sale, kgs="3701")
        self.assertIn("Not enough stock in unit 1: Single yarn 50s has 3,700 kgs and would become -1 kgs.",
                      self.errors("/sales-record/new/", big))
        self.assertIn("Not enough stock", self.errors("/doubling/new/", dict(self.job, issued_kgs="3701")))
        self.assertIn("Choose the count", self.errors("/sales-record/new/", dict(self.sale, count="")))
        self.login("stores")            # may sell, may not go below zero, not even with a reason
        self.assertIn("ask the administrator", self.errors("/sales-record/new/", dict(big, override_reason="please")))
        self.assertFalse(SalesRecord.objects.exists())
        self.login("admin")
        self.client.post("/sales-record/new/", dict(big, override_reason="stock not entered yet"))
        rec = SalesRecord.objects.get()
        self.assertIn("stock not entered yet", AuditLog.objects.get(action="OVERRIDE", object_id=str(rec.pk)).note)
        self.assertContains(self.client.get("/alerts/"), "Unit 1, single yarn 50s: -1 kgs")
        self.assertContains(self.client.get("/alerts/"), 'href="/inventory/"')
        # an edit that does not take more out is not stopped again
        self.client.post(f"/sales-record/{rec.pk}/edit/", dict(big, phone_number="9000000001", change_reason="x"))
        rec.refresh_from_db()
        self.assertEqual(rec.phone_number, "9000000001")

    def test_numbers_are_used_once(self):
        self.client.post("/sales-record/new/", self.sale)
        from core.models import AuditLog, Unit
        Unit.objects.create(code="U2", name="Unit 2")
        for again in ({"invoice": "t-1"}, {"invoice": " T-1 "}, {"unit": "U2"}, {"override_reason": "please"}):      # no reason lets it through
            page = self.client.post("/sales-record/new/", {**self.sale, "kgs": "1", **again})
            self.assertContains(page, "is already used")
            self.assertContains(page, "ERPPopup.show")
            self.assertNotContains(page, 'id="override_reason"')
            self.assertEqual(SalesRecord.objects.count(), 1)
        rec = SalesRecord.objects.get()
        other = SalesRecord.objects.create(**{f.name: getattr(rec, f.name) for f in rec._meta.fields if f.name not in ("id", "invoice")}, invoice="T-2")
        self.client.post(f"/sales-record/{other.pk}/edit/", dict(self.sale, invoice="T-1", change_reason="x"))
        other.refresh_from_db()
        self.assertEqual(other.invoice, "T-2")
        # a deleted sale does not come back while another one has its number
        self.client.post(f"/sales-record/{other.pk}/delete/", {"change_reason": "x"})
        gone = AuditLog.objects.get(action="DELETE", model="sales.SalesRecord")
        third = dict(self.sale, invoice="T-2", kgs="1")
        self.client.post("/sales-record/new/", third)
        self.client.post(f"/activity-log/{gone.pk}/restore/")
        SalesRecord.objects.get(invoice="T-2").delete()
        self.client.post(f"/sales-record/{rec.pk}/edit/", dict(self.sale, kgs="41", change_reason="x"))
        rec.refresh_from_db()
        self.assertEqual(rec.kgs, 41)
        self.client.post("/sales-record/new/", dict(self.sale, date="2026-03-31", kgs="1"))      # the financial year before
        self.assertEqual(SalesRecord.objects.count(), 2)
        self.client.post("/doubling/new/", self.job)
        self.assertIn("DC No. DC-1 is already used", self.errors("/doubling/new/", self.job))
        self.assertEqual(self.client.post("/doubling/new/", dict(self.job, issued_kgs="", issued_bags="")).status_code, 302)   # only received

    def test_mode_is_asked_when_it_is_paid(self):
        self.client.post("/sales-record/new/", self.sale)
        rec = SalesRecord.objects.get()
        self.assertEqual((rec.mode, rec.cash_at), ("", ""))
        page = self.client.post(f"/sales-record/{rec.pk}/paid/", follow=True)
        self.assertContains(page, "choose the Mode")
        self.assertEqual(page.context["form"]["payment_terms_status"].value(), "Paid")
        paid = dict(self.sale, payment_terms_status="Paid", change_reason="x")
        self.assertEqual(list(self.client.post(f"/sales-record/{rec.pk}/edit/", paid).context["form"].errors), ["mode"])
        self.client.post(f"/sales-record/{rec.pk}/edit/", dict(paid, mode="Bank Transfer"))
        rec.refresh_from_db()
        self.assertEqual(rec.payment_terms_status, "Paid")

    def test_deleted_entries_can_be_restored(self):
        from core.models import AuditLog
        from machine_maintenance.models import MaintenanceEntry
        self.client.post("/sales-record/new/", self.sale)
        rec = SalesRecord.objects.get()
        before = {f.attname: getattr(rec, f.attname) for f in rec._meta.concrete_fields}
        self.client.post(f"/sales-record/{rec.pk}/delete/", {"change_reason": "x"})
        log = AuditLog.objects.get(action="DELETE", model="sales.SalesRecord")
        url = f"/activity-log/{log.pk}/restore/"
        self.login("owner")
        self.assertNotContains(self.client.get("/activity-log/"), url)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.login("admin")
        self.assertContains(self.client.get("/activity-log/"), url)
        self.client.post(url)
        self.client.post(url)           # a second time: already back
        rec = SalesRecord.objects.get()
        self.assertEqual({f.attname: getattr(rec, f.attname) for f in rec._meta.concrete_fields}, before)
        self.assertNotContains(self.client.get("/activity-log/"), url)
        entry = MaintenanceEntry.objects.create(date=date(2026, 12, 10), unit=self.unit, department="Carding")
        entry.lines.create(machine_no="C-1", category="Work", remarks="Belt changed")
        self.client.post(f"/maintenance/{entry.pk}/delete/", {"change_reason": "x"})
        self.client.post(f"/activity-log/{AuditLog.objects.get(action='DELETE', model='machine_maintenance.MaintenanceEntry').pk}/restore/")
        self.assertEqual(MaintenanceEntry.objects.get().lines.get().remarks, "Belt changed")

    def test_history_of_a_number_used_again(self):
        import datetime as dt
        from django.utils import timezone
        from core.models import AuditLog
        from core.templatetags.erp import num
        from core.views import history
        self.client.post("/sales-record/new/", self.sale)
        rec = SalesRecord.objects.get()
        AuditLog.objects.create(action="CREATE", model="sales.SalesRecord", object_id=str(rec.pk), object_repr="older",
                                timestamp=timezone.now() - dt.timedelta(days=5))
        self.assertEqual([a.object_repr for a in history(rec)], [str(rec)])
        self.assertEqual(num(dt.datetime(2026, 12, 25, 6, 0, tzinfo=dt.timezone.utc)), "25-12-2026 11:30")     # IST

    def test_transfers_move_yarn_and_stop_below_zero(self):
        from core.models import Unit
        from stock_transfer.models import Transfer
        Unit.objects.create(code="U2", name="Unit 2")
        User.objects.get(username="admin").profile.units.set(Unit.objects.all())
        move = dict(date="2026-12-15", from_unit="U1", to_unit="U2", category="Single yarn stock", count="50s", quantity="700", bags="9", reason="")
        self.assertEqual(list(self.client.post("/transfers/new/", dict(move, count="")).context["form"].errors), ["count"])
        self.assertIn("Single yarn 50s has 3,700 kgs and would become -1 kgs", self.errors("/transfers/new/", dict(move, quantity="3701")))
        self.assertIn("Double yarn 50s", self.errors("/transfers/new/", dict(move, category="Double yarn stock")))
        self.assertIn("Bale has 1,000", self.errors("/transfers/new/", dict(move, category="Bale stock", quantity="1001")))
        self.assertIn("Sack has 0", self.errors("/transfers/new/", dict(move, category="Packaging material stock", packaging_material="Sack")))
        self.assertFalse(Transfer.objects.exists())
        self.assertEqual(self.client.post("/transfers/new/", move).status_code, 302)
        rows = [r[1]["yarn"] for r in self.client.get("/inventory/").context["rows"]]
        self.assertEqual(rows, [[("50s", 3000, 41)], [("50s", 700, 9)]])

    def test_less_coming_in_is_checked_too(self):
        from purchase.models import PurchaseOrder
        from spinning.models import ProductionEntry
        self.client.post("/sales-record/new/", dict(self.sale, kgs="3000"))
        made = ProductionEntry.objects.get()
        entry = dict(date="2026-12-10", unit="U1", count="50s", spinning_kgs="111", autoconer_kgs="2999", bags="50", remarks="", change_reason="x")
        self.assertIn("would become -1 kgs", self.errors(f"/production-entries/{made.pk}/edit/", entry))
        page = self.client.post(f"/production-entries/{made.pk}/delete/", {"change_reason": "x"}, follow=True)
        self.assertContains(page, "Single yarn 50s had 700 kgs and is now -3,000 kgs")
        buy = dict(unit="U1", date="2026-12-11", supplier="S", item="Bale", description="", quantity="5", bag="", rate="1", gst_percent="0",
                   category="Material payable", count="", invoice_number="p", remarks="")
        self.assertIn("Invoice Number p is already used", self.errors("/purchase-orders/new/", buy))
        self.assertEqual(self.client.post("/purchase-orders/new/", dict(buy, item="Other")).status_code, 200)     # item not in the list
        from purchase.models import Item
        Item.objects.create(name="Other")
        self.client.post("/purchase-orders/new/", dict(buy, item="Other"))      # another item of the same bill
        self.assertEqual(PurchaseOrder.objects.count(), 2)

    def test_packing_below_zero_is_an_alert(self):
        from stock_transfer.models import Transfer
        from core.models import Unit
        u2 = Unit.objects.create(code="U2", name="Unit 2")
        Transfer.objects.create(date=date(2026, 12, 12), from_unit=self.unit, to_unit=u2, category_id="Packaging material stock",
                                packaging_material="Sack", quantity=2)
        self.assertContains(self.client.get("/alerts/"), "Unit 1, sack: -2.")

    def test_the_bell_counts_alerts_not_seen_yet(self):
        from core.models import AuditLog
        from core.querycache import _writes
        url, big = "/alerts/menu/", dict(self.sale, override_reason="x")
        bell = lambda: self.client.get(url).context["unseen"]
        self.client.post("/sales-record/new/", dict(big, kgs="99999", invoice="big"))
        page = self.client.get(url)
        self.assertEqual(page.context["unseen"], len(page.context["alerts"]))
        self.assertGreater(bell(), 0)
        logs, writes = AuditLog.objects.count(), dict(_writes)
        with self.settings(REPORT_CACHE_SECONDS=300):
            self.assertEqual(self.client.post(url, {"keys": page.context["keys"]}).status_code, 204)
        self.assertEqual((AuditLog.objects.count(), dict(_writes)), (logs, writes))       # the kept figures of the pages stay
        self.assertEqual(bell(), 0)
        self.assertEqual(len(self.client.get(url).context["alerts"]), len(page.context["alerts"]))      # still in the list
        self.client.post("/sales-record/new/", dict(big, kgs="5", invoice="more"))
        self.assertEqual(bell(), 0)         # the same stock, only more below zero
        kept = list(SalesRecord.objects.values())
        SalesRecord.objects.all().delete()
        self.assertEqual(bell(), 0)
        SalesRecord.objects.bulk_create(SalesRecord(**row) for row in kept)
        self.assertGreater(bell(), 0)       # corrected, and wrong again: new

    def test_kept_figures_change_with_the_entries(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)
        kgs = lambda: self.client.get("/inventory/").context["rows"][0][1]["yarn"][0][1]
        with self.settings(REPORT_CACHE_SECONDS=300):
            for url in ("/", "/alerts/menu/", "/inventory/"):
                self.client.get(url)
            for url, most in (("/", 8), ("/alerts/menu/", 6), ("/inventory/", 9)):       # the second time
                with CaptureQueriesContext(connection) as ran:
                    self.assertEqual(self.client.get(url).status_code, 200)
                self.assertLessEqual(len(ran), most, url)
            before = kgs()
            self.client.post("/sales-record/new/", dict(self.sale, kgs="100"))
            self.assertEqual(kgs(), before - 100)
            self.client.post("/sales-record/new/", dict(self.sale, kgs="99999", invoice="big", override_reason="x"))
            self.assertContains(self.client.get("/alerts/menu/"), "Stock below zero")
            SalesRecord.objects.all().delete()
            self.assertEqual(kgs(), before)
            self.assertNotContains(self.client.get("/alerts/menu/"), "Stock below zero")

    def test_sign_in_page_reads_the_dashboard_ahead(self):
        from unittest import mock
        from django.core.cache import cache
        from core import warm
        cache.clear()
        self.addCleanup(cache.clear)
        user = User.objects.create_superuser("signer", "", "x")
        UserProfile.objects.create(user=user, role=roles.ADMIN)
        visitor = Client()
        with mock.patch("core.warm.threading.Thread") as thread, mock.patch("core.warm._last", -warm.EVERY):
            self.assertEqual(visitor.get("/accounts/login/").status_code, 200)
            thread.assert_not_called()          # rows are not kept: nothing to read ahead
            with self.settings(REPORT_CACHE_SECONDS=300):
                visitor.get("/accounts/login/"), visitor.get("/accounts/login/")
                self.assertEqual(thread.call_count, 1)
        with self.settings(REPORT_CACHE_SECONDS=300):
            warm.warm_dashboard()
            self.assertRedirects(visitor.post("/accounts/login/", {"username": "signer", "password": "x"}), "/", fetch_redirect_response=False)
            with CaptureQueriesContext(connection) as ran:
                self.assertEqual(visitor.get("/").status_code, 200)
            self.assertLessEqual(len(ran), 12)

    def test_pages_use_kept_rows_until_they_change(self):
        from unittest import mock
        from django.core.cache import cache
        from purchase.models import Item
        cache.clear()
        self.addCleanup(cache.clear)
        with self.settings(REPORT_CACHE_SECONDS=300):
            self.client.post("/sales-record/new/", self.sale)
            self.client.get("/")        # shows the "saved" message
            for url in ("/sales-record/", "/sales-record/new/", "/purchase-orders/", "/transfers/new/"):
                first = self.client.get(url)
                with CaptureQueriesContext(connection) as ran:
                    again = self.client.get(url)
                self.assertLessEqual(len(ran), 4, url)
                same = [re.sub(r'csrfmiddlewaretoken" value="[^"]*', "", r.content.decode()) for r in (first, again)]
                self.assertEqual(*same)
            sale = SalesRecord.objects.get()
            # changed without an AuditLog row by this server (a rename does this): seen, because the server notes its own writes
            with mock.patch("sales.views.stock.saved", lambda *a: SalesRecord.objects.filter(pk=sale.pk).update(name="Renamed Party")):
                self.client.post("/sales-record/new/", dict(self.sale, invoice="second"))
            self.assertContains(self.client.get("/sales-record/"), "Renamed Party")
            # changed from another computer: seen through its AuditLog row
            sale.refresh_from_db()
            sale.name = "Other Computer"
            sale.save()
            self.assertContains(self.client.get("/sales-record/"), "Other Computer")
            sale.delete()
            self.assertNotContains(self.client.get("/sales-record/"), "Other Computer")
            Item.objects.create(name="Brand new item")
            self.assertContains(self.client.get("/purchase-orders/new/"), "Brand new item")

    def test_a_failed_save_saves_nothing(self):
        from unittest import mock
        self.client.raise_request_exception = False
        with mock.patch("sales.views.stock.saved", side_effect=RuntimeError("stop")):
            self.assertEqual(self.client.post("/sales-record/new/", self.sale).status_code, 500)
        self.assertFalse(SalesRecord.objects.exists())

    def test_processing_kgs_move_from_bales_to_process(self):
        from spinning.models import ProductionEntry
        entry = dict(date="2026-12-15", unit="U1", count="50s", processing_kgs="300", spinning_kgs="0", autoconer_kgs="0", bags="0", remarks="")
        # the process stock only adds up the Processing Kgs: the Spinning Kgs (setUp has 111) do not lower it
        page = lambda q="": self.client.get("/inventory/" + q).context
        self.assertEqual((page()["bale_total"], page()["stages"][0][1]), (1000, 0))
        self.assertIn("Bale has 1,000 kgs and would become -1 kgs", self.errors("/production-entries/new/", dict(entry, processing_kgs="1001")))
        self.assertEqual(self.client.post("/production-entries/new/", entry).status_code, 302)
        self.assertEqual((page()["bale_total"], page()["stages"][0][1]), (700, 300))
        self.assertEqual((page("?as_of=2026-12-14")["bale_total"], page("?as_of=2026-12-14")["stages"][0][1]), (1000, 0))
        self.assertEqual(self.client.get("/").context["stock"][0][2], 700)
        self.assertContains(self.client.get("/inventory/"), "Used in production -300")
        self.client.post("/production-entries/new/", dict(entry, processing_kgs="", spinning_kgs="90", autoconer_kgs="80"))
        self.assertEqual(page()["stages"], [("Process stock", 300), ("Autoconer stock", 0)])
        self.assertEqual(self.stock()[0], [("50s", 3780, 50)])         # the Autoconer Kgs are single yarn
        made = ProductionEntry.objects.get(spinning_kgs=90)        # changed on its page, as a user does
        self.client.post(f"/production-entries/{made.pk}/edit/",
                         dict(entry, processing_kgs="", spinning_kgs="4000", autoconer_kgs="10", change_reason="x"))
        self.assertEqual(page()["stages"], [("Process stock", 300), ("Autoconer stock", (111 + 4000) - 300 - (3700 + 10))])
        ProductionEntry.objects.get(spinning_kgs=4000).delete()
        made = ProductionEntry.objects.get(processing_kgs=300)
        self.client.post(f"/production-entries/{made.pk}/edit/", dict(entry, processing_kgs="250", change_reason="x"))
        self.assertEqual((page()["bale_total"], page()["stages"][0][1]), (750, 250))
        self.client.post(f"/production-entries/{made.pk}/delete/", {"change_reason": "x"})
        self.assertEqual((page()["bale_total"], page()["stages"][0][1]), (1000, 0))
        for kind in ("xlsx", "pdf", "csv"):
            self.assertEqual(self.client.get("/inventory/?export=" + kind).status_code, 200)

    def test_one_sales_graph_for_all_units(self):
        from core.models import Unit
        Unit.objects.create(code="U2", name="Unit 2")
        User.objects.get(username="admin").profile.units.set(Unit.objects.all())
        self.client.post("/sales-record/new/", self.sale)
        self.client.post("/sales-record/new/", dict(self.sale, invoice="T-2", unit="U2", kgs="60", override_reason="x"))
        page = self.client.get("/sales-record/?date_from=2026-12-14&date_to=2026-12-16")
        self.assertContains(page, 'id="salesChart"', count=1)
        got = lambda page: [(u["no"], u["slot"], [p[1] for p in u["points"]]) for u in page.context["charts"]["units"]]
        self.assertEqual(got(page), [("1", 0, [None, 40, None]), ("2", 1, [None, 60, None])])
        self.assertEqual(got(self.client.get("/sales-record/?unit=U2&date_from=2026-12-15&date_to=2026-12-15")), [("2", 1, [60])])    # keeps its colour
        self.assertNotContains(self.client.get("/sales-record/?date_to=2020-01-01"), 'id="salesChart"')
