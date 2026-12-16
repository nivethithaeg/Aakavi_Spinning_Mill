import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse

from core.models import audit


def set_creator(request, obj):
    obj.created_by = request.user


def set_entered_by(request, obj):
    obj.entered_by = request.user


def employee_links(obj, user):
    out = [("Attendance history", reverse("rec_list", args=["attendance"]) + f"?q={obj.code}")]
    if obj.status == "ACTIVE":
        out.append(("Start exit workflow", reverse("rec_create", args=["exit"]) + f"?employee={obj.pk}"))
        out.append(("Apply leave", reverse("rec_create", args=["leave"]) + f"?employee={obj.pk}"))
    return out


def approve_joining(request, emp):
    emp.status = "ACTIVE"
    emp.approved_by = request.user
    emp.save()
    audit(request.user, "APPROVE_JOINING", emp)
    return f"{emp} is now active in {emp.unit} / {emp.department}."


@transaction.atomic
def approve_exit(request, ex):
    emp = ex.employee
    later = emp.attendance.filter(date__gt=ex.last_working_day, is_correction=False, status__in=["P", "HD", "OD"])
    if later.exists():
        raise ValidationError(f"{later.count()} attendance record(s) exist after the last working day. Correct them first.")
    ex.status = "APPROVED"
    ex.approved_by = request.user
    ex.save()
    emp.status = "INACTIVE"
    emp.last_working_day = ex.last_working_day
    emp.exit_reason = f"{ex.get_exit_type_display()}: {ex.reason}"
    emp.save()
    audit(request.user, "EMPLOYEE_EXIT", emp, note=emp.exit_reason)
    return f"{emp} marked inactive from {ex.last_working_day}. History retained."


def reject_exit(request, ex):
    ex.status = "REJECTED"
    ex.approved_by = request.user
    ex.save()
    return "Exit request rejected."


@transaction.atomic
def approve_leave(request, lv):
    from .models import Attendance
    lv.full_clean()
    lv.status = "APPROVED"
    lv.approved_by = request.user
    lv.save()
    d = lv.from_date
    while d <= lv.to_date:
        if lv.employee.can_attend(d):
            att, _ = Attendance.objects.get_or_create(employee=lv.employee, date=d,
                                                      defaults={"status": "L", "entered_by": request.user})
            if att.status in ("A", "L"):
                att.status = "HD" if lv.half_day else "L"
                att.remarks = f"Leave {lv.leave_type.code}"
                att.approved, att.approved_by = True, request.user
                att.save()
        d += datetime.timedelta(days=1)
    return "Leave approved and attendance marked."


def reject_leave(request, lv):
    lv.status = "REJECTED"
    lv.approved_by = request.user
    lv.save()
    return "Leave rejected."


@transaction.atomic
def cancel_leave(request, lv):
    from .models import Attendance
    if lv.status == "APPROVED":
        Attendance.objects.filter(employee=lv.employee, date__gte=lv.from_date, date__lte=lv.to_date,
                                  status="L").update(status="A", remarks="Leave cancelled")
    lv.status = "CANCELLED"
    lv.save()
    return "Leave cancelled."


def approve_attendance(request, att):
    att.approved = True
    att.approved_by = request.user
    att.save()
    return "Attendance approved."
