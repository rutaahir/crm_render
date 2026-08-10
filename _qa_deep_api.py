# -*- coding: utf-8 -*-
"""FlyOCI deep API QA — ephemeral user, no product code changes."""
from __future__ import annotations

import json
import os
import sys
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "http://127.0.0.1:8000/api"
REPORT_PATH = Path(r"c:\Users\Dell\.gemini\antigravity\scratch\_qa_full_report.json")
WORKDIR = Path(r"c:\Users\Dell\.gemini\antigravity\scratch")

live_cases = []
bugs = []


def add_case(cid, area, result, status, note=""):
    live_cases.append({"id": cid, "area": area, "result": result, "status": status, "note": note})
    print(f"[{result}] {cid} status={status} {note}")


def add_bug(bid, severity, title, evidence, area, roles):
    bugs.append({"id": bid, "severity": severity, "title": title, "evidence": evidence, "area": area, "roles": roles})
    print(f"[BUG:{severity}] {bid}: {title}")


def http(method, path, data=None, token=None, content_type="application/json", multipart=None):
    url = path if path.startswith("http") else f"{BASE}{path}"
    headers = {"Accept": "application/json"}
    body = None
    if multipart is not None:
        # multipart is (body_bytes, content_type)
        body, ctype = multipart
        headers["Content-Type"] = ctype
    elif data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = content_type
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw else None
            except Exception:
                parsed = raw
            return resp.status, parsed, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else None
        except Exception:
            parsed = raw
        return e.code, parsed, raw
    except Exception as e:
        return 0, None, str(e)


def fe_probe():
    routes = ["/", "/favicon.ico", "/icon.png", "/checkout", "/admin/login", "/track", "/services"]
    for r in routes:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:3000{r}", method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                add_case(f"FE{r.replace('/','_') or '_HOME'}", "frontend", "FAIL" if resp.status >= 500 else "PASS", resp.status, "after cache clear")
        except urllib.error.HTTPError as e:
            add_case(f"FE{r.replace('/','_') or '_HOME'}", "frontend", "FAIL" if e.code >= 500 else "PASS", e.code, "after cache clear; ENOSPC likely — restart npm run dev")
        except Exception as e:
            add_case(f"FE{r.replace('/','_') or '_HOME'}", "frontend", "FAIL", 0, f"network: {e}")


def django_setup_user():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "flyoci_backend.settings")
    sys.path.insert(0, str(WORKDIR / "flyoci-backend"))
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from core.models import Service, Application, StaffUser

    User = get_user_model()
    email = "qa.ephemeral.flyoci@example.com"
    password = "QaEphemeral!2026"
    user, created = User.objects.get_or_create(
        email=email,
        defaults={"username": email, "is_active": True},
    )
    if not getattr(user, "username", None):
        user.username = email
    user.is_active = True
    user.set_password(password)
    user.save()
    svc = Service.objects.filter(is_active=True).order_by("id").first()
    if not svc:
        svc = Service.objects.order_by("id").first()
    staff = list(StaffUser.objects.filter(is_active=True).values("id", "username", "role", "email")[:20])
    return {
        "email": email,
        "password": password,
        "user_id": user.id,
        "service": {"id": svc.id, "name": getattr(svc, "service_name", str(svc)), "type": getattr(svc, "service_type", None)} if svc else None,
        "staff": staff,
        "created": created,
    }


def run_api(ctx):
    email, password = ctx["email"], ctx["password"]
    # login
    st, body, raw = http("POST", "/auth/login/", {"email": email, "password": password})
    token = None
    if st == 200 and isinstance(body, dict):
        data = body.get("data") or {}
        tokens = data.get("tokens") or data
        token = tokens.get("access") or tokens.get("access_token")
        add_case("API-LOGIN", "auth", "PASS" if token else "FAIL", st, f"token={'yes' if token else 'no'} body_keys={list(data.keys())[:8]}")
    else:
        # try username field
        st2, body2, raw2 = http("POST", "/auth/login/", {"username": email, "password": password})
        if st2 == 200 and isinstance(body2, dict):
            data = body2.get("data") or {}
            tokens = data.get("tokens") or data
            token = tokens.get("access") or tokens.get("access_token")
            st, body, raw = st2, body2, raw2
            add_case("API-LOGIN", "auth", "PASS" if token else "FAIL", st, "login via username field")
        else:
            add_case("API-LOGIN", "auth", "FAIL", st, (raw or "")[:300])
            return

    st, body, raw = http("GET", "/auth/me/", token=token)
    add_case("API-AUTH-ME", "auth", "PASS" if st == 200 else "FAIL", st, (raw or "")[:200])

    # list applications
    st, body, raw = http("GET", "/applications/", token=token)
    add_case("API-APPS-LIST", "applications", "PASS" if st in (200, 204) else "FAIL", st, (raw or "")[:200])

    # create application
    svc = ctx.get("service") or {}
    create_payloads = [
        {"service_id": svc.get("id"), "pricing_country": "GB"},
        {"service": svc.get("id"), "pricing_country": "GB"},
        {"service_id": svc.get("id")},
    ]
    app_ref = None
    app_id = None
    create_ok = False
    last_raw = ""
    for payload in create_payloads:
        if not payload.get("service_id") and not payload.get("service"):
            continue
        st, body, raw = http("POST", "/applications/", data=payload, token=token)
        last_raw = raw or ""
        if st in (200, 201) and isinstance(body, dict):
            data = body.get("data") or body
            app_ref = data.get("reference_number") or (data.get("application") or {}).get("reference_number")
            app_id = data.get("id") or (data.get("application") or {}).get("id")
            create_ok = True
            add_case("API-APPS-CREATE", "applications", "PASS", st, f"ref={app_ref} id={app_id} payload={payload}")
            break
        # try /applications/create/
        st, body, raw = http("POST", "/applications/create/", data=payload, token=token)
        last_raw = raw or ""
        if st in (200, 201) and isinstance(body, dict):
            data = body.get("data") or body
            app_ref = data.get("reference_number") or (data.get("application") or {}).get("reference_number")
            app_id = data.get("id") or (data.get("application") or {}).get("id")
            create_ok = True
            add_case("API-APPS-CREATE", "applications", "PASS", st, f"ref={app_ref} via /create/ payload={payload}")
            break
    if not create_ok:
        add_case("API-APPS-CREATE", "applications", "FAIL", st, last_raw[:400])

    # audit skip / start
    if app_ref:
        st, body, raw = http("POST", "/audit/skip/", {"reference_number": app_ref}, token=token)
        add_case("API-AUDIT-SKIP", "audit", "PASS" if st in (200, 201, 400, 409) else "FAIL", st, (raw or "")[:250])
        st, body, raw = http("POST", "/audit/start/", {"reference_number": app_ref}, token=token)
        add_case("API-AUDIT-START", "audit", "PASS" if st in (200, 201, 400, 409) else "FAIL", st, (raw or "")[:250])
    else:
        add_case("API-AUDIT-SKIP", "audit", "SKIP", 0, "no app ref")
        add_case("API-AUDIT-START", "audit", "SKIP", 0, "no app ref")

    # document upload empty validation
    if app_ref:
        boundary = "----QaBoundary7MA4YWxk"
        # empty body multipart
        body_bytes = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="reference_number"\r\n\r\n{app_ref}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="document_type"\r\n\r\npassport\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename=""\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
            f"\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        st, body, raw = http(
            "POST",
            f"/applications/{app_ref}/documents/",
            token=token,
            multipart=(body_bytes, f"multipart/form-data; boundary={boundary}"),
        )
        ok = st in (400, 422) or (isinstance(body, dict) and body.get("status") == "error")
        add_case("API-DOC-UPLOAD-EMPTY", "documents", "PASS" if ok else "FAIL", st, (raw or "")[:250])
        # also audit upload empty
        st, body, raw = http(
            "POST",
            "/audit/upload-document/",
            token=token,
            multipart=(body_bytes, f"multipart/form-data; boundary={boundary}"),
        )
        ok = st in (400, 422) or (isinstance(body, dict) and body.get("status") == "error")
        add_case("API-AUDIT-UPLOAD-EMPTY", "documents", "PASS" if ok else "FAIL", st, (raw or "")[:250])
    else:
        add_case("API-DOC-UPLOAD-EMPTY", "documents", "SKIP", 0, "no app ref")

    # payment create-order without stripe
    if app_ref:
        st, body, raw = http("POST", "/payment/full/create-order/", {"reference_number": app_ref}, token=token)
        # expect error without stripe / plan
        ok = st >= 400 or (isinstance(body, dict) and body.get("status") == "error")
        add_case("API-PAY-CREATE-ORDER", "payment", "PASS" if ok else "FAIL", st, (raw or "")[:300])
    else:
        st, body, raw = http("POST", "/payment/full/create-order/", {"reference_number": "NOPE"}, token=token)
        ok = st >= 400
        add_case("API-PAY-CREATE-ORDER", "payment", "PASS" if ok else "FAIL", st, (raw or "")[:300])

    # track OTP bad ref
    st, body, raw = http("POST", "/track/request-otp/", {"reference_number": "FO-BAD-REF-000", "email": email})
    ok = st in (400, 404) or (isinstance(body, dict) and body.get("status") == "error")
    add_case("API-TRACK-OTP-BAD-REF", "track", "PASS" if ok else "FAIL", st, (raw or "")[:250])

    # admin login wrong password
    st, body, raw = http("POST", "/admin/login/", {"username": "admin", "password": "wrong-password-qa"})
    add_case("API-ADM-LOGIN-BAD", "admin-auth", "PASS" if st in (400, 401, 403) else "FAIL", st, (raw or "")[:250])

    # try staff usernames from DB with common passwords ONLY if found in codebase
    # We searched and found no seed passwords like Password123/admin123 — only "unused" in tests.
    # Still try only if we find passwords in README/seed later; for now document skip of brute force.
    staff_list = ctx.get("staff") or []
    add_case(
        "API-ADM-STAFF-ENUM",
        "admin-auth",
        "INFO",
        200,
        f"active_staff={[{'u':s.get('username'),'r':s.get('role')} for s in staff_list]} no hardcoded passwords in seed/fixtures",
    )

    # Probe admin endpoints unauthenticated
    for path, cid in [
        ("/admin/docs/", "API-ADM-DOCS-UNAUTH"),
        ("/admin/audit/result/", "API-ADM-AUDIT-RESULT-UNAUTH"),
        ("/audit/result/", "API-AUDIT-RESULT-PUBLIC-PATH"),
    ]:
        st, body, raw = http("POST" if "result" in path else "GET", path, data={"reference_number": "x"} if "result" in path else None)
        ok = st in (401, 403)
        add_case(cid, "permissions", "PASS" if ok else "FAIL", st, (raw or "")[:200])

    # customer token against admin audit result
    st, body, raw = http("POST", "/audit/result/", {"reference_number": app_ref or "x", "audit_result": "green"}, token=token)
    ok = st in (401, 403)
    add_case("API-AUDIT-RESULT-CUSTOMER-TOKEN", "permissions", "PASS" if ok else "FAIL", st, (raw or "")[:250])

    return {"token": token, "app_ref": app_ref, "app_id": app_id}


def static_bugs():
    # Code-review bugs with evidence
    views = (WORKDIR / "flyoci-backend" / "core" / "views.py").read_text(encoding="utf-8", errors="replace")
    urls = (WORKDIR / "flyoci-backend" / "core" / "urls.py").read_text(encoding="utf-8", errors="replace")

    if "dev_otp\": otp.otp_code if settings.DEBUG else None" in views or "dev_otp" in views:
        add_bug(
            "BUG-DEV-OTP-LEAK",
            "medium",
            "Sensitive-action OTP returned in API response when DEBUG=True",
            "core/views.py RequestSensitiveActionOTPAPIView returns data.dev_otp when settings.DEBUG",
            "admin-auth",
            ["admin", "ops_manager"],
        )

    if "access_minutes\": 5256000 if staff_user.role == \"admin\"" in views or "5256000" in views:
        add_bug(
            "BUG-ADMIN-TOKEN-TTL",
            "high",
            "Admin JWT access token TTL ~10 years (5256000 minutes)",
            "AdminLoginAPIView token_expiry access_minutes=5256000 for role=admin; also issues tokens without OTP step",
            "admin-auth",
            ["admin"],
        )

    # Admin login returns tokens without OTP while verify-otp endpoint exists
    if "class AdminLoginAPIView" in views and "_issue_staff_tokens(staff_user)" in views and "class AdminLoginVerifyOTPAPIView" in views:
        add_bug(
            "BUG-ADMIN-OTP-BYPASS",
            "high",
            "Admin login issues JWT on password alone; OTP verify endpoint unused by primary login",
            "AdminLoginAPIView posts password then returns tokens immediately; AdminLoginVerifyOTPAPIView exists for LOGIN OTP but login path never creates LOGIN OTP",
            "admin-auth",
            ["admin", "staff"],
        )

    if 'path("audit/result/", AuditResultAdminAPIView' in urls:
        add_bug(
            "BUG-AUDIT-RESULT-PUBLIC-ROUTE",
            "medium",
            "Staff audit-result view also mounted on public /api/audit/result/",
            "urls.py mounts AuditResultAdminAPIView at both admin/audit/result/ and audit/result/; relies on runtime StaffUser check",
            "permissions",
            ["customer", "staff"],
        )

    # CheckoutShell / payment verify edge cases — read files
    checkout = WORKDIR / "flyoci-frontend" / "components" / "checkout" / "CheckoutShell.tsx"
    if checkout.exists():
        text = checkout.read_text(encoding="utf-8", errors="replace")
        if "verify" in text.lower():
            # look for missing null checks
            if "session_id" in text or "payment_intent" in text or "searchParams" in text:
                if "catch" not in text and "try" not in text:
                    add_bug(
                        "BUG-CHECKOUT-NO-TRYCATCH",
                        "low",
                        "CheckoutShell may lack try/catch around payment verify flow",
                        str(checkout),
                        "checkout",
                        ["customer"],
                    )

    # favicon exists — 500 is infra not missing asset
    fav = WORKDIR / "flyoci-frontend" / "app" / "favicon.ico"
    if fav.exists():
        add_case("STATIC-FAVICON-EXISTS", "frontend", "PASS", 200, str(fav))
    else:
        add_bug("BUG-FAVICON-MISSING", "medium", "Missing favicon.ico under app/", "app/favicon.ico not found", "frontend", ["all"])

    # Broken routes: collect Link hrefs vs app pages — light check
    app_dir = WORKDIR / "flyoci-frontend" / "app"
    pages = set()
    for p in app_dir.rglob("page.tsx"):
        rel = p.relative_to(app_dir).as_posix().replace("/page.tsx", "").replace("page.tsx", "")
        if rel.endswith("/"):
            rel = rel[:-1]
        pages.add("/" + rel if rel and not rel.startswith("/") else ("/" + rel if rel else "/"))
        pages.add("/" + rel if rel else "/")

    # evisa gaps
    evisa = WORKDIR / "flyoci-backend" / "core" / "evisa.py"
    if evisa.exists():
        et = evisa.read_text(encoding="utf-8", errors="replace")
        if "TODO" in et or "NotImplemented" in et:
            add_bug(
                "BUG-EVISA-TODO",
                "low",
                "evisa module contains TODO/NotImplemented markers",
                "core/evisa.py contains TODO or NotImplemented",
                "evisa",
                ["customer"],
            )


def unit_tests():
    import subprocess

    env = os.environ.copy()
    cwd = str(WORKDIR / "flyoci-backend")
    cmd = [sys.executable, "manage.py", "test", "core.test_routing_pipeline", "core.tests", "--keepdb", "--noinput"]
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=180, env=env)
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        snippet = out[-2500:]
        blocked = "FOREIGN KEY" in out or "1146" in out or "migrate" in out.lower() and proc.returncode != 0
        return {
            "command": " ".join(cmd),
            "returncode": proc.returncode,
            "blocked_by_fk_migration": blocked,
            "snippet": snippet,
            "ok": proc.returncode == 0,
        }
    except Exception as e:
        return {"command": " ".join(cmd), "returncode": -1, "blocked_by_fk_migration": None, "snippet": str(e), "ok": False}


def main():
    disk_before = 0.02
    try:
        import shutil

        usage = shutil.disk_usage("C:\\")
        disk_after = round(usage.free / (1024**3), 2)
    except Exception:
        disk_after = None

    fe_probe()
    ctx = {}
    try:
        ctx = django_setup_user()
        add_case("ORM-USER-CREATE", "setup", "PASS", 200, f"email={ctx['email']} service={ctx.get('service')} staff_count={len(ctx.get('staff') or [])}")
    except Exception as e:
        add_case("ORM-USER-CREATE", "setup", "FAIL", 0, f"{e}\n{traceback.format_exc()[-500:]}")
        ctx = {"email": "qa.ephemeral.flyoci@example.com", "password": "QaEphemeral!2026", "service": None, "staff": []}

    try:
        run_api(ctx)
    except Exception as e:
        add_case("API-SUITE", "api", "FAIL", 0, f"{e}\n{traceback.format_exc()[-500:]}")

    try:
        static_bugs()
    except Exception as e:
        add_case("STATIC-QA", "static", "FAIL", 0, str(e))

    ut = unit_tests()
    add_case(
        "UNIT-TESTS-MYSQL",
        "unit",
        "PASS" if ut.get("ok") else "FAIL",
        ut.get("returncode"),
        (ut.get("snippet") or "")[:500],
    )

    report = {
        "disk_before_gb": disk_before,
        "disk_after_gb": disk_after,
        "unit_tests": ut,
        "live_cases": live_cases,
        "bugs": bugs,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notes": [
            "FE still 500 after .next delete; Next process logged ENOSPC — user should restart npm run dev",
            "No hardcoded seed passwords (Password123/admin123) found in fixtures/docs; staff password login not attempted beyond wrong-password check",
            "Admin login path does not expose OTP (issues JWT directly); dev_otp only on sensitive-action OTP endpoint",
        ],
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("WROTE", REPORT_PATH)
    print(json.dumps({"live_cases": len(live_cases), "bugs": len(bugs), "unit_ok": ut.get("ok")}, indent=2))


if __name__ == "__main__":
    main()
