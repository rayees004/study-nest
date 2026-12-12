from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from material_provider.models import MaterialProviderProfile

User = get_user_model()


class Command(BaseCommand):
    help = "Create a Material Admin user or promote an existing user to Material Admin."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True, help="Username for the material admin")
        parser.add_argument("--password", help="Password (required when creating a new user)")
        parser.add_argument("--email", default="", help="Optional email address")
        parser.add_argument("--full-name", default="", help="Optional full name")

    def handle(self, *args, **options):
        username = options["username"].strip()
        password = options.get("password")
        email = options.get("email", "").strip()
        full_name = options.get("full_name", "").strip()

        user = User.objects.filter(username=username).first()
        if user is None:
            if not password:
                raise CommandError("--password is required when creating a new material admin.")
            parts = full_name.split(" ", 1) if full_name else ["", ""]
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=parts[0],
                last_name=parts[1] if len(parts) > 1 else "",
            )
            action = "Created"
        else:
            if password:
                user.set_password(password)
                user.save(update_fields=["password"])
            action = "Updated"

        profile, _ = MaterialProviderProfile.objects.get_or_create(
            user=user,
            defaults={"user_type": "material_admin"},
        )
        if profile.user_type != "material_admin":
            profile.user_type = "material_admin"
            profile.save(update_fields=["user_type"])

        self.stdout.write(
            self.style.SUCCESS(f"{action} Material Admin account: {user.username}")
        )
