#!/usr/bin/env python3
"""Fast FlyOCI live QA probe — short timeouts; writes _qa_probe_results.json."""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "http://127.0.0.1:8000/api"
FE = "http://127.0.0.1:3000"
TIMEOUT = 10

results = []


def probe(method: str, url: str, *, body=None, headers=None, case_id: str, area: str, expect=None):
    h = {"Accept": "*/*", "User-Agent": "FlyOCI-QA-Probe/2.0"}
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    started = time.time()
    status = None
    text = ""
    err = None
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            status = resp.status
            text = resp.read().decode("utf-8", errors="replace")[:1500]
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            text = e.read().decode("utf-8", errors="replace")[:1500]
        except Exception:
            text = str(e)
        err = f"HTTP {e.code}"
    except Exception as e:
        err = str(e)
        status = 0
    ms = int((time.time() - started) * 1000)
    if expect is not None:
        if isinstance(expect, (list, tuple, set)):
            ok = status in expect
            note = f"expected {list(expect) if not isinstance(expect, list) else expect}, got {status}"
        else:
            ok = status == expect
            note = f"expected {expect}, got {status}"
    else:
        ok = bool(status) and status < 500
        note = "5xx/network fail" if not ok else "ok"
    entry = {
        "id": case_id,
        "area": area,
        "method": method,
        "url": url,
        "status": status,
        "ms": ms,
        "ok": ok,
        "note": note,
        "error": err,
        "body_snippet": text[:500] if (not ok or (status and status >= 400)) else "",
    }
    results.append(entry)
    flag = "PASS" if ok else "FAIL"
    print(f"[{flag}] {case_id} {method} {url} -> {status} ({ms}ms) {note}", flush=True)
    return entry


def probe_page(path: str, case_id: str, area: str, expect=(200, 301, 302, 307, 308)):
    return probe("GET", f"{FE}{path}", case_id=case_id, area=area, expect=expect)


def main():
    print("=== FlyOCI Fast QA Probe ===", datetime.now(timezone.utc).isoformat(), flush=True)
    print(f"TIMEOUT={TIMEOUT}s", flush=True)

    # Infra smoke
    probe("GET", f"{FE}/", case_id="INFRA-FE-UP", area="infra", expect=None)
    probe("GET", f"{API}/services/", case_id="INFRA-API-UP", area="infra", expect=(200, 401, 403))

    pages = [
        ("/", "FE-HOME", "marketing"),
        ("/services", "FE-SERVICES", "marketing"),
        ("/services/oci", "FE-OCI", "marketing"),
        ("/services/new-oci", "FE-NEW-OCI", "marketing"),
        ("/services/oci-renewal", "FE-OCI-REN", "marketing"),
        ("/services/oci-update", "FE-OCI-UPD", "marketing"),
        ("/services/indian-passport", "FE-PASS", "marketing"),
        ("/services/passport-renewal", "FE-PASS-REN", "marketing"),
        ("/services/indian-visa", "FE-VISA", "marketing"),
        ("/services/indian-evisa", "FE-EVISA-MKT", "marketing"),
        ("/services/apostille", "FE-APOST-MKT", "marketing"),
        ("/services/others", "FE-OTHERS", "marketing"),
        ("/pricing", "FE-PRICING", "marketing"),
        ("/how-it-works", "FE-HOW", "marketing"),
        ("/about", "FE-ABOUT", "marketing"),
        ("/contact", "FE-CONTACT", "marketing"),
        ("/faqs", "FE-FAQS", "marketing"),
        ("/blog", "FE-BLOG", "marketing"),
        ("/privacy-policy", "FE-PRIVACY", "legal"),
        ("/terms-and-conditions", "FE-TERMS", "legal"),
        ("/cookies", "FE-COOKIES", "legal"),
        ("/gdpr-compliance", "FE-GDPR", "legal"),
        ("/disclaimer", "FE-DISC", "legal"),
        ("/refund-policy", "FE-REFUND", "legal"),
        ("/auth/login", "FE-LOGIN", "customer_auth"),
        ("/auth/register", "FE-REGISTER", "customer_auth"),
        ("/auth/forgot-password", "FE-FORGOT", "customer_auth"),
        ("/dashboard", "FE-DASH", "customer_app"),
        ("/dashboard/applications", "FE-DASH-APPS", "customer_app"),
        ("/dashboard/document-audit", "FE-DASH-AUDIT", "customer_app"),
        ("/dashboard/start", "FE-DASH-START", "customer_app"),
        ("/dashboard/payment", "FE-DASH-PAY", "customer_app"),
        ("/document-audit", "FE-DOC-AUDIT", "customer_app"),
        ("/indian-e-visa", "FE-EVISA", "evisa"),
        ("/indian-e-visa/confirm-email", "FE-EVISA-EMAIL", "evisa"),
        ("/indian-e-visa/payment", "FE-EVISA-PAY", "evisa"),
        ("/indian-e-visa/upload", "FE-EVISA-UP", "evisa"),
        ("/indian-e-visa/review", "FE-EVISA-REV", "evisa"),
        ("/apostille-pre-check", "FE-AP-PRE", "apostille"),
        ("/apostille-pre-check/submitted", "FE-AP-SUB", "apostille"),
        ("/apostille-services", "FE-AP-SVC", "apostille"),
        ("/apostille-faq", "FE-AP-FAQ", "apostille"),
        ("/contact-apostille-support", "FE-AP-SUP", "apostille"),
        ("/apostille-payment/success", "FE-AP-PAY", "apostille"),
        ("/apostille-final-submission", "FE-AP-FINAL", "apostille"),
        ("/apostille-approved", "FE-AP-OK", "apostille"),
        ("/track-apostille", "FE-AP-TRACK", "apostille"),
        ("/track-apostille/status", "FE-AP-STAT", "apostille"),
        ("/track", "FE-TRACK", "track"),
        ("/track/filenumber", "FE-TRACK-FN", "track"),
        ("/passport-renewal/pay", "FE-PASS-PAY", "passport"),
        ("/admin/login", "FE-ADM-LOGIN", "admin_auth"),
        ("/admin/reset-password", "FE-ADM-RESET", "admin_auth"),
        ("/admin", "FE-ADM-HOME", "admin"),
        ("/admin/my-cases", "FE-ADM-CASES", "staff"),
        ("/admin/kanban", "FE-ADM-KANBAN", "staff"),
        ("/admin/workload", "FE-ADM-WORK", "staff"),
        ("/admin/apostille", "FE-ADM-AP", "staff"),
        ("/admin/team-performance", "FE-ADM-PERF", "admin"),
        ("/admin/staff", "FE-ADM-STAFF", "admin"),
        ("/admin/routing", "FE-ADM-ROUTE", "admin"),
        ("/admin/services", "FE-ADM-SVC", "admin"),
        ("/admin/categories", "FE-ADM-CAT", "admin"),
        ("/admin/origin-countries", "FE-ADM-OC", "admin"),
        ("/admin/service-hubs", "FE-ADM-HUB", "admin"),
        ("/admin/blog", "FE-ADM-BLOG", "admin"),
        ("/admin/homepage", "FE-ADM-HOME-CMS", "admin"),
        ("/admin/roles", "FE-ADM-ROLES", "admin"),
        ("/admin/team", "FE-ADM-TEAM", "admin"),
        ("/admin/easyfly", "FE-ADM-EF", "easyfly"),
        ("/admin/easyfly/action", "FE-ADM-EF-ACT", "easyfly"),
        ("/admin/easyfly/schedule", "FE-ADM-EF-SCH", "easyfly"),
        ("/admin/easyfly/travel", "FE-ADM-EF-TRV", "easyfly"),
        ("/admin/easyfly/revenue", "FE-ADM-EF-REV", "easyfly"),
        ("/admin/easyfly/new", "FE-ADM-EF-NEW", "easyfly"),
        ("/admin/reports", "FE-ADM-RPT", "admin"),
        ("/admin/billing", "FE-ADM-BILL", "admin"),
        ("/admin/alerts", "FE-ADM-ALERTS", "admin"),
        ("/admin/docs", "FE-ADM-DOCS", "admin"),
        ("/favicon.ico", "FE-FAVICON", "static"),
        ("/icon.png", "FE-ICON", "static"),
    ]
    for path, cid, area in pages:
        probe_page(path, cid, area)

    # Public catalog / content APIs (correct paths from core/urls.py)
    public_gets = [
        ("/public/home/", "API-PUBLIC-HOME", 200),
        ("/public/faqs/", "API-PUBLIC-FAQS", 200),
        ("/public/pricing/", "API-PUBLIC-PRICING", 200),
        ("/public/blog/", "API-PUBLIC-BLOG", 200),
        ("/public/testimonials/", "API-PUBLIC-TESTIMONIALS", 200),
        ("/public/homepage-modules/", "API-PUBLIC-HOME-MOD", 200),
        ("/public/homepage-settings/", "API-PUBLIC-HOME-SET", 200),
        ("/public/support-email/", "API-PUBLIC-SUPPORT", 200),
        ("/public/origin-countries/", "API-PUBLIC-ORIGIN", 200),
        ("/public/geo/countries/", "API-PUBLIC-GEO", 200),
        ("/countries/", "API-HUBS", 200),
        ("/services/", "API-SERVICES", 200),
        ("/cookies/policy/", "API-COOKIES-POLICY", 200),
        ("/security/ip-status/", "API-IP-STATUS", 200),
        # Wrong legacy paths (document actual 404s)
        ("/home/", "API-LEGACY-HOME", (200, 404)),
        ("/faqs/", "API-LEGACY-FAQS", (200, 404)),
        ("/ip-status/", "API-LEGACY-IP", (200, 404)),
        ("/origin-countries/", "API-LEGACY-ORIGIN", (200, 404)),
        ("/hubs/", "API-LEGACY-HUBS", (200, 404)),
    ]
    for path, cid, expect in public_gets:
        probe("GET", f"{API}{path}", case_id=cid, area="public_api", expect=expect if isinstance(expect, (list, tuple)) else (expect,))

    # Cookie consent POST (may accept empty/minimal)
    probe(
        "POST",
        f"{API}/cookies/consent/",
        body={"necessary": True, "analytics": False, "marketing": False},
        case_id="API-COOKIES-CONSENT",
        area="public_api",
        expect=(200, 201, 400, 405),
    )

    # Auth walls (expect 401/403)
    auth_walls = [
        ("/auth/me/", "API-AUTH-ME"),
        ("/applications/", "API-APPS"),
        ("/admin/staff/list/", "API-ADM-STAFF"),
        ("/admin/services/", "API-ADM-SERVICES"),
        ("/admin/alerts/", "API-ADM-ALERTS"),
        ("/admin/routing-rules/", "API-ADM-ROUTING"),
        ("/tasks/", "API-TASKS"),
    ]
    for path, cid in auth_walls:
        probe("GET", f"{API}{path}", case_id=cid, area="auth_wall", expect=(401, 403))

    # Negative auth / validation
    probe(
        "POST",
        f"{API}/auth/login/",
        body={"email": "nobody@example.com", "password": "wrong"},
        case_id="API-LOGIN-BAD",
        area="auth",
        expect=(400, 401, 403),
    )
    probe(
        "POST",
        f"{API}/admin/login/",
        body={"username": "nobody", "password": "wrong"},
        case_id="API-ADM-LOGIN-BAD",
        area="auth",
        expect=(400, 401, 403),
    )
    probe(
        "POST",
        f"{API}/auth/login/",
        body={"email": "' OR 1=1--", "password": "x"},
        case_id="API-LOGIN-SQLi",
        area="security",
        expect=(400, 401, 403),
    )

    passed = sum(1 for r in results if r["ok"])
    failed = sum(1 for r in results if not r["ok"])
    failures = [r for r in results if not r["ok"]]
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "timeout_s": TIMEOUT,
        "fe": FE,
        "api": API,
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "failures": failures,
        "results": results,
    }
    with open("_qa_probe_results.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\n=== SUMMARY total={len(results)} passed={passed} failed={failed} ===", flush=True)
    for f in failures:
        print(f"  FAIL {f['id']} {f['status']} {f['url']} :: {(f.get('body_snippet') or '')[:120]}", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
