from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models
from django.utils import timezone


class MaterialProviderProfile(models.Model):
    USER_TYPES = [
        ("student", "Student"),
        ("material_provider", "Material Provider"),
        ("material_admin", "Material Admin"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="provider_profile",
    )
    user_type = models.CharField(
        max_length=24,
        choices=USER_TYPES,
        default="student",
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="added_provider_profiles",
    )
    phone = models.CharField(max_length=30, blank=True)
    specialization = models.CharField(max_length=120, blank=True)
    account_holder_name = models.CharField(max_length=120, blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    account_number = models.CharField(max_length=50, blank=True)
    ifsc_code = models.CharField(max_length=20, blank=True)
    upi_id = models.CharField(max_length=100, blank=True)
    payout_details = models.CharField(max_length=255, blank=True)
    commission_rate = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
    )
    provided_details = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.user} · {self.get_user_type_display()}"

    @property
    def has_account_details(self):
        has_bank = bool(
            self.account_holder_name.strip()
            and self.bank_name.strip()
            and self.account_number.strip()
            and self.ifsc_code.strip()
        )
        has_upi = bool(
            self.account_holder_name.strip() and self.upi_id.strip()
        )
        has_legacy_payout = bool(self.payout_details.strip())
        return has_bank or has_upi or has_legacy_payout


class StudyMaterial(models.Model):
    CLASS_LEVELS = [
        ("Class 6", "Class 6"),
        ("Class 7", "Class 7"),
        ("Class 8", "Class 8"),
        ("Class 9", "Class 9"),
        ("Class 10", "Class 10"),
        ("Class 11", "Class 11"),
        ("Class 12", "Class 12"),
    ]

    title = models.CharField(max_length=180)
    subject = models.CharField(max_length=80)
    class_level = models.CharField(max_length=20)
    description = models.TextField()
    price = models.DecimalField(max_digits=8, decimal_places=2)
    cover_image = models.URLField(blank=True)
    cover_image_file = models.ImageField(
        upload_to="study_material_covers/",
        blank=True,
    )
    notes_content = models.TextField(blank=True)
    notes_file = models.FileField(upload_to="study_notes/", blank=True)
    explanation_video = models.FileField(
        upload_to="study_material_videos/",
        blank=True,
    )
    offer_percentage = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
    )
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="provided_study_materials",
    )

    class Meta:
        ordering = ["subject", "class_level", "title"]

    def __str__(self):
        return f"{self.title} · {self.class_level}"

    @property
    def sale_price(self):
        return (self.price * (100 - self.offer_percentage) / 100).quantize(
            Decimal("0.01")
        )


class Purchase(models.Model):
    PAYMENT_STATUSES = [
        ("completed", "Completed"),
        ("pending", "Pending"),
        ("refunded", "Refunded"),
    ]
    PAYMENT_METHODS = [
        ("card", "Card"),
        ("upi", "UPI"),
        ("qr", "QR Code"),
        ("demo", "Demo"),
        ("other", "Other"),
    ]

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="study_note_purchases",
    )
    material = models.ForeignKey(
        StudyMaterial,
        on_delete=models.CASCADE,
        related_name="purchases",
    )
    price_at_purchase = models.DecimalField(max_digits=8, decimal_places=2)
    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUSES,
        default="completed",
    )
    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHODS,
        default="other",
    )
    razorpay_order_id = models.CharField(max_length=100, blank=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True)
    razorpay_signature = models.CharField(max_length=255, blank=True)
    commission_rate_at_purchase = models.PositiveSmallIntegerField(default=0)
    provider_credit_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    admin_commission_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    credited_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="admin_commission_purchases",
    )
    purchased_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-purchased_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "material"],
                name="unique_student_material_purchase",
            )
        ]

    def __str__(self):
        return f"{self.student} · {self.material}"

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if is_new and self.payment_status == "completed":
            from .payments import sync_purchase_credits

            sync_purchase_credits(self)


class PaymentOrder(models.Model):
    PAYMENT_MODES = [
        ("card", "Card Payment"),
        ("upi", "Simple UPI Payment"),
        ("qr", "QR Code Payment"),
    ]
    STATUS_CHOICES = [
        ("created", "Created"),
        ("paid", "Paid"),
        ("failed", "Failed"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="payment_orders",
    )
    material = models.ForeignKey(
        StudyMaterial,
        on_delete=models.CASCADE,
        related_name="payment_orders",
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    amount_paise = models.PositiveIntegerField()
    currency = models.CharField(max_length=10, default="INR")
    preferred_method = models.CharField(
        max_length=20,
        choices=PAYMENT_MODES,
        default="card",
    )
    actual_method = models.CharField(max_length=20, blank=True)
    razorpay_order_id = models.CharField(max_length=100, unique=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True)
    razorpay_signature = models.CharField(max_length=255, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.razorpay_order_id} · {self.user} · ₹{self.amount}"


class CreditTransaction(models.Model):
    CREDIT_TYPES = [
        ("provider_credit", "Material Provider Credit"),
        ("admin_commission", "Admin Commission Credit"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="credit_transactions",
    )
    purchase = models.ForeignKey(
        Purchase,
        on_delete=models.CASCADE,
        related_name="credit_transactions",
    )
    credit_type = models.CharField(max_length=24, choices=CREDIT_TYPES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["purchase", "user", "credit_type"],
                name="unique_purchase_user_credit_type",
            )
        ]

    def __str__(self):
        return f"{self.user} · {self.get_credit_type_display()} · ₹{self.amount}"


class ProviderPayout(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("paid", "Paid"),
        ("cancelled", "Cancelled"),
    ]
    PAYMENT_METHODS = [
        ("bank_transfer", "Bank Transfer"),
        ("upi", "UPI"),
        ("cash", "Cash"),
        ("other", "Other"),
    ]

    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="provider_payouts",
    )
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="handled_provider_payouts",
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payment_method = models.CharField(
        max_length=24,
        choices=PAYMENT_METHODS,
        default="bank_transfer",
    )
    reference_id = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="paid",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.provider} · ₹{self.amount} ({self.get_status_display()})"
