from django.apps import AppConfig


class ECamsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "E_CAMS"

    def ready(self):
        # Register signal handlers (UserProfile auto-creation, notifications).
        import E_CAMS.signals  # noqa: F401