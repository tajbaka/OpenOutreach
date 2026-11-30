from django.apps import AppConfig


class EmailBouncesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "email_bounces"
    verbose_name = "Email Bounces"
