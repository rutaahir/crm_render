"""SMTP backend that prefers admin-managed MailCredential over EMAIL_* env."""

from __future__ import annotations

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend as DjangoSMTPEmailBackend

from core.mail_credentials import resolve_default_from_email, resolve_smtp_credentials


class DatabaseCredentialsEmailBackend(DjangoSMTPEmailBackend):
    """
    On open(), apply active default mailbox host/user/password when present.
    Falls back to EMAIL_HOST / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD otherwise.
    """

    def open(self):
        creds = resolve_smtp_credentials()
        if creds:
            self.host = creds.host
            self.port = creds.port
            self.username = creds.email
            self.password = creds.password
            self.use_tls = creds.use_tls
            self.use_ssl = creds.use_ssl
        return super().open()

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        creds = resolve_smtp_credentials()
        default_from = resolve_default_from_email() if creds else ""
        env_defaults = {
            (getattr(settings, "DEFAULT_FROM_EMAIL", "") or "").strip().lower(),
            (getattr(settings, "EMAIL_HOST_USER", "") or "").strip().lower(),
            "no-reply@flyoci.local",
        }
        env_defaults.discard("")

        if default_from:
            for message in email_messages:
                current = (getattr(message, "from_email", None) or "").strip()
                if not current or current.lower() in env_defaults:
                    message.from_email = default_from

        return super().send_messages(email_messages)
