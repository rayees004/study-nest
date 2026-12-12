from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce, TruncWeek
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import CreditTransaction, ProviderPayout, Purchase, StudyMaterial


class StudyMaterialForm(forms.ModelForm):
    subject = forms.ChoiceField(
        label="Category",
        widget=forms.Select(attrs={"class": "form-select", "id": "id_subject"}),
    )
    new_subject = forms.CharField(
        label="New category name",
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter category name (e.g. Science, Mathematics)",
                "class": "form-input",
                "id": "id_new_subject",
            }
        ),
    )
    class_level = forms.ChoiceField(
        label="Class",
        widget=forms.Select(attrs={"class": "form-select", "id": "id_class_level"}),
    )

    class Meta:
        model = StudyMaterial
        fields = (
            "title",
            "subject",
            "class_level",
            "description",
            "price",
            "cover_image_file",
            "notes_content",
            "notes_file",
            "explanation_video",
            "offer_percentage",
        )
        labels = {
            "title": "Material name",
            "class_level": "Class",
            "description": "Description",
            "price": "Amount",
            "cover_image_file": "Cover picture",
            "notes_content": "Material explanation",
            "notes_file": "Study material file",
            "explanation_video": "Explanation video (optional)",
            "offer_percentage": "Offer rate (%)",
        }
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "placeholder": "e.g., Complete Class 10 Physics Mechanics Notes",
                    "class": "form-input",
                    "id": "id_title",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Brief summary of what this study material covers (visible to students on cards)...",
                    "class": "form-textarea",
                    "id": "id_description",
                }
            ),
            "notes_content": forms.Textarea(
                attrs={
                    "rows": 6,
                    "placeholder": "Write or paste the full study notes, key formulas, summary, and explanations here...",
                    "class": "form-textarea",
                    "id": "id_notes_content",
                }
            ),
            "price": forms.NumberInput(
                attrs={
                    "min": "0",
                    "step": "1",
                    "placeholder": "0",
                    "class": "form-input",
                    "id": "id_price",
                }
            ),
            "offer_percentage": forms.NumberInput(
                attrs={
                    "min": 0,
                    "max": 100,
                    "placeholder": "0",
                    "class": "form-input",
                    "id": "id_offer_percentage",
                }
            ),
            "cover_image_file": forms.ClearableFileInput(
                attrs={"accept": "image/*", "class": "file-input-hidden", "id": "id_cover_image_file"}
            ),
            "notes_file": forms.ClearableFileInput(
                attrs={"accept": ".pdf,.doc,.docx,.txt,.zip", "class": "file-input-hidden", "id": "id_notes_file"}
            ),
            "explanation_video": forms.ClearableFileInput(
                attrs={"accept": "video/*", "class": "file-input-hidden", "id": "id_explanation_video"}
            ),
        }

    def __init__(self, *args, provider=None, **kwargs):
        super().__init__(*args, **kwargs)
        categories = []
        if provider is not None:
            categories = list(
                StudyMaterial.objects.filter(provider=provider)
                .order_by("subject")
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

        current_class = self.instance.class_level if self.instance.pk else ""
        classes = [c for c, _ in StudyMaterial.CLASS_LEVELS]
        if current_class and current_class not in classes:
            classes.append(current_class)
        posted_class = self.data.get("class_level") if self.data else None
        if posted_class and posted_class not in classes:
            classes.append(posted_class)
        self.fields["class_level"].choices = [
            ("", "Select target class"),
            *((c, c) for c in classes),
        ]

    def clean(self):
        cleaned_data = super().clean()
        category = cleaned_data.get("subject")
        new_category = cleaned_data.get("new_subject", "").strip()
        if category == "__new__":
            if not new_category:
                self.add_error("new_subject", "Enter a name for the new category.")
            else:
                cleaned_data["subject"] = new_category
        elif new_category:
            self.add_error(
                "new_subject",
                "Choose 'Add a new category' to use this field.",
            )
        return cleaned_data


class AccountDetailsForm(forms.Form):
    full_name = forms.CharField(
        label="Full name",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Your full name",
                "class": "form-input",
            }
        ),
    )
    email = forms.EmailField(
        label="Email address",
        required=False,
        widget=forms.EmailInput(
            attrs={
                "placeholder": "you@example.com",
                "class": "form-input",
            }
        ),
    )
    phone = forms.CharField(
        label="Phone number",
        max_length=30,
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
                "placeholder": "e.g., Class 10 Mathematics & Science",
                "class": "form-input",
            }
        ),
    )
    account_holder_name = forms.CharField(
        label="Account holder name",
        max_length=120,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Name as on bank account / UPI",
                "class": "form-input",
            }
        ),
    )
    bank_name = forms.CharField(
        label="Bank name",
        max_length=120,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., HDFC Bank, SBI",
                "class": "form-input",
            }
        ),
    )
    account_number = forms.CharField(
        label="Account number",
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter bank account number",
                "class": "form-input",
            }
        ),
    )
    ifsc_code = forms.CharField(
        label="IFSC code",
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., HDFC0001234",
                "class": "form-input",
            }
        ),
    )
    upi_id = forms.CharField(
        label="UPI ID",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "placeholder": "e.g., yourname@okaxis",
                "class": "form-input",
            }
        ),
    )

    def __init__(self, *args, user=None, profile=None, **kwargs):
        self.user = user
        self.profile = profile
        super().__init__(*args, **kwargs)
        if user is not None and not self.is_bound:
            self.initial.update(
                {
                    "full_name": user.get_full_name() or user.username,
                    "email": user.email,
                    "phone": profile.phone if profile else "",
                    "specialization": profile.specialization if profile else "",
                    "account_holder_name": (
                        profile.account_holder_name if profile else ""
                    )
                    or user.get_full_name()
                    or user.username,
                    "bank_name": profile.bank_name if profile else "",
                    "account_number": profile.account_number if profile else "",
                    "ifsc_code": profile.ifsc_code if profile else "",
                    "upi_id": profile.upi_id if profile else "",
                }
            )

    def clean(self):
        cleaned_data = super().clean()
        bank_name = (cleaned_data.get("bank_name") or "").strip()
        account_number = (cleaned_data.get("account_number") or "").strip()
        ifsc_code = (cleaned_data.get("ifsc_code") or "").strip().upper()
        upi_id = (cleaned_data.get("upi_id") or "").strip()

        cleaned_data["bank_name"] = bank_name
        cleaned_data["account_number"] = account_number
        cleaned_data["ifsc_code"] = ifsc_code
        cleaned_data["upi_id"] = upi_id

        bank_fields = [bank_name, account_number, ifsc_code]
        if any(bank_fields) and not all(bank_fields):
            if not bank_name:
                self.add_error("bank_name", "Enter the bank name.")
            if not account_number:
                self.add_error("account_number", "Enter the account number.")
            if not ifsc_code:
                self.add_error("ifsc_code", "Enter the IFSC code.")

        has_complete_bank = all(bank_fields)
        if not has_complete_bank and not upi_id:
            raise forms.ValidationError(
                "Please provide either complete Bank Account details (Bank name, Account number, IFSC) or a UPI ID."
            )
        return cleaned_data

    def save(self):
        full_name = " ".join(self.cleaned_data["full_name"].strip().split())
        parts = full_name.split(" ", 1) if full_name else ["", ""]
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ""

        with transaction.atomic():
            self.user.first_name = first_name
            self.user.last_name = last_name
            self.user.email = self.cleaned_data.get("email", "").strip()
            self.user.save(update_fields=["first_name", "last_name", "email"])

            profile = self.profile
            profile.phone = self.cleaned_data["phone"].strip()
            profile.specialization = (
                self.cleaned_data.get("specialization") or ""
            ).strip()
            profile.account_holder_name = self.cleaned_data[
                "account_holder_name"
            ].strip()
            profile.bank_name = self.cleaned_data["bank_name"]
            profile.account_number = self.cleaned_data["account_number"]
            profile.ifsc_code = self.cleaned_data["ifsc_code"]
            profile.upi_id = self.cleaned_data["upi_id"]

            summary_parts = []
            if profile.bank_name and profile.account_number and profile.ifsc_code:
                masked_ac = (
                    f"****{profile.account_number[-4:]}"
                    if len(profile.account_number) > 4
                    else profile.account_number
                )
                summary_parts.append(
                    f"{profile.account_holder_name} · {profile.bank_name} A/C {masked_ac} ({profile.ifsc_code})"
                )
            if profile.upi_id:
                summary_parts.append(f"UPI: {profile.upi_id}")
            if summary_parts:
                profile.payout_details = " | ".join(summary_parts)

            profile.save()
        return profile


def _base_provider_context(request, active_nav):
    profile = getattr(request.user, "provider_profile", None)
    return {
        "provider_name": request.user.get_full_name() or request.user.username,
        "provider_profile": profile,
        "has_account_details": bool(profile and profile.has_account_details),
        "active_nav": active_nav,
    }


def _build_weekly_credit_chart(purchases_qs):
    today = timezone.localdate()
    current_week = today - timedelta(days=today.weekday())
    week_starts = [
        current_week - timedelta(weeks=offset) for offset in range(3, -1, -1)
    ]
    weekly_revenue = {}
    for row in (
        purchases_qs.filter(purchased_at__date__gte=week_starts[0])
        .annotate(week=TruncWeek("purchased_at"))
        .values("week")
        .annotate(revenue=Sum("provider_credit_amount"))
    ):
        week = row["week"]
        if hasattr(week, "date"):
            week = week.date()
        weekly_revenue[week] = row["revenue"] or Decimal("0")

    sales_weeks = [
        {
            "label": f"Week {index + 1}",
            "revenue": weekly_revenue.get(week, Decimal("0")),
        }
        for index, week in enumerate(week_starts)
    ]
    max_revenue = max(
        (week["revenue"] for week in sales_weeks),
        default=Decimal("0"),
    ) or Decimal("1")
    chart_points = [
        {
            **week,
            "x": 30 + index * 155,
            "y": 128 - float(week["revenue"] / max_revenue) * 92,
        }
        for index, week in enumerate(sales_weeks)
    ]
    chart_path = " ".join(
        ("M" if index == 0 else "L")
        + f' {point["x"]} {point["y"]:.1f}'
        for index, point in enumerate(chart_points)
    )
    chart_area_path = (
        f"{chart_path} L {chart_points[-1]['x']} 128 "
        f"L {chart_points[0]['x']} 128 Z"
    )
    return {
        "sales_weeks": chart_points,
        "chart_path": chart_path,
        "chart_area_path": chart_area_path,
        "chart_max_revenue": max_revenue,
    }


def material_provider_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        profile = getattr(request.user, "provider_profile", None)
        if not profile or profile.user_type != "material_provider":
            messages.error(request, "A material provider account is required.")
            return redirect("public:catalog")
        return view(request, *args, **kwargs)

    return wrapped


@material_provider_required
def dashboard(request):
    materials = StudyMaterial.objects.filter(provider=request.user)
    query = request.GET.get("q", "").strip()
    matching_materials = materials
    if query:
        matching_materials = materials.filter(
            Q(title__icontains=query) | Q(subject__icontains=query)
        )
    purchases = Purchase.objects.filter(
        material__provider=request.user,
        payment_status="completed",
    ).select_related("student", "material")
    totals = purchases.aggregate(
        earnings=Sum("provider_credit_amount"),
        gross_sales=Sum("price_at_purchase"),
        admin_commission=Sum("admin_commission_amount"),
        orders=Count("pk"),
        students=Count("student", distinct=True),
    )
    paid_out = (
        ProviderPayout.objects.filter(
            provider=request.user, status="paid"
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )
    earnings = totals["earnings"] or Decimal("0")
    available_credit = max(Decimal("0"), earnings - paid_out)

    today = timezone.localdate()
    chart_data = _build_weekly_credit_chart(purchases)

    top_materials = list(
        matching_materials.annotate(
            sales=Count(
                "purchases", filter=Q(purchases__payment_status="completed")
            )
        ).order_by("-sales", "title")[:3]
    )
    max_sales = max((material.sales for material in top_materials), default=0)
    for material in top_materials:
        material.sales_percent = (
            round(material.sales * 100 / max_sales) if max_sales else 0
        )
    credit_transactions = (
        CreditTransaction.objects.filter(
            user=request.user,
            credit_type="provider_credit",
            purchase__payment_status="completed",
        )
        .select_related("purchase", "purchase__material")
        .order_by("-created_at")[:5]
    )
    context = {
        **_base_provider_context(request, "dashboard"),
        "materials_count": materials.count(),
        "earnings": earnings,
        "gross_sales": totals["gross_sales"] or Decimal("0"),
        "admin_commission": totals["admin_commission"] or Decimal("0"),
        "paid_out": paid_out,
        "available_credit": available_credit,
        "orders_count": totals["orders"],
        "students_count": totals["students"],
        "recent_purchases": purchases.order_by("-purchased_at")[:5],
        "credit_transactions": credit_transactions,
        "top_materials": top_materials,
        "date_range": f"{today.strftime('%b')} 1 – {today.strftime('%b %d, %Y')}",
        "search_query": query,
        **chart_data,
    }
    return render(request, "material_provider/dashboard.html", context)


@material_provider_required
def materials(request):
    provider_materials = StudyMaterial.objects.filter(provider=request.user)
    query = request.GET.get("q", "").strip()
    category = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()
    if query:
        provider_materials = provider_materials.filter(
            Q(title__icontains=query)
            | Q(subject__icontains=query)
            | Q(description__icontains=query)
        )
    if category:
        provider_materials = provider_materials.filter(subject=category)
    if status == "published":
        provider_materials = provider_materials.filter(is_published=True)
    elif status == "unpublished":
        provider_materials = provider_materials.filter(is_published=False)
    return render(
        request,
        "material_provider/materials.html",
        {
            **_base_provider_context(request, "materials"),
            "provider_materials": provider_materials.order_by("-created_at"),
            "materials_count": StudyMaterial.objects.filter(provider=request.user).count(),
            "categories": (
                StudyMaterial.objects.filter(provider=request.user)
                .order_by("subject")
                .values_list("subject", flat=True)
                .distinct()
            ),
            "selected_category": category,
            "selected_status": status,
            "search_query": query,
        },
    )


@material_provider_required
def add_material(request):
    profile = getattr(request.user, "provider_profile", None)
    if not profile or not profile.has_account_details:
        messages.warning(
            request,
            "Please add your Account Details (bank account or UPI) before providing new study materials.",
        )
        return redirect("material_provider:account_details")

    form = StudyMaterialForm(
        request.POST or None,
        request.FILES or None,
        provider=request.user,
    )
    if request.method == "POST" and form.is_valid():
        material = form.save(commit=False)
        material.provider = request.user
        material.save()
        messages.success(request, "Your study material has been added.")
        return redirect("material_provider:materials")
    return render(
        request,
        "material_provider/add_material.html",
        {
            **_base_provider_context(request, "materials"),
            "form": form,
            "is_edit": False,
        },
    )


@material_provider_required
def edit_material(request, material_id):
    material = get_object_or_404(
        StudyMaterial,
        pk=material_id,
        provider=request.user,
    )
    form = StudyMaterialForm(
        request.POST or None,
        request.FILES or None,
        instance=material,
        provider=request.user,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your study material has been updated.")
        return redirect("material_provider:materials")
    return render(
        request,
        "material_provider/add_material.html",
        {
            **_base_provider_context(request, "materials"),
            "form": form,
            "is_edit": True,
            "material": material,
        },
    )


@material_provider_required
@require_POST
def toggle_material_published(request, material_id):
    material = get_object_or_404(
        StudyMaterial,
        pk=material_id,
        provider=request.user,
    )
    material.is_published = not material.is_published
    material.save(update_fields=["is_published"])
    status = "published" if material.is_published else "unpublished"
    messages.success(request, f"Your study material is now {status}.")
    return redirect("material_provider:materials")


@material_provider_required
def my_earnings(request):
    query = request.GET.get("q", "").strip()
    method_filter = request.GET.get("method", "").strip()

    completed_purchases = Purchase.objects.filter(
        material__provider=request.user,
        payment_status="completed",
    ).select_related("student", "material")

    today = timezone.localdate()
    summary = completed_purchases.aggregate(
        credited_earnings=Coalesce(
            Sum("provider_credit_amount"), Decimal("0.00")
        ),
        gross_sales=Coalesce(Sum("price_at_purchase"), Decimal("0.00")),
        admin_commission=Coalesce(
            Sum("admin_commission_amount"), Decimal("0.00")
        ),
        orders_count=Count("id"),
        month_earnings=Coalesce(
            Sum(
                "provider_credit_amount",
                filter=Q(
                    purchased_at__year=today.year,
                    purchased_at__month=today.month,
                ),
            ),
            Decimal("0.00"),
        ),
        month_orders=Count(
            "id",
            filter=Q(
                purchased_at__year=today.year,
                purchased_at__month=today.month,
            ),
        ),
    )

    payout_stats = ProviderPayout.objects.filter(
        provider=request.user
    ).aggregate(
        paid_out=Coalesce(
            Sum("amount", filter=Q(status="paid")), Decimal("0.00")
        ),
        pending_payouts=Coalesce(
            Sum("amount", filter=Q(status="pending")), Decimal("0.00")
        ),
        payouts_count=Count("id"),
    )
    available_credit = max(
        Decimal("0.00"),
        summary["credited_earnings"] - payout_stats["paid_out"],
    )

    method_labels = dict(Purchase.PAYMENT_METHODS)
    method_breakdown = [
        {
            "code": row["payment_method"],
            "label": method_labels.get(row["payment_method"], "Other"),
            "count": row["count"],
            "amount": row["amount"],
        }
        for row in completed_purchases.values("payment_method")
        .annotate(
            count=Count("id"),
            amount=Coalesce(Sum("provider_credit_amount"), Decimal("0.00")),
        )
        .order_by("-amount")
    ]

    material_earnings = list(
        StudyMaterial.objects.filter(provider=request.user)
        .annotate(
            sales_count=Count(
                "purchases",
                filter=Q(purchases__payment_status="completed"),
            ),
            gross_sales=Coalesce(
                Sum(
                    "purchases__price_at_purchase",
                    filter=Q(purchases__payment_status="completed"),
                ),
                Decimal("0.00"),
            ),
            commission_deducted=Coalesce(
                Sum(
                    "purchases__admin_commission_amount",
                    filter=Q(purchases__payment_status="completed"),
                ),
                Decimal("0.00"),
            ),
            net_credited=Coalesce(
                Sum(
                    "purchases__provider_credit_amount",
                    filter=Q(purchases__payment_status="completed"),
                ),
                Decimal("0.00"),
            ),
        )
        .order_by("-net_credited", "title")
    )

    credits_qs = CreditTransaction.objects.filter(
        user=request.user,
        credit_type="provider_credit",
        purchase__payment_status="completed",
    ).select_related("purchase", "purchase__material", "purchase__student")
    if query:
        credits_qs = credits_qs.filter(
            Q(purchase__material__title__icontains=query)
            | Q(purchase__student__username__icontains=query)
            | Q(purchase__razorpay_payment_id__icontains=query)
        )
    if method_filter in method_labels:
        credits_qs = credits_qs.filter(purchase__payment_method=method_filter)

    payouts = ProviderPayout.objects.filter(
        provider=request.user
    ).select_related("handled_by")

    chart_data = _build_weekly_credit_chart(completed_purchases)
    context = {
        **_base_provider_context(request, "earnings"),
        "search_query": query,
        "selected_method": method_filter,
        "payment_methods": Purchase.PAYMENT_METHODS,
        "summary": summary,
        "payout_stats": payout_stats,
        "available_credit": available_credit,
        "method_breakdown": method_breakdown,
        "material_earnings": material_earnings,
        "credits": credits_qs.order_by("-created_at")[:50],
        "payouts": payouts[:30],
        **chart_data,
    }
    return render(request, "material_provider/earnings.html", context)


@material_provider_required
def order_details(request):
    query = request.GET.get("q", "").strip()
    material_filter = request.GET.get("material", "").strip()
    method_filter = request.GET.get("method", "").strip()
    status_filter = request.GET.get("status", "").strip()

    orders_qs = Purchase.objects.filter(
        material__provider=request.user
    ).select_related("student", "material")

    if query:
        orders_qs = orders_qs.filter(
            Q(material__title__icontains=query)
            | Q(material__subject__icontains=query)
            | Q(student__username__icontains=query)
            | Q(student__first_name__icontains=query)
            | Q(razorpay_payment_id__icontains=query)
            | Q(razorpay_order_id__icontains=query)
        )
    if material_filter.isdigit():
        orders_qs = orders_qs.filter(material_id=int(material_filter))
    if method_filter in dict(Purchase.PAYMENT_METHODS):
        orders_qs = orders_qs.filter(payment_method=method_filter)
    if status_filter in dict(Purchase.PAYMENT_STATUSES):
        orders_qs = orders_qs.filter(payment_status=status_filter)

    summary = orders_qs.aggregate(
        total_orders=Count("id"),
        completed_orders=Count("id", filter=Q(payment_status="completed")),
        gross_sales=Coalesce(
            Sum("price_at_purchase", filter=Q(payment_status="completed")),
            Decimal("0.00"),
        ),
        provider_credited=Coalesce(
            Sum(
                "provider_credit_amount",
                filter=Q(payment_status="completed"),
            ),
            Decimal("0.00"),
        ),
    )

    context = {
        **_base_provider_context(request, "orders"),
        "search_query": query,
        "selected_material": material_filter,
        "selected_method": method_filter,
        "selected_status": status_filter,
        "provider_materials": StudyMaterial.objects.filter(
            provider=request.user
        ).order_by("title"),
        "payment_methods": Purchase.PAYMENT_METHODS,
        "payment_statuses": Purchase.PAYMENT_STATUSES,
        "summary": summary,
        "orders": orders_qs.order_by("-purchased_at")[:100],
    }
    return render(request, "material_provider/orders.html", context)


@material_provider_required
def account_details(request):
    profile = getattr(request.user, "provider_profile", None)
    form = AccountDetailsForm(
        request.POST or None,
        user=request.user,
        profile=profile,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request,
            "Your account details have been saved. You can now provide new study materials.",
        )
        return redirect("material_provider:account_details")

    context = {
        **_base_provider_context(request, "account_details"),
        "form": form,
        "profile": profile,
    }
    return render(request, "material_provider/account_details.html", context)
