from django.urls import path

from . import views

app_name = "material_admin"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("providers/", views.providers, name="providers"),
    path("providers/add/", views.add_provider, name="add_provider"),
    path(
        "providers/<int:provider_id>/",
        views.provider_detail,
        name="provider_detail",
    ),
    path(
        "providers/<int:provider_id>/edit/",
        views.edit_provider,
        name="edit_provider",
    ),
    path(
        "providers/<int:provider_id>/toggle-active/",
        views.toggle_provider_active,
        name="toggle_provider_active",
    ),
    path("materials/", views.materials, name="materials"),
    path("materials/add/", views.add_material, name="add_material"),
    path(
        "materials/<int:material_id>/edit/",
        views.edit_material,
        name="edit_material",
    ),
    path(
        "materials/<int:material_id>/toggle-published/",
        views.toggle_material_published,
        name="toggle_material_published",
    ),
    path("payments/", views.payments, name="payments"),
    path("earnings/", views.my_earnings, name="my_earnings"),
    path(
        "payments/payouts/<int:payout_id>/status/",
        views.update_payout_status,
        name="update_payout_status",
    ),
    path(
        "payments/orders/<int:purchase_id>/status/",
        views.update_order_payment_status,
        name="update_order_payment_status",
    ),
    path("details/", views.admin_details, name="admin_details"),
]
