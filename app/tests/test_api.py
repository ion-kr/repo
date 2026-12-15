import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date

from submate.server import create_server

TODAY = date(2026, 12, 15)


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.tmp.name, "test.db")
        self.server = create_server(db_path, "127.0.0.1", 0, today_provider=lambda: TODAY)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, token=None, raw_body=None):
        data = raw_body if raw_body is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw and resp.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as err:
            raw = err.read()
            return err.code, json.loads(raw) if raw else None

    def register(self, email="kim@example.com", password="password123"):
        status, body = self.request("POST", "/api/auth/register", {"email": email, "password": password})
        self.assertEqual(status, 201, body)
        return body["token"]

    @staticmethod
    def subscription(**overrides):
        data = {
            "service_name": "ChatGPT",
            "plan_name": "Plus",
            "amount": 20,
            "currency": "USD",
            "billing_cycle": "월간",
            "next_billing_date": "2026-12-28",
            "usage_purpose": "대화·학습",
            "usage_frequency": "매일",
        }
        data.update(overrides)
        return data


class AuthApiTests(ApiTestCase):
    def test_register_returns_token_and_user_can_list_empty_subscriptions(self):
        token = self.register()
        status, body = self.request("GET", "/api/subscriptions", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"items": []})

    def test_register_rejects_short_password_and_duplicate_email(self):
        status, body = self.request("POST", "/api/auth/register", {"email": "a@example.com", "password": "short"})
        self.assertEqual(status, 400)
        self.assertIn("password", body["errors"])
        self.register(email="dup@example.com")
        status, _ = self.request("POST", "/api/auth/register", {"email": "dup@example.com", "password": "password123"})
        self.assertEqual(status, 409)

    def test_wrong_password_is_rejected(self):
        self.register(email="kim@example.com")
        status, _ = self.request("POST", "/api/auth/login", {"email": "kim@example.com", "password": "wrong-pass"})
        self.assertEqual(status, 401)

    def test_login_returns_a_working_token(self):
        self.register(email="kim@example.com")
        status, body = self.request("POST", "/api/auth/login", {"email": "kim@example.com", "password": "password123"})
        self.assertEqual(status, 200)
        status, _ = self.request("GET", "/api/subscriptions", token=body["token"])
        self.assertEqual(status, 200)

    def test_protected_endpoints_require_token(self):
        status, _ = self.request("GET", "/api/subscriptions")
        self.assertEqual(status, 401)

    def test_delete_account_removes_user_and_access(self):
        token = self.register(email="gone@example.com")
        self.request("POST", "/api/subscriptions", self.subscription(), token=token)
        status, _ = self.request("DELETE", "/api/account", token=token)
        self.assertEqual(status, 204)
        status, _ = self.request("GET", "/api/subscriptions", token=token)
        self.assertEqual(status, 401)
        status, _ = self.request("POST", "/api/auth/login", {"email": "gone@example.com", "password": "password123"})
        self.assertEqual(status, 401)


class SubscriptionApiTests(ApiTestCase):
    def test_create_then_list_and_detail(self):
        token = self.register()
        status, created = self.request("POST", "/api/subscriptions", self.subscription(), token=token)
        self.assertEqual(status, 201)
        self.assertEqual(created["status"], "이용 중")
        status, listed = self.request("GET", "/api/subscriptions", token=token)
        self.assertEqual([item["service_name"] for item in listed["items"]], ["ChatGPT"])
        status, detail = self.request("GET", f"/api/subscriptions/{created['id']}", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(detail["plan_name"], "Plus")

    def test_invalid_input_returns_field_errors(self):
        token = self.register()
        status, body = self.request("POST", "/api/subscriptions", self.subscription(amount=-5), token=token)
        self.assertEqual(status, 400)
        self.assertIn("amount", body["errors"])

    def test_malformed_json_is_400(self):
        token = self.register()
        status, _ = self.request("POST", "/api/subscriptions", raw_body=b"{not json", token=token)
        self.assertEqual(status, 400)

    def test_duplicate_is_conflict_until_user_forces_save(self):
        token = self.register()
        self.request("POST", "/api/subscriptions", self.subscription(), token=token)
        status, body = self.request("POST", "/api/subscriptions", self.subscription(), token=token)
        self.assertEqual(status, 409)
        self.assertEqual(body["error"], "DUPLICATE")
        status, _ = self.request("POST", "/api/subscriptions", self.subscription(force=True), token=token)
        self.assertEqual(status, 201)

    def test_update_changes_fields_and_delete_removes_item(self):
        token = self.register()
        _, created = self.request("POST", "/api/subscriptions", self.subscription(), token=token)
        status, updated = self.request(
            "PUT", f"/api/subscriptions/{created['id']}", self.subscription(amount=25, status="해지 예정"), token=token
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["amount"], 25)
        self.assertEqual(updated["status"], "해지 예정")
        status, _ = self.request("DELETE", f"/api/subscriptions/{created['id']}", token=token)
        self.assertEqual(status, 204)
        status, _ = self.request("GET", f"/api/subscriptions/{created['id']}", token=token)
        self.assertEqual(status, 404)

    def test_users_cannot_access_each_others_subscriptions(self):
        owner = self.register(email="owner@example.com")
        other = self.register(email="other@example.com")
        _, created = self.request("POST", "/api/subscriptions", self.subscription(), token=owner)
        status, _ = self.request("GET", f"/api/subscriptions/{created['id']}", token=other)
        self.assertEqual(status, 404)
        status, listed = self.request("GET", "/api/subscriptions", token=other)
        self.assertEqual(listed["items"], [])


class ViewApiTests(ApiTestCase):
    def test_dashboard_reports_monthly_total_and_upcoming_payment(self):
        token = self.register()
        self.request("POST", "/api/subscriptions", self.subscription(amount=20), token=token)
        self.request(
            "POST",
            "/api/subscriptions",
            self.subscription(service_name="Claude", plan_name="Pro", amount=120, billing_cycle="연간", next_billing_date="2027-01-05"),
            token=token,
        )
        status, body = self.request("GET", "/api/dashboard", token=token)
        self.assertEqual(status, 200)
        self.assertAlmostEqual(body["monthly_totals"]["USD"], 30)
        self.assertEqual(body["upcoming"][0]["service_name"], "ChatGPT")

    def test_notifications_show_payment_notice_in_app(self):
        token = self.register()
        self.request("POST", "/api/subscriptions", self.subscription(next_billing_date="2026-12-17"), token=token)
        status, body = self.request("GET", "/api/notifications", token=token)
        self.assertEqual(status, 200)
        self.assertEqual([item["type"] for item in body["items"]], ["결제 예정"])

    def test_analysis_flags_low_usage_and_missing_input(self):
        token = self.register()
        self.request("POST", "/api/subscriptions", self.subscription(usage_frequency="거의 사용 안 함"), token=token)
        self.request("POST", "/api/subscriptions", self.subscription(service_name="Claude", plan_name="Pro", usage_purpose="", usage_frequency=""), token=token)
        status, body = self.request("GET", "/api/analysis", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "partial")
        self.assertEqual(len(body["low_usage"]), 1)
        self.assertEqual(len(body["needs_input"]), 1)

    def test_meta_lists_fixed_options_for_forms(self):
        status, body = self.request("GET", "/api/meta")
        self.assertEqual(status, 200)
        self.assertIn("월간", body["billing_cycles"])
        self.assertIn("거의 사용 안 함", body["usage_frequencies"])

    def test_index_page_is_served(self):
        status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("등골이 휜다".encode("utf-8"), body)


if __name__ == "__main__":
    unittest.main()
