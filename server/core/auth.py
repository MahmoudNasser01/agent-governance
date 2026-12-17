"""Two kinds of caller: the dashboard (one admin token) and developer machines
(one token per device, issued at enrolment)."""
import hmac

from django.conf import settings
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission

from .models import Device, hash_token


def bearer_token(request):
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


class AdminPrincipal:
    is_authenticated = True
    is_admin_principal = True


class AdminTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        token = bearer_token(request)
        expected = settings.ADMIN_API_TOKEN
        if not token or not expected:
            return None
        if hmac.compare_digest(token.encode(), expected.encode()):
            return (AdminPrincipal(), "admin")
        return None

    def authenticate_header(self, request):
        return "Bearer"


class DevicePrincipal:
    is_authenticated = True

    def __init__(self, device):
        self.device = device


class DeviceTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        token = bearer_token(request)
        if not token:
            return None
        device = Device.objects.select_related("developer").filter(token_hash=hash_token(token)).first()
        if device is None:
            return None
        return (DevicePrincipal(device), device)

    def authenticate_header(self, request):
        return "Bearer"


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(getattr(request.user, "is_admin_principal", False))


class IsDevice(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.auth, Device)
