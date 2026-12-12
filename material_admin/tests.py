from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from material_provider.models import (
    MaterialProviderProfile,
    ProviderPayout,
    Purchase,
    StudyMaterial,
)

User = get_user_model()


class MaterialAdminAccessTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username="student_user",
            password="a-safe-test-password",
        )
        MaterialProviderProfile.objects.create(
            user=self.student, user_type="student"
        )
        self.provider = User.objects.create_user(
            username="provider_user",
            password="a-safe-test-password",
        )
        MaterialProviderProfile.objects.create(
            user=self.provider, user_type="material_provider"
        )
        self.admin_user = User.objects.create_user(
            username="mat_admin",
            password="a-safe-test-password",
            first_name="Asha",
            last_name="Menon",
            email="asha@studynest.test",
        )
        MaterialProviderProfile.objects.create(
            user=self.admin_user,
            user_type="material_admin",
            phone="+91 90000 11111",
            specialization="STEM Operations",
            provided_details="Overseeing high school STEM providers.",
        )

    def test_anonymous_and_non_admin_users_cannot_open_material_admin(self):
        dashboard_url = reverse("material_admin:dashboard")

        anon_resp = self.client.get(dashboard_url)
        self.assertRedirects(
            anon_resp, f"{reverse('public:login')}?next={dashboard_url}"
        )

        self.client.force_login(self.student)
        student_resp = self.client.get(dashboard_url)
        self.assertRedirects(student_resp, reverse("public:catalog"))

        self.client.force_login(self.provider)
        provider_resp = self.client.get(dashboard_url)
        self.assertRedirects(provider_resp, reverse("material_provider:dashboard"))

    def test_material_admin_login_redirects_to_admin_dashboard(self):
        response = self.client.post(
            reverse("public:login"),
            {"username": "mat_admin", "password": "a-safe-test-password"},
        )
        self.assertRedirects(response, reverse("material_admin:dashboard"))

    def test_public_registration_cannot_register_as_material_admin(self):
        response = self.client.post(
            reverse("public:register"),
            {
                "username": "rogue_admin",
                "password1": "a-very-safe-test-password",
                "password2": "a-very-safe-test-password",
                "user_type": "material_admin",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="rogue_admin").exists())


class MaterialAdminWorkflowTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username="lead_admin",
            password="a-safe-test-password",
            first_name="Kiran",
            last_name="Rao",
            email="kiran@studynest.test",
        )
        MaterialProviderProfile.objects.create(
            user=self.admin_user,
            user_type="material_admin",
            phone="+91 99999 88888",
            specialization="Regional Material Admin",
            provided_details="Manages science & math providers.",
        )
        self.other_provider = User.objects.create_user(
            username="independent_provider",
            password="a-safe-test-password",
        )
        MaterialProviderProfile.objects.create(
            user=self.other_provider,
            user_type="material_provider",
        )
        self.student = User.objects.create_user(
            username="buyer_student",
            password="a-safe-test-password",
        )
        MaterialProviderProfile.objects.create(
            user=self.student, user_type="student"
        )
        self.client.force_login(self.admin_user)

    def test_admin_can_add_and_edit_material_provider_with_details(self):
        add_resp = self.client.post(
            reverse("material_admin:add_provider"),
            {
                "full_name": "Priya Nair",
                "username": "priya_notes",
                "email": "priya@example.com",
                "password": "a-very-safe-test-password",
                "confirm_password": "a-very-safe-test-password",
                "phone": "+91 98765 12345",
                "specialization": "Physics & Calculus",
                "commission_rate": "20",
                "payout_details": "priya@okaxis",
                "provided_details": "Onboarded with 80/20 split agreement.",
                "is_active": "on",
            },
        )
        provider = User.objects.get(username="priya_notes")
        self.assertRedirects(
            add_resp,
            reverse("material_admin:provider_detail", args=[provider.id]),
        )
        profile = provider.provider_profile
        self.assertEqual(profile.user_type, "material_provider")
        self.assertEqual(profile.added_by, self.admin_user)
        self.assertEqual(profile.commission_rate, 20)
        self.assertEqual(profile.payout_details, "priya@okaxis")
        self.assertEqual(
            profile.provided_details,
            "Onboarded with 80/20 split agreement.",
        )

        # Verify created provider can log in to the provider dashboard
        self.client.logout()
        login_resp = self.client.post(
            reverse("public:login"),
            {
                "username": "priya_notes",
                "password": "a-very-safe-test-password",
            },
        )
        self.assertRedirects(
            login_resp, reverse("material_provider:dashboard")
        )

        # Log back in as admin and edit details
        self.client.force_login(self.admin_user)
        edit_resp = self.client.post(
            reverse("material_admin:edit_provider", args=[provider.id]),
            {
                "full_name": "Priya Menon",
                "email": "priya.m@example.com",
                "phone": "+91 98765 00000",
                "specialization": "Physics Notes",
                "commission_rate": "15",
                "payout_details": "HDFC-4821",
                "provided_details": "Updated 85/15 agreement.",
                "is_active": "on",
            },
        )
        self.assertRedirects(
            edit_resp,
            reverse("material_admin:provider_detail", args=[provider.id]),
        )
        provider.refresh_from_db()
        profile.refresh_from_db()
        self.assertEqual(provider.get_full_name(), "Priya Menon")
        self.assertEqual(profile.commission_rate, 15)
        self.assertEqual(profile.payout_details, "HDFC-4821")

    def test_added_providers_incomes_total_sales_and_materials_display(self):
        added_provider = User.objects.create_user(
            username="added_prov",
            password="a-safe-test-password",
            first_name="Meera",
            last_name="Das",
        )
        MaterialProviderProfile.objects.create(
            user=added_provider,
            user_type="material_provider",
            added_by=self.admin_user,
            commission_rate=20,
            payout_details="meera@upi",
            provided_details="Chemistry specialist",
        )

        mat_added = StudyMaterial.objects.create(
            title="Organic Chemistry Handbook",
            subject="Chemistry",
            class_level="Class 12",
            description="Complete reaction mechanisms.",
            price=Decimal("250.00"),
            provider=added_provider,
        )
        mat_other = StudyMaterial.objects.create(
            title="World History Summary",
            subject="History",
            class_level="Class 10",
            description="Independent provider notes.",
            price=Decimal("500.00"),
            provider=self.other_provider,
        )

        # Completed purchase for added provider (gross=250, 20% fee=50, net income=200)
        Purchase.objects.create(
            student=self.student,
            material=mat_added,
            price_at_purchase=Decimal("250.00"),
            payment_status="completed",
        )
        # Refunded purchase should not count towards sales/income
        student_two = User.objects.create_user(
            username="buyer_two", password="a-safe-test-password"
        )
        Purchase.objects.create(
            student=student_two,
            material=mat_added,
            price_at_purchase=Decimal("250.00"),
            payment_status="refunded",
        )
        # Purchase for independent provider should not pollute added_totals
        Purchase.objects.create(
            student=self.student,
            material=mat_other,
            price_at_purchase=Decimal("500.00"),
            payment_status="completed",
        )

        dashboard = self.client.get(reverse("material_admin:dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        added_totals = dashboard.context["added_totals"]
        self.assertEqual(added_totals["providers_count"], 1)
        self.assertEqual(added_totals["materials_count"], 1)
        self.assertEqual(added_totals["sales_count"], 1)
        self.assertEqual(added_totals["gross_sales"], Decimal("250.00"))
        self.assertEqual(added_totals["commission_amount"], Decimal("50.00"))
        self.assertEqual(added_totals["net_income"], Decimal("200.00"))
        self.assertNotContains(dashboard, "Material Providers &amp; Details")
        self.assertNotContains(dashboard, "Material Admin Provided Details")
        self.assertNotContains(dashboard, "meera@upi")

        # Providers page shows added and other providers with full details
        providers_resp = self.client.get(reverse("material_admin:providers"))
        self.assertContains(providers_resp, "Meera Das")
        self.assertContains(providers_resp, "independent_provider")
        self.assertContains(providers_resp, "meera@upi")
        self.assertContains(providers_resp, "Chemistry specialist")

        providers_added = self.client.get(
            reverse("material_admin:providers"), {"scope": "added"}
        )
        self.assertContains(providers_added, "Meera Das")
        self.assertNotContains(providers_added, "@independent_provider")

        # Materials page filtering by added providers scope
        materials_resp = self.client.get(
            reverse("material_admin:materials"), {"scope": "added"}
        )
        self.assertContains(materials_resp, "Organic Chemistry Handbook")
        self.assertNotContains(materials_resp, "World History Summary")

        # Admin can toggle publish status of a material
        toggle_resp = self.client.post(
            reverse(
                "material_admin:toggle_material_published", args=[mat_added.id]
            )
        )
        self.assertRedirects(toggle_resp, reverse("material_admin:materials"))
        mat_added.refresh_from_db()
        self.assertFalse(mat_added.is_published)

    def test_payments_handling_payouts_and_order_statuses(self):
        added_provider = User.objects.create_user(
            username="pay_prov",
            password="a-safe-test-password",
            first_name="Arjun",
            last_name="Verma",
        )
        MaterialProviderProfile.objects.create(
            user=added_provider,
            user_type="material_provider",
            added_by=self.admin_user,
            commission_rate=10,
            payout_details="arjun@upi",
        )
        mat = StudyMaterial.objects.create(
            title="Calculus Mastery",
            subject="Mathematics",
            class_level="Class 12",
            description="Integration & differentiation.",
            price=Decimal("200.00"),
            provider=added_provider,
        )
        purchase = Purchase.objects.create(
            student=self.student,
            material=mat,
            price_at_purchase=Decimal("200.00"),
            payment_status="completed",
        )
        # Gross=200, 10% fee=20, net provider income=180

        # Reject non-positive payout
        bad_payout = self.client.post(
            reverse("material_admin:payments"),
            {
                "provider": added_provider.id,
                "amount": "0",
                "payment_method": "upi",
                "status": "paid",
            },
        )
        self.assertEqual(bad_payout.status_code, 200)
        self.assertEqual(ProviderPayout.objects.count(), 0)

        # Create pending payout of 100
        pending_resp = self.client.post(
            reverse("material_admin:payments"),
            {
                "provider": added_provider.id,
                "amount": "100.00",
                "payment_method": "upi",
                "reference_id": "UTR-100",
                "status": "pending",
                "notes": "First installment",
            },
        )
        self.assertRedirects(pending_resp, reverse("material_admin:payments"))
        payout = ProviderPayout.objects.get()
        self.assertEqual(payout.status, "pending")
        self.assertIsNone(payout.paid_at)

        # Before marking paid, balance due should still be 180
        detail_resp = self.client.get(
            reverse("material_admin:provider_detail", args=[added_provider.id])
        )
        self.assertEqual(
            detail_resp.context["provider_summary"]["balance_due"],
            Decimal("180.00"),
        )

        # Mark pending payout as paid
        mark_paid = self.client.post(
            reverse("material_admin:update_payout_status", args=[payout.id]),
            {"status": "paid"},
        )
        self.assertRedirects(mark_paid, reverse("material_admin:payments"))
        payout.refresh_from_db()
        self.assertEqual(payout.status, "paid")
        self.assertIsNotNone(payout.paid_at)
        self.assertEqual(payout.handled_by, self.admin_user)

        # Now balance due should be 80.00
        detail_after = self.client.get(
            reverse("material_admin:provider_detail", args=[added_provider.id])
        )
        self.assertEqual(
            detail_after.context["provider_summary"]["paid_out"],
            Decimal("100.00"),
        )
        self.assertEqual(
            detail_after.context["provider_summary"]["balance_due"],
            Decimal("80.00"),
        )

        # Admin can record payout directly from provider_detail page
        direct_payout = self.client.post(
            reverse("material_admin:provider_detail", args=[added_provider.id]),
            {
                "amount": "80.00",
                "payment_method": "bank_transfer",
                "reference_id": "NEFT-80",
                "status": "paid",
                "notes": "Final settlement",
            },
        )
        self.assertRedirects(
            direct_payout,
            reverse("material_admin:provider_detail", args=[added_provider.id]),
        )
        settled_detail = self.client.get(
            reverse("material_admin:provider_detail", args=[added_provider.id])
        )
        self.assertEqual(
            settled_detail.context["provider_summary"]["balance_due"],
            Decimal("0.00"),
        )

        # Admin can refund a student purchase payment
        refund_resp = self.client.post(
            reverse(
                "material_admin:update_order_payment_status",
                args=[purchase.id],
            ),
            {"payment_status": "refunded"},
        )
        self.assertRedirects(refund_resp, reverse("material_admin:payments"))
        purchase.refresh_from_db()
        self.assertEqual(purchase.payment_status, "refunded")

    def test_admin_can_view_and_update_provided_details_and_add_material(self):
        added_provider = User.objects.create_user(
            username="notes_creator",
            password="a-safe-test-password",
            first_name="Sita",
            last_name="Sharma",
        )
        MaterialProviderProfile.objects.create(
            user=added_provider,
            user_type="material_provider",
            added_by=self.admin_user,
            phone="+91 91234 56789",
            specialization="Biology",
            payout_details="sita@upi",
            provided_details="Verified biology educator",
        )

        details_resp = self.client.post(
            reverse("material_admin:admin_details"),
            {
                "full_name": "Kiran Rao",
                "email": "kiran.updated@studynest.test",
                "phone": "+91 99999 00001",
                "specialization": "Head of Material Operations",
                "payout_details": "ops@studynest.test",
                "provided_details": "Updated admin profile details.",
            },
        )
        self.assertRedirects(
            details_resp, reverse("material_admin:admin_details")
        )
        page = self.client.get(reverse("material_admin:admin_details"))
        self.assertContains(page, "Head of Material Operations")
        self.assertContains(page, "Updated admin profile details.")
        self.assertContains(page, "Verified biology educator")

        # Admin can add a material for a provider
        add_mat_resp = self.client.post(
            reverse("material_admin:add_material"),
            {
                "provider": added_provider.id,
                "title": "Botany Quick Notes",
                "subject": "__new__",
                "new_subject": "Botany",
                "class_level": "Class 11",
                "description": "Plant physiology notes",
                "price": "150",
                "offer_percentage": "10",
                "notes_content": "Photosynthesis overview.",
            },
        )
        self.assertRedirects(add_mat_resp, reverse("material_admin:materials"))
        created_mat = StudyMaterial.objects.get(title="Botany Quick Notes")
        self.assertEqual(created_mat.provider, added_provider)
        self.assertEqual(created_mat.subject, "Botany")

    def test_create_material_admin_management_command(self):
        out = StringIO()
        call_command(
            "create_material_admin",
            "--username",
            "cli_admin",
            "--password",
            "a-safe-test-password",
            "--email",
            "cli@studynest.test",
            "--full-name",
            "CLI Admin",
            stdout=out,
        )
        cli_user = User.objects.get(username="cli_admin")
        self.assertEqual(cli_user.provider_profile.user_type, "material_admin")
        self.assertEqual(cli_user.get_full_name(), "CLI Admin")
