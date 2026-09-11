from pathlib import Path
from uuid import uuid4

from django.db import models
from django.utils import timezone
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction


def _easyfly_upload_to(folder: str):
    def _upload_to(instance, filename):
        suffix = Path((filename or "").strip()).suffix.lower()
        return f"easyfly/{folder}/{timezone.now().strftime('%Y%m%d%H%M%S')}_{uuid4().hex}{suffix}"

    return _upload_to


class ReferenceSequence(models.Model):
    prefix = models.CharField(max_length=20, unique=True, primary_key=True)
    last_seq = models.PositiveIntegerField(default=0)

    @classmethod
    def get_next(cls, prefix: str, seed_fn=None) -> int:
        with transaction.atomic():
            seq, created = cls.objects.select_for_update().get_or_create(prefix=prefix)
            if created and seed_fn:
                seq.last_seq = seed_fn(prefix)
            seq.last_seq += 1
            seq.save(update_fields=['last_seq'])
            return seq.last_seq



class User(models.Model):
    ROLE_CHOICES = [
        ('customer', 'Customer'),
        ('admin', 'Admin'),
        ('ops_manager', 'Operations Manager'),
        ('case_processor', 'Case Processor'),
        ('reviewer', 'Reviewer'),
        ('support_agent', 'Support Agent'),
    ]

    COUNTRY_CHOICES = [
        ('UK', 'United Kingdom'),
        ('US', 'United States'),
        ('OTHER', 'Other'),
    ]
    
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    phone_number = models.CharField(max_length=20, blank=True)
    role = models.CharField(max_length=30, choices=ROLE_CHOICES, default='customer')
    country = models.CharField(max_length=100, choices=COUNTRY_CHOICES, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    nationality = models.CharField(max_length=100, blank=True)
    is_eligible = models.BooleanField(null=True, blank=True)
    eligibility_status = models.CharField(max_length=50, blank=True)
    evisa_registration_snapshot = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_activity = models.DateTimeField(null=True, blank=True, help_text="Track idle timeout for JWT")

    class Meta:
        db_table = 'users'
        verbose_name_plural = 'Users'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.email})"


class Category(models.Model):
    """Service catalog category (OCI, e-Visa, Passport, etc.)."""

    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64, unique=True, db_index=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "service_categories"
        verbose_name = "Category"
        verbose_name_plural = "Categories"
        ordering = ["display_order", "name"]

    def __str__(self):
        return self.name


class Service(models.Model):
    SERVICE_TYPE_CHOICES = [
        # OCI
        ("new_oci", "New OCI"),
        ("oci_renewal", "OCI Renewal"),
        ("oci_update", "OCI Update (Gratis)"),
        ("oci_link_passport", "OCI link current passport"),
        ("oci_through_spouse", "OCI through spouse"),
        ("e_oci", "e-OCI"),
        ("oci_surrender_bundle", "Surrender and OCI bundle"),
        # Indian Passport
        ("passport_services", "Passport services"),
        ("passport_renewal", "Passport renewal"),
        ("birth_reg_minor_passport", "Birth registration and minor passport"),
        ("surrender_indian_passport", "Surrender of Indian passport"),
        ("police_clearance", "Police clearance certificate"),
        # Indian Visa
        ("evisa_30days", "30 days e-Visa"),
        ("evisa_1year", "1 year e-Visa"),
        ("evisa_5year", "5 year e-Visa"),
        ("evisa_business", "Business e-Visa"),
        ("evisa_medical", "Medical e-Visa"),
        # Apostille
        ("apostille", "Apostille Services"),
        ("apostille_marriage", "Marriage certificate"),
        ("apostille_birth", "Birth certificate"),
        ("apostille_death", "Death certificate"),
        # Others
        ("uk_passport_renewal", "UK passport renewal"),
        ("morocco_turkey_evisa", "Morocco or Turkey e-Visa"),
        ("express_file", "Express file"),
        # Uncategorized / legacy workflows
        ("pan_card", "PAN CARD SERVICE"),
        ("document_audit", "Assessment"),
        ("combo", "Combo Package"),
    ]

    # Production MySQL `services.id` is INT (not BIGINT). Keep AutoField so FKs match.
    id = models.AutoField(primary_key=True)
    service_name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True)
    base_fee = models.DecimalField(max_digits=10, decimal_places=2)
    government_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_fee = models.DecimalField(max_digits=10, decimal_places=2)
    audit_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=15.00,
        help_text="Document-audit fee (for audit service) or audit credit amount applied to this service.",
    )
    service_type = models.CharField(max_length=50, choices=SERVICE_TYPE_CHOICES)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="services",
        null=True,
        blank=True,
    )
    combo_components = models.ManyToManyField('self', through='ServiceCombo', symmetrical=False, related_name='included_in_combos', blank=True)
    processing_time_days = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    show_on_homepage = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Include this service in the homepage pricing teaser (limited by homepage preview count).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'services'
        verbose_name_plural = 'Services'
        ordering = ['service_name']

    def __str__(self):
        return self.service_name

    @staticmethod
    def category_slug_for_service_type(service_type: str) -> str | None:
        """Map service_type → category slug. Assessment / PAN stay uncategorized."""
        key = (service_type or "").strip().lower()
        if key in {"document_audit", "pan_card"}:
            return "oci" if key == "document_audit" else None
        if key == "apostille" or key.startswith("apostille_"):
            return "apostille"
        if key in {
            "passport_renewal",
            "passport_services",
            "birth_reg_minor_passport",
            "surrender_indian_passport",
            "police_clearance",
        }:
            return "passport"
        if key.startswith("evisa") or key == "morocco_turkey_evisa":
            return "evisa"
        if key in {"uk_passport_renewal", "express_file", "express"}:
            return "other"
        if "oci" in key:
            return "oci"
        return "other"

    # Backward-compatible alias used by older call sites / migrations.
    category_for_service_type = category_slug_for_service_type

    def default_fee_plan(self):
        plans = getattr(self, "fee_plans", None)
        if plans is None:
            return None
        default = plans.filter(is_active=True, is_default=True).order_by("display_order", "id").first()
        if default:
            return default
        return plans.filter(is_active=True).order_by("display_order", "id").first()

    def save(self, *args, **kwargs):
        # Category is optional — do not auto-assign from service_type.
        super().save(*args, **kwargs)


class FeePlan(models.Model):
    """Per-service fee tier. Most services have a single default plan today."""

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="fee_plans")
    plan_code = models.CharField(max_length=64)
    label = models.CharField(max_length=128)
    fee = models.DecimalField(max_digits=10, decimal_places=2)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "fee_plans"
        ordering = ["display_order", "id"]
        verbose_name = "Fee plan"
        verbose_name_plural = "Fee plans"
        constraints = [
            models.UniqueConstraint(fields=["service", "plan_code"], name="uniq_fee_plan_service_code"),
        ]

    def __str__(self):
        return f"{self.service.service_type}:{self.plan_code}"


class OriginCountry(models.Model):
    """Homepage country cards — apply for Indian services from these countries."""

    country_code = models.CharField(
        max_length=8,
        help_text="Short code shown in badge, e.g. USA, UK, CA.",
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(
        max_length=160,
        unique=True,
        db_index=True,
        blank=True,
        default="",
        help_text="Public page path segment, e.g. american-citizens → /visa/india/american-citizens",
    )
    destination_code = models.CharField(max_length=8, default="IN")
    service_label = models.CharField(
        max_length=120,
        blank=True,
        default="Indian e-Visa",
        help_text="Primary link label under the country name.",
    )
    href = models.CharField(
        max_length=255,
        blank=True,
        default="/services/indian-evisa",
        help_text="Fallback CTA path when slug is empty. Public cards prefer /visa/india/{slug}.",
    )
    secondary_label = models.CharField(max_length=120, blank=True)
    secondary_href = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="origin-countries/", blank=True, null=True)
    image_url = models.URLField(blank=True, help_text="Optional external thumbnail URL.")
    page_title = models.CharField(
        max_length=255,
        blank=True,
        help_text="Country landing hero title, e.g. Indian Visa for American Citizens.",
    )
    page_subtitle = models.TextField(
        blank=True,
        help_text="Country landing hero supporting copy.",
    )
    faqs = models.JSONField(
        default=list,
        blank=True,
        help_text='[{"question": "...", "answer": "..."}]',
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="origin_countries",
        help_text="Optional linked catalog service — used to resolve href dynamically.",
    )
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "origin_countries"
        verbose_name = "Origin country"
        verbose_name_plural = "Origin countries"
        ordering = ["display_order", "name"]

    def __str__(self):
        return f"{self.name} ({self.country_code})"


class OriginCountryVisaOption(models.Model):
    """Per-nationality e-Visa plan card (Visament-style label/fee/copy)."""

    origin_country = models.ForeignKey(
        OriginCountry,
        on_delete=models.CASCADE,
        related_name="visa_options",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.CASCADE,
        related_name="origin_country_visa_options",
    )
    label = models.CharField(max_length=160)
    fee = models.DecimalField(max_digits=10, decimal_places=2)
    entries = models.CharField(max_length=64, blank=True, default="")
    max_stay = models.CharField(max_length=64, blank=True, default="")
    validity = models.CharField(max_length=64, blank=True, default="")
    travel_purpose = models.CharField(max_length=64, blank=True, default="Tourism")
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "origin_country_visa_options"
        ordering = ["display_order", "id"]
        verbose_name = "Origin country visa option"
        verbose_name_plural = "Origin country visa options"
        constraints = [
            models.UniqueConstraint(
                fields=["origin_country", "service"],
                name="uniq_origin_country_visa_option_service",
            ),
        ]

    def __str__(self):
        return f"{self.origin_country.country_code}:{self.label}"


class HomepageModule(models.Model):
    """Ordered homepage sections — drag-and-drop order managed from admin."""

    key = models.SlugField(max_length=64, unique=True, db_index=True)
    label = models.CharField(max_length=120)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "homepage_modules"
        verbose_name = "Homepage module"
        verbose_name_plural = "Homepage modules"
        ordering = ["display_order", "id"]

    def __str__(self):
        return f"{self.label} ({self.key})"


class HomepageSettings(models.Model):
    """Singleton homepage content settings (id=1)."""

    pricing_preview_count = models.PositiveIntegerField(
        default=6,
        help_text="How many service fee cards to show on the homepage pricing teaser.",
    )
    pricing_title = models.CharField(
        max_length=160,
        blank=True,
        default="Our services & fees",
    )
    pricing_subtitle = models.CharField(
        max_length=320,
        blank=True,
        default="Transparent pricing, clearly separated from government fees where they apply.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "homepage_settings"
        verbose_name = "Homepage settings"
        verbose_name_plural = "Homepage settings"

    def __str__(self):
        return "Homepage settings"

    @classmethod
    def get_solo(cls):
        row, _ = cls.objects.get_or_create(
            id=1,
            defaults={
                "pricing_preview_count": 6,
                "pricing_title": "Our services & fees",
                "pricing_subtitle": "Transparent pricing, clearly separated from government fees where they apply.",
            },
        )
        return row


class MailCredential(models.Model):
    """SMTP mailbox credentials managed from admin (password stored encrypted)."""

    ROUTING_SUPPORT = "support"
    ROUTING_CHOICES = [
        (ROUTING_SUPPORT, "Support"),
    ]

    label = models.CharField(max_length=120, blank=True, default="")
    email = models.EmailField(db_index=True)
    smtp_host = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Leave blank to use EMAIL_HOST from the server environment.",
    )
    smtp_port = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Leave blank to use EMAIL_PORT. 465 = SSL, 587 = STARTTLS.",
    )
    password_encrypted = models.TextField(blank=True, default="")
    routing_key = models.CharField(
        max_length=40,
        choices=ROUTING_CHOICES,
        default=ROUTING_SUPPORT,
        db_index=True,
    )
    is_default = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Use for outgoing mail (default sender).",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mail_credentials"
        verbose_name = "Mail credential"
        verbose_name_plural = "Mail credentials"
        ordering = ["-is_default", "label", "email", "id"]

    def __str__(self):
        name = (self.label or "").strip() or self.email
        return f"{name} ({self.routing_key})"

    @property
    def has_password(self) -> bool:
        return bool((self.password_encrypted or "").strip())


class DocumentRequirement(models.Model):
    """Per-service document catalog row (required/optional checklist items)."""

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="document_requirements")
    code = models.CharField(
        max_length=64,
        help_text="Stable checklist id used by upload UI (e.g. passport, old-oci).",
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    mistakes = models.TextField(blank=True, help_text="Common mistakes shown in the audit journey.")
    sample = models.TextField(blank=True, help_text="Sample guidance shown in the audit journey.")
    is_mandatory = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True)
    # Upload specs enforced on the frontend (and optionally backend later).
    # Empty list = default PDF/JPG/PNG. Extensions stored lowercase without dots.
    allowed_file_types = models.JSONField(
        default=list,
        blank=True,
        help_text='Allowed extensions, e.g. ["pdf","jpg","png"]. Empty = PDF/JPG/PNG default.',
    )
    max_file_size_mb = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Max upload size in MB. Blank = no max-size check on the client.",
    )
    # When set, document is only required if the questionnaire answer matches.
    show_when_question_code = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="ServiceQuestion.code that gates this document. Blank = always show.",
    )
    show_when_value = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Answer value that must match (exact). Blank with a question code = any non-empty answer.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "document_requirements"
        ordering = ["display_order", "id"]
        verbose_name = "Document requirement"
        verbose_name_plural = "Document requirements"
        constraints = [
            models.UniqueConstraint(fields=["service", "code"], name="uniq_document_requirement_service_code"),
        ]

    def __str__(self):
        return f"{self.service.service_type}:{self.code}"

    def matches_answers(self, answers: dict | None) -> bool:
        """Show when this document has no question gate, or the customer's answer matches it."""
        qcode = (self.show_when_question_code or "").strip()
        if not qcode:
            return True
        answers = answers or {}
        raw = answers.get(qcode)
        if raw is None:
            raw = answers.get(qcode.replace("-", "_")) or answers.get(qcode.replace("_", ""))
        value = "" if raw is None else str(raw).strip()
        expected = (self.show_when_value or "").strip()
        if not expected:
            return bool(value)
        if value == expected:
            return True
        if value.lower() == expected.lower():
            return True
        expected_parts = [part.strip() for part in expected.split(",") if part.strip()]
        if len(expected_parts) > 1:
            return any(value.lower() == part.lower() for part in expected_parts)
        if len(expected) >= 4 and expected.lower() in value.lower():
            return True
        return False


class ServiceQuestion(models.Model):
    """Per-service smart questionnaire item (admin-editable, drives conditional documents)."""

    QUESTION_TYPE_CHOICES = [
        ("single", "Single choice"),
        ("yes_no", "Yes / No"),
        ("text", "Free text"),
        ("date", "Date picker"),
        ("country", "Country → State"),
    ]

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="questions")
    code = models.CharField(
        max_length=64,
        help_text="Stable answer key (e.g. journeyType, nameChanged).",
    )
    label = models.CharField(max_length=512)
    question_type = models.CharField(max_length=16, choices=QUESTION_TYPE_CHOICES, default="single")
    options = models.JSONField(
        default=list,
        blank=True,
        help_text="List of option strings for single/yes_no questions.",
    )
    depends_on_code = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Parent question code (e.g. country). When set, this question is shown after the parent is answered.",
    )
    options_by_answer = models.JSONField(
        default=dict,
        blank=True,
        help_text='Cascading choices: map parent answer → list of options, e.g. {"United Kingdom": ["England", "Scotland"]}.',
    )
    help_text = models.CharField(max_length=512, blank=True, default="")
    is_required = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "service_questions"
        ordering = ["display_order", "id"]
        verbose_name = "Service question"
        verbose_name_plural = "Service questions"
        constraints = [
            models.UniqueConstraint(fields=["service", "code"], name="uniq_service_question_service_code"),
        ]

    def __str__(self):
        return f"{self.service.service_type}:{self.code}"


class ServiceReminder(models.Model):
    """Admin-configured email reminder for a service (send after N days)."""

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="reminders")
    title = models.CharField(max_length=120, help_text="Short label for admin list.")
    delay_days = models.PositiveIntegerField(
        help_text="Send this many days after the application is started.",
    )
    email_subject = models.CharField(max_length=255)
    email_body = models.TextField(help_text="Plain text message. Placeholders: {reference_number}, {service_name}, {customer_name}.")
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "service_reminders"
        ordering = ["display_order", "id"]
        verbose_name = "Service reminder"
        verbose_name_plural = "Service reminders"

    def __str__(self):
        return f"{self.service.service_type}:{self.title} ({self.delay_days}d)"


class ServiceReminderSendLog(models.Model):
    """Dedup log — one send per reminder per application."""

    reminder = models.ForeignKey(ServiceReminder, on_delete=models.CASCADE, related_name="send_logs")
    application = models.ForeignKey("Application", on_delete=models.CASCADE, related_name="reminder_send_logs")
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "service_reminder_send_logs"
        ordering = ["-sent_at"]
        verbose_name = "Service reminder send log"
        verbose_name_plural = "Service reminder send logs"
        constraints = [
            models.UniqueConstraint(
                fields=["reminder", "application"],
                name="uniq_service_reminder_send_reminder_application",
            ),
        ]

    def __str__(self):
        return f"reminder={self.reminder_id} app={self.application_id}"


class PaymentReminderLog(models.Model):
    """Log of payment reminders sent by staff from the pending payments report."""

    CHANNEL_CHOICES = [
        ("email", "Email"),
        ("sms", "SMS"),
        ("whatsapp", "WhatsApp"),
    ]

    application = models.ForeignKey(
        "Application",
        on_delete=models.CASCADE,
        related_name="payment_reminder_logs",
    )
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES, default="email")
    message = models.TextField(blank=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_by = models.ForeignKey(
        "StaffUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_payment_reminders",
    )

    class Meta:
        db_table = "payment_reminder_logs"
        ordering = ["-sent_at"]
        verbose_name = "Payment reminder log"
        verbose_name_plural = "Payment reminder logs"

    def __str__(self):
        return f"app={self.application_id} channel={self.channel} at={self.sent_at}"


class Country(models.Model):
    """Geographic service-hub country (distinct from OriginCountry nationality pages)."""

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=64, unique=True, db_index=True)
    currency_code = models.CharField(max_length=8, default="USD")
    currency_symbol = models.CharField(max_length=8, default="$")
    is_active = models.BooleanField(default=True, db_index=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hub_countries"
        ordering = ["display_order", "name"]
        verbose_name = "Service hub country"
        verbose_name_plural = "Service hub countries"

    def __str__(self):
        return self.name


class City(models.Model):
    """City under a service-hub country (overrides country offerings when present)."""

    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="cities")
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=64, unique=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hub_cities"
        ordering = ["display_order", "name"]
        verbose_name = "Service hub city"
        verbose_name_plural = "Service hub cities"

    def __str__(self):
        return f"{self.name} ({self.country.slug})"


class CountryServiceOffering(models.Model):
    """Per-country pricing/timing for a catalog Service."""

    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="service_offerings")
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="country_offerings")
    govt_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    service_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    audit_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Country override for assessment fee. Blank = use Service.audit_fee.",
    )
    processing_time = models.CharField(max_length=64, blank=True, default="")
    validity = models.CharField(max_length=64, blank=True, default="")
    is_popular = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hub_country_service_offerings"
        ordering = ["display_order", "id"]
        verbose_name = "Country service offering"
        verbose_name_plural = "Country service offerings"
        constraints = [
            models.UniqueConstraint(
                fields=["country", "service"],
                name="uniq_hub_country_service_offering",
            ),
        ]

    def __str__(self):
        return f"{self.country.slug}:{self.service.service_type}"


class CityServiceOffering(models.Model):
    """Optional city-level override of country offering fees/timing."""

    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name="service_offerings")
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="city_offerings")
    govt_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    service_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    processing_time = models.CharField(max_length=64, blank=True, default="")
    validity = models.CharField(max_length=64, blank=True, default="")
    is_popular = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "hub_city_service_offerings"
        ordering = ["display_order", "id"]
        verbose_name = "City service offering"
        verbose_name_plural = "City service offerings"
        constraints = [
            models.UniqueConstraint(
                fields=["city", "service"],
                name="uniq_hub_city_service_offering",
            ),
        ]

    def __str__(self):
        return f"{self.city.slug}:{self.service.service_type}"

    def save(self, *args, **kwargs):
        """On create, pre-fill blank fields from the parent country's offering."""
        creating = self.pk is None
        if creating and self.city_id and self.service_id:
            parent = CountryServiceOffering.objects.filter(
                country_id=self.city.country_id,
                service_id=self.service_id,
            ).first()
            if parent:
                if self.govt_fee is None:
                    self.govt_fee = parent.govt_fee
                if self.service_fee in (None, 0) and parent.service_fee is not None:
                    self.service_fee = parent.service_fee
                if not (self.processing_time or "").strip():
                    self.processing_time = parent.processing_time or ""
                if not (self.validity or "").strip():
                    self.validity = parent.validity or ""
                if not self.is_popular and parent.is_popular:
                    self.is_popular = parent.is_popular
        super().save(*args, **kwargs)


class ServiceCombo(models.Model):
    id = models.AutoField(primary_key=True)
    from_service = models.ForeignKey('Service', on_delete=models.CASCADE, related_name='+')
    to_service = models.ForeignKey('Service', on_delete=models.CASCADE, related_name='+')

    class Meta:
        db_table = 'service_combos'


class ComboGroup(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='combo_groups')
    combo_service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, blank=True, related_name='combo_purchases')
    reference_number = models.CharField(max_length=100, unique=True)
    total_amount_pence = models.PositiveIntegerField()
    payment_confirmed = models.BooleanField(default=False)
    payment_order_id = models.CharField(max_length=255, blank=True)
    full_payment_status = models.CharField(max_length=50, blank=True)
    payment_id = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'combo_groups'
        verbose_name_plural = 'Combo Groups'
        ordering = ['-created_at']

    def __str__(self):
        return f"Combo {self.reference_number}"


class Application(models.Model):
    CASE_TYPE_CHOICES = [
        ('oci', 'OCI'),
        ('evisa', 'E-Visa'),
        ('passport', 'Passport'),
        ('apostille', 'Apostille'),
        ('other', 'Other'),
    ]

    AUDIT_RESULT_CHOICES = [
        ('pending', 'Pending'),
        ('green', 'Green'),
        ('amber', 'Amber'),
        ('red', 'Red'),
    ]

    PAYMENT_TRACKING_CHOICES = [
        ('pending', 'Pending'),
        ('created', 'Created'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
    ]

    STAGE_CHOICES = [
        ('registered', 'Registered'),
        ('email_confirmed', 'Email Confirmed'),
        ('payment_pending', 'Payment Pending'),
        ('paid', 'Payment Confirmed'),
        ('audit_pending', 'Assessment Pending'),
        ('docs_received', 'Documents Received'),
        ('initial_review', 'Initial Review'),
        ('in_preparation', 'In Preparation'),
        ('submitted', 'Submitted'),
        ('decision_received', 'Decision Received'),
        ('closed', 'Closed'),
        ('correction_requested', 'Correction Requested'),
    ]

    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('audit_pending', 'Assessment Pending'),
        ('pending_quote', 'Pending Quote'),
        ('quoted', 'Quoted'),
        ('submitted', 'Submitted'),
        ('under_review', 'Under Review'),
        ('correction_requested', 'Correction Requested'),
        ('reuploaded_pending_review', 'Reuploaded Pending Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('payment_pending', 'Payment Pending'),
        ('payment_received', 'Payment Received'),
        ('final_submission_pending', 'Final Submission Pending'),
        ('processing', 'Processing'),
        ('paid', 'Paid'),
        ('completed', 'Completed'),
        ('dispatched', 'Dispatched'),
    ]

    QUOTE_STATUS_CHOICES = [
        ('PENDING_QUOTE', 'Pending Quote'),
        ('QUOTED', 'Quoted'),
        ('QUOTE_ACCEPTED', 'Quote Accepted'),
        ('PAID', 'Paid'),
        ('EXPIRED', 'Expired'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='applications')
    combo_group = models.ForeignKey(ComboGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='applications')
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_applications',
        help_text="Customer who started the order when the application belongs to a verified co-applicant email.",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='applications',
        help_text="Catalog service. Null if the service was deleted from the admin catalog.",
    )
    case_type = models.CharField(max_length=20, choices=CASE_TYPE_CHOICES, default='oci')
    file_number = models.CharField(max_length=30, unique=True, null=True, blank=True)
    current_stage = models.CharField(max_length=40, choices=STAGE_CHOICES, default='registered')
    kanban_stage = models.CharField(max_length=40, null=True, blank=True, help_text='UI-only Kanban stage persistence field')
    application_status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='draft')
    reference_number = models.CharField(max_length=100, unique=True)
    consent_captured = models.BooleanField(default=False)
    consent_timestamp = models.DateTimeField(null=True, blank=True)
    consent_ip = models.GenericIPAddressField(null=True, blank=True)
    email_confirmed = models.BooleanField(default=False)
    email_confirmed_at = models.DateTimeField(null=True, blank=True)
    email_otp = models.CharField(max_length=6, blank=True)
    email_otp_expires = models.DateTimeField(null=True, blank=True)
    email_otp_resend_count = models.IntegerField(default=0, help_text="Number of times OTP was resent (max 1)")
    email_otp_last_resend_at = models.DateTimeField(null=True, blank=True, help_text="Last time OTP was resent")
    magic_link_token = models.CharField(max_length=255, blank=True, unique=True, help_text="Token for passwordless login")
    magic_link_expires = models.DateTimeField(null=True, blank=True, help_text="When magic link expires")
    payment_confirmed = models.BooleanField(default=False)
    payment_confirmed_at = models.DateTimeField(null=True, blank=True)
    audit_fee_pence = models.PositiveIntegerField(
        default=0,
        help_text="Early assessment fee in pence (0 = not offered; customer pays full service fee).",
    )
    audit_fee_paid = models.BooleanField(default=False)
    audit_fee_paid_at = models.DateTimeField(null=True, blank=True)
    audit_payment_order_id = models.CharField(max_length=255, blank=True)
    audit_payment_id = models.CharField(max_length=255, blank=True)
    audit_payment_status = models.CharField(max_length=50, choices=PAYMENT_TRACKING_CHOICES, default='pending')
    audit_skipped = models.BooleanField(default=False)
    audit_skip_disclaimer_accepted = models.BooleanField(default=False)
    audit_skipped_at = models.DateTimeField(null=True, blank=True)
    audit_result = models.CharField(max_length=20, choices=AUDIT_RESULT_CHOICES, default='pending')
    auditor_notes = models.TextField(blank=True)
    flagged_documents = models.JSONField(default=list, blank=True)
    correction_requested_at = models.DateTimeField(null=True, blank=True)
    correction_resubmitted_at = models.DateTimeField(null=True, blank=True)
    last_reuploaded_at = models.DateTimeField(null=True, blank=True)
    audit_logs = models.JSONField(default=list, blank=True)
    service_total_pence = models.PositiveIntegerField(default=0)
    audit_credit_pence = models.PositiveIntegerField(default=1500)
    amount_due_pence = models.PositiveIntegerField(default=0)
    # Immutable checkout snapshot of selected FeePlan (set once at lock time; never rewrite paid cases).
    fee_plan_code = models.CharField(max_length=64, blank=True, default="")
    fee_plan_fee_pence = models.PositiveIntegerField(null=True, blank=True)
    quoted_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    quote_currency = models.CharField(max_length=3, default='GBP', blank=True)
    review_note = models.TextField(blank=True, help_text='Customer-visible review note for Apostille/public tracking')
    internal_admin_notes = models.TextField(blank=True, help_text='Internal admin notes (not exposed on public track)')
    delivery_name = models.CharField(max_length=255, blank=True)
    delivery_address_line1 = models.CharField(max_length=255, blank=True)
    delivery_address_line2 = models.CharField(max_length=255, blank=True)
    delivery_city = models.CharField(max_length=120, blank=True)
    delivery_postcode = models.CharField(max_length=30, blank=True)
    delivery_country = models.CharField(max_length=120, blank=True)
    delivery_special_instructions = models.TextField(blank=True)
    # Hub country slug used for catalog checkout price overrides (not apostille delivery).
    pricing_country_slug = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        help_text="Selected pricing country slug (hub Country.slug). Empty = base Service fees.",
    )
    final_submission_completed = models.BooleanField(default=False)
    quote_amount_pence = models.PositiveIntegerField(null=True, blank=True)
    quote_notes = models.TextField(blank=True)
    quote_status = models.CharField(max_length=20, choices=QUOTE_STATUS_CHOICES, default='PENDING_QUOTE')
    quote_set_at = models.DateTimeField(null=True, blank=True)
    quote_expires_at = models.DateTimeField(null=True, blank=True)
    full_payment_order_id = models.CharField(max_length=255, blank=True)
    full_payment_id = models.CharField(max_length=255, blank=True)
    full_payment_status = models.CharField(max_length=50, choices=PAYMENT_TRACKING_CHOICES, default='pending')
    full_payment_paid_at = models.DateTimeField(null=True, blank=True)
    intended_arrival_date = models.DateField(null=True, blank=True)
    port_of_entry = models.CharField(max_length=255, blank=True)
    address_in_india = models.TextField(blank=True)
    emergency_contact = models.CharField(max_length=255, blank=True)
    tracking_otp = models.CharField(max_length=6, blank=True)
    tracking_otp_expires = models.DateTimeField(null=True, blank=True)
    has_prior_evisa = models.BooleanField(null=True, blank=True, help_text="Whether applicant disclosed holding a prior Indian e-Visa")
    prior_evisa_type = models.CharField(max_length=50, blank=True, help_text="Disclosed existing e-Visa type: evisa_30days, evisa_1year, evisa_5year")
    prior_evisa_start_date = models.DateField(null=True, blank=True, help_text="Start date of current valid e-Visa")
    prior_evisa_end_date = models.DateField(null=True, blank=True, help_text="Calculated end date of current valid e-Visa")
    prior_evisa_disclosed_at = models.DateTimeField(null=True, blank=True, help_text="Timestamp when prior e-Visa was disclosed")
    application_date = models.DateTimeField(auto_now_add=True)
    submission_date = models.DateTimeField(null=True, blank=True)
    approval_date = models.DateTimeField(null=True, blank=True)
    completion_date = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    documents_deleted = models.BooleanField(default=False)
    documents_deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'applications'
        verbose_name_plural = 'Applications'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.reference_number} - {self.user.email}"

    def load_questionnaire_answers(self) -> dict[str, str]:
        logs = self.audit_logs if isinstance(getattr(self, "audit_logs", []), list) else []
        for entry in reversed(logs):
            if not isinstance(entry, dict):
                continue
            if str(entry.get("action") or "").strip() != "questionnaire_answers_saved":
                continue
            metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
            raw = metadata.get("answers")
            if not isinstance(raw, dict):
                return {}
            return {str(k).strip(): "" if v is None else str(v) for k, v in raw.items() if str(k).strip()}
        return {}


class MiscCharge(models.Model):
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("sent", "Sent"),
        ("paid", "Paid"),
        ("cancelled", "Cancelled"),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="misc_charges")
    description = models.CharField(max_length=500)
    amount_pence = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft", db_index=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="misc_charges_created",
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    stripe_session_id = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "misc_charges"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["application", "status"]),
        ]

    def __str__(self):
        return f"MiscCharge #{self.pk} · {self.application.reference_number} · {self.status}"


class Document(models.Model):
    VERIFICATION_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('needs_correction', 'Needs Correction'),
    ]

    DOCUMENT_TYPES = [
        ('passport', 'Passport'),
        ('proof_of_address', 'Proof of Address'),
        ('old_oci', 'Old OCI Card'),
        ('birth_certificate', 'Birth Certificate'),
        ('marriage_certificate', 'Marriage Certificate'),
        ('divorce_decree', 'Divorce Decree'),
        ('photograph', 'Photograph'),
        ('signature', 'Signature'),
        ('affidavit', 'Affidavit'),
        ('apostille', 'Apostille'),
        ('other', 'Other'),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='documents')
    document_type = models.CharField(max_length=100, choices=DOCUMENT_TYPES)
    document_name = models.CharField(max_length=255, blank=True)
    original_filename = models.CharField(max_length=255, blank=True)
    stored_filename = models.CharField(max_length=255, blank=True)
    file_path = models.CharField(max_length=500, blank=True)
    is_encrypted = models.BooleanField(default=False)
    encryption_algorithm = models.CharField(max_length=50, blank=True)
    file_size = models.IntegerField(null=True, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)
    upload_date = models.DateTimeField(auto_now_add=True)
    verification_status = models.CharField(max_length=50, choices=VERIFICATION_STATUS_CHOICES, default='pending')
    verification_notes = models.TextField(blank=True)
    issue_reason = models.TextField(blank=True)
    required_action = models.TextField(blank=True)
    issue_priority = models.CharField(max_length=20, choices=[('high', 'High'), ('medium', 'Medium'), ('low', 'Low')], default='medium')
    issue_last_updated = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_documents')
    verified_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'documents'
        verbose_name_plural = 'Documents'
        ordering = ['-upload_date']

    def __str__(self):
        return f"{self.document_type} - {self.application.reference_number}"


class DocumentDeletionRequest(models.Model):
    """User request to purge application documents after service completion."""

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_EXECUTED = "executed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
        (STATUS_EXECUTED, "Executed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]
    EXECUTED_BY_USER = "user"
    EXECUTED_BY_STAFF = "staff"
    EXECUTED_BY_CHOICES = [
        (EXECUTED_BY_USER, "User"),
        (EXECUTED_BY_STAFF, "Staff"),
    ]

    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="document_deletion_requests",
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="document_deletion_requests")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    reason = models.TextField(blank=True, default="")
    reference_number = models.CharField(max_length=64, blank=True, default="", db_index=True)
    file_number = models.CharField(max_length=64, blank=True, default="", db_index=True)
    customer_email = models.EmailField(blank=True, default="", db_index=True)
    service_name = models.CharField(max_length=255, blank=True, default="")
    service_type = models.CharField(max_length=64, blank=True, default="", db_index=True)
    requested_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Last time staff were emailed (initial request or 2-day reminder).
    last_staff_notified_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # Stored as bigint id (no DB FK): staff_users.id is bigint while migration state
    # still treats StaffUser PK as AutoField, which breaks MySQL FK creation.
    reviewed_by_staff_id = models.PositiveBigIntegerField(null=True, blank=True, db_index=True)
    reviewed_by_name = models.CharField(max_length=255, blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True, default="")
    executed_at = models.DateTimeField(null=True, blank=True)
    executed_by = models.CharField(max_length=20, choices=EXECUTED_BY_CHOICES, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "document_deletion_requests"
        ordering = ["-requested_at", "-id"]
        indexes = [
            models.Index(fields=["status", "requested_at"]),
            models.Index(fields=["service_type", "status"]),
            models.Index(fields=["application", "status"]),
        ]

    def __str__(self):
        return f"Doc delete {self.reference_number or self.application_id} ({self.status})"


class AuditReport(models.Model):
    AUDIT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    OVERALL_STATUS_CHOICES = [
        ('pass', 'Pass'),
        ('needs_correction', 'Needs Correction'),
        ('incomplete', 'Incomplete'),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='audit_reports')
    audit_status = models.CharField(max_length=50, choices=AUDIT_STATUS_CHOICES, default='pending')
    overall_status = models.CharField(max_length=50, choices=OVERALL_STATUS_CHOICES, default='incomplete')
    audit_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    audit_date = models.DateTimeField(null=True, blank=True)
    auditor_notes = models.TextField(blank=True)
    audit_report_file = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'audit_reports'
        verbose_name_plural = 'Audit Reports'
        ordering = ['-created_at']

    def __str__(self):
        return f"Audit - {self.application.reference_number}"


class AuditFinding(models.Model):
    FINDING_TYPE_CHOICES = [
        ('pass', 'Pass'),
        ('fix', 'Fix'),
        ('missing', 'Missing'),
        ('additional_required', 'Additional Required'),
    ]

    PRIORITY_CHOICES = [
        ('high', 'High'),
        ('medium', 'Medium'),
        ('low', 'Low'),
    ]

    audit_report = models.ForeignKey(AuditReport, on_delete=models.CASCADE, related_name='findings')
    document = models.ForeignKey(Document, on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_findings')
    finding_type = models.CharField(max_length=50, choices=FINDING_TYPE_CHOICES)
    finding_description = models.TextField()
    required_action = models.CharField(max_length=500, blank=True)
    priority = models.CharField(max_length=50, choices=PRIORITY_CHOICES, default='medium')
    resolved = models.BooleanField(default=False)
    resolution_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'audit_findings'
        verbose_name_plural = 'Audit Findings'
        ordering = ['-priority', '-created_at']

    def __str__(self):
        return f"{self.finding_type} - {self.audit_report.application.reference_number}"


class Order(models.Model):
    ORDER_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='orders')
    order_number = models.CharField(max_length=100, unique=True)
    service_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    government_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    audit_credit = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    final_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Immutable FeePlan snapshot at order creation (e-Visa / Order-based checkouts).
    fee_plan_code = models.CharField(max_length=64, blank=True, default="")
    order_status = models.CharField(max_length=50, choices=ORDER_STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'orders'
        verbose_name_plural = 'Orders'
        ordering = ['-created_at']

    def __str__(self):
        return f"Order {self.order_number}"


class Payment(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('credit_card', 'Credit Card'),
        ('debit_card', 'Debit Card'),
        ('paypal', 'PayPal'),
        ('stripe', 'Stripe'),
        ('bank_transfer', 'Bank Transfer'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='payments')
    payment_method = models.CharField(max_length=50, choices=PAYMENT_METHOD_CHOICES)
    transaction_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_status = models.CharField(max_length=50, choices=PAYMENT_STATUS_CHOICES, default='pending')
    payment_date = models.DateTimeField(null=True, blank=True)
    gateway_response = models.TextField(blank=True)
    receipt_number = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'payments'
        verbose_name_plural = 'Payments'
        ordering = ['-created_at']

    def __str__(self):
        return f"Payment {self.transaction_id or self.id}"


class SupportTicket(models.Model):
    CATEGORY_CHOICES = [
        ('general_inquiry', 'General Inquiry'),
        ('document_help', 'Document Help'),
        ('payment_issue', 'Payment Issue'),
        ('status_update', 'Status Update'),
        ('other', 'Other'),
    ]

    PRIORITY_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
        ('urgent', 'Urgent'),
    ]

    STATUS_CHOICES = [
        ('open', 'Open'),
        ('in_progress', 'In Progress'),
        ('resolved', 'Resolved'),
        ('closed', 'Closed'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='support_tickets')
    application = models.ForeignKey(Application, on_delete=models.SET_NULL, null=True, blank=True, related_name='support_tickets')
    ticket_number = models.CharField(max_length=100, unique=True)
    subject = models.CharField(max_length=255)
    description = models.TextField()
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='general_inquiry')
    priority = models.CharField(max_length=50, choices=PRIORITY_CHOICES, default='medium')
    ticket_status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='open')
    assigned_to = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_tickets')
    response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'support_tickets'
        verbose_name_plural = 'Support Tickets'
        ordering = ['-priority', '-created_at']

    def __str__(self):
        return f"Ticket {self.ticket_number}"


class Testimonial(models.Model):
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='testimonials')
    application = models.ForeignKey(Application, on_delete=models.SET_NULL, null=True, blank=True, related_name='testimonials')
    testimonial_text = models.TextField()
    author_name = models.CharField(max_length=255, blank=True)
    service_type = models.CharField(max_length=100, blank=True)
    rating = models.IntegerField(choices=[(i, str(i)) for i in range(1, 6)])
    is_approved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'testimonials'
        verbose_name_plural = 'Testimonials'
        ordering = ['-created_at']

    def __str__(self):
        return f"Testimonial by {self.author_name or self.user.email}"


class BlogCategory(models.Model):
    """Public blog category (OCI guides, passport, visa, etc.)."""

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True, db_index=True)
    description = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "blog_categories"
        verbose_name = "Blog category"
        verbose_name_plural = "Blog categories"
        ordering = ["display_order", "name"]

    def __str__(self):
        return self.name


class BlogPost(models.Model):
    """CMS blog article — manageable from admin, shown on /blog and homepage."""

    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, db_index=True)
    category = models.ForeignKey(
        BlogCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="posts",
    )
    excerpt = models.TextField(blank=True, help_text="Short summary for cards and SEO.")
    content = models.TextField(help_text="HTML body with headings, lists, tables.")
    featured_image = models.ImageField(upload_to="blog/featured/", blank=True, null=True)
    featured_image_url = models.URLField(blank=True, help_text="Optional external image URL.")

    author_name = models.CharField(max_length=120, blank=True, default="FlyOCI Team")
    author_title = models.CharField(max_length=160, blank=True, default="Consular & OCI Services Expert")
    author_bio = models.TextField(blank=True)
    author_image = models.ImageField(upload_to="blog/authors/", blank=True, null=True)
    author_image_url = models.URLField(blank=True)

    read_time_minutes = models.PositiveSmallIntegerField(default=5)
    faqs = models.JSONField(default=list, blank=True, help_text='[{"question": "...", "answer": "..."}]')

    cta_title = models.CharField(max_length=200, blank=True)
    cta_body = models.TextField(blank=True)
    cta_button_text = models.CharField(max_length=80, blank=True, default="Consult an Expert")
    cta_button_url = models.CharField(max_length=255, blank=True, default="/contact")

    meta_title = models.CharField(max_length=255, blank=True)
    meta_description = models.CharField(max_length=320, blank=True)

    is_published = models.BooleanField(default=False, db_index=True)
    show_on_homepage = models.BooleanField(default=False, db_index=True)
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "blog_posts"
        verbose_name = "Blog post"
        verbose_name_plural = "Blog posts"
        ordering = ["-published_at", "-created_at"]

    def __str__(self):
        return self.title


# ============================================
# HIGH PRIORITY MODELS
# ============================================

class Lead(models.Model):
    SOURCE_CHOICES = [
        ('seo', 'SEO'),
        ('ads', 'Ads'),
        ('referral', 'Referral'),
        ('partner', 'Partner'),
        ('website', 'Website'),
        ('social_media', 'Social Media'),
        ('other', 'Other'),
    ]

    STATUS_CHOICES = [
        ('new', 'New'),
        ('contacted', 'Contacted'),
        ('qualified', 'Qualified'),
        ('converted', 'Converted'),
        ('rejected', 'Rejected'),
        ('lost', 'Lost'),
    ]

    SERVICE_CHOICES = [
        ('new_oci', 'New OCI Card'),
        ('oci_renewal', 'OCI Renewal'),
        ('oci_update', 'OCI Update'),
        ('evisa_1year', 'e-Visa 1 Year'),
        ('evisa_5year', 'e-Visa 5 Year'),
        ('passport_renewal', 'Passport Renewal'),
        ('not_sure', 'Not Sure'),
    ]

    full_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    nationality = models.CharField(max_length=100, blank=True)
    current_country = models.CharField(max_length=100, blank=True)
    service_interested = models.CharField(max_length=50, choices=SERVICE_CHOICES, default='not_sure')
    source = models.CharField(max_length=50, choices=SOURCE_CHOICES, default='website')
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='new')
    conversion_date = models.DateTimeField(null=True, blank=True)
    converted_to_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='converted_from_leads')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'leads'
        verbose_name_plural = 'Leads'
        ordering = ['-created_at']

    def __str__(self):
        return f"Lead - {self.full_name or self.email}"




class Task(models.Model):
    TASK_TYPE_CHOICES = [
        ('audit', 'Assessment'),
        ('document_review', 'Document Review'),
        ('form_filling', 'Form Filling'),
        ('form_review', 'Form Review'),
        ('submission', 'Submission'),
        ('delivery_follow_up', 'Delivery Follow-up'),
        ('other', 'Other'),
    ]

    STATUS_CHOICES = [
        ('new', 'New'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('blocked', 'Waiting'),
        ('cancelled', 'Cancelled'),
    ]

    PRIORITY_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
        ('urgent', 'Urgent'),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='tasks')
    assigned_to = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_tasks')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_tasks')
    assigned_staff = models.ForeignKey('StaffUser', on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_tasks')
    task_type = models.CharField(max_length=50, choices=TASK_TYPE_CHOICES)
    description = models.TextField()
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='new')
    priority = models.CharField(max_length=50, choices=PRIORITY_CHOICES, default='medium')
    deadline = models.DateTimeField(null=True, blank=True)
    sla_hours = models.IntegerField(null=True, blank=True)
    time_taken_minutes = models.IntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        'StaffUser',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='completed_tasks',
    )
    is_sla_breached = models.BooleanField(default=False)
    completion_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tasks'
        verbose_name_plural = 'Tasks'
        ordering = ['-priority', 'deadline']

    def __str__(self):
        return f"Task - {self.task_type} for {self.application.reference_number}"




class InternalChat(models.Model):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='internal_chats')
    sent_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='sent_chats')
    message_text = models.TextField()
    tagged_users = models.JSONField(default=list, blank=True, help_text="List of user IDs mentioned in @tags")
    attachment_file_path = models.CharField(max_length=500, blank=True)
    is_actionable = models.BooleanField(default=False, help_text="Flag if message requires action/response")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'internal_chats'
        verbose_name_plural = 'Internal Chats'
        ordering = ['-created_at']

    def __str__(self):
        return f"Chat - {self.application.reference_number} by {self.sent_by.email if self.sent_by else 'Unknown'}"


class StaffInternalMessage(models.Model):
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="staff_internal_messages",
    )
    sender = models.ForeignKey(
        "StaffUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_staff_internal_messages",
        db_constraint=False,
    )
    recipient = models.ForeignKey(
        "StaffUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="received_staff_internal_messages",
        db_constraint=False,
        help_text="Null = visible to all console staff",
    )
    message_text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "staff_internal_messages"
        verbose_name_plural = "Staff Internal Messages"
        ordering = ["-created_at"]

    def __str__(self):
        recipient_label = self.recipient.full_name if self.recipient else "All team"
        sender_label = self.sender.full_name if self.sender else "Unknown"
        return f"Staff note - {self.application.reference_number} ({sender_label} → {recipient_label})"


class ActivityLog(models.Model):
    ACTION_TYPE_CHOICES = [
        ('view', 'View'),
        ('create', 'Create'),
        ('update', 'Update'),
        ('delete', 'Delete'),
        ('download', 'Download'),
        ('export', 'Export'),
        ('login', 'Login'),
        ('logout', 'Logout'),
        ('send_email', 'Send Email'),
        ('send_whatsapp', 'Send WhatsApp'),
    ]

    ENTITY_TYPE_CHOICES = [
        ('application', 'Application'),
        ('document', 'Document'),
        ('payment', 'Payment'),
        ('order', 'Order'),
        ('user', 'User'),
        ('task', 'Task'),
        ('audit_report', 'Audit Report'),
    ]

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='activity_logs')
    application = models.ForeignKey(Application, on_delete=models.CASCADE, null=True, blank=True, related_name='activity_logs')
    action_type = models.CharField(max_length=50, choices=ACTION_TYPE_CHOICES)
    entity_type = models.CharField(max_length=50, choices=ENTITY_TYPE_CHOICES)
    entity_id = models.IntegerField(null=True, blank=True)
    change_description = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    device_info = models.CharField(max_length=500, blank=True)
    failed_login_attempt = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'activity_logs'
        verbose_name_plural = 'Activity Logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['application', '-created_at']),
        ]

    def __str__(self):
        return f"{self.action_type} - {self.entity_type} by {self.user.email if self.user else 'System'}"


class Invoice(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('sent', 'Sent'),
        ('unpaid', 'Unpaid'),
        ('partially_paid', 'Partially Paid'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled'),
    ]

    CURRENCY_CHOICES = [
        ('GBP', '£ British Pound'),
        ('USD', '$ US Dollar'),
        ('EUR', '€ Euro'),
        ('INR', '₹ Indian Rupee'),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='invoices')
    invoice_number = models.CharField(max_length=100, unique=True)
    issue_date = models.DateField(auto_now_add=True)
    due_date = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=10, choices=CURRENCY_CHOICES, default='GBP')
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='draft')
    pdf_file_path = models.CharField(max_length=500, blank=True)
    sent_to_email = models.EmailField(blank=True)
    sent_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'invoices'
        verbose_name_plural = 'Invoices'
        ordering = ['-created_at']

    def __str__(self):
        return f"Invoice {self.invoice_number}"


# ============================================
# MEDIUM PRIORITY MODELS
# ============================================

class SLAPolicy(models.Model):
    STAGE_CHOICES = [
        ('audit', 'Assessment'),
        ('document_review', 'Document Review'),
        ('form_filling', 'Form Filling'),
        ('submission', 'Submission'),
        ('delivery', 'Delivery'),
    ]

    stage_name = models.CharField(max_length=100, choices=STAGE_CHOICES)
    target_hours = models.IntegerField(help_text="Target completion time in hours")
    warning_hours = models.IntegerField(help_text="Alert threshold hours")
    escalation_users = models.JSONField(default=list, blank=True, help_text="List of user IDs to alert if breached")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'sla_policies'
        verbose_name_plural = 'SLA Policies'
        unique_together = ['stage_name']

    def __str__(self):
        return f"SLA - {self.stage_name} ({self.target_hours}h)"


class ComplianceRecord(models.Model):
    CONSENT_TYPE_CHOICES = [
        ('terms_and_conditions', 'Terms and Conditions'),
        ('privacy_policy', 'Privacy Policy'),
        ('data_processing', 'Data Processing'),
        ('marketing', 'Marketing'),
        ('communication', 'Communication'),
    ]

    STATUS_CHOICES = [
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('withdrawn', 'Withdrawn'),
        ('pending', 'Pending'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='compliance_records')
    application = models.ForeignKey(Application, on_delete=models.SET_NULL, null=True, blank=True, related_name='compliance_records')
    consent_type = models.CharField(max_length=50, choices=CONSENT_TYPE_CHOICES)
    consent_captured = models.BooleanField(default=False)
    consent_date = models.DateTimeField(null=True, blank=True)
    version_accepted = models.CharField(max_length=50, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'compliance_records'
        verbose_name_plural = 'Compliance Records'
        ordering = ['-created_at']

    def __str__(self):
        return f"Compliance - {self.user.email} - {self.consent_type}"


class TeamPerformance(models.Model):
    REPORT_PERIOD_CHOICES = [
        ('daily', 'Daily'),
        ('weekly', 'Weekly'),
        ('monthly', 'Monthly'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='performance_records')
    report_date = models.DateField()
    report_period = models.CharField(max_length=50, choices=REPORT_PERIOD_CHOICES, default='daily')
    tasks_assigned = models.IntegerField(default=0)
    tasks_completed = models.IntegerField(default=0)
    tasks_pending = models.IntegerField(default=0)
    avg_time_per_task_minutes = models.IntegerField(null=True, blank=True)
    accuracy_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text="Percentage 0-100")
    audits_passed = models.IntegerField(default=0)
    audits_failed = models.IntegerField(default=0)
    sla_breached_count = models.IntegerField(default=0)
    customer_satisfaction_rating = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True, help_text="1-5 rating")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'team_performance'
        verbose_name_plural = 'Team Performance'
        ordering = ['-report_date']
        unique_together = ['user', 'report_date', 'report_period']

    def __str__(self):
        return f"Performance - {self.user.email} ({self.report_date})"


class WorkflowStage(models.Model):
    STAGE_CHOICES = [
        ('new_lead', 'New Lead'),
        ('audit_pending', 'Assessment Pending'),
        ('audit_completed', 'Audit Completed'),
        ('docs_required', 'Docs Required'),
        ('payment_pending', 'Payment Pending'),
        ('form_filling', 'Form Filling'),
        ('review_pending', 'Review Pending'),
        ('ready_for_submission', 'Ready for Submission'),
        ('submitted', 'Submitted'),
        ('delivered', 'Delivered'),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='workflow_stages')
    stage_name = models.CharField(max_length=50, choices=STAGE_CHOICES)
    entered_date = models.DateTimeField(auto_now_add=True)
    exited_date = models.DateTimeField(null=True, blank=True)
    duration_hours = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    blocked_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'workflow_stages'
        verbose_name_plural = 'Workflow Stages'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.stage_name} - {self.application.reference_number}"


# ============================================
# LOW PRIORITY MODELS
# ============================================

class Vendor(models.Model):
    vendor_name = models.CharField(max_length=255, unique=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    contact_person = models.CharField(max_length=255, blank=True)
    commission_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0.00)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'vendors'
        verbose_name_plural = 'Vendors'
        ordering = ['vendor_name']

    def __str__(self):
        return self.vendor_name


class PartnerReferral(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
    ]

    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name='referrals')
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='partner_referrals')
    commission_percentage = models.DecimalField(max_digits=5, decimal_places=2)
    commission_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='pending')
    paid_date = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'partner_referrals'
        verbose_name_plural = 'Partner Referrals'
        ordering = ['-created_at']

    def __str__(self):
        return f"Referral - {self.vendor.vendor_name} for {self.application.reference_number}"


class Contact(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='contact_profile')
    full_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    nationality = models.CharField(max_length=100, blank=True)
    current_address = models.TextField(blank=True)
    current_country = models.CharField(max_length=100, blank=True)
    preferred_communication_channel = models.CharField(
        max_length=50,
        choices=[('email', 'Email'), ('whatsapp', 'WhatsApp'), ('both', 'Both'), ('phone', 'Phone')],
        default='email'
    )
    is_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'contacts'
        verbose_name_plural = 'Contacts'
        ordering = ['-created_at']

    def __str__(self):
        return f"Contact - {self.full_name or self.user.email}"


# ============================================
# COMPLIANCE & PRIVACY MODELS
# ============================================

class CookieConsent(models.Model):
    """
    Track user cookie preferences and consent history.
    Used for GDPR/privacy policy compliance.
    """
    CONSENT_STATUS_CHOICES = [
        ('accepted', 'All Accepted'),
        ('declined', 'All Declined'),
        ('managed', 'Managed Preferences'),
        ('withdrawn', 'Withdrawn'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='cookie_consent', null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, help_text="Browser/device information")
    
    # Cookie preferences
    status = models.CharField(max_length=20, choices=CONSENT_STATUS_CHOICES, default='accepted')
    essential_accepted = models.BooleanField(default=True, help_text="Session & Security cookies")
    analytics_accepted = models.BooleanField(default=False, help_text="Analytics tracking cookies")
    marketing_accepted = models.BooleanField(default=False, help_text="Marketing & advertising cookies")
    preferences_accepted = models.BooleanField(default=False, help_text="Functional preference cookies")
    
    # Tracking
    consent_date = models.DateTimeField(auto_now_add=True)
    last_updated_date = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Consent expiration (e.g., 12 months)")
    
    # Tracking source
    page_url = models.URLField(blank=True, help_text="URL where consent was given")
    referred_from = models.CharField(max_length=50, blank=True, help_text="cookie_banner, policy_page, settings_modal")

    class Meta:
        db_table = 'cookie_consents'
        verbose_name_plural = 'Cookie Consents'
        ordering = ['-consent_date']
        indexes = [
            models.Index(fields=['user', '-consent_date']),
            models.Index(fields=['ip_address', '-consent_date']),
        ]

    def __str__(self):
        return f"Cookie Consent - {self.user.email if self.user else self.ip_address} ({self.status})"

    @property
    def is_expired(self):
        """Check if consent has expired"""
        if self.expires_at and timezone.now() > self.expires_at:
            return True
        return False


class StaffUser(models.Model):
    ROLE_CHOICES = [
        ("admin", "Admin"),
        ("ops_manager", "Operations Manager"),
        ("case_processor", "Case Processor"),
        ("reviewer", "Reviewer"),
        ("support_agent", "Support Agent"),
    ]
    ACCESS_SCOPE_CHOICES = [
        ("all", "All Access"),
        ("easyfly_only", "EasyFly Only"),
        ("exclude_easyfly", "Exclude EasyFly"),
    ]

    full_name = models.CharField(max_length=255)
    username = models.CharField(max_length=150, unique=True)
    email = models.EmailField(unique=True, null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    password = models.CharField(max_length=255)
    role = models.CharField(max_length=30, choices=ROLE_CHOICES)
    access_scope = models.CharField(max_length=20, choices=ACCESS_SCOPE_CHOICES, default="all")
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_staff_users",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_login = models.DateTimeField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    last_activity = models.DateTimeField(null=True, blank=True)
    failed_login_attempts = models.PositiveIntegerField(default=0)
    is_locked = models.BooleanField(default=False)
    locked_at = models.DateTimeField(null=True, blank=True)
    reset_token = models.CharField(max_length=255, blank=True)
    reset_token_expires = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "staff_users"
        verbose_name_plural = "Staff Users"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.full_name} ({self.username})"

    def save(self, *args, **kwargs):
        # Global guard: never allow more than one active admin account.
        with transaction.atomic():
            if self.role == "admin" and self.is_active:
                existing_admin = (
                    StaffUser.objects.select_for_update()
                    .filter(role="admin", is_active=True)
                    .exclude(pk=self.pk)
                    .first()
                )
                if existing_admin:
                    raise ValidationError(
                        f"Only one active admin is allowed (existing: {existing_admin.username})."
                    )
            super().save(*args, **kwargs)

    def set_password(self, raw_password: str) -> None:
        self.password = make_password(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password(raw_password, self.password)

    @property
    def is_authenticated(self) -> bool:
        """Compatibility with Django/DRF auth checks for request.user."""
        return True

    @property
    def is_anonymous(self) -> bool:
        return False

    @property
    def is_staff(self) -> bool:
        return self.role == "admin"

    def get_username(self) -> str:
        return self.username


class StaffLeave(models.Model):
    """Staff availability / leave for calendar + auto-assignment."""

    LEAVE_TYPE_CHOICES = [
        ("full_day", "Full day"),
        ("half_day", "Half day"),
        ("sick", "Sick"),
        ("other", "Other"),
    ]

    staff = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="leave_entries",
    )
    marked_by = models.ForeignKey(
        StaffUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="leave_entries_marked",
    )
    date = models.DateField(db_index=True)
    leave_type = models.CharField(max_length=20, choices=LEAVE_TYPE_CHOICES, default="full_day")
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "staff_leave"
        verbose_name = "Staff leave"
        verbose_name_plural = "Staff leave"
        ordering = ["-date", "staff_id"]
        constraints = [
            models.UniqueConstraint(fields=["staff", "date"], name="uniq_staff_leave_staff_date"),
        ]
        indexes = [
            models.Index(fields=["date", "leave_type"]),
        ]

    def __str__(self):
        return f"{self.staff_id} {self.date} ({self.leave_type})"


class TaskRoutingRule(models.Model):
    """
    Admin-defined routing: pin matching cases/tasks to a staff member.

    Null/blank match fields are wildcards. When auto_assign is True, new and
    bulk auto-assign flows prefer this staff (if available / not on blocking leave).
    """

    EXPRESS_MODE_CHOICES = [
        ("any", "Any plan"),
        ("express_only", "Express / urgent only"),
        ("standard_only", "Standard only (non-express)"),
    ]

    TASK_TYPE_CHOICES = [
        ("", "Any stage"),
        ("audit", "Assessment"),
        ("document_review", "Document Review"),
        ("form_filling", "Form Filling"),
        ("form_review", "Form Review"),
        ("submission", "Submission"),
        ("delivery_follow_up", "Delivery Follow-up"),
        ("other", "Other"),
    ]

    CASE_TYPE_CHOICES = [
        ("", "Any case type"),
        ("oci", "OCI"),
        ("evisa", "e-Visa"),
        ("passport", "Passport"),
        ("apostille", "Apostille"),
        ("other", "Other"),
    ]

    name = models.CharField(max_length=120, blank=True, help_text="Optional label for admins.")
    staff = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="routing_rules",
    )
    service = models.ForeignKey(
        "Service",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="routing_rules",
    )
    category = models.ForeignKey(
        "Category",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="routing_rules",
    )
    express_mode = models.CharField(
        max_length=20,
        choices=EXPRESS_MODE_CHOICES,
        default="any",
        db_index=True,
    )
    task_type = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Optional task stage filter (blank = any).",
    )
    case_type = models.CharField(
        max_length=50,
        blank=True,
        default="",
        help_text="Optional application case_type filter (blank = any).",
    )
    pricing_country_slug = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Optional pricing country slug filter (blank = any).",
    )
    auto_assign = models.BooleanField(
        default=True,
        help_text="When enabled, matching cases auto-assign to this staff.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    priority = models.PositiveIntegerField(
        default=100,
        help_text="Higher wins when multiple rules match equally.",
    )
    created_by = models.ForeignKey(
        StaffUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="routing_rules_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "task_routing_rules"
        verbose_name = "Task routing rule"
        verbose_name_plural = "Task routing rules"
        ordering = ["-priority", "-id"]
        indexes = [
            models.Index(fields=["is_active", "auto_assign", "priority"]),
        ]

    def __str__(self):
        label = self.name or f"Rule #{self.id}"
        return f"{label} → staff {self.staff_id}"


class StaffLoginOTP(models.Model):
    ACTION_TYPE_CHOICES = [
        ("LOGIN", "Login"),
        ("SENSITIVE_ACTION", "Sensitive Action"),
    ]

    staff_user = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="login_otps")
    otp_code = models.CharField(max_length=6)
    action_type = models.CharField(max_length=20, choices=ACTION_TYPE_CHOICES, default="LOGIN")
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "staff_login_otps"
        verbose_name_plural = "Staff Login OTPs"
        ordering = ["-created_at"]

    def __str__(self):
        return f"OTP for {self.staff_user.username}"

    @property
    def is_expired(self) -> bool:
        return timezone.now() > self.expires_at


class StaffLoginAttempt(models.Model):
    email = models.EmailField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    success = models.BooleanField(default=False)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "staff_login_attempts"
        verbose_name_plural = "Staff Login Attempts"
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.email} - {'success' if self.success else 'failed'}"


class StaffAuditLog(models.Model):
    staff_user = models.ForeignKey(
        StaffUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=100)
    target = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "staff_audit_logs"
        verbose_name_plural = "Staff Audit Logs"
        ordering = ["-timestamp"]

    def __str__(self):
        staff_identifier = self.staff_user.username if self.staff_user else "unknown"
        return f"{self.action} by {staff_identifier}"


class EmailDeliveryLog(models.Model):
    RECIPIENT_TYPE_CHOICES = [
        ("staff", "Staff"),
        ("user", "Customer/User"),
        ("other", "Other"),
    ]
    STATUS_CHOICES = [
        ("sent", "Sent"),
        ("failed", "Failed"),
    ]

    recipient_email = models.EmailField()
    recipient_type = models.CharField(max_length=20, choices=RECIPIENT_TYPE_CHOICES, default="other")
    subject = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="sent")
    error_message = models.TextField(blank=True)
    context_label = models.CharField(max_length=120, blank=True)
    application_reference = models.CharField(max_length=64, blank=True)
    triggered_by = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "email_delivery_logs"
        verbose_name_plural = "Email Delivery Logs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient_type", "status"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self):
        return f"{self.recipient_email} — {self.subject} ({self.status})"


class StaffPerformanceLog(models.Model):
    ACTION_TYPE_CHOICES = [
        ("audit", "Audit"),
        ("form_fill", "Form Fill"),
        ("document_review", "Document Review"),
        ("correction", "Correction"),
        ("submission", "Submission"),
    ]

    CORRECTION_CAUSE_CHOICES = [
        ("staff_error", "Staff Error"),
        ("customer_error", "Customer Error"),
    ]

    staff = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="performance_logs",
    )
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name="staff_performance_logs",
    )
    action_type = models.CharField(max_length=30, choices=ACTION_TYPE_CHOICES)
    timestamp = models.DateTimeField(auto_now_add=True)
    was_accurate = models.BooleanField(default=True)
    sla_deadline = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    correction_cause = models.CharField(
        max_length=30,
        choices=CORRECTION_CAUSE_CHOICES,
        null=True,
        blank=True,
    )
    notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "staff_performance_logs"
        verbose_name_plural = "Staff Performance Logs"
        ordering = ["-timestamp", "-id"]
        indexes = [
            models.Index(fields=["staff", "-timestamp"]),
            models.Index(fields=["application", "-timestamp"]),
            models.Index(fields=["action_type", "-timestamp"]),
            models.Index(fields=["correction_cause", "-timestamp"]),
        ]

    def __str__(self):
        return f"{self.staff.username} {self.action_type} {self.application.reference_number}"


class StaffAccuracySnapshot(models.Model):
    staff = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="accuracy_snapshots",
    )
    snapshot_date = models.DateField()
    audit_accuracy = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    form_fill_accuracy = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    sla_compliance = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    correction_rate_score = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    overall_accuracy = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    badge = models.CharField(max_length=30, default="Needs Improvement")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "staff_accuracy_snapshots"
        verbose_name_plural = "Staff Accuracy Snapshots"
        ordering = ["-snapshot_date", "-overall_accuracy"]
        unique_together = ["staff", "snapshot_date"]
        indexes = [
            models.Index(fields=["snapshot_date", "-overall_accuracy"]),
            models.Index(fields=["staff", "-snapshot_date"]),
        ]

    def __str__(self):
        return f"{self.staff.username} accuracy {self.snapshot_date}"


class EasyFlyBooking(models.Model):
    REFUND_STATUS_CHOICES = [
        ("none", "None"),
        ("pending", "Pending"),
        ("credit_note", "Credit Note"),
    ]

    SCHEDULE_CHANGE_CHOICES = [
        ("none", "None"),
        ("minor", "Minor"),
        ("major", "Major"),
    ]

    PAYMENT_MODE_CHOICES = [
        ("card", "Card"),
        ("bank_transfer", "Bank Transfer"),
        ("cash", "Cash"),
    ]

    sr_no = models.CharField(max_length=30, unique=True)
    supplier = models.CharField(max_length=255)
    invoice_number = models.CharField(max_length=100)
    pnr = models.CharField(max_length=20, db_index=True)
    pax_name = models.CharField(max_length=255)
    airline_code = models.CharField(max_length=10)
    from_airport = models.CharField(max_length=10, blank=True, default="", help_text="Origin airport IATA code.")
    to_airport = models.CharField(max_length=10, blank=True, default="", help_text="Destination airport IATA code.")
    dep_date = models.DateField()
    return_date = models.DateField()
    amount_paid = models.PositiveIntegerField(
        default=0,
        help_text="Supplier fees / amount paid to supplier.",
    )
    amount_received = models.PositiveIntegerField(
        default=0,
        help_text="Amount paid by the customer.",
    )
    pay_agreed = models.PositiveIntegerField(
        default=0,
        help_text="Agreed total payable by the customer.",
    )
    amount_due = models.PositiveIntegerField(default=0)
    extra_amount = models.PositiveIntegerField(
        default=0,
        help_text="Any extra amount paid to supplier, customer, or other party.",
    )
    payment_due_date = models.DateField(null=True, blank=True)
    refund_status = models.CharField(max_length=20, choices=REFUND_STATUS_CHOICES, default="none")
    schedule_change = models.CharField(max_length=20, choices=SCHEDULE_CHANGE_CHOICES, default="none")
    payment_mode = models.CharField(max_length=20, choices=PAYMENT_MODE_CHOICES, default="card")
    docs_invoice = models.BooleanField(default=False)
    docs_atol = models.BooleanField(default=False)
    docs_passport = models.BooleanField(default=False)
    # Use string upload paths so Django can serialize migrations reliably.
    invoice_file = models.FileField(upload_to="easyfly/docs/invoice/", blank=True, null=True)
    atol_file = models.FileField(upload_to="easyfly/docs/atol/", blank=True, null=True)
    passport_file = models.FileField(upload_to="easyfly/docs/passport/", blank=True, null=True)
    age_screenshot_file = models.FileField(upload_to="easyfly/docs/age/", blank=True, null=True)
    payment_screenshot_file = models.FileField(upload_to="easyfly/payment/screenshots/", blank=True, null=True)
    receipt_file = models.FileField(upload_to="easyfly/payment/receipts/", blank=True, null=True)
    transfer_screenshot_file = models.FileField(upload_to="easyfly/payment/transfer/", blank=True, null=True)
    ticket_file = models.FileField(upload_to="easyfly/docs/ticket/", blank=True, null=True)
    attachment_name_tokens = models.JSONField(default=dict, blank=True)
    razorpay_order_id = models.CharField(max_length=255, blank=True)
    razorpay_payment_id = models.CharField(max_length=255, blank=True)
    razorpay_signature = models.CharField(max_length=255, blank=True)
    payment_status = models.CharField(
        max_length=20,
        choices=[("pending", "Pending"), ("created", "Created"), ("paid", "Paid"), ("failed", "Failed")],
        default="pending",
    )
    created_by_staff_id = models.PositiveIntegerField(null=True, blank=True)
    is_youth_category = models.BooleanField(default=False)
    deposit_type = models.CharField(max_length=20, choices=[("office", "Office"), ("home", "Home Deposit")], default="office")
    receipt_received = models.BooleanField(default=False)
    refund_received_from_supplier = models.BooleanField(default=False)
    given_to_customer = models.BooleanField(default=False)
    is_reissued = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "easyfly_bookings"
        verbose_name_plural = "EasyFly Bookings"
        ordering = ["-dep_date", "-created_at"]
        indexes = [
            models.Index(fields=["supplier", "-dep_date"]),
            models.Index(fields=["airline_code", "-dep_date"]),
            models.Index(fields=["schedule_change", "-dep_date"]),
        ]

    def __str__(self):
        return f"{self.sr_no} - {self.pnr}"


class EasyFlyPassenger(models.Model):
    PASSENGER_TYPE_CHOICES = [
        ("adult", "Adult"),
        ("youth", "Youth"),
        ("child", "Child"),
        ("infant", "Infant"),
    ]

    booking = models.ForeignKey(EasyFlyBooking, on_delete=models.CASCADE, related_name="passengers")
    passenger_type = models.CharField(max_length=20, choices=PASSENGER_TYPE_CHOICES, default="adult")
    first_name = models.CharField(max_length=100, blank=True, default="")
    last_name = models.CharField(max_length=100, blank=True, default="")
    dob = models.DateField(null=True, blank=True)
    passport_expiry = models.DateField(null=True, blank=True)
    passport_file = models.FileField(upload_to="easyfly/docs/passport/", blank=True, null=True)

    class Meta:
        db_table = "easyfly_passengers"
        ordering = ["id"]

    def __str__(self):
        return f"{self.first_name} {self.last_name}".strip() or f"Passenger #{self.id}"


class EasyFlyPaymentLedger(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ("cash", "Cash"),
        ("card", "Card"),
        ("bank_transfer", "Bank Transfer"),
        ("payment_link", "Payment Link"),
        ("other", "Other"),
    ]

    STATUS_CHOICES = [
        ("unverified", "Unverified"),
        ("verified", "Verified"),
    ]

    booking = models.ForeignKey(
        EasyFlyBooking,
        on_delete=models.CASCADE,
        related_name="payment_ledger",
    )
    date = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default="cash")
    proof_file = models.FileField(upload_to="easyfly/payment/ledger/", blank=True, null=True)
    attachment_name_tokens = models.JSONField(default=dict, blank=True)
    entered_by = models.CharField(max_length=255, blank=True, default="")
    entered_by_staff_id = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="unverified")
    verified_by = models.CharField(max_length=255, blank=True, default="")
    verified_by_staff_id = models.PositiveIntegerField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "easyfly_payment_ledger"
        ordering = ["date", "created_at"]

    def __str__(self):
        return f"{self.booking.sr_no} — {self.method} {self.amount} ({self.status})"


class EasyFlyStaffRevenueEntry(models.Model):
    PAYMENT_MODE_CHOICES = [
        ("cash", "Cash"),
        ("card", "Card"),
        ("bank_transfer", "Bank Transfer"),
    ]

    STATUS_CHOICES = [
        ("pending_review", "Pending Review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    ]

    booking_reference = models.CharField(max_length=100)
    customer_name = models.CharField(max_length=255)
    supplier = models.CharField(max_length=255)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    amount_received = models.DecimalField(max_digits=10, decimal_places=2)
    pay_agreed = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    govt_fees = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    payment_mode = models.CharField(max_length=20, choices=PAYMENT_MODE_CHOICES, default="cash")
    receipt_file = models.FileField(upload_to="easyfly/revenue/receipts/", blank=True, null=True)
    attachment_name_tokens = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True, default="")
    entry_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending_review")
    entered_by = models.CharField(max_length=255, blank=True, default="")
    entered_by_staff_id = models.PositiveIntegerField(null=True, blank=True)
    reviewed_by = models.CharField(max_length=255, blank=True, default="")
    reviewed_by_staff_id = models.PositiveIntegerField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "easyfly_staff_revenue_entries"
        ordering = ["-entry_date", "-created_at"]
        indexes = [
            models.Index(fields=["entry_date", "status"]),
            models.Index(fields=["entered_by_staff_id", "entry_date"]),
        ]

    def __str__(self):
        return f"{self.booking_reference} — {self.entry_date} ({self.status})"


class AdminAlert(models.Model):
    ALERT_TYPE_CHOICES = [
        ("sla_breach", "SLA Breach"),
        ("payment_pending", "Payment Pending"),
        ("security", "Security"),
        ("security_breach", "Security Breach"),
        ("correction", "Correction"),
        ("follow_up_required", "Follow Up Required"),
        ("lead_converted", "Lead Converted"),
        ("staff_idle", "Staff Idle"),
        ("staff_leave_express", "Staff Leave With Express Tickets"),
        ("task_reassign_pending", "Staff Reassign Pending Approval"),
        ("staff_help_needed", "Staff Needs Help (Waiting)"),
        ("form_review_pending", "Form Review Pending"),
        ("submission_ready", "Submission Ready"),
        ("system", "System"),
    ]

    SEVERITY_CHOICES = [
        ("super_critical", "Super Critical"),
        ("critical", "Critical"),
        ("high", "High"),
        ("medium", "Medium"),
        ("low", "Low"),
    ]

    STATUS_CHOICES = [
        ("open", "Open"),
        ("acknowledged", "Acknowledged"),
        ("resolved", "Resolved"),
        ("dismissed", "Dismissed"),
    ]

    key = models.CharField(max_length=255, unique=True)
    alert_type = models.CharField(max_length=30, choices=ALERT_TYPE_CHOICES, default="system")
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default="medium")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    title = models.CharField(max_length=255)
    message = models.TextField(blank=True)
    source_reference = models.CharField(max_length=120, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    occurrences = models.PositiveIntegerField(default=1)
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        StaffUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_admin_alerts",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "admin_alerts"
        verbose_name_plural = "Admin Alerts"
        ordering = ["-last_seen_at", "-created_at"]
        indexes = [
            models.Index(fields=["status", "-last_seen_at"]),
            models.Index(fields=["alert_type", "severity"]),
        ]

    def __str__(self):
        return f"{self.get_severity_display()} - {self.title} ({self.status})"


class ConsoleRoleDefinition(models.Model):
    """Dynamic admin role catalogue (slug assigned on staff users)."""

    slug = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_system = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "console_role_definitions"
        verbose_name_plural = "Console Role Definitions"
        ordering = ["label"]

    def __str__(self):
        return self.label


class ConsoleNotificationModule(models.Model):
    """Dynamic notification categories for admin console."""

    key = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    is_system = models.BooleanField(default=False)
    admin_default_enabled = models.BooleanField(default=True)
    alert_types = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "console_notification_modules"
        verbose_name_plural = "Console Notification Modules"
        ordering = ["label"]

    def __str__(self):
        return self.label


class ConsolePermissionModule(models.Model):
    """Dynamic permission modules for admin console access."""

    key = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "console_permission_modules"
        verbose_name_plural = "Console Permission Modules"
        ordering = ["label"]

    def __str__(self):
        return self.label


class StaffModulePermission(models.Model):
    """Per-staff module access overrides."""

    staff_user = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="module_permissions",
        db_constraint=False,
    )
    module_key = models.CharField(max_length=50)
    allowed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "staff_module_permissions"
        verbose_name_plural = "Staff Module Permissions"
        unique_together = [["staff_user", "module_key"]]
        indexes = [models.Index(fields=["staff_user", "module_key"])]

    def __str__(self):
        return f"{self.staff_user_id}:{self.module_key}={'allow' if self.allowed else 'deny'}"


class RoleModulePermission(models.Model):
    """Per-role access to admin console modules."""

    role = models.CharField(max_length=30, choices=StaffUser.ROLE_CHOICES)
    module_key = models.CharField(max_length=50)
    allowed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "role_module_permissions"
        verbose_name_plural = "Role Module Permissions"
        unique_together = [["role", "module_key"]]
        indexes = [models.Index(fields=["role", "module_key"])]

    def __str__(self):
        return f"{self.role}:{self.module_key}={'allow' if self.allowed else 'deny'}"


class StaffNotificationPreference(models.Model):
    """Per-staff notification toggles by module/category."""

    staff_user = models.OneToOneField(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="notification_preferences",
        db_constraint=False,
    )
    modules = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "staff_notification_preferences"
        verbose_name_plural = "Staff Notification Preferences"

    def __str__(self):
        return f"Notification prefs for {self.staff_user_id}"


class IpSecuritySettings(models.Model):
    """Singleton-style settings for IP rate limiting and alerts."""

    daily_request_threshold = models.PositiveIntegerField(default=25)
    alerts_enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ip_security_settings"
        verbose_name_plural = "IP Security Settings"

    def __str__(self):
        return f"IP security (threshold={self.daily_request_threshold}/day)"


class WorkloadSettings(models.Model):
    """
    Singleton operational toggles for workload / assignment.

    When require_admin_approval_on_leave_reassign is True, staff who are on leave
    today cannot peer-reassign their tasks directly — admin must approve.
    Peer reassign is only available when the staff member is on leave today.
    When False, on-leave peer reassign applies immediately.
    """

    require_admin_approval_on_leave_reassign = models.BooleanField(
        default=False,
        help_text="If enabled, staff on leave need admin approval to reassign tasks to colleagues.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        StaffUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="workload_settings_updates",
    )

    class Meta:
        db_table = "workload_settings"
        verbose_name_plural = "Workload Settings"

    def __str__(self):
        return (
            "Workload settings "
            f"(leave-reassign-approval={'on' if self.require_admin_approval_on_leave_reassign else 'off'})"
        )


class TaskReassignRequest(models.Model):
    """Pending peer reassignment that requires admin approval (leave policy)."""

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
    ]

    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="reassign_requests")
    from_staff = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="reassign_requests_from",
    )
    to_staff = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="reassign_requests_to",
    )
    requested_by = models.ForeignKey(
        StaffUser,
        on_delete=models.CASCADE,
        related_name="reassign_requests_created",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    note = models.TextField(blank=True, default="")
    review_note = models.TextField(blank=True, default="")
    reviewed_by = models.ForeignKey(
        StaffUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reassign_requests_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "task_reassign_requests"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["task", "status"]),
        ]

    def __str__(self):
        return f"ReassignRequest #{self.id} task={self.task_id} ({self.status})"


class BlockedIpAddress(models.Model):
    ip_address = models.GenericIPAddressField(unique=True)
    reason = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    blocked_by_staff_id = models.BigIntegerField(null=True, blank=True)
    blocked_by_name = models.CharField(max_length=255, blank=True)
    blocked_at = models.DateTimeField(default=timezone.now)
    unblocked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "blocked_ip_addresses"
        verbose_name_plural = "Blocked IP Addresses"
        ordering = ["-blocked_at"]

    def __str__(self):
        return f"Blocked {self.ip_address}"


