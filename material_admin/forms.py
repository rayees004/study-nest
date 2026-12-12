from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from material_provider.models import (
    MaterialProviderProfile,
    ProviderPayout,
    StudyMaterial,
)
from material_provider.views import StudyMaterialForm

from .services import get_provider_queryset, split_full_name

User = get_user_model()


class AddMaterialProviderForm(forms.Form):
    full_name = forms.CharField(
        label="Full name",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., Priya Nair",
                "class": "form-input",
            }
        ),
    )
    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., priya_notes",
                "class": "form-input",
            }
        ),
    )
    email = forms.EmailField(
        label="Email address",
        required=False,
        widget=forms.EmailInput(
            attrs={
                "placeholder": "e.g., priya@example.com",
                "class": "form-input",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Create a secure password",
                "class": "form-input",
            }
        ),
    )
    confirm_password = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Re-enter password",
                "class": "form-input",
            }
        ),
    )
    phone = forms.CharField(
        label="Phone number",
        max_length=30,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., +91 98765 43210",
                "class": "form-input",
            }
        ),
    )
    specialization = forms.CharField(
        label="Subject specialization",
        max_length=120,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., Class 10 Mathematics & Physics",
                "class": "form-input",
            }
        ),
    )
    commission_rate = forms.IntegerField(
        label="Platform commission (%)",
        min_value=0,
        max_value=100,
        initial=10,
        widget=forms.NumberInput(
            attrs={
                "min": 0,
                "max": 100,
                "class": "form-input",
                "id": "id_commission_rate",
            }
        ),
    )
    payout_details = forms.CharField(
        label="Payout details (UPI / Bank account)",
        max_length=255,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., priya@okaxis or HDFC A/C ending 4821",
                "class": "form-input",
            }
        ),
    )
    provided_details = forms.CharField(
        label="Admin provided details & notes",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Agreement terms, bio, or onboarding notes provided by the material admin...",
                "class": "form-textarea",
            }
        ),
    )
    is_active = forms.BooleanField(
        label="Active account (provider can log in right away)",
        initial=True,
        required=False,
    )

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(
                "A user with this username already exists."
            )
        return username

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm = cleaned_data.get("confirm_password")
        if password and confirm and password != confirm:
            self.add_error("confirm_password", "Passwords do not match.")
        if password:
            first_name, last_name = split_full_name(
                cleaned_data.get("full_name", "")
            )
            temp_user = User(
                username=cleaned_data.get("username", ""),
                email=cleaned_data.get("email", ""),
                first_name=first_name,
                last_name=last_name,
            )
            try:
                validate_password(password, temp_user)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return cleaned_data

    def save(self, added_by):
        first_name, last_name = split_full_name(
            self.cleaned_data["full_name"]
        )
        with transaction.atomic():
            user = User.objects.create_user(
                username=self.cleaned_data["username"],
                email=self.cleaned_data.get("email", ""),
                password=self.cleaned_data["password"],
                first_name=first_name,
                last_name=last_name,
                is_active=bool(self.cleaned_data.get("is_active")),
            )
            MaterialProviderProfile.objects.create(
                user=user,
                user_type="material_provider",
                added_by=added_by,
                phone=self.cleaned_data.get("phone", "").strip(),
                specialization=self.cleaned_data.get(
                    "specialization", ""
                ).strip(),
                payout_details=self.cleaned_data.get(
                    "payout_details", ""
                ).strip(),
                commission_rate=self.cleaned_data.get("commission_rate") or 0,
                provided_details=self.cleaned_data.get(
                    "provided_details", ""
                ).strip(),
            )
        return user


class EditMaterialProviderForm(forms.Form):
    full_name = forms.CharField(
        label="Full name",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    email = forms.EmailField(
        label="Email address",
        required=False,
        widget=forms.EmailInput(attrs={"class": "form-input"}),
    )
    phone = forms.CharField(
        label="Phone number",
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    specialization = forms.CharField(
        label="Subject specialization",
        max_length=120,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    commission_rate = forms.IntegerField(
        label="Platform commission (%)",
        min_value=0,
        max_value=100,
        widget=forms.NumberInput(
            attrs={
                "min": 0,
                "max": 100,
                "class": "form-input",
                "id": "id_commission_rate",
            }
        ),
    )
    payout_details = forms.CharField(
        label="Payout details (UPI / Bank account)",
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    provided_details = forms.CharField(
        label="Admin provided details & notes",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "class": "form-textarea"}),
    )
    new_password = forms.CharField(
        label="New password (leave blank to keep current)",
        required=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Optional password reset",
                "class": "form-input",
            }
        ),
    )
    is_active = forms.BooleanField(
        label="Account active",
        required=False,
    )

    def __init__(self, *args, provider_user=None, **kwargs):
        self.provider_user = provider_user
        super().__init__(*args, **kwargs)
        if provider_user is not None and not self.is_bound:
            profile = getattr(provider_user, "provider_profile", None)
            self.initial.update(
                {
                    "full_name": provider_user.get_full_name()
                    or provider_user.username,
                    "email": provider_user.email,
                    "phone": profile.phone if profile else "",
                    "specialization": profile.specialization if profile else "",
                    "commission_rate": (
                        profile.commission_rate if profile else 0
                    ),
                    "payout_details": profile.payout_details if profile else "",
                    "provided_details": (
                        profile.provided_details if profile else ""
                    ),
                    "is_active": provider_user.is_active,
                }
            )

    def clean_new_password(self):
        password = self.cleaned_data.get("new_password", "")
        if password:
            validate_password(password, self.provider_user)
        return password

    def save(self):
        first_name, last_name = split_full_name(
            self.cleaned_data["full_name"]
        )
        with transaction.atomic():
            self.provider_user.first_name = first_name
            self.provider_user.last_name = last_name
            self.provider_user.email = self.cleaned_data.get("email", "")
            self.provider_user.is_active = bool(
                self.cleaned_data.get("is_active")
            )
            if self.cleaned_data.get("new_password"):
                self.provider_user.set_password(
                    self.cleaned_data["new_password"]
                )
            self.provider_user.save()

            profile, _ = MaterialProviderProfile.objects.get_or_create(
                user=self.provider_user,
                defaults={"user_type": "material_provider"},
            )
            profile.phone = self.cleaned_data.get("phone", "").strip()
            profile.specialization = self.cleaned_data.get(
                "specialization", ""
            ).strip()
            profile.commission_rate = (
                self.cleaned_data.get("commission_rate") or 0
            )
            profile.payout_details = self.cleaned_data.get(
                "payout_details", ""
            ).strip()
            profile.provided_details = self.cleaned_data.get(
                "provided_details", ""
            ).strip()
            profile.save()
        return self.provider_user


class AdminStudyMaterialForm(StudyMaterialForm):
    provider = forms.ModelChoiceField(
        label="Material provider",
        queryset=User.objects.none(),
        widget=forms.Select(attrs={"class": "form-select", "id": "id_provider"}),
    )

    class Meta(StudyMaterialForm.Meta):
        fields = ("provider", *StudyMaterialForm.Meta.fields)

    def __init__(self, *args, admin_user=None, **kwargs):
        super().__init__(*args, provider=None, **kwargs)
        self.admin_user = admin_user
        self.fields["provider"].queryset = get_provider_queryset(
            admin_user=admin_user
        ).order_by("username")
        self.fields["provider"].empty_label = "Select a material provider"

        materials_qs = StudyMaterial.objects.all()
        if admin_user is not None:
            materials_qs = materials_qs.filter(
                provider__provider_profile__added_by=admin_user
            )
        categories = list(
            materials_qs.order_by("subject")
            .values_list("subject", flat=True)
            .distinct()
        )
        current_category = self.instance.subject if self.instance.pk else ""
        if current_category and current_category not in categories:
            categories.append(current_category)
        self.fields["subject"].choices = [
            ("", "Select a category"),
            *((category, category) for category in categories),
            ("__new__", "Add a new category"),
        ]


class ProviderPayoutForm(forms.ModelForm):
    class Meta:
        model = ProviderPayout
        fields = (
            "provider",
            "amount",
            "payment_method",
            "reference_id",
            "status",
            "notes",
        )
        labels = {
            "provider": "Material provider",
            "amount": "Payout amount (₹)",
            "payment_method": "Payment method",
            "reference_id": "Transaction / UTR reference",
            "status": "Payment status",
            "notes": "Payment notes",
        }
        widgets = {
            "provider": forms.Select(attrs={"class": "form-select"}),
            "amount": forms.NumberInput(
                attrs={
                    "min": "0.01",
                    "step": "0.01",
                    "placeholder": "0.00",
                    "class": "form-input",
                }
            ),
            "payment_method": forms.Select(attrs={"class": "form-select"}),
            "reference_id": forms.TextInput(
                attrs={
                    "placeholder": "e.g., UTR948201948",
                    "class": "form-input",
                }
            ),
            "status": forms.Select(attrs={"class": "form-select"}),
            "notes": forms.Textarea(
                attrs={
                    "rows": 2,
                    "placeholder": "Optional payout notes or settlement period...",
                    "class": "form-textarea",
                }
            ),
        }

    def __init__(self, *args, fixed_provider=None, admin_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fixed_provider = fixed_provider
        self.fields["provider"].queryset = get_provider_queryset(
            admin_user=admin_user
        ).order_by("username")
        self.fields["provider"].empty_label = "Select a material provider"
        self.fields["status"].choices = [
            ("paid", "Paid (Mark completed now)"),
            ("pending", "Pending (Schedule payout)"),
        ]
        if fixed_provider is not None:
            self.fields["provider"].initial = fixed_provider
            self.fields["provider"].disabled = True

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        if amount is None or amount <= Decimal("0.00"):
            raise forms.ValidationError("Payout amount must be greater than zero.")
        return amount


class MaterialAdminDetailsForm(forms.Form):
    full_name = forms.CharField(
        label="Full name",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    email = forms.EmailField(
        label="Email address",
        required=False,
        widget=forms.EmailInput(attrs={"class": "form-input"}),
    )
    phone = forms.CharField(
        label="Contact phone",
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    specialization = forms.CharField(
        label="Admin role / department",
        max_length=120,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., Lead Material Coordinator",
                "class": "form-input",
            }
        ),
    )
    payout_details = forms.CharField(
        label="Settlement / office contact info",
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )
    provided_details = forms.CharField(
        label="Material admin provided details & bio",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "placeholder": "Details about your admin profile, provider onboarding guidelines, or payout schedule...",
                "class": "form-textarea",
            }
        ),
    )

    def __init__(self, *args, admin_user=None, **kwargs):
        self.admin_user = admin_user
        super().__init__(*args, **kwargs)
        if admin_user is not None and not self.is_bound:
            profile = getattr(admin_user, "provider_profile", None)
            self.initial.update(
                {
                    "full_name": admin_user.get_full_name()
                    or admin_user.username,
                    "email": admin_user.email,
                    "phone": profile.phone if profile else "",
                    "specialization": profile.specialization if profile else "",
                    "payout_details": profile.payout_details if profile else "",
                    "provided_details": (
                        profile.provided_details if profile else ""
                    ),
                }
            )

    def save(self):
        first_name, last_name = split_full_name(
            self.cleaned_data["full_name"]
        )
        with transaction.atomic():
            self.admin_user.first_name = first_name
            self.admin_user.last_name = last_name
            self.admin_user.email = self.cleaned_data.get("email", "")
            self.admin_user.save()

            profile, _ = MaterialProviderProfile.objects.get_or_create(
                user=self.admin_user,
                defaults={"user_type": "material_admin"},
            )
            profile.phone = self.cleaned_data.get("phone", "").strip()
            profile.specialization = self.cleaned_data.get(
                "specialization", ""
            ).strip()
            profile.payout_details = self.cleaned_data.get(
                "payout_details", ""
            ).strip()
            profile.provided_details = self.cleaned_data.get(
                "provided_details", ""
            ).strip()
            profile.save()
        return self.admin_user
