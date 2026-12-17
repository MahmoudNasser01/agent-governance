"""Data model for the agent governance service.

One organisation per deployment. Rules, skills and connectors make up the
"config" that every developer machine pulls; `Organisation.config_version`
goes up by one whenever any of them changes, so a client can tell cheaply
whether its copy is current.
"""
import hashlib
import secrets
from datetime import timedelta

from django.db import models
from django.utils import timezone


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


class Organisation(models.Model):
    ENFORCE = "enforce"
    DEVELOPER_CHOICE = "developer_choice"
    MONITOR = "monitor"
    ENFORCEMENT_CHOICES = [
        (ENFORCE, "Enforce rules on every machine"),
        (DEVELOPER_CHOICE, "Let developers choose"),
        (MONITOR, "Monitor only"),
    ]
    KNOWN_TOOLS = ["claude-code", "codex", "cursor"]

    name = models.CharField(max_length=120, default="My organisation")
    enabled_tools = models.JSONField(default=list)
    enforcement = models.CharField(max_length=20, choices=ENFORCEMENT_CHOICES, default=MONITOR)
    # Prompt text stays on the machine unless this is switched on.
    capture_prompts = models.BooleanField(default=False)
    config_version = models.PositiveIntegerField(default=1)
    # The address developer machines use to reach this server.
    public_url = models.CharField(max_length=200, default="http://127.0.0.1:8000")
    # Starter templates this install has been offered, so a deleted group is not re-added.
    seen_templates = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.name

    @classmethod
    def get(cls):
        org = cls.objects.order_by("pk").first()
        if org is None:
            org = cls.objects.create(enabled_tools=["claude-code"])
        return org

    @classmethod
    def bump_config(cls):
        org = cls.get()
        cls.objects.filter(pk=org.pk).update(config_version=models.F("config_version") + 1)


class Developer(models.Model):
    ADMIN = "admin"
    DEVELOPER = "developer"
    INVITED = "invited"
    ACCEPTED = "accepted"

    email = models.EmailField(unique=True)
    name = models.CharField(max_length=120, blank=True)
    role = models.CharField(max_length=12, choices=[(ADMIN, "Admin"), (DEVELOPER, "Developer")], default=DEVELOPER)
    status = models.CharField(max_length=12, choices=[(INVITED, "Invited"), (ACCEPTED, "Accepted")], default=INVITED)
    invited_at = models.DateTimeField(default=timezone.now)
    enroll_token_hash = models.CharField(max_length=64, blank=True)
    enroll_expires_at = models.DateTimeField(null=True, blank=True)
    # Made-up account created by seed_demo. Never a real enrolment.
    is_demo = models.BooleanField(default=False)

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.email

    def issue_enroll_token(self, days: int) -> str:
        """Create a fresh enrolment token. Only its hash is stored."""
        token = new_token()
        self.enroll_token_hash = hash_token(token)
        self.enroll_expires_at = timezone.now() + timedelta(days=days)
        self.save(update_fields=["enroll_token_hash", "enroll_expires_at"])
        return token

    def enroll_token_valid(self, token: str) -> bool:
        if not self.enroll_token_hash or not self.enroll_expires_at:
            return False
        if timezone.now() > self.enroll_expires_at:
            return False
        return secrets.compare_digest(self.enroll_token_hash, hash_token(token))


class Device(models.Model):
    developer = models.ForeignKey(Developer, on_delete=models.CASCADE, related_name="devices")
    device_id = models.CharField(max_length=64, unique=True)
    hostname = models.CharField(max_length=255, blank=True)
    platform = models.CharField(max_length=64, blank=True)
    client_version = models.CharField(max_length=32, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    # What the machine last reported about itself.
    config_version = models.PositiveIntegerField(default=0)
    mode = models.CharField(max_length=12, default=Organisation.MONITOR)
    hooks_installed = models.BooleanField(default=False)
    agents = models.JSONField(default=list)
    last_seen = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.hostname or self.device_id} ({self.developer.email})"

    def state(self, current_version: int) -> str:
        if not self.hooks_installed:
            return "hooks_removed"
        if self.config_version == current_version:
            return "up_to_date"
        return "outdated"


class RuleGroup(models.Model):
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    tech_stack = models.JSONField(default=list, blank=True)
    enabled = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)
    # Set when the group was added from a built-in template.
    template_key = models.CharField(max_length=64, blank=True)
    template_version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return self.name


class Rule(models.Model):
    SHELL = "Shell"
    FILE_READ = "FileRead"
    FILE_WRITE = "FileWrite"
    MCP = "MCP"
    WEB_FETCH = "WebFetch"
    TOOL_CHOICES = [(t, t) for t in (SHELL, FILE_READ, FILE_WRITE, MCP, WEB_FETCH)]

    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"
    DECISION_CHOICES = [(d, d) for d in (ALLOW, ASK, DENY)]

    group = models.ForeignKey(RuleGroup, on_delete=models.CASCADE, related_name="rules")
    tool = models.CharField(max_length=12, choices=TOOL_CHOICES)
    pattern = models.CharField(max_length=500)
    decision = models.CharField(max_length=6, choices=DECISION_CHOICES, default=DENY)
    note = models.CharField(max_length=300, blank=True)
    enabled = models.BooleanField(default=True)
    # True for rules that came with a starter template; these are replaced when the template is updated.
    from_template = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.decision} {self.tool}({self.pattern})"

    @property
    def label(self) -> str:
        return f"{self.tool}({self.pattern})"


class Skill(models.Model):
    name = models.SlugField(max_length=64, unique=True)
    description = models.CharField(max_length=1024, blank=True)
    content = models.TextField(help_text="The skill's SKILL.md file.")
    # Supporting text files that SKILL.md refers to: {"reference.md": "...", ...}
    files = models.JSONField(default=dict, blank=True)
    source_url = models.URLField(blank=True)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Connector(models.Model):
    """A remote MCP server that every developer's agent should connect to."""

    name = models.SlugField(max_length=64, unique=True)
    url = models.URLField()
    transport = models.CharField(max_length=8, choices=[("http", "HTTP"), ("sse", "SSE")], default="http")
    description = models.CharField(max_length=300, blank=True)
    # Shown in the dashboard only. Empty means: use the icon of the server's own website.
    icon_url = models.URLField(blank=True)
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Event(models.Model):
    PROMPT = "prompt"
    TOOL = "tool"

    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, related_name="events")
    developer = models.ForeignKey(Developer, on_delete=models.SET_NULL, null=True, related_name="events")
    # Kept as text so history survives a developer being removed.
    developer_email = models.EmailField()
    agent = models.CharField(max_length=24)
    session_id = models.CharField(max_length=128, blank=True)
    kind = models.CharField(max_length=8, choices=[(PROMPT, "Prompt"), (TOOL, "Tool call")])
    tool = models.CharField(max_length=24, blank=True)
    target = models.CharField(max_length=500, blank=True)
    decision = models.CharField(max_length=6, choices=Rule.DECISION_CHOICES, default=Rule.ALLOW)
    # False when the machine was in monitor mode: the decision was recorded, not applied.
    enforced = models.BooleanField(default=False)
    rule = models.ForeignKey(Rule, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    rule_label = models.CharField(max_length=540, blank=True)
    repo = models.CharField(max_length=200, blank=True)
    branch = models.CharField(max_length=200, blank=True)
    prompt_chars = models.PositiveIntegerField(default=0)
    prompt_text = models.TextField(blank=True)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    is_demo = models.BooleanField(default=False)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [
            models.Index(fields=["-occurred_at"]),
            models.Index(fields=["developer_email", "-occurred_at"]),
            models.Index(fields=["decision", "-occurred_at"]),
        ]

    def __str__(self):
        return f"{self.occurred_at:%Y-%m-%d %H:%M} {self.developer_email} {self.kind} {self.decision}"
