import unittest
from datetime import date

from submate import domain

TODAY = date(2026, 12, 15)


def make_subscription(confirmed_on=None, **overrides):
    data = {
        "service_name": "ChatGPT",
        "plan_name": "Plus",
        "amount": 20,
        "currency": "USD",
        "billing_cycle": "월간",
        "next_billing_date": "2026-12-28",
    }
    data.update(overrides)
    cleaned = domain.validate_subscription(data)
    cleaned["id"] = f"{data['service_name']}-{id(data)}"
    cleaned["confirmed_on"] = confirmed_on
    return cleaned


class MonthlyCostTests(unittest.TestCase):
    def test_monthly_cycle_keeps_amount(self):
        self.assertEqual(domain.monthly_cost(20, "월간"), 20)

    def test_yearly_cycle_divides_by_twelve(self):
        self.assertAlmostEqual(domain.monthly_cost(120, "연간"), 10)

    def test_weekly_cycle_uses_52_weeks_over_12_months(self):
        self.assertAlmostEqual(domain.monthly_cost(10, "주간"), 10 * 52 / 12)

    def test_unknown_cycle_is_rejected(self):
        with self.assertRaises(ValueError):
            domain.monthly_cost(10, "기타")


class ValidationTests(unittest.TestCase):
    def valid_input(self, **overrides):
        data = {
            "service_name": "ChatGPT",
            "amount": 20,
            "currency": "USD",
            "billing_cycle": "월간",
            "next_billing_date": "2026-12-18",
        }
        data.update(overrides)
        return data

    def test_accepts_required_fields_and_defaults_status(self):
        cleaned = domain.validate_subscription(self.valid_input())
        self.assertEqual(cleaned["service_name"], "ChatGPT")
        self.assertEqual(cleaned["status"], "이용 중")

    def test_reports_every_missing_required_field(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription({})
        self.assertEqual(
            set(ctx.exception.errors),
            {"service_name", "amount", "currency", "billing_cycle", "next_billing_date"},
        )

    def test_amount_must_be_non_negative_number(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription(self.valid_input(amount=-1))
        self.assertIn("amount", ctx.exception.errors)

    def test_amount_rejects_boolean_and_text(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription(self.valid_input(amount=True))
        self.assertIn("amount", ctx.exception.errors)

    def test_rejects_unknown_currency(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription(self.valid_input(currency="JPY"))
        self.assertIn("currency", ctx.exception.errors)

    def test_rejects_impossible_date(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription(self.valid_input(next_billing_date="2026-02-30"))
        self.assertIn("next_billing_date", ctx.exception.errors)

    def test_purpose_and_frequency_must_come_from_fixed_lists(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription(self.valid_input(usage_purpose="잡담", usage_frequency="가끔"))
        self.assertIn("usage_purpose", ctx.exception.errors)
        self.assertIn("usage_frequency", ctx.exception.errors)

    def test_purpose_and_frequency_may_be_left_empty(self):
        cleaned = domain.validate_subscription(self.valid_input(usage_purpose="", usage_frequency=""))
        self.assertEqual(cleaned["usage_purpose"], "")

    def test_management_url_must_be_http_or_https_when_given(self):
        with self.assertRaises(domain.ValidationError) as ctx:
            domain.validate_subscription(self.valid_input(management_url="javascript:alert(1)"))
        self.assertIn("management_url", ctx.exception.errors)

    def test_trial_end_date_is_optional_and_validated(self):
        cleaned = domain.validate_subscription(self.valid_input(trial_end_date="2026-12-20"))
        self.assertEqual(cleaned["trial_end_date"], "2026-12-20")
        with self.assertRaises(domain.ValidationError):
            domain.validate_subscription(self.valid_input(trial_end_date="not-a-date"))


class SummaryTests(unittest.TestCase):
    def test_totals_are_split_by_currency_and_only_spend_statuses_count(self):
        subs = [
            make_subscription(service_name="ChatGPT", amount=20, billing_cycle="월간"),
            make_subscription(service_name="Claude", amount=120, billing_cycle="연간", currency="USD"),
            make_subscription(service_name="Trial", amount=9000, currency="KRW", status="무료 체험 중"),
            make_subscription(service_name="Old", amount=5000, currency="KRW", status="이용 종료"),
        ]
        summary = domain.summarize(subs, TODAY)
        self.assertAlmostEqual(summary["monthly_totals"]["USD"], 30)
        self.assertNotIn("KRW", summary["monthly_totals"])
        self.assertAlmostEqual(summary["yearly_totals"]["USD"], 360)

    def test_monthly_total_converts_usd_and_krw_into_one_krw_figure(self):
        subs = [
            make_subscription(service_name="ChatGPT", amount=20, currency="USD", billing_cycle="월간"),
            make_subscription(service_name="넷플릭스", amount=13500, currency="KRW", billing_cycle="월간"),
            make_subscription(service_name="Claude", amount=120, currency="USD", billing_cycle="연간"),
        ]
        summary = domain.summarize(subs, TODAY)
        expected = (20 + 10) * domain.USD_TO_KRW + 13500
        self.assertAlmostEqual(summary["monthly_total_krw"], expected)
        self.assertEqual(summary["usd_to_krw"], domain.USD_TO_KRW)

    def test_service_count_excludes_ended_subscriptions(self):
        subs = [
            make_subscription(service_name="A"),
            make_subscription(service_name="B", status="무료 체험 중"),
            make_subscription(service_name="C", status="이용 종료"),
        ]
        self.assertEqual(domain.summarize(subs, TODAY)["service_count"], 2)

    def test_service_shares_add_up_to_one_per_currency(self):
        subs = [
            make_subscription(service_name="A", amount=10),
            make_subscription(service_name="B", amount=30),
        ]
        shares = domain.summarize(subs, TODAY)["service_shares"]
        self.assertAlmostEqual(sum(item["share"] for item in shares), 1.0, places=3)

    def test_upcoming_payments_are_sorted_by_date_and_exclude_non_active_payers(self):
        subs = [
            make_subscription(service_name="Late", next_billing_date="2026-12-30"),
            make_subscription(service_name="Soon", next_billing_date="2026-12-20"),
            make_subscription(service_name="Paused", next_billing_date="2026-12-18", status="일시 중지"),
        ]
        names = [item["service_name"] for item in domain.summarize(subs, TODAY)["upcoming"]]
        self.assertEqual(names, ["Soon", "Late"])


class NotificationTests(unittest.TestCase):
    def test_payment_notice_within_three_days(self):
        subs = [make_subscription(next_billing_date="2026-12-18")]
        notices = domain.notifications(subs, TODAY)
        self.assertEqual([n["type"] for n in notices], ["결제 예정"])

    def test_payment_day_notice(self):
        subs = [make_subscription(next_billing_date="2026-12-15")]
        self.assertEqual([n["type"] for n in domain.notifications(subs, TODAY)], ["결제 당일"])

    def test_no_payment_notice_further_than_three_days(self):
        subs = [make_subscription(next_billing_date="2026-12-19")]
        self.assertEqual(domain.notifications(subs, TODAY), [])

    def test_trial_end_notice_within_three_days(self):
        subs = [
            make_subscription(
                status="무료 체험 중",
                next_billing_date="2026-12-28",
                trial_end_date="2026-12-17",
            )
        ]
        self.assertEqual([n["type"] for n in domain.notifications(subs, TODAY)], ["체험 종료 예정"])

    def test_overdue_without_confirmation_asks_user_to_check(self):
        subs = [make_subscription(next_billing_date="2026-12-10", confirmed_on=None)]
        self.assertEqual([n["type"] for n in domain.notifications(subs, TODAY)], ["정보 확인 요청"])

    def test_overdue_notice_clears_after_user_confirms_past_due_date(self):
        subs = [make_subscription(next_billing_date="2026-12-10", confirmed_on="2026-12-14")]
        self.assertEqual(domain.notifications(subs, TODAY), [])

    def test_ended_subscriptions_never_notify(self):
        subs = [make_subscription(next_billing_date="2026-12-15", status="이용 종료")]
        self.assertEqual(domain.notifications(subs, TODAY), [])


class AnalysisTests(unittest.TestCase):
    def test_no_subscriptions_returns_insufficient_status(self):
        result = domain.analyze([], TODAY)
        self.assertEqual(result["status"], "insufficient")

    def test_rarely_used_subscription_is_a_candidate_not_a_verdict(self):
        subs = [make_subscription(service_name="Gemini", usage_purpose="리서치·검색", usage_frequency="거의 사용 안 함")]
        result = domain.analyze(subs, TODAY)
        self.assertEqual([item["service_name"] for item in result["low_usage"]], ["Gemini"])
        self.assertIn("단정", result["low_usage"][0]["message"])
        self.assertIn("참고 의견", result["disclaimer"])

    def test_same_purpose_subscriptions_are_flagged_for_confirmation(self):
        subs = [
            make_subscription(service_name="B", usage_purpose="업무 문서", usage_frequency="주 1회"),
            make_subscription(service_name="C", usage_purpose="업무 문서", usage_frequency="매일"),
            make_subscription(service_name="D", usage_purpose="이미지·영상", usage_frequency="매일"),
        ]
        overlaps = domain.analyze(subs, TODAY)["overlaps"]
        self.assertEqual(len(overlaps), 1)
        self.assertEqual(overlaps[0]["purpose"], "업무 문서")
        self.assertEqual(overlaps[0]["services"], ["B", "C"])

    def test_missing_purpose_or_frequency_requests_input_instead_of_judging(self):
        subs = [make_subscription(service_name="Claude", usage_purpose="", usage_frequency="")]
        result = domain.analyze(subs, TODAY)
        self.assertEqual(result["status"], "partial")
        self.assertEqual([item["service_name"] for item in result["needs_input"]], ["Claude"])

    def test_ended_subscriptions_are_ignored_by_analysis(self):
        subs = [make_subscription(service_name="Old", usage_frequency="거의 사용 안 함", status="이용 종료")]
        self.assertEqual(domain.analyze(subs, TODAY)["low_usage"], [])


class DuplicateTests(unittest.TestCase):
    def test_same_service_plan_and_date_is_duplicate(self):
        existing = [make_subscription(service_name="ChatGPT", plan_name="Plus", next_billing_date="2026-12-28")]
        candidate = domain.validate_subscription(
            {
                "service_name": "chatgpt",
                "plan_name": "Plus",
                "amount": 20,
                "currency": "USD",
                "billing_cycle": "월간",
                "next_billing_date": "2026-12-28",
            }
        )
        self.assertIsNotNone(domain.find_duplicate(existing, candidate))

    def test_different_date_is_not_duplicate(self):
        existing = [make_subscription(service_name="ChatGPT", next_billing_date="2026-12-28")]
        candidate = make_subscription(service_name="ChatGPT", next_billing_date="2026-12-29")
        self.assertIsNone(domain.find_duplicate(existing, candidate))


if __name__ == "__main__":
    unittest.main()
