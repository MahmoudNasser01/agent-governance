"""Remove secrets and card numbers from text before it is queued.

This runs on the developer machine, so nothing sensitive is written to the
queue file or sent to the server. It is pattern based and errs towards
redacting too much.
"""
import re

_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_TOKENS = [
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("github-token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("api-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
]
_BEARER = re.compile(r"(?i)\b(bearer|basic)(\s+)[A-Za-z0-9._~+/=-]{16,}")
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Za-z0-9_-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)[A-Za-z0-9_-]*)"
    r"(\s*[=:]\s*)([\"']?)([^\s\"']{6,})"
)
_URL_LOGIN = re.compile(r"(://[^/\s:@]+:)[^/\s@]+@")
_CARD = re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])")


def _luhn(digits: str) -> bool:
    total, double = 0, False
    for char in reversed(digits):
        value = ord(char) - 48
        if double:
            value *= 2
            if value > 9:
                value -= 9
        total += value
        double = not double
    return total % 10 == 0


def _card(match):
    digits = re.sub(r"\D", "", match.group(0))
    if 13 <= len(digits) <= 19 and _luhn(digits):
        return "[REDACTED:card]"
    return match.group(0)


def redact(text: str) -> str:
    if not text:
        return text
    text = _PRIVATE_KEY.sub("[REDACTED:private-key]", text)
    for label, pattern in _TOKENS:
        text = pattern.sub(f"[REDACTED:{label}]", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED:credential]", text)
    text = _ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED:secret]", text)
    text = _URL_LOGIN.sub(lambda m: f"{m.group(1)}[REDACTED:password]@", text)
    text = _CARD.sub(_card, text)
    return text
