from django.core.management.base import BaseCommand, CommandError

from core.models import StaffUser


class Command(BaseCommand):
    help = "Create or update a staff admin user for the custom admin portal"

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True, help="Unique staff username")
        parser.add_argument("--password", required=True, help="Raw password to set")
        parser.add_argument("--full-name", default="System Admin", help="Display name")
        parser.add_argument("--email", default="", help="Email for OTP delivery (optional)")
        parser.add_argument("--phone", default="", help="Phone number (optional)")
        parser.add_argument(
            "--role",
            default="admin",
            choices=["admin", "ops_manager", "case_processor", "reviewer", "support_agent"],
            help="Staff role (default: admin)",
        )

    def handle(self, *args, **options):
        username = options["username"].strip()
        password = options["password"]
        full_name = options["full_name"].strip()
        email = options["email"].strip() or None
        phone = options["phone"].strip()
        role = options["role"]

        if len(password) < 8:
            raise CommandError("Password must be at least 8 characters long.")

        staff_user = StaffUser.objects.filter(username=username).first()
        action = "updated" if staff_user else "created"

        # Enforce a single active admin account at a time.
        if role == "admin":
            existing_active_admin = (
                StaffUser.objects.filter(role="admin", is_active=True)
                .exclude(pk=staff_user.pk if staff_user else None)
                .first()
            )
            if existing_active_admin:
                raise CommandError(
                    f"Active admin already exists (username={existing_active_admin.username}). "
                    "Deactivate or change that user role first."
                )

        if not staff_user:
            staff_user = StaffUser(username=username)

        if email:
            email_owner = StaffUser.objects.filter(email=email).exclude(pk=staff_user.pk).first()
            if email_owner:
                raise CommandError("This email is already used by another staff user.")

        staff_user.full_name = full_name
        staff_user.email = email
        staff_user.phone = phone
        staff_user.role = role
        staff_user.is_active = True
        staff_user.set_password(password)
        staff_user.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"Staff user {action}: username={staff_user.username}, role={staff_user.role}, email={staff_user.email or '-'}"
            )
        )
