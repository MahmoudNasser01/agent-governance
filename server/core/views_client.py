"""Endpoints the hook client on a developer machine calls."""
from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .auth import DeviceTokenAuthentication, IsDevice
from .models import Connector, Developer, Device, Event, Organisation, Rule, Skill, hash_token, new_token
from .serializers import IncomingEventSerializer


def _clip(value, limit):
    return value if len(value) <= limit else value[: limit - 1] + "…"


class EnrollView(APIView):
    """Exchange an invite token for a per-device token."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        email = str(data.get("email", "")).strip().lower()
        token = str(data.get("enroll_token", ""))
        device_id = str(data.get("device_id", "")).strip()
        if not email or not token or not device_id:
            return Response({"detail": "email, enroll_token and device_id are required."}, status=400)

        developer = Developer.objects.filter(email=email).first()
        # Same answer for an unknown email and a wrong token.
        if developer is None or not developer.enroll_token_valid(token):
            return Response({"detail": "This invite is not valid or has expired."}, status=403)

        device_token = new_token()
        Device.objects.update_or_create(
            device_id=device_id[:64],
            defaults={
                "developer": developer,
                "hostname": str(data.get("hostname", ""))[:255],
                "platform": str(data.get("platform", ""))[:64],
                "client_version": str(data.get("client_version", ""))[:32],
                "token_hash": hash_token(device_token),
                "last_seen": timezone.now(),
            },
        )
        # An invite works once: it may have been pasted into a terminal and saved in shell history.
        developer.status = Developer.ACCEPTED
        developer.enroll_token_hash = ""
        developer.enroll_expires_at = None
        developer.save(update_fields=["status", "enroll_token_hash", "enroll_expires_at"])

        org = Organisation.get()
        return Response({"device_token": device_token, "organisation": org.name, "email": developer.email})


def build_config(org):
    rules = (
        Rule.objects.filter(enabled=True, group__enabled=True)
        .select_related("group")
        .order_by("group__position", "id")
    )
    return {
        "version": org.config_version,
        "organisation": org.name,
        "enforcement": org.enforcement,
        "capture_prompts": org.capture_prompts,
        "enabled_tools": org.enabled_tools,
        "rules": [
            {
                "id": r.id,
                "group": r.group.name,
                "tool": r.tool,
                "pattern": r.pattern,
                "decision": r.decision,
                "note": r.note,
            }
            for r in rules
        ],
        "skills": [
            {"name": s.name, "description": s.description, "content": s.content, "files": s.files}
            for s in Skill.objects.filter(enabled=True)
        ],
        "connectors": [
            {"name": c.name, "url": c.url, "transport": c.transport}
            for c in Connector.objects.filter(enabled=True)
        ],
    }


class ConfigView(APIView):
    """The rules, skills and connectors a machine should hold."""

    authentication_classes = [DeviceTokenAuthentication]
    permission_classes = [IsDevice]

    def get(self, request):
        org = Organisation.get()
        if request.query_params.get("version") == str(org.config_version):
            return Response(status=status.HTTP_304_NOT_MODIFIED)
        return Response(build_config(org))


class EventsView(APIView):
    """Receive a batch of queued events plus the machine's current status."""

    authentication_classes = [DeviceTokenAuthentication]
    permission_classes = [IsDevice]

    def post(self, request):
        device = request.auth
        data = request.data if isinstance(request.data, dict) else {}
        raw_events = data.get("events", [])
        if not isinstance(raw_events, list):
            return Response({"detail": "events must be a list."}, status=400)
        if len(raw_events) > settings.MAX_EVENTS_PER_BATCH:
            return Response(
                {"detail": f"Send at most {settings.MAX_EVENTS_PER_BATCH} events per request."}, status=413
            )

        serializer = IncomingEventSerializer(data=raw_events, many=True)
        serializer.is_valid(raise_exception=True)

        known_rules = set(
            Rule.objects.filter(
                id__in=[e["rule_id"] for e in serializer.validated_data if e["rule_id"]]
            ).values_list("id", flat=True)
        )
        org = Organisation.get()
        events = []
        for item in serializer.validated_data:
            rule_id = item["rule_id"] if item["rule_id"] in known_rules else None
            events.append(
                Event(
                    device=device,
                    developer=device.developer,
                    developer_email=device.developer.email,
                    agent=item["agent"],
                    session_id=item["session_id"],
                    kind=item["kind"],
                    tool=item["tool"],
                    target=_clip(item["target"], 500),
                    decision=item["decision"],
                    enforced=item["enforced"],
                    rule_id=rule_id,
                    rule_label=_clip(item["rule_label"], 540),
                    repo=_clip(item["repo"], 200),
                    branch=_clip(item["branch"], 200),
                    prompt_chars=item["prompt_chars"],
                    # Never keep prompt text the organisation has not opted in to.
                    prompt_text=item["prompt_text"] if org.capture_prompts else "",
                    occurred_at=item["occurred_at"],
                )
            )
        Event.objects.bulk_create(events)

        report = data.get("status") if isinstance(data.get("status"), dict) else {}
        device.last_seen = timezone.now()
        if "config_version" in report:
            try:
                device.config_version = max(0, int(report["config_version"]))
            except (TypeError, ValueError):
                pass
        if report.get("mode") in (Organisation.ENFORCE, Organisation.MONITOR):
            device.mode = report["mode"]
        if "hooks_installed" in report:
            device.hooks_installed = bool(report["hooks_installed"])
        if isinstance(report.get("agents"), list):
            device.agents = [str(a)[:24] for a in report["agents"][:8]]
        if report.get("client_version"):
            device.client_version = str(report["client_version"])[:32]
        device.save()

        return Response({"accepted": len(events), "config_version": org.config_version})
