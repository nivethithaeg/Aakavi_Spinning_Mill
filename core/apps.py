from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Core / Organisation"

    def ready(self):
        from . import signals  # noqa: F401
        from conversion.models import ConversionRecord, ConversionWastage
        from doubling.models import DoublingRecord, DoublingWastage
        from doubling.pending import connect
        connect(DoublingRecord, DoublingWastage)
        connect(ConversionRecord, ConversionWastage)
