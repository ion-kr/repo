"""SubMate AI HTTP 서버. 표준 라이브러리만 사용한다.

API 응답 형식: 성공은 JSON 본문, 실패는 {"error": 코드, "message": 설명, "errors"?: 필드별 사유}.
"""

from __future__ import annotations

import json
import mimetypes
import re
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from . import domain
from .catalog import catalog_payload
from .auth import hash_password, new_token, verify_password
from .store import EmailTakenError, Store

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8
MAX_BODY_BYTES = 64 * 1024
SUBSCRIPTION_PATH = re.compile(r"^/api/subscriptions/([0-9a-f]{32})$")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, errors: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.errors = errors


DEMO_EMAIL = "demo@submate.local"


def create_server(db_path: str, host: str, port: int, today_provider=date.today, demo_mode: bool = False) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), SubMateHandler)
    server.store = Store(db_path)
    server.today_provider = today_provider
    server.demo_mode = demo_mode
    return server


def _demo_user(store: Store) -> dict:
    """데모 모드에서 모든 방문자가 함께 쓰는 공용 계정. 로그인 없이 바로 쓴다."""
    user = store.find_user_by_email(DEMO_EMAIL)
    if user is None:
        salt, digest = hash_password(new_token())
        store.create_user(DEMO_EMAIL, salt, digest)
        user = store.find_user_by_email(DEMO_EMAIL)
    return user


class SubMateHandler(BaseHTTPRequestHandler):
    server_version = "SubMate/0.1"

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def log_message(self, format, *args):  # 테스트와 콘솔을 조용하게 유지
        pass

    # 요청 처리
    def _dispatch(self, method: str) -> None:
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/"):
                status, payload = self._route_api(method, path)
                self._send_json(status, payload)
            elif method == "GET":
                self._send_static(path)
            else:
                raise ApiError(405, "METHOD_NOT_ALLOWED", "지원하지 않는 요청입니다.")
        except ApiError as err:
            body = {"error": err.code, "message": err.message}
            if err.errors:
                body["errors"] = err.errors
            self._send_json(err.status, body)
        except Exception:  # 예상하지 못한 오류는 상세를 숨기고 서버 콘솔에만 남긴다
            import traceback

            traceback.print_exc()
            self._send_json(500, {"error": "INTERNAL", "message": "서버 오류가 발생했습니다."})

    def _route_api(self, method: str, path: str):
        if path == "/api/meta" and method == "GET":
            return 200, {**_meta(), "demo_mode": self.server.demo_mode}
        if path == "/api/auth/register" and method == "POST":
            return self._register()
        if path == "/api/auth/login" and method == "POST":
            return self._login()
        if path == "/api/auth/logout" and method == "POST":
            _, token = self._require_user()
            self.server.store.delete_session(token)
            return 204, None
        if path == "/api/account" and method == "DELETE":
            user, _ = self._require_user()
            self.server.store.delete_user(user["id"])
            return 204, None
        if path == "/api/subscriptions":
            if method == "GET":
                return self._list_subscriptions()
            if method == "POST":
                return self._create_subscription()
        match = SUBSCRIPTION_PATH.match(path)
        if match:
            sub_id = match.group(1)
            if method == "GET":
                return self._get_subscription(sub_id)
            if method == "PUT":
                return self._update_subscription(sub_id)
            if method == "DELETE":
                return self._delete_subscription(sub_id)
        if path == "/api/dashboard" and method == "GET":
            return self._dashboard()
        if path == "/api/notifications" and method == "GET":
            return self._notifications()
        if path == "/api/analysis" and method == "GET":
            return self._analysis()
        raise ApiError(404, "NOT_FOUND", "요청한 API를 찾을 수 없습니다.")

    # 인증
    def _register(self):
        body = self._read_json()
        email = str(body.get("email") or "").strip().lower()
        password = body.get("password") if isinstance(body.get("password"), str) else ""
        errors = {}
        if not EMAIL_PATTERN.match(email):
            errors["email"] = "이메일 형식이 아닙니다"
        if len(password) < MIN_PASSWORD_LENGTH:
            errors["password"] = f"{MIN_PASSWORD_LENGTH}자 이상이어야 합니다"
        if errors:
            raise ApiError(400, "VALIDATION", "입력값을 확인해 주세요.", errors)
        salt, digest = hash_password(password)
        try:
            user_id = self.server.store.create_user(email, salt, digest)
        except EmailTakenError as err:
            raise ApiError(409, "EMAIL_TAKEN", "이미 가입된 이메일입니다.") from err
        token = new_token()
        self.server.store.create_session(token, user_id)
        return 201, {"token": token, "user": {"id": user_id, "email": email}}

    def _login(self):
        body = self._read_json()
        email = str(body.get("email") or "").strip().lower()
        password = body.get("password") if isinstance(body.get("password"), str) else ""
        user = self.server.store.find_user_by_email(email)
        if user is None or not verify_password(password, user["salt"], user["password_hash"]):
            raise ApiError(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 올바르지 않습니다.")
        token = new_token()
        self.server.store.create_session(token, user["id"])
        return 200, {"token": token, "user": {"id": user["id"], "email": user["email"]}}

    def _require_user(self) -> tuple[dict, str]:
        if self.server.demo_mode:
            return _demo_user(self.server.store), ""
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise ApiError(401, "UNAUTHORIZED", "로그인이 필요합니다.")
        token = header[len("Bearer "):].strip()
        user = self.server.store.find_user_by_token(token)
        if user is None:
            raise ApiError(401, "UNAUTHORIZED", "로그인이 필요합니다.")
        return user, token

    # 구독
    def _list_subscriptions(self):
        user, _ = self._require_user()
        return 200, {"items": self.server.store.list_subscriptions(user["id"])}

    def _get_subscription(self, sub_id: str):
        user, _ = self._require_user()
        return 200, self._found_subscription(user["id"], sub_id)

    def _create_subscription(self):
        user, _ = self._require_user()
        body = self._read_json()
        force = body.pop("force", False) is True
        cleaned = self._validated(body)
        if not force:
            duplicate = domain.find_duplicate(self.server.store.list_subscriptions(user["id"]), cleaned)
            if duplicate is not None:
                raise ApiError(
                    409,
                    "DUPLICATE",
                    "같은 서비스·요금제·다음 결제일의 구독이 이미 있습니다. 그래도 저장하려면 force를 true로 보내 주세요.",
                )
        today = self.server.today_provider()
        record = {**cleaned, "id": uuid4().hex, "confirmed_on": today.isoformat()}
        self.server.store.insert_subscription(user["id"], record)
        return 201, record

    def _update_subscription(self, sub_id: str):
        user, _ = self._require_user()
        current = self._found_subscription(user["id"], sub_id)
        cleaned = self._validated(self._read_json())
        changed = cleaned["status"] != current["status"] or cleaned["next_billing_date"] != current["next_billing_date"]
        confirmed_on = self.server.today_provider().isoformat() if changed else current.get("confirmed_on")
        record = {**cleaned, "id": sub_id, "confirmed_on": confirmed_on}
        self.server.store.replace_subscription(user["id"], sub_id, record)
        return 200, record

    def _delete_subscription(self, sub_id: str):
        user, _ = self._require_user()
        if not self.server.store.delete_subscription(user["id"], sub_id):
            raise ApiError(404, "NOT_FOUND", "구독을 찾을 수 없습니다.")
        return 204, None

    def _found_subscription(self, user_id: int, sub_id: str) -> dict:
        record = self.server.store.get_subscription(user_id, sub_id)
        if record is None:
            raise ApiError(404, "NOT_FOUND", "구독을 찾을 수 없습니다.")
        return record

    def _validated(self, body: dict) -> dict:
        try:
            return domain.validate_subscription(body)
        except domain.ValidationError as err:
            raise ApiError(400, "VALIDATION", "입력값을 확인해 주세요.", err.errors) from err

    # 화면용 집계
    def _dashboard(self):
        user, _ = self._require_user()
        subs = self.server.store.list_subscriptions(user["id"])
        return 200, domain.summarize(subs, self.server.today_provider())

    def _notifications(self):
        user, _ = self._require_user()
        subs = self.server.store.list_subscriptions(user["id"])
        return 200, {"items": domain.notifications(subs, self.server.today_provider())}

    def _analysis(self):
        user, _ = self._require_user()
        subs = self.server.store.list_subscriptions(user["id"])
        return 200, domain.analyze(subs, self.server.today_provider())

    # 입출력
    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "TOO_LARGE", "요청이 너무 큽니다.")
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise ApiError(400, "BAD_JSON", "JSON 형식이 올바르지 않습니다.") from err
        if not isinstance(body, dict):
            raise ApiError(400, "BAD_JSON", "JSON 객체를 보내 주세요.")
        return body

    def _send_json(self, status: int, payload) -> None:
        if payload is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_static(self, path: str) -> None:
        relative = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC_DIR / relative).resolve()
        if STATIC_DIR.resolve() not in target.parents or not target.is_file():
            raise ApiError(404, "NOT_FOUND", "파일을 찾을 수 없습니다.")
        data = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8" if content_type.startswith("text/") else content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _meta() -> dict:
    return {
        "billing_cycles": list(domain.BILLING_CYCLES),
        "currencies": list(domain.CURRENCIES),
        "statuses": list(domain.STATUSES),
        "purposes": list(domain.PURPOSES),
        "usage_frequencies": list(domain.FREQUENCIES),
        "catalog": catalog_payload(),
    }
