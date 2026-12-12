import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from material_provider.models import (
    CreditTransaction,
    MaterialProviderProfile,
    PaymentOrder,
    Purchase,
    StudyMaterial,
)
from material_provider.razorpay_client import verify_razorpay_signature

User = get_user_model()


def _make_signature(order_id, payment_id, secret):
    return hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class RazorpayOnlinePaymentAndCreditTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username="pay_admin",
            password="a-safe-test-password",
            email="admin@studynest.test",
        )
        MaterialProviderProfile.objects.create(
            user=self.admin_user,
            user_type="material_admin",
        )
        self.provider_user = User.objects.create_user(
            username="pay_provider",
            password="a-safe-test-password",
            email="provider@studynest.test",
        )
        MaterialProviderProfile.objects.create(
            user=self.provider_user,
            user_type="material_provider",
            added_by=self.admin_user,
            commission_rate=20,
        )
        self.second_provider = User.objects.create_user(
            username="buyer_provider",
            password="a-safe-test-password",
            email="buyerprov@studynest.test",
        )
        MaterialProviderProfile.objects.create(
            user=self.second_provider,
            user_type="material_provider",
            added_by=self.admin_user,
            commission_rate=10,
        )
        self.student_user = User.objects.create_user(
            username="pay_student",
            password="a-safe-test-password",
            email="student@studynest.test",
        )
        MaterialProviderProfile.objects.create(
            user=self.student_user,
            user_type="student",
        )
        self.material = StudyMaterial.objects.create(
            title="Thermodynamics Complete Notes",
            subject="Physics",
            class_level="Class 11",
            description="Detailed laws of thermodynamics.",
            price=Decimal("200.00"),
            offer_percentage=10,
            provider=self.provider_user,
            notes_content="First law: dU = dQ - dW.",
        )

    def test_razorpay_test_keys_are_loaded_from_env(self):
        self.assertTrue(settings.RAZORPAY_KEY_ID.startswith("rzp_test_"))
        self.assertTrue(bool(settings.RAZORPAY_KEY_SECRET))

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_sample_id",
        RAZORPAY_KEY_SECRET="sample_test_secret",
    )
    def test_signature_verification_accepts_valid_and_rejects_invalid(self):
        sig = _make_signature(
            "order_abc", "pay_xyz", "sample_test_secret"
        )
        self.assertTrue(
            verify_razorpay_signature(
                order_id="order_abc", payment_id="pay_xyz", signature=sig
            )
        )
        self.assertFalse(
            verify_razorpay_signature(
                order_id="order_abc",
                payment_id="pay_xyz",
                signature="tampered_sig",
            )
        )

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_sample_id",
        RAZORPAY_KEY_SECRET="sample_test_secret",
    )
    @patch("public.views.fetch_razorpay_payment")
    @patch("public.views.create_razorpay_order")
    def test_all_three_interfaces_can_purchase_via_card_upi_and_qr(
        self, mock_create_order, mock_fetch_payment
    ):
        cases = [
            (self.student_user, "card", "card", "order_card_1", "pay_card_1"),
            (self.second_provider, "upi", "upi", "order_upi_2", "pay_upi_2"),
            (self.admin_user, "qr", "upi", "order_qr_3", "pay_qr_3"),
        ]

        for idx, (buyer, method, rzp_method, order_id, payment_id) in enumerate(
            cases, start=1
        ):
            mat = StudyMaterial.objects.create(
                title=f"Online Notes {idx}",
                subject="Science",
                class_level="Class 10",
                description="Test online checkout.",
                price=Decimal("100.00"),
                provider=self.provider_user,
                notes_content=f"Unlocked content {idx}",
            )
            mock_create_order.return_value = {
                "id": order_id,
                "amount": 10000,
                "currency": "INR",
            }
            mock_fetch_payment.return_value = {
                "id": payment_id,
                "order_id": order_id,
                "status": "captured",
                "method": rzp_method,
            }

            self.client.force_login(buyer)
            detail_page = self.client.get(
                reverse("public:detail", args=[mat.id])
            )
            self.assertContains(detail_page, "Card Payment")
            self.assertContains(detail_page, "Simple UPI")
            self.assertContains(detail_page, "QR Code")

            create_resp = self.client.post(
                reverse("public:create_payment_order", args=[mat.id]),
                data=json.dumps({"payment_method": method}),
                content_type="application/json",
            )
            self.assertEqual(create_resp.status_code, 200)
            order_json = create_resp.json()
            self.assertEqual(order_json["order_id"], order_id)
            self.assertEqual(order_json["amount_paise"], 10000)
            self.assertEqual(order_json["payment_method"], method)

            signature = _make_signature(
                order_id, payment_id, "sample_test_secret"
            )
            verify_resp = self.client.post(
                reverse("public:verify_payment", args=[mat.id]),
                data=json.dumps(
                    {
                        "razorpay_order_id": order_id,
                        "razorpay_payment_id": payment_id,
                        "razorpay_signature": signature,
                        "payment_method": method,
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(verify_resp.status_code, 200)
            verify_json = verify_resp.json()
            self.assertEqual(verify_json["status"], "ok")
            self.assertEqual(verify_json["payment_method"], method)

            purchase = Purchase.objects.get(student=buyer, material=mat)
            self.assertEqual(purchase.payment_status, "completed")
            self.assertEqual(purchase.payment_method, method)
            self.assertEqual(purchase.razorpay_order_id, order_id)
            self.assertEqual(purchase.razorpay_payment_id, payment_id)

            unlocked = self.client.get(reverse("public:detail", args=[mat.id]))
            self.assertContains(unlocked, f"Unlocked content {idx}")

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_sample_id",
        RAZORPAY_KEY_SECRET="sample_test_secret",
    )
    @patch("public.views.fetch_razorpay_payment")
    @patch("public.views.create_razorpay_order")
    def test_purchase_credits_provider_and_admin_commission_on_time(
        self, mock_create_order, mock_fetch_payment
    ):
        mock_create_order.return_value = {
            "id": "order_split_1",
            "amount": 18000,
            "currency": "INR",
        }
        mock_fetch_payment.return_value = {
            "id": "pay_split_1",
            "order_id": "order_split_1",
            "status": "captured",
            "method": "upi",
        }

        self.client.force_login(self.student_user)
        self.client.post(
            reverse("public:create_payment_order", args=[self.material.id]),
            data=json.dumps({"payment_method": "upi"}),
            content_type="application/json",
        )
        sig = _make_signature(
            "order_split_1", "pay_split_1", "sample_test_secret"
        )
        verify_resp = self.client.post(
            reverse("public:verify_payment", args=[self.material.id]),
            data=json.dumps(
                {
                    "razorpay_order_id": "order_split_1",
                    "razorpay_payment_id": "pay_split_1",
                    "razorpay_signature": sig,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(verify_resp.status_code, 200)

        # Sale price = 200 - 10% = 180.00; 20% commission = 36.00; provider = 144.00
        purchase = Purchase.objects.get(
            student=self.student_user, material=self.material
        )
        self.assertEqual(purchase.price_at_purchase, Decimal("180.00"))
        self.assertEqual(purchase.commission_rate_at_purchase, 20)
        self.assertEqual(purchase.provider_credit_amount, Decimal("144.00"))
        self.assertEqual(purchase.admin_commission_amount, Decimal("36.00"))
        self.assertEqual(purchase.credited_admin, self.admin_user)

        provider_credit = CreditTransaction.objects.get(
            purchase=purchase, user=self.provider_user, credit_type="provider_credit"
        )
        admin_credit = CreditTransaction.objects.get(
            purchase=purchase, user=self.admin_user, credit_type="admin_commission"
        )
        self.assertEqual(provider_credit.amount, Decimal("144.00"))
        self.assertEqual(admin_credit.amount, Decimal("36.00"))

        # Provider dashboard shows net credited earnings (144) and commission (36)
        self.client.force_login(self.provider_user)
        prov_dash = self.client.get(reverse("material_provider:dashboard"))
        self.assertEqual(prov_dash.context["earnings"], Decimal("144.00"))
        self.assertEqual(prov_dash.context["gross_sales"], Decimal("180.00"))
        self.assertEqual(prov_dash.context["admin_commission"], Decimal("36.00"))

        # Admin details & payments show on-time commission credit (36)
        self.client.force_login(self.admin_user)
        admin_details = self.client.get(reverse("material_admin:admin_details"))
        self.assertEqual(
            admin_details.context["admin_commission_total"], Decimal("36.00")
        )
        self.assertContains(admin_details, "36.00")

        # Refunding reverses credit entries
        self.client.post(
            reverse(
                "material_admin:update_order_payment_status",
                args=[purchase.id],
            ),
            {"payment_status": "refunded"},
        )
        purchase.refresh_from_db()
        self.assertEqual(purchase.provider_credit_amount, Decimal("0.00"))
        self.assertEqual(purchase.admin_commission_amount, Decimal("0.00"))
        self.assertEqual(purchase.credit_transactions.count(), 0)

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_sample_id",
        RAZORPAY_KEY_SECRET="sample_test_secret",
    )
    @patch("public.views.create_razorpay_order")
    def test_tampered_signature_fails_and_does_not_credit(
        self, mock_create_order
    ):
        mock_create_order.return_value = {
            "id": "order_bad_1",
            "amount": 18000,
            "currency": "INR",
        }
        self.client.force_login(self.student_user)
        self.client.post(
            reverse("public:create_payment_order", args=[self.material.id]),
            data=json.dumps({"payment_method": "card"}),
            content_type="application/json",
        )
        bad_verify = self.client.post(
            reverse("public:verify_payment", args=[self.material.id]),
            data=json.dumps(
                {
                    "razorpay_order_id": "order_bad_1",
                    "razorpay_payment_id": "pay_bad_1",
                    "razorpay_signature": "invalid_signature",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(bad_verify.status_code, 400)
        self.assertEqual(
            PaymentOrder.objects.get(razorpay_order_id="order_bad_1").status,
            "failed",
        )
        self.assertEqual(Purchase.objects.count(), 0)
        self.assertEqual(CreditTransaction.objects.count(), 0)
