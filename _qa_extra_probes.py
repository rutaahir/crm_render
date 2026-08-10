import json as J
import os
import sys
import urllib.error
import urllib.request

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "flyoci_backend.settings")
sys.path.insert(0, r"c:\Users\Dell\.gemini\antigravity\scratch\flyoci-backend")
import django

django.setup()
from core.models import Application, Document


def http(method, path, data=None, token=None):
    url = "http://127.0.0.1:8000/api" + path
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    body = None
    if data is not None:
        body = J.dumps(data).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, J.loads(raw) if raw else None, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, J.loads(raw), raw
        except Exception:
            return e.code, None, raw


st, b, raw = http(
    "POST",
    "/auth/login/",
    {"email": "qa.ephemeral.flyoci@example.com", "password": "QaEphemeral!2026"},
)
token = (b.get("data") or {}).get("tokens", {}).get("access")
print("TOKEN", bool(token))
ref = "FO-202608-00096"
st, b, raw = http(
    "POST",
    "/payment/full/verify/",
    {"reference_number": ref, "stripe_session_id": "cs_test_fake_qa"},
    token=token,
)
print("PAY_VERIFY", st, raw[:350])
st, b, raw = http("POST", "/audit/skip/", {"reference_number": ref, "disclaimer_accepted": True}, token=token)
print("AUDIT_SKIP", st, raw[:350])
app = Application.objects.filter(reference_number=ref).first()
st, b, raw = http("POST", "/audit/start/", {"application_id": app.id}, token=token)
print("AUDIT_START", st, raw[:350])
st, b, raw = http(
    "POST",
    "/track/request-otp/",
    {"case_number": "FO-BAD-000", "email": "qa.ephemeral.flyoci@example.com", "phone": "07000000000"},
)
print("TRACK_OTP", st, raw[:350])
st, b, raw = http("POST", "/indian-e-visa/payment/create-order/", {"reference_number": ref})
print("EVISA_PAY_UNAUTH", st, raw[:300])
st, b, raw = http("GET", "/documents/126/file/", token=token)
print("DOC_FILE", st, raw[:300])
doc = Document.objects.filter(id=126).first()
print("DOC126", None if not doc else {"file_path": doc.file_path, "original": doc.original_filename, "type": doc.document_type})
st, b, raw = http("POST", "/apostille/track/", {"reference_number": "BAD", "email": "x@y.com"})
print("APOSTILLE_TRACK", st, raw[:300])
# StaffRolePermission: customer token on admin staff list
st, b, raw = http("GET", "/admin/staff/", token=token)
print("ADM_STAFF_CUSTOMER", st, raw[:250])
st, b, raw = http("GET", "/admin/applications/", token=token)
print("ADM_APPS_CUSTOMER", st, raw[:250])
