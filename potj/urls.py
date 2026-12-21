from django.conf import settings
from django.contrib.auth import views as auth_views
from django.urls import include, path
from kik_os.project.urls import urlpatterns as base_patterns

urlpatterns = [
    p for p in base_patterns if getattr(p, "name", None) not in {"login", "logout"}
]
if settings.OIDC_REQUIRED:
    from kik_oidc.views import logout

    urlpatterns.insert(1, path("logout/", logout, name="logout"))
    urlpatterns.insert(2, path("oidc/", include("kik_oidc.urls")))
    # Prompts made by agents through the MCP server (ADR-005).
    from prompts.api import PromptCreateView

    urlpatterns.insert(
        3, path("api/prompts/", PromptCreateView.as_view(), name="api_prompts")
    )
urlpatterns.insert(
    0,
    path(
        "login/",
        auth_views.LoginView.as_view(redirect_authenticated_user=True),
        name="login",
    ),
)
if not settings.OIDC_REQUIRED:
    urlpatterns.insert(
        1, path("logout/", auth_views.LogoutView.as_view(), name="logout")
    )
