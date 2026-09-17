"""SMTP backend that prefers admin-managed MailCredential over EMAIL_* env."""

from __future__ import annotations

import ssl

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend as DjangoSMTPEmailBackend
from django.utils.functional import cached_property

from core.mail_credentials import resolve_default_from_email, resolve_smtp_credentials


def _smtp_ssl_context() -> ssl.SSLContext:
    """TLS context that still verifies Gmail, but works on Python 3.13+."""
    context = ssl.create_default_context()
    # Python 3.13/3.14 enable VERIFY_X509_STRICT, which rejects some public CAs
    # (including Google) whose basicConstraints is not marked critical.
    strict_flag = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if strict_flag:
        context.verify_flags &= ~strict_flag
    return context


class DatabaseCredentialsEmailBackend(DjangoSMTPEmailBackend):
    """
    On open(), apply active default mailbox host/user/password when present.
    Falls back to EMAIL_HOST / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD otherwise.
    """

    @cached_property
    def ssl_context(self):
        if self.ssl_certfile or self.ssl_keyfile:
            context = ssl.SSLContext(protocol=ssl.PROTOCOL_TLS_CLIENT)
            context.load_cert_chain(self.ssl_certfile, self.ssl_keyfile)
        else:
            context = _smtp_ssl_context()
        return context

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
