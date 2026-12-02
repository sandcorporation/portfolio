from django.apps import AppConfig


class OauthConfig(AppConfig):
    name = "oauth"

    def ready(self) -> None:
        from sandcorp_kit.auth.tokens import register_check

        from oauth.kit_checks import owner_only_check

        register_check(owner_only_check)
