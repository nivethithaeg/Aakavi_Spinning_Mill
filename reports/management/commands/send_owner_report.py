"""Send the daily owner summary across all units by e-mail.
Schedule it each morning (Windows Task Scheduler / cron):
    python manage.py send_owner_report
Recipients come from Settings > owner_report_emails."""
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.utils import timezone

from core.models import Config, Unit
from reports import services


class Command(BaseCommand):
    help = "E-mail the daily owner report"

    def add_arguments(self, parser):
        parser.add_argument("--base-url", default="", help="Public URL of the ERP for links, e.g. https://erp.aakavi.in")
        parser.add_argument("--to", default="", help="Override recipients (comma separated)")

    def handle(self, *args, **o):
        to = [e.strip() for e in (o["to"] or Config.get("owner_report_emails") or "").split(",") if e.strip()]
        ids = list(Unit.objects.filter(active=True).values_list("id", flat=True))
        d = services.dashboard(ids)
        d["alerts"] = services.alerts(ids)
        d["units"] = [(u, services.dashboard([u.pk])) for u in Unit.objects.filter(pk__in=ids)]
        d["base"] = o["base_url"].rstrip("/")
        d["company"] = Config.get("company_name")
        html = render_to_string("reports/owner_email.html", d)
        subject = f"{d['company']} - daily report {timezone.localdate():%d-%m-%Y}"
        if not to:
            self.stdout.write(self.style.WARNING("No recipients configured (owner_report_emails); printing instead."))
            self.stdout.write(html)
            return
        send_mail(subject, "Please view this e-mail in HTML.", settings.DEFAULT_FROM_EMAIL, to, html_message=html)
        self.stdout.write(self.style.SUCCESS(f"Sent to {', '.join(to)}"))
