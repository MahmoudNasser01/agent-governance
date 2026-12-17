from rest_framework import serializers

from .models import Connector, Developer, Device, Event, Organisation, Rule, RuleGroup, Skill
from .skill_files import MAX_FILE_CHARS, MAX_FILES, parse_frontmatter, safe_relative_path


class RuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Rule
        fields = ["id", "group", "tool", "pattern", "decision", "note", "enabled"]

    def validate_pattern(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Enter a pattern.")
        return value


class RuleGroupSerializer(serializers.ModelSerializer):
    rule_count = serializers.IntegerField(read_only=True)
    enabled_rule_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = RuleGroup
        fields = ["id", "name", "description", "tech_stack", "enabled", "position", "template_key", "rule_count", "enabled_rule_count"]
        read_only_fields = ["template_key"]

    def validate_tech_stack(self, value):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise serializers.ValidationError("Give a list of tags.")
        return sorted({v.strip().lower() for v in value if v.strip()})


class RuleGroupDetailSerializer(RuleGroupSerializer):
    rules = RuleSerializer(many=True, read_only=True)

    class Meta(RuleGroupSerializer.Meta):
        fields = RuleGroupSerializer.Meta.fields + ["rules"]


class SkillSerializer(serializers.ModelSerializer):
    # Supporting files can be sent, but lists only show their names.
    files = serializers.DictField(
        child=serializers.CharField(allow_blank=True, trim_whitespace=False), write_only=True, required=False
    )
    file_names = serializers.SerializerMethodField()

    class Meta:
        model = Skill
        fields = ["id", "name", "description", "content", "files", "file_names", "source_url", "enabled", "updated_at"]

    def get_file_names(self, skill):
        return sorted(skill.files)

    def validate_files(self, value):
        if len(value) > MAX_FILES:
            raise serializers.ValidationError(f"A skill can hold at most {MAX_FILES} supporting files.")
        for path, text in value.items():
            if not safe_relative_path(path):
                raise serializers.ValidationError(f"{path}: use a plain relative path inside the skill folder.")
            if len(text) > MAX_FILE_CHARS:
                raise serializers.ValidationError(f"{path}: larger than {MAX_FILE_CHARS} characters.")
        return value

    def validate(self, attrs):
        # When SKILL.md carries its own description, that is the one agents read.
        described = parse_frontmatter(attrs.get("content", "")).get("description")
        if described:
            attrs["description"] = described[:1024]
        return attrs


class ConnectorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Connector
        fields = ["id", "name", "url", "transport", "description", "icon_url", "enabled"]

    def validate_icon_url(self, value):
        if value and not value.startswith("https://"):
            raise serializers.ValidationError("The icon address must use https.")
        return value

    def validate_url(self, value):
        if not value.startswith("https://") and not value.startswith("http://localhost"):
            raise serializers.ValidationError("Remote MCP servers must use https.")
        return value


class DeviceSerializer(serializers.ModelSerializer):
    state = serializers.SerializerMethodField()

    class Meta:
        model = Device
        fields = [
            "id",
            "hostname",
            "platform",
            "client_version",
            "config_version",
            "mode",
            "hooks_installed",
            "agents",
            "last_seen",
            "state",
        ]

    def get_state(self, device):
        return device.state(self.context["config_version"])


class DeveloperSerializer(serializers.ModelSerializer):
    devices = DeviceSerializer(many=True, read_only=True)

    class Meta:
        model = Developer
        fields = ["id", "email", "name", "role", "status", "invited_at", "is_demo", "devices"]
        read_only_fields = ["status", "invited_at", "is_demo"]

    def validate_email(self, value):
        return value.strip().lower()


class OrganisationSerializer(serializers.ModelSerializer):
    known_tools = serializers.SerializerMethodField()

    class Meta:
        model = Organisation
        fields = ["name", "enabled_tools", "enforcement", "capture_prompts", "public_url", "config_version", "known_tools"]
        read_only_fields = ["config_version"]

    def get_known_tools(self, _org):
        return Organisation.KNOWN_TOOLS

    def validate_public_url(self, value):
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise serializers.ValidationError("Start the address with http:// or https://.")
        return value

    def validate_enabled_tools(self, value):
        unknown = [v for v in value if v not in Organisation.KNOWN_TOOLS]
        if unknown:
            raise serializers.ValidationError(f"Unknown tool: {', '.join(unknown)}")
        return [t for t in Organisation.KNOWN_TOOLS if t in value]


class EventSerializer(serializers.ModelSerializer):
    hostname = serializers.CharField(source="device.hostname", default="", read_only=True)

    class Meta:
        model = Event
        fields = [
            "id",
            "occurred_at",
            "developer_email",
            "hostname",
            "agent",
            "session_id",
            "kind",
            "tool",
            "target",
            "decision",
            "enforced",
            "rule",
            "rule_label",
            "repo",
            "branch",
            "prompt_chars",
            "prompt_text",
            "is_demo",
        ]


class IncomingEventSerializer(serializers.Serializer):
    """One event as a client sends it. Unknown keys are ignored."""

    occurred_at = serializers.DateTimeField()
    agent = serializers.CharField(max_length=24)
    session_id = serializers.CharField(max_length=128, allow_blank=True, required=False, default="")
    kind = serializers.ChoiceField(choices=[Event.PROMPT, Event.TOOL])
    tool = serializers.CharField(max_length=24, allow_blank=True, required=False, default="")
    target = serializers.CharField(allow_blank=True, required=False, default="", trim_whitespace=False)
    decision = serializers.ChoiceField(choices=[Rule.ALLOW, Rule.ASK, Rule.DENY], required=False, default=Rule.ALLOW)
    enforced = serializers.BooleanField(required=False, default=False)
    rule_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    rule_label = serializers.CharField(allow_blank=True, required=False, default="")
    repo = serializers.CharField(allow_blank=True, required=False, default="")
    branch = serializers.CharField(allow_blank=True, required=False, default="")
    prompt_chars = serializers.IntegerField(min_value=0, required=False, default=0)
    prompt_text = serializers.CharField(allow_blank=True, required=False, default="", trim_whitespace=False)
