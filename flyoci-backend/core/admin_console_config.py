"""
Admin console: role module permissions and notification preference definitions.
"""

from __future__ import annotations

STAFF_ROLES = ["admin", "ops_manager", "case_processor", "reviewer", "support_agent"]

ROLE_LABELS = {
    "admin": "Admin",
    "ops_manager": "Operations Manager",
    "case_processor": "Case Processor",
    "reviewer": "Reviewer",
    "support_agent": "Support Agent",
}

ROLE_DESCRIPTIONS = {
    "admin": "Full access across console modules and settings.",
    "ops_manager": "Operational control: pipeline, alerts, reports, team ops.",
    "case_processor": "Works assigned cases: kanban, dashboard tasks, EasyFly (if allowed).",
    "reviewer": "Review workflows, kanban, reports (if allowed).",
    "support_agent": "Limited dashboard view and support-only actions.",
}

CONSOLE_MODULES = [
    {"key": "dashboard", "label": "Dashboard"},
    {"key": "workload", "label": "Workload"},
    {"key": "staff", "label": "Staff Management"},
    {"key": "routing", "label": "Case Routing"},
    {"key": "services", "label": "Services"},
    {"key": "categories", "label": "Categories"},
    {"key": "origin_countries", "label": "Origin Countries"},
    {"key": "hub_countries", "label": "Service Hubs"},
    {"key": "blog", "label": "Blog"},
    {"key": "homepage", "label": "Homepage Settings"},
    {"key": "docs", "label": "Document Storage"},
    {"key": "roles", "label": "Roles"},
    {"key": "permissions", "label": "Permissions"},
    {"key": "kanban", "label": "Kanban Pipeline"},
    {"key": "reports", "label": "Reports"},
    {"key": "easyfly", "label": "EasyFly Bookings"},
    {"key": "logs", "label": "Logs Module"},
    {"key": "notifications", "label": "Notifications"},
    {"key": "email", "label": "Email Module"},
    {"key": "team_performance", "label": "Team Performance"},
    {"key": "alerts", "label": "NDR / SLA Alerts"},
    {"key": "team", "label": "Team Management"},
    {"key": "revenue", "label": "Remittance / Revenue"},
    {"key": "billing", "label": "Billing"},
    {"key": "settings", "label": "Settings"},
]

# Default module access per role (matches current sidebar / layout guards).
DEFAULT_ROLE_PERMISSIONS: dict[str, dict[str, bool]] = {
    "admin": {m["key"]: True for m in CONSOLE_MODULES},
    "ops_manager": {
        "dashboard": True,
        "workload": True,
        "staff": False,
        "routing": True,
        "services": False,
        "categories": False,
        "origin_countries": False,
        "hub_countries": False,
        "blog": False,
        "homepage": False,
        "docs": True,
        "roles": True,
        "permissions": True,
        "kanban": True,
        "reports": True,
        "easyfly": True,
        "logs": True,
        "notifications": True,
        "email": True,
        "team_performance": True,
        "alerts": True,
        "team": True,
        "revenue": False,
        "billing": False,
        "settings": True,
    },
    "case_processor": {
        "dashboard": True,
        "workload": False,
        "staff": False,
        "routing": False,
        "services": False,
        "categories": False,
        "origin_countries": False,
        "hub_countries": False,
        "blog": False,
        "homepage": False,
        "docs": False,
        "roles": False,
        "permissions": False,
        "kanban": True,
        "reports": False,
        "easyfly": True,
        "logs": False,
        "notifications": False,
        "email": False,
        "team_performance": False,
        "alerts": False,
        "team": False,
        "revenue": False,
        "billing": False,
        "settings": False,
    },
    "reviewer": {
        "dashboard": True,
        "workload": False,
        "staff": False,
        "routing": False,
        "services": False,
        "categories": False,
        "origin_countries": False,
        "hub_countries": False,
        "blog": False,
        "homepage": False,
        "docs": False,
        "roles": False,
        "permissions": False,
        "kanban": True,
        "reports": True,
        "easyfly": True,
        "logs": False,
        "notifications": False,
        "email": False,
        "team_performance": False,
        "alerts": False,
        "team": False,
        "revenue": False,
        "billing": False,
        "settings": False,
    },
    "support_agent": {
        "dashboard": True,
        "workload": False,
        "staff": False,
        "routing": False,
        "services": False,
        "categories": False,
        "origin_countries": False,
        "hub_countries": False,
        "blog": False,
        "homepage": False,
        "docs": False,
        "roles": False,
        "permissions": False,
        "kanban": False,
        "reports": False,
        "easyfly": False,
        "logs": False,
        "notifications": False,
        "email": False,
        "team_performance": False,
        "alerts": False,
        "team": False,
        "revenue": False,
        "billing": False,
        "settings": False,
    },
}

NOTIFICATION_MODULES = [
    {
        "key": "sla_alerts",
        "label": "SLA / Overdue Cases",
        "description": "Pipeline breaches and overdue case alerts.",
        "alert_types": ["sla_breach"],
    },
    {
        "key": "payments",
        "label": "Payments",
        "description": "Pending payment and billing-related alerts.",
        "alert_types": ["payment_pending"],
    },
    {
        "key": "corrections",
        "label": "Corrections & Follow-ups",
        "description": "Document correction requests and follow-up reminders.",
        "alert_types": ["correction", "follow_up_required"],
    },
    {
        "key": "security",
        "label": "Security",
        "description": "Security events and breach notifications.",
        "alert_types": ["security", "security_breach"],
    },
    {
        "key": "staff_activity",
        "label": "Staff Idle / Activity",
        "description": "Staff idle warnings, leave conflicts, reassign approvals, and workload signals.",
        "alert_types": ["staff_idle", "staff_leave_express", "task_reassign_pending", "staff_help_needed"],
    },
    {
        "key": "leads",
        "label": "Lead Conversions",
        "description": "When leads convert to applications.",
        "alert_types": ["lead_converted"],
    },
    {
        "key": "system",
        "label": "System",
        "description": "General system messages (usually hidden from feed).",
        "alert_types": ["system"],
    },
    {
        "key": "staff_login",
        "label": "Staff Login Activity",
        "description": "Login success/failure activity from other staff (admin feed).",
        "alert_types": [],
        "audit_actions": ["login", "login_success", "login_failed", "account_locked"],
    },
    {
        "key": "tasks",
        "label": "Task Assignments",
        "description": "Notifications that include assigned task references.",
        "alert_types": [],
        "has_task_ids": True,
        "extra_alert_types": ["task_assigned", "task_activity"],
    },
    {
        "key": "document_uploads",
        "label": "Customer Document Uploads",
        "description": "When customers upload or re-upload documents on a case.",
        "alert_types": ["document_uploaded"],
    },
]

DEFAULT_NOTIFICATION_PREFS_BY_ROLE: dict[str, dict[str, bool]] = {
    "admin": {m["key"]: True for m in NOTIFICATION_MODULES if m["key"] != "system"},
    "ops_manager": {
        "sla_alerts": True,
        "payments": True,
        "corrections": True,
        "security": True,
        "staff_activity": True,
        "leads": True,
        "system": False,
        "staff_login": False,
        "tasks": True,
        "document_uploads": True,
    },
    "case_processor": {
        "sla_alerts": False,
        "payments": False,
        "corrections": True,
        "security": False,
        "staff_activity": False,
        "leads": False,
        "system": False,
        "staff_login": False,
        "tasks": True,
    },
    "reviewer": {
        "sla_alerts": True,
        "payments": False,
        "corrections": True,
        "security": False,
        "staff_activity": False,
        "leads": False,
        "system": False,
        "staff_login": False,
        "tasks": True,
    },
    "support_agent": {
        "sla_alerts": False,
        "payments": False,
        "corrections": False,
        "security": False,
        "staff_activity": False,
        "leads": False,
        "system": False,
        "staff_login": False,
        "tasks": True,
    },
}

ALERT_TYPE_TO_NOTIFICATION_MODULE: dict[str, str] = {}
for _mod in NOTIFICATION_MODULES:
    for _atype in (_mod.get("alert_types") or []) + (_mod.get("extra_alert_types") or []):
        ALERT_TYPE_TO_NOTIFICATION_MODULE[_atype] = _mod["key"]

AUDIT_ACTION_TO_NOTIFICATION_MODULE: dict[str, str] = {}
for _mod in NOTIFICATION_MODULES:
    for _action in _mod.get("audit_actions") or []:
        AUDIT_ACTION_TO_NOTIFICATION_MODULE[_action] = _mod["key"]


def default_notification_prefs_for_role(role: str) -> dict[str, bool]:
    from core.admin_console_crud import active_notification_modules

    role_key = (role or "").strip().lower()
    static = DEFAULT_NOTIFICATION_PREFS_BY_ROLE.get(role_key) or DEFAULT_NOTIFICATION_PREFS_BY_ROLE["support_agent"]
    result: dict[str, bool] = {}
    for mod in active_notification_modules():
        key = mod["key"]
        if key in static:
            result[key] = bool(static[key])
        else:
            result[key] = bool(mod.get("admin_default_enabled", False))
    return result


def notification_module_enabled(prefs: dict[str, bool] | None, module_key: str, role: str) -> bool:
    if prefs is None:
        prefs = default_notification_prefs_for_role(role)
    if module_key in prefs:
        return bool(prefs[module_key])
    return bool(default_notification_prefs_for_role(role).get(module_key, False))


def alert_notification_module(alert_type: str) -> str | None:
    return ALERT_TYPE_TO_NOTIFICATION_MODULE.get((alert_type or "").strip().lower())


def role_can_access_module(role: str, module_key: str, matrix: dict[str, dict[str, bool]] | None = None) -> bool:
    role_key = (role or "").strip().lower()
    key = (module_key or "").strip().lower()
    if matrix and role_key in matrix:
        return bool(matrix[role_key].get(key, False))
    return bool(DEFAULT_ROLE_PERMISSIONS.get(role_key, {}).get(key, False))
