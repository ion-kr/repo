"""SubMate AI 구독 도메인 규칙.

기획서 v1.1(16-1 MVP 확정 결정)의 계산, 검증, 알림, 분석 규칙을 담는다.
외부 의존성이 없는 순수 함수로 구성해 날짜와 저장소를 주입받아 테스트한다.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

BILLING_CYCLES = ("월간", "연간", "주간")
CURRENCIES = ("KRW", "USD")
STATUSES = ("이용 중", "무료 체험 중", "해지 예정", "일시 중지", "이용 종료")
DEFAULT_STATUS = "이용 중"
# 지출 합계에 포함되는 상태: 아직 이용 기간이 남아 있는 유료 구독
SPEND_STATUSES = ("이용 중", "해지 예정")
# 다가오는 결제, 결제 알림 대상 상태
PAYING_STATUS = "이용 중"
TRIAL_STATUS = "무료 체험 중"
ENDED_STATUS = "이용 종료"
PURPOSES = ("대화·학습", "업무 문서", "이미지·영상", "리서치·검색", "번역·음성·음악", "기타")
FREQUENCIES = ("매일", "주 2~3회", "주 1회", "거의 사용 안 함")
LOW_USAGE_FREQUENCY = "거의 사용 안 함"

MONTHS_PER_YEAR = 12
WEEKS_PER_YEAR = 52
# 합계를 원화로 환산할 때 쓰는 기본 환율(1 USD = 원). 실제 환율과 다르면 이 값을 고친다.
USD_TO_KRW = 1400
PAYMENT_NOTICE_DAYS = 3
TRIAL_NOTICE_DAYS = 3
SERVICE_NAME_MAX = 100
PLAN_NAME_MAX = 100

DISCLAIMER = (
    "입력하신 정보를 바탕으로 한 참고 의견입니다. 실제 이용량을 자동으로 측정한 결과가 아니며, "
    "해지나 요금제 변경은 직접 결정해 주세요."
)


class ValidationError(Exception):
    """입력값 검증 실패. errors는 필드명 → 사유 문자열 매핑이다."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid subscription")
        self.errors = errors


def monthly_cost(amount: float, cycle: str) -> float:
    """결제 주기별 월 환산 금액 (기획서 8.2)."""
    if cycle == "월간":
        return float(amount)
    if cycle == "연간":
        return amount / MONTHS_PER_YEAR
    if cycle == "주간":
        return amount * WEEKS_PER_YEAR / MONTHS_PER_YEAR
    raise ValueError(f"unknown billing cycle: {cycle}")


def parse_date(value) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _clean_text(errors: dict, data: dict, key: str, max_len: int, required: bool) -> str:
    raw = data.get(key)
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        errors[key] = "문자열이어야 합니다"
        return ""
    value = raw.strip()
    if required and not value:
        errors[key] = "필수 입력입니다"
    elif len(value) > max_len:
        errors[key] = f"{max_len}자 이하로 입력해 주세요"
    return value


def _choice(errors: dict, data: dict, key: str, options: tuple, required: bool, default: str = "") -> str:
    value = data.get(key)
    if value in (None, ""):
        if required:
            errors[key] = "필수 입력입니다"
        return default
    if value not in options:
        errors[key] = "허용되지 않은 값입니다"
        return default
    return value


def _date_field(errors: dict, data: dict, key: str, required: bool) -> str | None:
    value = data.get(key)
    if value in (None, ""):
        if required:
            errors[key] = "필수 입력입니다"
        return None
    if parse_date(value) is None:
        errors[key] = "YYYY-MM-DD 형식의 실제 날짜여야 합니다"
        return None
    return value


def _amount(errors: dict, data: dict) -> float:
    value = data.get("amount")
    if value is None or value == "":
        errors["amount"] = "필수 입력입니다"
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors["amount"] = "숫자여야 합니다"
        return 0.0
    if value < 0:
        errors["amount"] = "0 이상이어야 합니다"
        return 0.0
    return float(value)


def _url(errors: dict, data: dict) -> str:
    value = data.get("management_url") or ""
    if not isinstance(value, str):
        errors["management_url"] = "문자열이어야 합니다"
        return ""
    value = value.strip()
    if value and urlparse(value).scheme not in ("http", "https"):
        errors["management_url"] = "http 또는 https 주소여야 합니다"
    return value


def validate_subscription(data: dict) -> dict:
    """등록·수정 입력을 검증하고 정리된 dict를 돌려준다 (기획서 7.3, 16-1)."""
    errors: dict[str, str] = {}
    cleaned = {
        "service_name": _clean_text(errors, data, "service_name", SERVICE_NAME_MAX, required=True),
        "plan_name": _clean_text(errors, data, "plan_name", PLAN_NAME_MAX, required=False),
        "amount": _amount(errors, data),
        "currency": _choice(errors, data, "currency", CURRENCIES, required=True),
        "billing_cycle": _choice(errors, data, "billing_cycle", BILLING_CYCLES, required=True),
        "next_billing_date": _date_field(errors, data, "next_billing_date", required=True),
        "trial_end_date": _date_field(errors, data, "trial_end_date", required=False),
        "usage_purpose": _choice(errors, data, "usage_purpose", PURPOSES, required=False),
        "usage_frequency": _choice(errors, data, "usage_frequency", FREQUENCIES, required=False),
        "management_url": _url(errors, data),
        "status": _choice(errors, data, "status", STATUSES, required=False, default=DEFAULT_STATUS),
    }
    if errors:
        raise ValidationError(errors)
    return cleaned


def find_duplicate(existing: list[dict], candidate: dict) -> dict | None:
    """서비스명·요금제·다음 결제일이 같은 기존 구독을 찾는다 (기획서 16-1 중복 등록)."""
    for item in existing:
        if (
            item["service_name"].casefold() == candidate["service_name"].casefold()
            and item["plan_name"] == candidate["plan_name"]
            and item["next_billing_date"] == candidate["next_billing_date"]
        ):
            return item
    return None


def _round(value: float) -> float:
    return round(value, 2)


def service_shares(subs: list[dict]) -> list[dict]:
    """서비스별 월 환산 비중. 비중은 같은 통화 안에서만 계산한다."""
    spend = [s for s in subs if s["status"] in SPEND_STATUSES]
    monthly = [(s, monthly_cost(s["amount"], s["billing_cycle"])) for s in spend]
    totals: dict[str, float] = {}
    for sub, cost in monthly:
        totals[sub["currency"]] = totals.get(sub["currency"], 0.0) + cost
    shares = []
    for sub, cost in monthly:
        total = totals[sub["currency"]]
        shares.append(
            {
                "service_name": sub["service_name"],
                "currency": sub["currency"],
                "monthly_cost": _round(cost),
                "share": round(cost / total, 4) if total else 0.0,
            }
        )
    return shares


def upcoming_payments(subs: list[dict], today: date) -> list[dict]:
    """이용 중 구독의 다음 결제 일정을 날짜순으로 돌려준다 (시나리오 B)."""
    items = []
    for sub in subs:
        due = parse_date(sub["next_billing_date"])
        if sub["status"] != PAYING_STATUS or due is None or due < today:
            continue
        items.append(
            {
                "id": sub["id"],
                "service_name": sub["service_name"],
                "amount": sub["amount"],
                "currency": sub["currency"],
                "next_billing_date": sub["next_billing_date"],
                "days_until": (due - today).days,
            }
        )
    return sorted(items, key=lambda item: item["next_billing_date"])


def to_krw(amount: float, currency: str) -> float:
    """금액을 원화로 환산한다. 지원하지 않는 통화는 원화로 보지 않고 예외를 낸다."""
    if currency == "KRW":
        return float(amount)
    if currency == "USD":
        return amount * USD_TO_KRW
    raise ValueError(f"unknown currency: {currency}")


def summarize(subs: list[dict], today: date) -> dict:
    """대시보드 지표 (기획서 7.1, F-07)."""
    monthly_totals: dict[str, float] = {}
    for sub in subs:
        if sub["status"] not in SPEND_STATUSES:
            continue
        cost = monthly_cost(sub["amount"], sub["billing_cycle"])
        monthly_totals[sub["currency"]] = monthly_totals.get(sub["currency"], 0.0) + cost
    return {
        "as_of": today.isoformat(),
        "service_count": sum(1 for s in subs if s["status"] != ENDED_STATUS),
        "monthly_totals": {c: _round(v) for c, v in monthly_totals.items()},
        "monthly_total_krw": _round(sum(to_krw(v, c) for c, v in monthly_totals.items())),
        "usd_to_krw": USD_TO_KRW,
        "yearly_totals": {c: _round(v * MONTHS_PER_YEAR) for c, v in monthly_totals.items()},
        "service_shares": service_shares(subs),
        "upcoming": upcoming_payments(subs, today),
    }


def _confirmed_after_due(sub: dict, due: date) -> bool:
    confirmed = parse_date(sub.get("confirmed_on"))
    return confirmed is not None and confirmed >= due


def notifications(subs: list[dict], today: date) -> list[dict]:
    """앱 내 알림함 항목 (기획서 9, 16-1). 상태는 자동으로 바꾸지 않는다."""
    result = []

    def add(kind: str, sub: dict, due: date, message: str) -> None:
        result.append(
            {
                "type": kind,
                "subscription_id": sub["id"],
                "service_name": sub["service_name"],
                "date": due.isoformat(),
                "message": message,
            }
        )

    for sub in subs:
        due = parse_date(sub["next_billing_date"])
        if due is not None and sub["status"] == PAYING_STATUS:
            days = (due - today).days
            if days == 0:
                add("결제 당일", sub, due, f"{sub['service_name']} 결제일입니다.")
            elif 0 < days <= PAYMENT_NOTICE_DAYS:
                add("결제 예정", sub, due, f"{sub['service_name']} 결제가 {days}일 남았습니다.")
            elif days < 0 and not _confirmed_after_due(sub, due):
                add(
                    "정보 확인 요청",
                    sub,
                    due,
                    f"{sub['service_name']} 결제일이 지났습니다. 실제 결제 여부를 확인하고 결제일이나 상태를 수정해 주세요.",
                )
        trial_end = parse_date(sub.get("trial_end_date"))
        if trial_end is not None and sub["status"] == TRIAL_STATUS:
            days = (trial_end - today).days
            if 0 <= days <= TRIAL_NOTICE_DAYS:
                add("체험 종료 예정", sub, trial_end, f"{sub['service_name']} 무료 체험이 {days}일 후 종료됩니다.")
    return result


def analyze(subs: list[dict], today: date) -> dict:
    """규칙 기반 구독 분석 (기획서 7.4, 10, 16-1). 외부 AI를 호출하지 않는다."""
    active = [s for s in subs if s["status"] != ENDED_STATUS]
    base = {"as_of": today.isoformat(), "disclaimer": DISCLAIMER}
    if not active:
        return {
            **base,
            "status": "insufficient",
            "message": "분석할 구독이 없습니다. 구독을 먼저 등록해 주세요.",
            "needs_input": [],
            "low_usage": [],
            "overlaps": [],
        }

    needs_input = []
    for sub in active:
        missing = [label for key, label in (("usage_purpose", "사용 목적"), ("usage_frequency", "사용 빈도")) if not sub.get(key)]
        if missing:
            needs_input.append({"id": sub["id"], "service_name": sub["service_name"], "missing": missing})

    low_usage = [
        {
            "id": sub["id"],
            "service_name": sub["service_name"],
            "message": "입력하신 사용 빈도가 '거의 사용 안 함'입니다. 해지를 단정하지 않고 필요 여부만 검토해 보세요.",
        }
        for sub in active
        if sub.get("usage_frequency") == LOW_USAGE_FREQUENCY
    ]

    by_purpose: dict[str, list[str]] = {}
    for sub in active:
        if sub.get("usage_purpose"):
            by_purpose.setdefault(sub["usage_purpose"], []).append(sub["service_name"])
    overlaps = [
        {
            "purpose": purpose,
            "services": names,
            "message": "같은 사용 목적으로 등록된 구독입니다. 실제로 같은 작업에 쓰는지 확인해 보세요.",
        }
        for purpose, names in by_purpose.items()
        if len(names) >= 2
    ]

    return {
        **base,
        "status": "partial" if needs_input else "complete",
        "message": "일부 구독에 사용 목적 또는 사용 빈도가 없어 분석을 보류했습니다." if needs_input else "",
        "needs_input": needs_input,
        "low_usage": low_usage,
        "overlaps": overlaps,
    }
