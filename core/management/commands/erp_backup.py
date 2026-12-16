"""Full logical backup of ERP data (JSON) into ./backups, plus restore check.

    python manage.py erp_backup                 # write backups/erp_YYYYmmdd_HHMM.json.gz
    python manage.py erp_backup --verify FILE   # confirm a backup file is readable and count records

Restore into an empty database:  python manage.py migrate && python manage.py loaddata FILE
For PostgreSQL production use pg_dump nightly as well (see README)."""
import gzip
import io
import json
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Backup ERP data to a compressed JSON file"

    def add_arguments(self, parser):
        parser.add_argument("--verify", default="")
        parser.add_argument("--keep", type=int, default=30, help="Number of backups to keep")

    def handle(self, *args, **o):
        if o["verify"]:
            with gzip.open(o["verify"], "rt", encoding="utf-8") as f:
                data = json.load(f)
            models = {}
            for row in data:
                models[row["model"]] = models.get(row["model"], 0) + 1
            for m, n in sorted(models.items()):
                self.stdout.write(f"{m}: {n}")
            self.stdout.write(self.style.SUCCESS(f"Backup readable - {len(data)} records."))
            return
        folder = Path(settings.BASE_DIR) / "backups"
        folder.mkdir(exist_ok=True)
        buf = io.StringIO()
        call_command("dumpdata", "--natural-foreign", "--exclude", "contenttypes", "--exclude", "auth.permission",
                     "--exclude", "sessions", stdout=buf)
        name = folder / f"erp_{timezone.localtime():%Y%m%d_%H%M}.json.gz"
        with gzip.open(name, "wt", encoding="utf-8") as f:
            f.write(buf.getvalue())
        files = sorted(folder.glob("erp_*.json.gz"))
        for old in files[:-o["keep"]]:
            old.unlink()
        self.stdout.write(self.style.SUCCESS(f"Backup written: {name}"))
