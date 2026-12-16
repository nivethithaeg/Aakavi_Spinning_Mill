from django.apps import AppConfig


class ExpensesConfig(AppConfig):
    name = "expenses"

    def ready(self):
        from . import settlement  # noqa: F401  (connects its signal)
