"""Bump the config version whenever something clients cache has changed."""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Connector, Organisation, Rule, RuleGroup, Skill

CONFIG_MODELS = (RuleGroup, Rule, Skill, Connector)


@receiver(post_save)
@receiver(post_delete)
def bump_on_config_change(sender, **kwargs):
    if kwargs.get("raw"):
        return
    if sender in CONFIG_MODELS:
        Organisation.bump_config()
