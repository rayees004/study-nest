from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q

from .models import CreditTransaction, Purchase


def _fallback_admin_user():
    User = get_user_model()
    return (
        User.objects.filter(
            Q(provider_profile__user_type="material_admin")
            | Q(is_superuser=True)
        )
        .order_by("id")
        .first()
    )


def calculate_purchase_split(material, amount):
    """
    Calculate (commission_rate, provider_credit, admin_commission, credited_admin)
    for a study material purchase amount.
    """
    amount_dec = Decimal(amount).quantize(Decimal("0.01"))
    provider = material.provider
    if provider is None:
        return (
            100,
            Decimal("0.00"),
            amount_dec,
            _fallback_admin_user(),
        )

    profile = getattr(provider, "provider_profile", None)
    rate = profile.commission_rate if profile else 0
    credited_admin = (
        profile.added_by if (profile and profile.added_by_id) else None
    )
    if credited_admin is None and rate > 0:
        credited_admin = _fallback_admin_user()

    admin_commission = (
        amount_dec * Decimal(rate) / Decimal("100")
    ).quantize(Decimal("0.01"))
    provider_credit = (amount_dec - admin_commission).quantize(Decimal("0.01"))
    return rate, provider_credit, admin_commission, credited_admin


def sync_purchase_credits(purchase):
    """
    Ensure purchase split fields and CreditTransaction ledger rows stay
    accurately synchronized with purchase.payment_status.
    """
    if purchase.payment_status != "completed":
        purchase.credit_transactions.all().delete()
        if (
            purchase.provider_credit_amount != Decimal("0.00")
            or purchase.admin_commission_amount != Decimal("0.00")
        ):
            Purchase.objects.filter(pk=purchase.pk).update(
                provider_credit_amount=Decimal("0.00"),
                admin_commission_amount=Decimal("0.00"),
            )
            purchase.provider_credit_amount = Decimal("0.00")
            purchase.admin_commission_amount = Decimal("0.00")
        return purchase

    if (
        purchase.provider_credit_amount == Decimal("0.00")
        and purchase.admin_commission_amount == Decimal("0.00")
        and Decimal(purchase.price_at_purchase) > Decimal("0.00")
    ):
        rate, provider_credit, admin_commission, credited_admin = (
            calculate_purchase_split(
                purchase.material, purchase.price_at_purchase
            )
        )
        Purchase.objects.filter(pk=purchase.pk).update(
            commission_rate_at_purchase=rate,
            provider_credit_amount=provider_credit,
            admin_commission_amount=admin_commission,
            credited_admin=credited_admin,
        )
        purchase.commission_rate_at_purchase = rate
        purchase.provider_credit_amount = provider_credit
        purchase.admin_commission_amount = admin_commission
        purchase.credited_admin = credited_admin

    if (
        purchase.material.provider_id
        and purchase.provider_credit_amount > Decimal("0.00")
    ):
        CreditTransaction.objects.get_or_create(
            purchase=purchase,
            user=purchase.material.provider,
            credit_type="provider_credit",
            defaults={
                "amount": purchase.provider_credit_amount,
                "description": (
                    f"Sale credit for '{purchase.material.title}' "
                    f"(Order #{purchase.pk})"
                ),
            },
        )

    if (
        purchase.credited_admin_id
        and purchase.admin_commission_amount > Decimal("0.00")
    ):
        CreditTransaction.objects.get_or_create(
            purchase=purchase,
            user=purchase.credited_admin,
            credit_type="admin_commission",
            defaults={
                "amount": purchase.admin_commission_amount,
                "description": (
                    f"Commission ({purchase.commission_rate_at_purchase}%) "
                    f"for '{purchase.material.title}' (Order #{purchase.pk})"
                ),
            },
        )

    return purchase


@transaction.atomic
def complete_material_purchase(
    *,
    student,
    material,
    price_at_purchase,
    payment_method="other",
    razorpay_order_id="",
    razorpay_payment_id="",
    razorpay_signature="",
):
    """
    Create or reactivate a completed Purchase and immediately record
    Material Provider credit and Material Admin commission credit.
    """
    amount_dec = Decimal(price_at_purchase).quantize(Decimal("0.01"))
    rate, provider_credit, admin_commission, credited_admin = (
        calculate_purchase_split(material, amount_dec)
    )

    purchase, created = Purchase.objects.select_for_update().get_or_create(
        student=student,
        material=material,
        defaults={
            "price_at_purchase": amount_dec,
            "payment_status": "completed",
            "payment_method": payment_method,
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": razorpay_signature,
            "commission_rate_at_purchase": rate,
            "provider_credit_amount": provider_credit,
            "admin_commission_amount": admin_commission,
            "credited_admin": credited_admin,
        },
    )

    newly_completed = created
    if not created and purchase.payment_status != "completed":
        purchase.price_at_purchase = amount_dec
        purchase.payment_status = "completed"
        purchase.payment_method = payment_method
        purchase.razorpay_order_id = razorpay_order_id
        purchase.razorpay_payment_id = razorpay_payment_id
        purchase.razorpay_signature = razorpay_signature
        purchase.commission_rate_at_purchase = rate
        purchase.provider_credit_amount = provider_credit
        purchase.admin_commission_amount = admin_commission
        purchase.credited_admin = credited_admin
        purchase.save()
        newly_completed = True

    sync_purchase_credits(purchase)
    return purchase, newly_completed
