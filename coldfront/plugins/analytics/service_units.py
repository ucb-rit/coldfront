"""A project's service units for its current allocation period, as the
portal records them. This is the portal's own accounting, not the analytics API's."""

from decimal import Decimal

from django.core.exceptions import MultipleObjectsReturned, ObjectDoesNotExist

from coldfront.api.statistics.utils import get_accounting_allocation_objects
from coldfront.core.allocation.models import AllocationUserAttribute
from coldfront.core.allocation.utils_.accounting_utils.services.service_units_usage_service import (
    ServiceUnitsUsageService,
)
from coldfront.core.utils.common import display_time_zone_current_date


def project_service_units(project, include_members=False):
    """Return the project's SU allowance and usage for its current period.

    For projects without a fixed allowance (recharge, unlimited, inactive),
    return only {"status": <the portal's usual label>}. With
    include_members, also return {username: SUs used} for its members.
    """
    service = ServiceUnitsUsageService()
    display = service.get_usage_display(project)
    if display in service.NO_USAGE_DISPLAY_MESSAGES:
        return {"status": display}
    try:
        objects = get_accounting_allocation_objects(project)
    except (ObjectDoesNotExist, MultipleObjectsReturned):
        return {"status": service.N_A}

    allowance = Decimal(objects.allocation_attribute.value)
    used = Decimal(objects.allocation_attribute_usage.value)
    start, end = objects.allocation.start_date, objects.allocation.end_date
    result = {
        "allowance": allowance,
        "used": used,
        "used_pct": round(100 * used / allowance, 1) if allowance else None,
        "start": start,
        "end": end,
    }
    if start and end and end > start:
        today = display_time_zone_current_date()
        elapsed = min(max((today - start).days, 0), (end - start).days)
        result["elapsed_pct"] = round(100 * elapsed / (end - start).days)

    if include_members:
        members = {}
        attributes = AllocationUserAttribute.objects.filter(
            allocation=objects.allocation,
            allocation_attribute_type__name="Service Units",
        ).select_related("allocation_user__user", "allocationuserattributeusage")
        for attribute in attributes:
            usage = getattr(attribute, "allocationuserattributeusage", None)
            if usage is not None:
                members[attribute.allocation_user.user.username] = Decimal(usage.value)
        result["members"] = members
    return result
