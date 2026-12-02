from django import template

register = template.Library()


@register.filter
def count(value):
    """Format a sample as a whole number with thousands separators; "—" when
    there is no value."""
    if value is None:
        return "—"
    return f"{round(value):,}"
