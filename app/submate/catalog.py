"""대표 AI·OTT 서비스와 요금제 기본 가격 목록.

입력 폼에서 서비스와 요금제를 고르면 금액, 통화, 결제 주기를 자동으로 채운다.
가격은 공개 요금표를 참고한 기본값이며, 정책 변경이나 지역 차이가 있을 수 있다.
실제 결제 금액과 다르면 사용자가 금액을 직접 고쳐 저장해야 한다.
"""

from __future__ import annotations

MONTHLY = "월간"
KRW = "KRW"
USD = "USD"

CATEGORY_AI = "AI"
CATEGORY_OTT_KR = "국내 OTT"
CATEGORY_OTT_GLOBAL = "해외 OTT"


def _plan(name: str, amount: float, currency: str) -> dict:
    return {"name": name, "amount": amount, "currency": currency, "billing_cycle": MONTHLY}


CATALOG: tuple[dict, ...] = (
    {
        "name": "ChatGPT",
        "category": CATEGORY_AI,
        "plans": (_plan("Plus", 20, USD), _plan("Pro", 200, USD)),
    },
    {
        "name": "Claude",
        "category": CATEGORY_AI,
        "plans": (_plan("Pro", 20, USD), _plan("Max 5x", 100, USD), _plan("Max 20x", 200, USD)),
    },
    {
        "name": "Gemini",
        "category": CATEGORY_AI,
        "plans": (_plan("Google AI Pro", 19.99, USD), _plan("Google AI Ultra", 249.99, USD)),
    },
    {
        "name": "Perplexity",
        "category": CATEGORY_AI,
        "plans": (_plan("Pro", 20, USD),),
    },
    {
        "name": "Midjourney",
        "category": CATEGORY_AI,
        "plans": (_plan("Basic", 10, USD), _plan("Standard", 30, USD), _plan("Pro", 60, USD)),
    },
    {
        "name": "넷플릭스",
        "category": CATEGORY_OTT_KR,
        "plans": (_plan("광고형", 5500, KRW), _plan("스탠다드", 13500, KRW), _plan("프리미엄", 17000, KRW)),
    },
    {
        "name": "디즈니+",
        "category": CATEGORY_OTT_KR,
        "plans": (_plan("스탠다드", 9900, KRW), _plan("프리미엄", 13900, KRW)),
    },
    {
        "name": "티빙",
        "category": CATEGORY_OTT_KR,
        "plans": (_plan("베이직", 5500, KRW), _plan("스탠다드", 9500, KRW), _plan("프리미엄", 13500, KRW)),
    },
    {
        "name": "쿠팡플레이",
        "category": CATEGORY_OTT_KR,
        "plans": (_plan("쿠팡플레이 단독", 7890, KRW),),
    },
    {
        "name": "웨이브",
        "category": CATEGORY_OTT_KR,
        "plans": (_plan("스탠다드", 13900, KRW), _plan("프리미엄", 17000, KRW)),
    },
    {
        "name": "Netflix",
        "category": CATEGORY_OTT_GLOBAL,
        "plans": (_plan("Standard with ads", 7.99, USD), _plan("Standard", 17.99, USD), _plan("Premium", 24.99, USD)),
    },
    {
        "name": "Disney+",
        "category": CATEGORY_OTT_GLOBAL,
        "plans": (_plan("Basic with ads", 9.99, USD), _plan("Premium", 18.99, USD)),
    },
    {
        "name": "HBO Max",
        "category": CATEGORY_OTT_GLOBAL,
        "plans": (_plan("Basic with ads", 10.99, USD), _plan("Standard", 17.99, USD), _plan("Premium", 22.99, USD)),
    },
    {
        "name": "YouTube Premium",
        "category": CATEGORY_OTT_GLOBAL,
        "plans": (_plan("Individual", 13.99, USD),),
    },
)


def catalog_payload() -> list[dict]:
    """/api/meta 응답에 넣을 JSON 형태의 카탈로그."""
    return [
        {
            "name": service["name"],
            "category": service["category"],
            "plans": [dict(plan) for plan in service["plans"]],
        }
        for service in CATALOG
    ]
