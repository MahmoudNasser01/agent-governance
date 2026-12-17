"""Endpoints the dashboard calls. All require the admin token."""
import base64
import json
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .auth import AdminTokenAuthentication, IsAdmin
from .client_download import client_archive, client_version
from .models import Connector, Developer, Device, Event, Organisation, Rule, RuleGroup, Skill
from .rule_templates import (
    TEMPLATES,
    TEMPLATES_BY_KEY,
    install_template,
    pilot_summary,
    use_all_starter_rules,
    use_pilot_set,
)
from .serializers import (
    ConnectorSerializer,
    DeveloperSerializer,
    EventSerializer,
    OrganisationSerializer,
    RuleGroupDetailSerializer,
    RuleGroupSerializer,
    RuleSerializer,
    SkillSerializer,
)


class AdminMixin:
    authentication_classes = [AdminTokenAuthentication]
    permission_classes = [IsAdmin]


class RuleGroupViewSet(AdminMixin, viewsets.ModelViewSet):
    def get_queryset(self):
        queryset = RuleGroup.objects.annotate(
            rule_count=Count("rules", distinct=True),
            enabled_rule_count=Count("rules", filter=Q(rules__enabled=True), distinct=True),
        )
        if self.action == "retrieve":
            queryset = queryset.prefetch_related("rules")
        query = self.request.query_params.get("q", "").strip()
        if query and self.action == "list":
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(description__icontains=query)
                | Q(rules__pattern__icontains=query)
                | Q(rules__note__icontains=query)
            ).distinct()
        return queryset

    def get_serializer_class(self):
        return RuleGroupDetailSerializer if self.action == "retrieve" else RuleGroupSerializer

    def list(self, request, *args, **kwargs):
        groups = list(self.get_queryset())
        # Tag filtering is done in Python: JSON containment is not portable to SQLite.
        tech = request.query_params.get("tech", "").strip().lower()
        every_tag = sorted({tag for g in RuleGroup.objects.only("tech_stack") for tag in g.tech_stack})
        if tech:
            groups = [g for g in groups if tech in g.tech_stack]
        return Response(
            {
                "groups": RuleGroupSerializer(groups, many=True).data,
                "total_groups": RuleGroup.objects.count(),
                "total_rules": Rule.objects.count(),
                "rules_on": Rule.objects.filter(enabled=True, group__enabled=True).count(),
                "starter_rules_off": Rule.objects.filter(from_template=True, enabled=False).count(),
                "pilot": pilot_summary(),
                "tech_stack": every_tag,
            }
        )

    @action(detail=False, methods=["post"], url_path="pilot-set")
    def pilot_set(self, request):
        """Switch on only the short list of starter rules meant for the start of a rollout."""
        on, off = use_pilot_set()
        return Response({"switched_on": on, "switched_off": off})

    @action(detail=False, methods=["post"], url_path="all-starter-rules")
    def all_starter_rules(self, request):
        return Response({"switched_on": use_all_starter_rules()})

    def perform_create(self, serializer):
        serializer.save(position=RuleGroup.objects.count())


class RuleViewSet(
    AdminMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Rule.objects.all()
    serializer_class = RuleSerializer


class TemplatesView(AdminMixin, APIView):
    def get(self, request):
        installed = set(RuleGroup.objects.exclude(template_key="").values_list("template_key", flat=True))
        return Response(
            [
                {
                    "key": t["key"],
                    "name": t["name"],
                    "description": t["description"],
                    "tech_stack": t["tech_stack"],
                    "rule_count": len(t["rules"]),
                    "installed": t["key"] in installed,
                }
                for t in TEMPLATES
            ]
        )

    def post(self, request):
        keys = request.data.get("keys", []) if isinstance(request.data, dict) else []
        if not isinstance(keys, list) or not keys:
            return Response({"detail": "Choose at least one template."}, status=400)
        unknown = [k for k in keys if k not in TEMPLATES_BY_KEY]
        if unknown:
            return Response({"detail": f"Unknown template: {', '.join(map(str, unknown))}"}, status=400)
        added = [g.id for g in (install_template(k) for k in keys) if g is not None]
        return Response({"added": added}, status=201)


class SkillViewSet(AdminMixin, viewsets.ModelViewSet):
    queryset = Skill.objects.all()
    serializer_class = SkillSerializer


class ConnectorViewSet(AdminMixin, viewsets.ModelViewSet):
    queryset = Connector.objects.all()
    serializer_class = ConnectorSerializer


def invite_code(org, developer, token):
    """Everything `agov setup --invite` needs, in one string a developer can paste."""
    payload = json.dumps({"s": org.public_url, "e": developer.email, "t": token}, separators=(",", ":"))
    return "agov1." + base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def fleet_summary(org):
    """Counts for the header of the Users page."""
    developers = Developer.objects.prefetch_related("devices")
    summary = {"up_to_date": 0, "outdated": 0, "not_installed": 0, "hooks_removed": 0}
    for developer in developers:
        devices = list(developer.devices.all())
        if not devices:
            summary["not_installed"] += 1
            continue
        for device in devices:
            summary[device.state(org.config_version)] += 1
    summary["developers"] = len(developers)
    summary["config_version"] = org.config_version
    summary["client_version"] = client_version()
    return summary


class DeveloperViewSet(
    AdminMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Developer.objects.prefetch_related("devices")
    serializer_class = DeveloperSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["config_version"] = Organisation.get().config_version
        return context

    def list(self, request, *args, **kwargs):
        org = Organisation.get()
        data = self.get_serializer(self.get_queryset(), many=True).data
        return Response({"summary": fleet_summary(org), "developers": data})

    def create(self, request, *args, **kwargs):
        # Inviting a real person replaces a made-up demo account with the same address.
        email = str(request.data.get("email", "")).strip().lower() if isinstance(request.data, dict) else ""
        stand_in = Developer.objects.filter(email=email, is_demo=True).first()
        if stand_in is not None:
            Event.objects.filter(developer=stand_in, is_demo=True).delete()
            stand_in.delete()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        developer = serializer.save()
        token = developer.issue_enroll_token(settings.ENROLL_TOKEN_DAYS)
        body = dict(self.get_serializer(developer).data)
        # Shown once: only the hash is stored.
        body["enroll_token"] = token
        body["invite_code"] = invite_code(Organisation.get(), developer, token)
        body["enroll_expires_at"] = developer.enroll_expires_at
        return Response(body, status=201)

    @action(detail=True, methods=["post"])
    def reinvite(self, request, pk=None):
        developer = self.get_object()
        token = developer.issue_enroll_token(settings.ENROLL_TOKEN_DAYS)
        return Response(
            {
                "email": developer.email,
                "enroll_token": token,
                "invite_code": invite_code(Organisation.get(), developer, token),
                "enroll_expires_at": developer.enroll_expires_at,
            }
        )


class OrganisationView(AdminMixin, APIView):
    def get(self, request):
        return Response(OrganisationSerializer(Organisation.get()).data)

    def patch(self, request):
        org = Organisation.get()
        serializer = OrganisationSerializer(org, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        # Enforcement, prompt capture and enabled tools are part of what clients cache.
        Organisation.bump_config()
        org.refresh_from_db()
        return Response(OrganisationSerializer(org).data)


class StatusView(AdminMixin, APIView):
    """Small facts every dashboard page needs."""

    def get(self, request):
        org = Organisation.get()
        return Response(
            {
                "organisation": org.name,
                "public_url": org.public_url,
                "demo": Developer.objects.filter(is_demo=True).exists() or Event.objects.filter(is_demo=True).exists(),
                "demo_developers": Developer.objects.filter(is_demo=True).count(),
            }
        )


class DemoView(AdminMixin, APIView):
    """Remove the made-up accounts and activity."""

    def delete(self, request):
        events, _ = Event.objects.filter(is_demo=True).delete()
        developers = Developer.objects.filter(is_demo=True).count()
        Developer.objects.filter(is_demo=True).delete()
        return Response({"developers_removed": developers, "events_removed": events})


class OnboardingView(AdminMixin, APIView):
    """Where the rollout stands, counted from real accounts only."""

    def get(self, request):
        org = Organisation.get()
        real_developers = Developer.objects.filter(is_demo=False)
        real_devices = Device.objects.filter(developer__is_demo=False)
        real_events = Event.objects.filter(is_demo=False)
        first_event = real_events.order_by("occurred_at").values_list("occurred_at", flat=True).first()
        return Response(
            {
                "organisation": org.name,
                "public_url": org.public_url,
                "enforcement": org.enforcement,
                "capture_prompts": org.capture_prompts,
                "rule_groups": RuleGroup.objects.filter(enabled=True).count(),
                "rules": Rule.objects.filter(enabled=True, group__enabled=True).count(),
                "invited": real_developers.count(),
                "accepted": real_developers.filter(status=Developer.ACCEPTED).count(),
                "machines": real_devices.count(),
                "machines_with_hooks": real_devices.filter(hooks_installed=True).count(),
                "events": real_events.count(),
                "first_event_at": first_event,
                "admins": list(
                    real_developers.filter(role=Developer.ADMIN).order_by("email").values_list("email", flat=True)
                ),
                "client_available": client_archive() is not None,
                "client_version": client_version(),
            }
        )


class EventPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


class EventViewSet(AdminMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = EventSerializer
    pagination_class = EventPagination

    def get_queryset(self):
        queryset = Event.objects.select_related("device")
        params = self.request.query_params
        if params.get("developer"):
            queryset = queryset.filter(developer_email=params["developer"].lower())
        if params.get("agent"):
            queryset = queryset.filter(agent=params["agent"])
        if params.get("decision") in (Rule.ALLOW, Rule.ASK, Rule.DENY):
            queryset = queryset.filter(decision=params["decision"])
        if params.get("kind") in (Event.PROMPT, Event.TOOL):
            queryset = queryset.filter(kind=params["kind"])
        if params.get("session"):
            queryset = queryset.filter(session_id=params["session"])
        query = params.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(target__icontains=query) | Q(rule_label__icontains=query) | Q(repo__icontains=query)
            )
        return queryset


class OverviewView(AdminMixin, APIView):
    def get(self, request):
        org = Organisation.get()
        today = timezone.now().date()
        start = today - timedelta(days=13)
        recent = Event.objects.filter(occurred_at__date__gte=start)

        by_day = {
            (start + timedelta(days=i)).isoformat(): {"allow": 0, "ask": 0, "deny": 0} for i in range(14)
        }
        rows = (
            recent.filter(kind=Event.TOOL)
            .annotate(day=TruncDate("occurred_at"))
            .values("day", "decision")
            .annotate(n=Count("id"))
        )
        for row in rows:
            day = row["day"].isoformat()
            if day in by_day:
                by_day[day][row["decision"]] = row["n"]

        top_rules = (
            recent.exclude(rule_label="")
            .exclude(decision=Rule.ALLOW)
            .values("rule_label", "decision")
            .annotate(n=Count("id"))
            .order_by("-n")[:8]
        )
        week_ago = timezone.now() - timedelta(days=7)
        return Response(
            {
                "organisation": org.name,
                "enforcement": org.enforcement,
                "fleet": fleet_summary(org),
                "rules": {"groups": RuleGroup.objects.count(), "rules": Rule.objects.count()},
                "skills": Skill.objects.count(),
                "connectors": Connector.objects.count(),
                "last_7_days": {
                    "prompts": Event.objects.filter(kind=Event.PROMPT, occurred_at__gte=week_ago).count(),
                    "tool_calls": Event.objects.filter(kind=Event.TOOL, occurred_at__gte=week_ago).count(),
                    "denied": Event.objects.filter(decision=Rule.DENY, occurred_at__gte=week_ago).count(),
                    "asked": Event.objects.filter(decision=Rule.ASK, occurred_at__gte=week_ago).count(),
                    "active_developers": Event.objects.filter(occurred_at__gte=week_ago)
                    .values("developer_email")
                    .distinct()
                    .count(),
                },
                "by_day": [{"day": day, **counts} for day, counts in by_day.items()],
                "top_rules": list(top_rules),
                "recent_stops": EventSerializer(
                    Event.objects.select_related("device").exclude(decision=Rule.ALLOW)[:8], many=True
                ).data,
                "devices_seen_today": Device.objects.filter(last_seen__date=today).count(),
            }
        )
