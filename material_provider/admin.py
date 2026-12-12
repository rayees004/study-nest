from django.contrib import admin

from .models import MaterialProviderProfile, ProviderPayout, Purchase, StudyMaterial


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
    list_display = ("student", "material", "price_at_purchase", "payment_status", "purchased_at")
    list_filter = ("payment_status", "purchased_at")
    search_fields = ("student__username", "material__title")


@admin.register(ProviderPayout)
class ProviderPayoutAdmin(admin.ModelAdmin):
    list_display = ("provider", "amount", "payment_method", "status", "handled_by", "created_at", "paid_at")
    list_filter = ("status", "payment_method", "created_at")
    search_fields = ("provider__username", "reference_id", "notes")
