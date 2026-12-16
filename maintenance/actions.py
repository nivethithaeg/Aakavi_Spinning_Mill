from django.urls import reverse


def set_creator(request, obj):
    obj.created_by = request.user


def pm_links(obj, user):
    return [("Record PM done", reverse("rec_create", args=["pmrecord"]) + f"?schedule={obj.pk}")]
