from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views_admin, views_client

router = DefaultRouter()
router.register("rule-groups", views_admin.RuleGroupViewSet, basename="rule-group")
router.register("rules", views_admin.RuleViewSet, basename="rule")
router.register("skills", views_admin.SkillViewSet, basename="skill")
router.register("connectors", views_admin.ConnectorViewSet, basename="connector")
router.register("developers", views_admin.DeveloperViewSet, basename="developer")
router.register("events", views_admin.EventViewSet, basename="event")

urlpatterns = [
    # Developer machines
    path("client/enroll", views_client.EnrollView.as_view()),
    path("client/config", views_client.ConfigView.as_view()),
    path("client/events", views_client.EventsView.as_view()),
    # Dashboard
    path("admin/overview/", views_admin.OverviewView.as_view()),
    path("admin/status/", views_admin.StatusView.as_view()),
    path("admin/onboarding/", views_admin.OnboardingView.as_view()),
    path("admin/demo/", views_admin.DemoView.as_view()),
    path("admin/organisation/", views_admin.OrganisationView.as_view()),
    path("admin/templates/", views_admin.TemplatesView.as_view()),
    path("admin/", include(router.urls)),
]
