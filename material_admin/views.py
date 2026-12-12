from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce, TruncWeek
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from material_provider.models import (
    CreditTransaction,
    MaterialProviderProfile,
    ProviderPayout,
    Purchase,
    StudyMaterial,
)
from material_provider.payments import sync_purchase_credits

from .forms import (
    AddMaterialProviderForm,
    AdminStudyMaterialForm,
    EditMaterialProviderForm,
    MaterialAdminDetailsForm,
    ProviderPayoutForm,
)
from .services import (
    get_provider_metrics,
    get_provider_queryset,
    is_material_admin,
)

User = get_user_model()


def material_admin_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not is_material_admin(request.user):
            messages.error(request, "A material admin account is required.")
            profile = getattr(request.user, "provider_profile", None)
            if profile and profile.user_type == "material_provider":
                return redirect("material_provider:dashboard")
            return redirect("public:catalog")
        return view(request, *args, **kwargs)

    return wrapped


def _admin_display_name(user):
    return user.get_full_name() or user.username


def _build_weekly_sales_chart(
    queryset, *, date_field="purchased_at", amount_field="price_at_purchase"
):
    today = timezone.localdate()
    current_week = today - timedelta(days=today.weekday())
    week_starts = [
        current_week - timedelta(weeks=offset) for offset in range(3, -1, -1)
    ]
    weekly_revenue = {}
    for row in (
        queryset.filter(**{f"{date_field}__date__gte": week_starts[0]})
        .annotate(week=TruncWeek(date_field))
        .values("week")
        .annotate(revenue=Sum(amount_field))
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


def _annotate_materials_with_sales(queryset):
    return queryset.select_related(
        "provider", "provider__provider_profile"
    ).annotate(
        sales_count=Count(
            "purchases", filter=Q(purchases__payment_status="completed")
        ),
        gross_revenue=Coalesce(
            Sum(
                "purchases__price_at_purchase",
                filter=Q(purchases__payment_status="completed"),
            ),
            Decimal("0.00"),
        ),
    )


def _safe_next_url(request, fallback_name):
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}
    ):
        return next_url
    return redirect(fallback_name).url


def _base_admin_context(request, active_nav):
    pending_payouts_count = ProviderPayout.objects.filter(
        provider__provider_profile__added_by=request.user,
        status="pending",
    ).count()
    return {
        "admin_name": _admin_display_name(request.user),
        "admin_profile": getattr(request.user, "provider_profile", None),
        "active_nav": active_nav,
        "pending_payouts_count": pending_payouts_count,
    }


def _get_owned_provider_or_404(admin_user, provider_id):
    return get_object_or_404(
        User,
        pk=provider_id,
        provider_profile__user_type="material_provider",
        provider_profile__added_by=admin_user,
    )


@material_admin_required
def dashboard(request):
    query = request.GET.get("q", "").strip()
    added_providers_qs = get_provider_queryset(admin_user=request.user)
    if query:
        added_providers_qs = added_providers_qs.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(provider_profile__specialization__icontains=query)
        )

    added_rows, added_totals = get_provider_metrics(
        added_providers_qs, admin_user=request.user
    )

    added_purchases = Purchase.objects.filter(
        material__provider__provider_profile__added_by=request.user,
        payment_status="completed",
    )
    chart_data = _build_weekly_sales_chart(added_purchases)

    recent_purchases_qs = Purchase.objects.filter(
        material__provider__provider_profile__added_by=request.user
    ).select_related("student", "material", "material__provider")
    if query:
        recent_purchases_qs = recent_purchases_qs.filter(
            Q(material__title__icontains=query)
            | Q(material__subject__icontains=query)
            | Q(material__provider__username__icontains=query)
        )
    recent_purchases = recent_purchases_qs.order_by("-purchased_at")[:5]

    today = timezone.localdate()
    context = {
        **_base_admin_context(request, "dashboard"),
        "search_query": query,
        "date_range": f"{today.strftime('%b')} 1 – {today.strftime('%b %d, %Y')}",
        "added_rows": added_rows,
        "added_totals": added_totals,
        "recent_purchases": recent_purchases,
        "chart_scope_label": "Your added providers · Last 4 weeks",
        **chart_data,
    }
    return render(request, "material_admin/dashboard.html", context)


@material_admin_required
def providers(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    added_qs = get_provider_queryset(admin_user=request.user)
    if query:
        added_qs = added_qs.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(provider_profile__specialization__icontains=query)
            | Q(provider_profile__provided_details__icontains=query)
        )
    if status == "active":
        added_qs = added_qs.filter(is_active=True)
    elif status == "inactive":
        added_qs = added_qs.filter(is_active=False)

    added_rows, added_totals = get_provider_metrics(
        added_qs, admin_user=request.user
    )

    context = {
        **_base_admin_context(request, "providers"),
        "search_query": query,
        "selected_status": status,
        "added_rows": added_rows,
        "added_totals": added_totals,
    }
    return render(request, "material_admin/providers.html", context)


@material_admin_required
def add_provider(request):
    form = AddMaterialProviderForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        provider_user = form.save(added_by=request.user)
        messages.success(
            request,
            f"Material provider '{provider_user.get_full_name() or provider_user.username}' has been added.",
        )
        return redirect(
            "material_admin:provider_detail", provider_id=provider_user.id
        )
    return render(
        request,
        "material_admin/provider_form.html",
        {
            **_base_admin_context(request, "providers"),
            "form": form,
            "is_edit": False,
        },
    )


@material_admin_required
def provider_detail(request, provider_id):
    provider_user = _get_owned_provider_or_404(request.user, provider_id)
    payout_form = ProviderPayoutForm(
        request.POST or None,
        fixed_provider=provider_user,
        admin_user=request.user,
    )
    if request.method == "POST" and payout_form.is_valid():
        payout = payout_form.save(commit=False)
        payout.provider = provider_user
        payout.handled_by = request.user
        if payout.status == "paid":
            payout.paid_at = timezone.now()
        payout.save()
        messages.success(
            request,
            f"Recorded ₹{payout.amount} payout ({payout.get_status_display()}) for {provider_user.get_full_name() or provider_user.username}.",
        )
        return redirect(
            "material_admin:provider_detail", provider_id=provider_user.id
        )

    rows, _ = get_provider_metrics(
        User.objects.filter(pk=provider_user.pk), admin_user=request.user
    )
    provider_summary = rows[0]
    provider_materials = _annotate_materials_with_sales(
        StudyMaterial.objects.filter(provider=provider_user)
    ).order_by("-created_at")
    payouts = ProviderPayout.objects.filter(
        provider=provider_user
    ).select_related("handled_by")
    recent_orders = (
        Purchase.objects.filter(material__provider=provider_user)
        .select_related("student", "material")
        .order_by("-purchased_at")[:15]
    )

    context = {
        **_base_admin_context(request, "providers"),
        "provider_summary": provider_summary,
        "provider_user": provider_user,
        "profile": provider_summary["profile"],
        "provider_materials": provider_materials,
        "payouts": payouts,
        "recent_orders": recent_orders,
        "payout_form": payout_form,
    }
    return render(request, "material_admin/provider_detail.html", context)


@material_admin_required
def edit_provider(request, provider_id):
    provider_user = _get_owned_provider_or_404(request.user, provider_id)
    form = EditMaterialProviderForm(
        request.POST or None,
        provider_user=provider_user,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(
            request,
            f"Updated details for {provider_user.get_full_name() or provider_user.username}.",
        )
        return redirect(
            "material_admin:provider_detail", provider_id=provider_user.id
        )
    return render(
        request,
        "material_admin/provider_form.html",
        {
            **_base_admin_context(request, "providers"),
            "form": form,
            "is_edit": True,
            "provider_user": provider_user,
        },
    )


@material_admin_required
@require_POST
def toggle_provider_active(request, provider_id):
    provider_user = _get_owned_provider_or_404(request.user, provider_id)
    if provider_user.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own account.")
        return redirect("material_admin:providers")
    provider_user.is_active = not provider_user.is_active
    provider_user.save(update_fields=["is_active"])
    state = "activated" if provider_user.is_active else "deactivated"
    messages.success(
        request,
        f"Provider account '{provider_user.username}' has been {state}.",
    )
    return redirect(_safe_next_url(request, "material_admin:providers"))


@material_admin_required
def materials(request):
    query = request.GET.get("q", "").strip()
    provider_id = request.GET.get("provider", "").strip()
    category = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()

    owned_materials = StudyMaterial.objects.filter(
        provider__provider_profile__added_by=request.user
    )
    materials_qs = _annotate_materials_with_sales(owned_materials)
    if provider_id.isdigit():
        materials_qs = materials_qs.filter(provider_id=int(provider_id))
    if query:
        materials_qs = materials_qs.filter(
            Q(title__icontains=query)
            | Q(subject__icontains=query)
            | Q(description__icontains=query)
            | Q(provider__username__icontains=query)
            | Q(provider__first_name__icontains=query)
            | Q(provider__last_name__icontains=query)
        )
    if category:
        materials_qs = materials_qs.filter(subject=category)
    if status == "published":
        materials_qs = materials_qs.filter(is_published=True)
    elif status == "unpublished":
        materials_qs = materials_qs.filter(is_published=False)

    ordered_materials = list(materials_qs.order_by("-created_at"))
    total_material_revenue = sum(
        (m.gross_revenue for m in ordered_materials), Decimal("0.00")
    )
    total_material_sales = sum(m.sales_count for m in ordered_materials)

    providers_list = get_provider_queryset(
        admin_user=request.user
    ).order_by("username")
    categories = (
        owned_materials.order_by("subject")
        .values_list("subject", flat=True)
        .distinct()
    )

    context = {
        **_base_admin_context(request, "materials"),
        "materials_list": ordered_materials,
        "materials_count": len(ordered_materials),
        "total_material_revenue": total_material_revenue,
        "total_material_sales": total_material_sales,
        "providers_list": providers_list,
        "categories": categories,
        "search_query": query,
        "selected_provider": provider_id,
        "selected_category": category,
        "selected_status": status,
    }
    return render(request, "material_admin/materials.html", context)


@material_admin_required
def add_material(request):
    initial = {}
    provider_param = request.GET.get("provider", "").strip()
    if provider_param.isdigit():
        owned_provider = get_provider_queryset(admin_user=request.user).filter(
            pk=int(provider_param)
        ).first()
        if owned_provider:
            initial["provider"] = owned_provider.id

    form = AdminStudyMaterialForm(
        request.POST or None,
        request.FILES or None,
        initial=initial,
        admin_user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        material = form.save()
        messages.success(
            request,
            f"Study material '{material.title}' has been added for {material.provider}.",
        )
        return redirect("material_admin:materials")
    return render(
        request,
        "material_admin/add_material.html",
        {
            **_base_admin_context(request, "materials"),
            "form": form,
            "is_edit": False,
        },
    )


@material_admin_required
def edit_material(request, material_id):
    material = get_object_or_404(
        StudyMaterial,
        pk=material_id,
        provider__provider_profile__added_by=request.user,
    )
    form = AdminStudyMaterialForm(
        request.POST or None,
        request.FILES or None,
        instance=material,
        admin_user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        updated = form.save()
        messages.success(
            request,
            f"Study material '{updated.title}' has been updated.",
        )
        return redirect("material_admin:materials")
    return render(
        request,
        "material_admin/add_material.html",
        {
            **_base_admin_context(request, "materials"),
            "form": form,
            "is_edit": True,
            "material": material,
        },
    )


@material_admin_required
@require_POST
def toggle_material_published(request, material_id):
    material = get_object_or_404(
        StudyMaterial,
        pk=material_id,
        provider__provider_profile__added_by=request.user,
    )
    material.is_published = not material.is_published
    material.save(update_fields=["is_published"])
    state = "published" if material.is_published else "unpublished"
    messages.success(request, f"'{material.title}' is now {state}.")
    return redirect(_safe_next_url(request, "material_admin:materials"))


@material_admin_required
def payments(request):
    payout_status = request.GET.get("payout_status", "").strip()
    order_status = request.GET.get("order_status", "").strip()
    provider_filter = request.GET.get("provider", "").strip()

    payout_form = ProviderPayoutForm(
        request.POST or None,
        admin_user=request.user,
    )
    if request.method == "POST" and payout_form.is_valid():
        payout = payout_form.save(commit=False)
        payout.handled_by = request.user
        if payout.status == "paid":
            payout.paid_at = timezone.now()
        payout.save()
        messages.success(
            request,
            f"Recorded ₹{payout.amount} payout ({payout.get_status_display()}) for {payout.provider.get_full_name() or payout.provider.username}.",
        )
        return redirect("material_admin:payments")

    providers_qs = get_provider_queryset(admin_user=request.user)
    provider_rows, summary_totals = get_provider_metrics(
        providers_qs, admin_user=request.user
    )

    payouts_qs = ProviderPayout.objects.filter(
        provider__provider_profile__added_by=request.user
    ).select_related("provider", "provider__provider_profile", "handled_by")
    if payout_status in {"pending", "paid", "cancelled"}:
        payouts_qs = payouts_qs.filter(status=payout_status)
    if provider_filter.isdigit():
        payouts_qs = payouts_qs.filter(provider_id=int(provider_filter))

    orders_qs = Purchase.objects.filter(
        material__provider__provider_profile__added_by=request.user
    ).select_related(
        "student",
        "material",
        "material__provider",
        "material__provider__provider_profile",
    )
    if order_status in {"completed", "pending", "refunded"}:
        orders_qs = orders_qs.filter(payment_status=order_status)
    if provider_filter.isdigit():
        orders_qs = orders_qs.filter(
            material__provider_id=int(provider_filter)
        )

    context = {
        **_base_admin_context(request, "payments"),
        "payout_form": payout_form,
        "provider_rows": provider_rows,
        "summary_totals": summary_totals,
        "payouts": payouts_qs[:50],
        "orders": orders_qs.order_by("-purchased_at")[:50],
        "selected_payout_status": payout_status,
        "selected_order_status": order_status,
        "selected_provider": provider_filter,
        "providers_list": get_provider_queryset(
            admin_user=request.user
        ).order_by("username"),
    }
    return render(request, "material_admin/payments.html", context)


@material_admin_required
@require_POST
def update_payout_status(request, payout_id):
    payout = get_object_or_404(
        ProviderPayout,
        pk=payout_id,
        provider__provider_profile__added_by=request.user,
    )
    new_status = request.POST.get("status", "").strip()
    if new_status not in {"paid", "pending", "cancelled"}:
        messages.error(request, "Invalid payout status selected.")
        return redirect(_safe_next_url(request, "material_admin:payments"))

    payout.status = new_status
    payout.handled_by = request.user
    payout.paid_at = timezone.now() if new_status == "paid" else None
    payout.save(update_fields=["status", "handled_by", "paid_at"])
    messages.success(
        request,
        f"Payout #{payout.pk} updated to {payout.get_status_display()}.",
    )
    return redirect(_safe_next_url(request, "material_admin:payments"))


@material_admin_required
@require_POST
def update_order_payment_status(request, purchase_id):
    purchase = get_object_or_404(
        Purchase,
        pk=purchase_id,
        material__provider__provider_profile__added_by=request.user,
    )
    new_status = request.POST.get("payment_status", "").strip()
    if new_status not in {"completed", "pending", "refunded"}:
        messages.error(request, "Invalid order payment status.")
        return redirect(_safe_next_url(request, "material_admin:payments"))

    purchase.payment_status = new_status
    purchase.save(update_fields=["payment_status"])
    sync_purchase_credits(purchase)
    messages.success(
        request,
        f"Order #{purchase.pk} payment status updated to {purchase.get_payment_status_display()}.",
    )
    return redirect(_safe_next_url(request, "material_admin:payments"))


@material_admin_required
def admin_details(request):
    form = MaterialAdminDetailsForm(
        request.POST or None,
        admin_user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Material admin details have been updated.")
        return redirect("material_admin:admin_details")

    added_providers_qs = get_provider_queryset(admin_user=request.user)
    added_rows, added_totals = get_provider_metrics(
        added_providers_qs, admin_user=request.user
    )
    handled_payouts = ProviderPayout.objects.filter(
        handled_by=request.user
    ).aggregate(
        total_count=Count("id"),
        paid_count=Count("id", filter=Q(status="paid")),
        paid_total=Coalesce(
            Sum("amount", filter=Q(status="paid")), Decimal("0.00")
        ),
    )
    admin_credits_qs = CreditTransaction.objects.filter(
        user=request.user,
        credit_type="admin_commission",
        purchase__payment_status="completed",
    ).select_related("purchase", "purchase__material", "purchase__student")
    admin_commission_total = admin_credits_qs.aggregate(
        total=Coalesce(Sum("amount"), Decimal("0.00"))
    )["total"]

    profile = getattr(request.user, "provider_profile", None)
    context = {
        **_base_admin_context(request, "details"),
        "form": form,
        "admin_user": request.user,
        "profile": profile,
        "added_rows": added_rows,
        "added_totals": added_totals,
        "handled_payouts": handled_payouts,
        "admin_commission_credits": admin_credits_qs[:20],
        "admin_commission_total": admin_commission_total,
    }
    return render(request, "material_admin/details.html", context)


@material_admin_required
def my_earnings(request):
    query = request.GET.get("q", "").strip()
    provider_filter = request.GET.get("provider", "").strip()
    method_filter = request.GET.get("method", "").strip()

    base_credits_qs = CreditTransaction.objects.filter(
        user=request.user,
        purchase__payment_status="completed",
    ).select_related(
        "purchase",
        "purchase__material",
        "purchase__material__provider",
        "purchase__student",
    )

    today = timezone.localdate()
    summary = base_credits_qs.aggregate(
        total_earnings=Coalesce(Sum("amount"), Decimal("0.00")),
        commission_earnings=Coalesce(
            Sum("amount", filter=Q(credit_type="admin_commission")),
            Decimal("0.00"),
        ),
        direct_earnings=Coalesce(
            Sum("amount", filter=Q(credit_type="provider_credit")),
            Decimal("0.00"),
        ),
        total_count=Count("id"),
        month_earnings=Coalesce(
            Sum(
                "amount",
                filter=Q(
                    created_at__year=today.year, created_at__month=today.month
                ),
            ),
            Decimal("0.00"),
        ),
        month_count=Count(
            "id",
            filter=Q(
                created_at__year=today.year, created_at__month=today.month
            ),
        ),
    )

    method_labels = dict(Purchase.PAYMENT_METHODS)
    method_breakdown = [
        {
            "code": row["purchase__payment_method"],
            "label": method_labels.get(
                row["purchase__payment_method"], "Other"
            ),
            "count": row["count"],
            "amount": row["amount"],
        }
        for row in base_credits_qs.values("purchase__payment_method")
        .annotate(
            count=Count("id"),
            amount=Coalesce(Sum("amount"), Decimal("0.00")),
        )
        .order_by("-amount")
    ]

    chart_data = _build_weekly_sales_chart(
        base_credits_qs, date_field="created_at", amount_field="amount"
    )

    filtered_credits = base_credits_qs
    if query:
        filtered_credits = filtered_credits.filter(
            Q(purchase__material__title__icontains=query)
            | Q(purchase__material__subject__icontains=query)
            | Q(purchase__material__provider__username__icontains=query)
            | Q(purchase__student__username__icontains=query)
            | Q(purchase__razorpay_payment_id__icontains=query)
        )
    if provider_filter.isdigit():
        filtered_credits = filtered_credits.filter(
            purchase__material__provider_id=int(provider_filter)
        )
    if method_filter in method_labels:
        filtered_credits = filtered_credits.filter(
            purchase__payment_method=method_filter
        )

    added_providers_qs = get_provider_queryset(admin_user=request.user)
    added_rows, added_totals = get_provider_metrics(
        added_providers_qs, admin_user=request.user
    )

    context = {
        **_base_admin_context(request, "earnings"),
        "search_query": query,
        "selected_provider": provider_filter,
        "selected_method": method_filter,
        "providers_list": added_providers_qs.order_by("username"),
        "payment_methods": Purchase.PAYMENT_METHODS,
        "summary": summary,
        "added_rows": added_rows,
        "added_totals": added_totals,
        "method_breakdown": method_breakdown,
        "credits": filtered_credits.order_by("-created_at")[:50],
        "filtered_total": filtered_credits.aggregate(
            total=Coalesce(Sum("amount"), Decimal("0.00"))
        )["total"],
        **chart_data,
    }
    return render(request, "material_admin/my_earnings.html", context)
