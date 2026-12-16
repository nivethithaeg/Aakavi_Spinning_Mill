import datetime
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from core.models import Department, Unit
from masters.models import LeaveType, Shift


class Employee(models.Model):
    """Group-wide employee master. Employees are never deleted: they are
    created through a joining workflow and relieved through an exit workflow."""

    STATUS_CHOICES = [("JOINING", "Joining - pending approval"), ("ACTIVE", "Active"),
                      ("INACTIVE", "Inactive / relieved")]
    TYPE_CHOICES = [("PERMANENT", "Permanent"), ("CONTRACT", "Contract"), ("TRAINEE", "Trainee / apprentice"),
                    ("DAILY", "Daily wage"), ("STAFF", "Staff")]
    WAGE_BASIS_CHOICES = [("MONTHLY", "Monthly salary"), ("DAILY", "Daily wage"), ("PIECE", "Piece rate")]

    code = models.CharField("Employee code", max_length=20, unique=True)
    name = models.CharField(max_length=120)
    father_name = models.CharField(max_length=120, blank=True)
    gender = models.CharField(max_length=10, choices=[("M", "Male"), ("F", "Female"), ("O", "Other")], blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    joining_date = models.DateField()
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="employees")
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    designation = models.CharField(max_length=80)
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.PROTECT)
    employment_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="PERMANENT")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="JOINING", editable=False, db_index=True)
    device_id = models.CharField("Attendance device ID", max_length=30, blank=True, db_index=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    emergency_contact = models.CharField(max_length=120, blank=True)
    # salary inputs (visible only with payroll permission)
    wage_basis = models.CharField(max_length=10, choices=WAGE_BASIS_CHOICES, default="MONTHLY")
    basic = models.DecimalField("Basic (monthly)", max_digits=10, decimal_places=2, default=0)
    da = models.DecimalField("DA", max_digits=10, decimal_places=2, default=0)
    hra = models.DecimalField("HRA", max_digits=10, decimal_places=2, default=0)
    other_allowance = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    ot_rate_per_hour = models.DecimalField("OT rate / hour", max_digits=8, decimal_places=2, default=0)
    bank_name = models.CharField(max_length=80, blank=True)
    bank_account = models.CharField(max_length=30, blank=True)
    ifsc = models.CharField("IFSC", max_length=15, blank=True)
    pf_no = models.CharField("PF / UAN", max_length=30, blank=True)
    esi_no = models.CharField("ESI no.", max_length=30, blank=True)
    # exit
    last_working_day = models.DateField(null=True, blank=True, editable=False)
    exit_reason = models.CharField(max_length=200, blank=True, editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True)

    SALARY_FIELDS = ["wage_basis", "basic", "da", "hra", "other_allowance", "daily_rate", "ot_rate_per_hour",
                     "bank_name", "bank_account", "ifsc", "pf_no", "esi_no"]

    class Meta:
        ordering = ["unit", "code"]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def delete(self, *args, **kwargs):
        raise ValidationError("Employees cannot be deleted. Use the exit workflow.")

    @property
    def monthly_gross(self):
        if self.wage_basis == "MONTHLY":
            return self.basic + self.da + self.hra + self.other_allowance
        return self.daily_rate * 26

    def can_attend(self, d):
        if d < self.joining_date:
            return False
        if self.last_working_day and d > self.last_working_day:
            return False
        return self.status in ("ACTIVE", "INACTIVE")


class EmployeeExit(models.Model):
    TYPE_CHOICES = [("RESIGNATION", "Resignation"), ("TERMINATION", "Termination"), ("RETIREMENT", "Retirement"),
                    ("ABSCONDING", "Absconding"), ("CONTRACT_END", "Contract end"), ("DEATH", "Death")]
    STATUS_CHOICES = [("PENDING", "Pending approval"), ("APPROVED", "Approved"), ("REJECTED", "Rejected")]
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="exits",
                                 limit_choices_to={"status": "ACTIVE"})
    exit_type = models.CharField(max_length=15, choices=TYPE_CHOICES)
    notice_date = models.DateField(default=timezone.localdate)
    last_working_day = models.DateField()
    reason = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="PENDING", editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+", editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-notice_date"]

    def __str__(self):
        return f"Exit {self.employee} ({self.get_status_display()})"

    def clean(self):
        if self.employee_id and self.last_working_day and self.last_working_day < self.employee.joining_date:
            raise ValidationError({"last_working_day": "Before joining date."})


class Attendance(models.Model):
    STATUS_CHOICES = [("P", "Present"), ("A", "Absent"), ("HD", "Half day"), ("WO", "Weekly off"),
                      ("L", "Leave"), ("H", "Holiday"), ("OD", "On duty")]
    SOURCE_CHOICES = [("MANUAL", "Manual"), ("BIOMETRIC", "Biometric import")]

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="attendance")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, editable=False)
    date = models.DateField(db_index=True)
    status = models.CharField(max_length=2, choices=STATUS_CHOICES, default="P")
    shift = models.ForeignKey(Shift, null=True, blank=True, on_delete=models.PROTECT)
    in_time = models.TimeField(null=True, blank=True)
    out_time = models.TimeField(null=True, blank=True)
    late_minutes = models.PositiveIntegerField(default=0)
    early_exit_minutes = models.PositiveIntegerField(default=0)
    ot_hours = models.DecimalField("OT hours", max_digits=5, decimal_places=2, default=0)
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="MANUAL")
    approved = models.BooleanField(default=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    is_correction = models.BooleanField(default=False, help_text="Authorised correction (e.g. after exit date)")
    remarks = models.CharField(max_length=150, blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    modified_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("employee", "date")]
        ordering = ["-date", "employee__code"]

    def __str__(self):
        return f"{self.employee.code} {self.date} {self.status}"

    @property
    def missing_punch(self):
        return self.status in ("P", "HD") and bool(self.in_time) != bool(self.out_time)

    def clean(self):
        if self.employee_id and self.date and not self.employee.can_attend(self.date) and not self.is_correction:
            raise ValidationError(f"{self.employee} is not employed on {self.date} (joining/exit date). "
                                  "Only an authorised correction can record attendance.")

    def save(self, *args, **kwargs):
        self.unit_id = self.employee.unit_id
        super().save(*args, **kwargs)

    def compute_from_punches(self, grace_minutes=10):
        """Derive late / early / OT from in/out punches and the shift."""
        shift = self.shift or self.employee.shift
        if not (self.in_time and self.out_time):
            return
        d = self.date
        tin = datetime.datetime.combine(d, self.in_time)
        tout = datetime.datetime.combine(d, self.out_time)
        if tout <= tin:
            tout += datetime.timedelta(days=1)
        worked_h = Decimal((tout - tin).total_seconds() / 3600).quantize(Decimal("0.01"))
        if shift:
            s_start = datetime.datetime.combine(d, shift.start_time)
            s_end = datetime.datetime.combine(d, shift.end_time)
            if s_end <= s_start:
                s_end += datetime.timedelta(days=1)
            if tin < s_start - datetime.timedelta(hours=6):   # night shift punched after midnight etc.
                pass
            late = int((tin - s_start).total_seconds() // 60)
            self.late_minutes = late if late > grace_minutes else 0
            early = int((s_end - tout).total_seconds() // 60)
            self.early_exit_minutes = early if early > 0 else 0
            ot = worked_h - shift.hours
            self.ot_hours = ot.quantize(Decimal("0.5")) if ot >= Decimal("0.5") else Decimal("0")
            if worked_h < shift.hours / 2:
                self.status = "A"
            elif worked_h < shift.hours - 2:
                self.status = "HD"
            else:
                self.status = "P"


class LeaveApplication(models.Model):
    STATUS_CHOICES = [("PENDING", "Pending"), ("APPROVED", "Approved"), ("REJECTED", "Rejected"), ("CANCELLED", "Cancelled")]
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="leaves", limit_choices_to={"status": "ACTIVE"})
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT)
    from_date = models.DateField()
    to_date = models.DateField()
    half_day = models.BooleanField(default=False)
    reason = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="PENDING", editable=False)
    applied_on = models.DateField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+", editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", editable=False)

    class Meta:
        ordering = ["-from_date"]

    def __str__(self):
        return f"{self.employee.code} {self.leave_type.code} {self.from_date}..{self.to_date}"

    @property
    def days(self):
        if self.half_day:
            return Decimal("0.5")
        return Decimal((self.to_date - self.from_date).days + 1)

    def clean(self):
        if self.from_date and self.to_date and self.to_date < self.from_date:
            raise ValidationError({"to_date": "End date before start date."})
        if self.employee_id and self.leave_type_id and self.from_date and self.leave_type.annual_quota:
            bal = leave_balance(self.employee, self.leave_type, self.from_date.year, exclude=self.pk)
            if self.days > bal:
                raise ValidationError(f"Insufficient {self.leave_type} balance ({bal} days available).")


def leave_balance(employee, leave_type, year, exclude=None):
    qs = LeaveApplication.objects.filter(employee=employee, leave_type=leave_type, status="APPROVED",
                                         from_date__year=year)
    if exclude:
        qs = qs.exclude(pk=exclude)
    used = sum((l.days for l in qs), Decimal("0"))
    return leave_type.annual_quota - used
