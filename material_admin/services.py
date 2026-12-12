from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from material_provider.models import ProviderPayout, Purchase, StudyMaterial


def is_material_admin(user):
    """Return True if the user is a Material Admin or Django superuser."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "provider_profile", None)
    return bool(profile and profile.user_type == "material_admin")


def split_full_name(full_name):
    """Split a full name string into (first_name, last_name)."""
    cleaned = " ".join((full_name or "").strip().split())
    if not cleaned:
        return "", ""
    parts = cleaned.split(" ", 1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def get_provider_metrics(providers_qs, *, admin_user=None):
    """
    Compute sales, commission, net income, material counts, and payout balances
    for the given provider User queryset without N+1 queries.
    """
    providers = list(
        providers_qs.select_related(
            "provider_profile", "provider_profile__added_by"
        ).order_by("-provider_profile__created_at", "username")
    )
    provider_ids = [p.id for p in providers]

    material_stats = {}
    payout_stats = {}
    sales_stats = {}

    if provider_ids:
        for row in (
            StudyMaterial.objects.filter(provider_id__in=provider_ids)
            .values("provider_id")
            .annotate(
                total_materials=Count("id"),
                published_materials=Count("id", filter=Q(is_published=True)),
            )
        ):
            material_stats[row["provider_id"]] = row

        for row in (
            Purchase.objects.filter(
                material__provider_id__in=provider_ids,
                payment_status="completed",
            )
            .values("material__provider_id")
            .annotate(
                sales_count=Count("id"),
                gross_sales=Coalesce(Sum("price_at_purchase"), Decimal("0.00")),
                net_income=Coalesce(
                    Sum("provider_credit_amount"), Decimal("0.00")
                ),
                commission_amount=Coalesce(
                    Sum("admin_commission_amount"), Decimal("0.00")
                ),
            )
        ):
            sales_stats[row["material__provider_id"]] = row

        for row in (
            ProviderPayout.objects.filter(provider_id__in=provider_ids)
            .values("provider_id")
            .annotate(
                paid_out=Coalesce(
                    Sum("amount", filter=Q(status="paid")), Decimal("0.00")
                ),
                pending_payouts=Coalesce(
                    Sum("amount", filter=Q(status="pending")), Decimal("0.00")
                ),
            )
        ):
            payout_stats[row["provider_id"]] = row

    rows = []
    totals = {
        "providers_count": len(providers),
        "materials_count": 0,
        "published_materials_count": 0,
        "sales_count": 0,
        "gross_sales": Decimal("0.00"),
        "commission_amount": Decimal("0.00"),
        "net_income": Decimal("0.00"),
        "paid_out": Decimal("0.00"),
        "pending_payouts": Decimal("0.00"),
        "balance_due": Decimal("0.00"),
    }

    for provider in providers:
        profile = getattr(provider, "provider_profile", None)
        commission_rate = profile.commission_rate if profile else 0
        mat_row = material_stats.get(provider.id, {})
        sale_row = sales_stats.get(provider.id, {})
        pay_row = payout_stats.get(provider.id, {})

        materials_count = mat_row.get("total_materials", 0)
        published_count = mat_row.get("published_materials", 0)
        sales_count = sale_row.get("sales_count", 0)
        gross_sales = Decimal(sale_row.get("gross_sales", Decimal("0.00"))).quantize(
            Decimal("0.01")
        )
        commission_amount = Decimal(
            sale_row.get("commission_amount", Decimal("0.00"))
        ).quantize(Decimal("0.01"))
        net_income = Decimal(
            sale_row.get("net_income", Decimal("0.00"))
        ).quantize(Decimal("0.01"))
        paid_out = Decimal(pay_row.get("paid_out", Decimal("0.00"))).quantize(
            Decimal("0.01")
        )
        pending_payouts = Decimal(
            pay_row.get("pending_payouts", Decimal("0.00"))
        ).quantize(Decimal("0.01"))
        balance_due = max(
            Decimal("0.00"), (net_income - paid_out).quantize(Decimal("0.01"))
        )

        rows.append(
            {
                "user": provider,
                "profile": profile,
                "display_name": provider.get_full_name() or provider.username,
                "is_added_by_me": bool(
                    admin_user
                    and profile
                    and profile.added_by_id == admin_user.id
                ),
                "commission_rate": commission_rate,
                "materials_count": materials_count,
                "published_materials_count": published_count,
                "sales_count": sales_count,
                "gross_sales": gross_sales,
                "commission_amount": commission_amount,
                "net_income": net_income,
                "paid_out": paid_out,
                "pending_payouts": pending_payouts,
                "balance_due": balance_due,
            }
        )

        totals["materials_count"] += materials_count
        totals["published_materials_count"] += published_count
        totals["sales_count"] += sales_count
        totals["gross_sales"] += gross_sales
        totals["commission_amount"] += commission_amount
        totals["net_income"] += net_income
        totals["paid_out"] += paid_out
        totals["pending_payouts"] += pending_payouts
        totals["balance_due"] += balance_due

    return rows, totals


def get_provider_queryset(admin_user=None):
    """Base queryset of Material Provider accounts, optionally scoped to an admin."""
    User = get_user_model()
    queryset = User.objects.filter(
        provider_profile__user_type="material_provider"
    ).select_related("provider_profile", "provider_profile__added_by")
    if admin_user is not None:
        queryset = queryset.filter(provider_profile__added_by=admin_user)
    return queryset
