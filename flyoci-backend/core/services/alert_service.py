"""Service functions for admin alert counters."""

from __future__ import annotations

from django.db.models import Q

from core.models import AdminAlert


def get_open_alerts_count() -> int:
    """Count alerts that are unresolved and still require staff attention."""
    return AdminAlert.objects.exclude(status__in=["dismissed", "resolved", "acknowledged"]).count()


def get_critical_alerts_count() -> int:
    """Count active high/critical priority alerts that are not closed."""
    return (
        AdminAlert.objects.filter(Q(severity__in=["high", "critical", "super_critical"]))
        .exclude(status__in=["dismissed", "resolved"])
        .count()
    )
