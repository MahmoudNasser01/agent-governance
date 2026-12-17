from django.contrib import admin

from .models import Connector, Developer, Device, Event, Organisation, Rule, RuleGroup, Skill


class RuleInline(admin.TabularInline):
    model = Rule
    extra = 0


@admin.register(RuleGroup)
class RuleGroupAdmin(admin.ModelAdmin):
    list_display = ["name", "enabled", "position"]
    inlines = [RuleInline]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["occurred_at", "developer_email", "agent", "kind", "tool", "decision", "enforced"]
    list_filter = ["decision", "kind", "agent", "enforced"]
    search_fields = ["developer_email", "target", "rule_label"]


admin.site.register([Organisation, Developer, Device, Skill, Connector])
