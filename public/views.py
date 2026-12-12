from decimal import Decimal
import json
from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from material_provider.models import (
    MaterialProviderProfile,
    PaymentOrder,
    Purchase,
    StudyMaterial,
)
from material_provider.payments import complete_material_purchase
from material_provider.razorpay_client import (
    RazorpayError,
    create_razorpay_order,
    fetch_razorpay_payment,
    verify_razorpay_signature,
)


PUBLIC_USER_TYPES = [
    ("student", "Student"),
    ("material_provider", "Material Provider"),
]


class StudyNestUserCreationForm(UserCreationForm):
    user_type = forms.ChoiceField(
        label="I want to join as",
        choices=PUBLIC_USER_TYPES,
        initial="student",
        required=False,
    )

    class Meta(UserCreationForm.Meta):
        fields = ("username",)

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            MaterialProviderProfile.objects.create(
                user=user,
                user_type=self.cleaned_data.get("user_type") or "student",
            )
        return user


class StudyNestLoginView(LoginView):
    def get_success_url(self):
        redirect_to = self.get_redirect_url()
        if redirect_to:
            return redirect_to
        profile = getattr(self.request.user, "provider_profile", None)
        if profile and profile.user_type == "material_admin":
            return reverse("material_admin:dashboard")
        if self.request.user.is_superuser and not profile:
            return reverse("material_admin:dashboard")
        if profile and profile.user_type == "material_provider":
            return reverse("material_provider:dashboard")
        return reverse("public:catalog")


def material_catalog(request):
    collection = request.GET.get("collection", "available")
    if collection not in {"available", "purchased"}:
        collection = "available"

    materials = StudyMaterial.objects.filter(is_published=True)
    purchased_ids = set()
    if request.user.is_authenticated:
        purchased_ids = set(
            Purchase.objects.filter(student=request.user)
            .exclude(payment_status="refunded")
            .values_list("material_id", flat=True)
        )

    if collection == "purchased":
        materials = materials.filter(pk__in=purchased_ids)
    else:
        materials = materials.exclude(pk__in=purchased_ids)

    query = request.GET.get("q", "").strip()
    subject = request.GET.get("subject", "").strip()
    class_level = request.GET.get("class_level", "").strip()
    if query:
        materials = materials.filter(
            Q(title__icontains=query) | Q(subject__icontains=query)
        )
    if subject:
        materials = materials.filter(subject=subject)
    if class_level:
        materials = materials.filter(class_level=class_level)

    subjects = (
        StudyMaterial.objects.filter(is_published=True)
        .order_by("subject")
        .values_list("subject", flat=True)
        .distinct()
    )
    return render(
        request,
        "public/catalog.html",
        {
            "materials": materials,
            "collection": collection,
            "purchased_ids": purchased_ids,
            "query": query,
            "selected_subject": subject,
            "selected_class": class_level,
            "subjects": subjects,
            "class_levels": StudyMaterial.CLASS_LEVELS,
        },
    )


def material_detail(request, material_id):
    material = get_object_or_404(
        StudyMaterial, pk=material_id, is_published=True
    )
    purchased = request.user.is_authenticated and (
        Purchase.objects.filter(student=request.user, material=material)
        .exclude(payment_status="refunded")
        .exists()
    )
    razorpay_enabled = bool(
        getattr(settings, "RAZORPAY_KEY_ID", "")
        and getattr(settings, "RAZORPAY_KEY_SECRET", "")
    )
    return render(
        request,
        "public/material_detail.html",
        {
            "material": material,
            "purchased": purchased,
            "razorpay_enabled": razorpay_enabled,
            "payment_modes": PaymentOrder.PAYMENT_MODES,
        },
    )


def _parse_request_payload(request):
    if request.content_type and "application/json" in request.content_type:
        try:
            return json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST


def _build_checkout_config(payment_method):
    if payment_method == "card":
        block = {
            "name": "Card Payment",
            "instruments": [{"method": "card"}],
        }
    elif payment_method == "upi":
        block = {
            "name": "Simple UPI Payment",
            "instruments": [
                {"method": "upi", "flows": ["collect", "intent"]}
            ],
        }
    else:
        block = {
            "name": "QR Code Payment",
            "instruments": [{"method": "upi", "flows": ["qr", "intent"]}],
        }
    return {
        "display": {
            "blocks": {"selected": block},
            "sequence": ["block.selected"],
            "preferences": {"show_default_blocks": True},
        }
    }


@login_required
@require_POST
def create_payment_order(request, material_id):
    material = get_object_or_404(
        StudyMaterial, pk=material_id, is_published=True
    )
    already_owned = (
        Purchase.objects.filter(student=request.user, material=material)
        .exclude(payment_status="refunded")
        .exists()
    )
    if already_owned:
        return JsonResponse(
            {"error": "This study material is already in your library."},
            status=400,
        )

    payload = _parse_request_payload(request)
    payment_method = str(payload.get("payment_method", "card")).strip().lower()
    if payment_method not in {"card", "upi", "qr"}:
        return JsonResponse(
            {"error": "Choose Card, Simple UPI, or QR Code payment."},
            status=400,
        )

    amount = material.sale_price
    amount_paise = int((amount * 100).quantize(Decimal("1")))
    if amount_paise < 100:
        return JsonResponse(
            {"error": "Free materials can be unlocked directly without payment."},
            status=400,
        )

    receipt = f"sn_m{material.pk}_u{request.user.pk}"[:40]
    try:
        order_data = create_razorpay_order(
            amount_paise=amount_paise,
            receipt=receipt,
            notes={
                "material_id": str(material.pk),
                "user_id": str(request.user.pk),
                "preferred_method": payment_method,
            },
        )
    except RazorpayError as exc:
        return JsonResponse({"error": str(exc)}, status=502)

    razorpay_order_id = order_data.get("id", "")
    if not razorpay_order_id:
        return JsonResponse(
            {"error": "Razorpay did not return an order id."}, status=502
        )

    PaymentOrder.objects.create(
        user=request.user,
        material=material,
        amount=amount,
        amount_paise=amount_paise,
        currency=order_data.get("currency", "INR"),
        preferred_method=payment_method,
        razorpay_order_id=razorpay_order_id,
    )

    return JsonResponse(
        {
            "key_id": settings.RAZORPAY_KEY_ID,
            "order_id": razorpay_order_id,
            "amount_paise": amount_paise,
            "currency": order_data.get("currency", "INR"),
            "material_title": material.title,
            "material_description": f"{material.subject} · {material.class_level}",
            "user_name": request.user.get_full_name() or request.user.username,
            "user_email": request.user.email or "",
            "payment_method": payment_method,
            "checkout_config": _build_checkout_config(payment_method),
        }
    )


@login_required
@require_POST
def verify_payment(request, material_id):
    material = get_object_or_404(
        StudyMaterial, pk=material_id, is_published=True
    )
    payload = _parse_request_payload(request)
    razorpay_order_id = str(payload.get("razorpay_order_id", "")).strip()
    razorpay_payment_id = str(payload.get("razorpay_payment_id", "")).strip()
    razorpay_signature = str(payload.get("razorpay_signature", "")).strip()

    payment_order = get_object_or_404(
        PaymentOrder,
        razorpay_order_id=razorpay_order_id,
        user=request.user,
        material=material,
    )

    if not verify_razorpay_signature(
        order_id=razorpay_order_id,
        payment_id=razorpay_payment_id,
        signature=razorpay_signature,
    ):
        if payment_order.status != "paid":
            payment_order.status = "failed"
            payment_order.save(update_fields=["status"])
        return JsonResponse(
            {"error": "Payment signature verification failed."}, status=400
        )

    actual_method = payment_order.preferred_method
    try:
        payment_info = fetch_razorpay_payment(razorpay_payment_id)
    except RazorpayError as exc:
        if "Razorpay API error" in str(exc):
            return JsonResponse({"error": str(exc)}, status=400)
        payment_info = None

    if payment_info:
        if payment_info.get("order_id") and payment_info.get("order_id") != razorpay_order_id:
            return JsonResponse(
                {"error": "Payment does not match the created order."},
                status=400,
            )
        rzp_status = payment_info.get("status", "")
        if rzp_status and rzp_status not in {"captured", "authorized"}:
            return JsonResponse(
                {"error": f"Payment status is '{rzp_status}', not completed."},
                status=400,
            )
        rzp_method = (payment_info.get("method") or "").lower()
        if rzp_method == "card":
            actual_method = "card"
        elif rzp_method == "upi":
            actual_method = "qr" if payment_order.preferred_method == "qr" else "upi"
        elif rzp_method:
            actual_method = "other"

    with transaction.atomic():
        locked_order = PaymentOrder.objects.select_for_update().get(
            pk=payment_order.pk
        )
        locked_order.status = "paid"
        locked_order.razorpay_payment_id = razorpay_payment_id
        locked_order.razorpay_signature = razorpay_signature
        locked_order.actual_method = actual_method
        locked_order.paid_at = locked_order.paid_at or timezone.now()
        locked_order.save()

        purchase, _ = complete_material_purchase(
            student=request.user,
            material=material,
            price_at_purchase=locked_order.amount,
            payment_method=actual_method,
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
            razorpay_signature=razorpay_signature,
        )

    method_labels = {
        "card": "Card Payment",
        "upi": "Simple UPI Payment",
        "qr": "QR Code Payment",
    }
    messages.success(
        request,
        f"Payment successful via {method_labels.get(actual_method, 'Online Payment')}! Your study material is unlocked.",
    )
    return JsonResponse(
        {
            "status": "ok",
            "purchase_id": purchase.pk,
            "payment_method": actual_method,
            "redirect_url": reverse("public:detail", args=[material.id]),
            "library_url": reverse("public:library"),
        }
    )


@login_required
@require_POST
def purchase_material(request, material_id):
    material = get_object_or_404(
        StudyMaterial, pk=material_id, is_published=True
    )
    _, created = complete_material_purchase(
        student=request.user,
        material=material,
        price_at_purchase=material.sale_price,
        payment_method="demo",
    )
    if created:
        messages.success(
            request,
            "Demo purchase complete. No payment was charged.",
        )
    else:
        messages.info(request, "This note is already in your library.")
    return redirect("public:library")


@login_required
def student_library(request):
    purchases = (
        Purchase.objects.filter(student=request.user, material__is_published=True)
        .exclude(payment_status="refunded")
        .select_related("material")
    )
    return render(request, "public/library.html", {"purchases": purchases})


@login_required
def download_material(request, material_id):
    material = get_object_or_404(
        StudyMaterial, pk=material_id, is_published=True
    )
    has_purchase = (
        Purchase.objects.filter(student=request.user, material=material)
        .exclude(payment_status="refunded")
        .exists()
    )
    if not has_purchase or not material.notes_file:
        raise Http404("Study notes are not available.")
    return FileResponse(
        material.notes_file.open("rb"),
        as_attachment=True,
        filename=Path(material.notes_file.name).name,
    )


def register_student(request):
    if request.user.is_authenticated:
        profile = getattr(request.user, "provider_profile", None)
        if profile and profile.user_type == "material_admin":
            return redirect("material_admin:dashboard")
        if request.user.is_superuser and not profile:
            return redirect("material_admin:dashboard")
        if profile and profile.user_type == "material_provider":
            return redirect("material_provider:dashboard")
        return redirect("public:catalog")

    form = StudyNestUserCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        if form.cleaned_data.get("user_type") == "material_provider":
            messages.success(request, "Your material provider account is ready.")
            return redirect("material_provider:dashboard")
        messages.success(request, "Your student account is ready.")
        return redirect("public:catalog")
    return render(request, "public/register.html", {"form": form})
