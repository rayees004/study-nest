from django.contrib import admin

from .models import (
    CreditTransaction,
    MaterialProviderProfile,
    PaymentOrder,
    ProviderPayout,
    Purchase,
    StudyMaterial,
)


@admin.register(MaterialProviderProfile)
class MaterialProviderProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "user_type", "added_by", "commission_rate", "created_at")
    list_filter = ("user_type",)
    search_fields = ("user__username", "user__first_name", "user__email", "specialization")


@admin.register(StudyMaterial)
class StudyMaterialAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "provider",
        "subject",
        "class_level",
        "price",
        "is_published",
    )
    list_filter = ("subject", "class_level", "is_published")
    search_fields = ("title", "subject", "description")
    list_editable = ("price", "is_published")


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "material",
        "price_at_purchase",
        "payment_method",
        "payment_status",
        "provider_credit_amount",
        "admin_commission_amount",
        "purchased_at",
    )
    list_filter = ("payment_status", "payment_method", "purchased_at")
    search_fields = ("student__username", "material__title", "razorpay_payment_id")


@admin.register(PaymentOrder)
class PaymentOrderAdmin(admin.ModelAdmin):
    list_display = (
        "razorpay_order_id",
        "user",
        "material",
        "amount",
        "preferred_method",
        "actual_method",
        "status",
        "created_at",
    )
    list_filter = ("status", "preferred_method", "created_at")
    search_fields = ("razorpay_order_id", "razorpay_payment_id", "user__username")


@admin.register(CreditTransaction)
class CreditTransactionAdmin(admin.ModelAdmin):
    list_display = ("user", "credit_type", "amount", "purchase", "created_at")
    list_filter = ("credit_type", "created_at")
    search_fields = ("user__username", "description")


@admin.register(ProviderPayout)
class ProviderPayoutAdmin(admin.ModelAdmin):
    list_display = ("provider", "amount", "payment_method", "status", "handled_by", "created_at", "paid_at")
    list_filter = ("status", "payment_method", "created_at")
    search_fields = ("provider__username", "reference_id", "notes")
