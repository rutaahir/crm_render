"""Django signals for core app — keep task ownership continuous."""

from __future__ import annotations

from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender="core.Task")
def auto_assign_task_on_create(sender, instance, created, **kwargs):
    """
    New pending tasks without an assignee are assigned immediately
    (routing rules → least-loaded staff). No Workload button click required.
    """
    if not created:
        return
    if getattr(instance, "assigned_staff_id", None):
        return
    status = str(getattr(instance, "status", "") or "").strip().lower()
    if status not in {"new", "in_progress", "blocked"}:
        return

    try:
        from core.services.task_assignment_service import assign_task_if_unassigned

        assign_task_if_unassigned(instance)
    except Exception:
        # Never break task creation on assignment/notification failures.
        import logging

        logging.getLogger(__name__).exception(
            "auto_assign_task_on_create failed for task_id=%s",
            getattr(instance, "id", None),
        )
