from django.apps import AppConfig


class ContentConfig(AppConfig):
    name = "content"
    verbose_name = "공개 콘텐츠"

    def ready(self) -> None:
        # The retention policies (#91) are sandcorp-kit policies; the kit wants them registered
        # once the apps are loaded.
        from services import retention

        retention.register_policies()
