from django import template

register = template.Library()


@register.filter
def status_label(value: str) -> str:
    """'pending_review' -> 'Pending review'."""
    return str(value).replace("_", " ").capitalize()


@register.filter
def status_badge(value: str) -> str:
    """Bootstrap colour for a status badge (text is always shown too)."""
    return {
        "registered": "secondary",
        "pending_review": "warning",
        "verified": "info",
        "enrolled": "success",
        "exited": "dark",
        "rejected": "danger",
    }.get(value, "light")


@register.filter
def subtract(value, arg):
    """{{ total|subtract:active }}"""
    return int(value) - int(arg)


@register.filter
def absolute(value):
    """{{ -12|absolute }} -> 12 (the arrow already shows the direction)."""
    return abs(int(value))
