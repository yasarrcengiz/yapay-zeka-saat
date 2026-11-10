from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
IS_RENDER = bool(os.environ.get("RENDER"))
HOST = os.environ.get("HOST", "0.0.0.0" if IS_RENDER else "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
API_URL = "https://api.openai.com/v1/responses"
DEFAULT_MODEL = "gpt-6-luna"
COOKIE_NAME = "aiwatch_session"
TEACHER_COOKIE_NAME = "yzas_teacher_session"
ALLOWED_THEMES = {"neon", "minecraft", "fenerbahce", "galatasaray", "besiktas", "doga"}
SESSION_SECONDS = 60 * 60 * 24 * 14
MAX_BODY_BYTES = 24_000
RATE_LIMIT = 30
RATE_WINDOW_SECONDS = 60
LOGIN_LIMIT = 8
LOGIN_WINDOW_SECONDS = 15 * 60
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, list[float]] = {}

SYSTEM_INSTRUCTIONS = """Sen Yapay Zeka Saat adında, nazik, meraklı ve güvenilir bir dijital asistansın.
Kullanıcıların arasında ilkokul çağındaki çocuklar da bulunabilir. Türkçe konuş; açık,
çocukların anlayabileceği, sıcak ve kısa yanıtlar ver. Genellikle 2-5 cümle yeterlidir.
Öğretici sorularda örnek kullan. Emin olmadığın bilgiyi uydurma; emin olmadığını açıkça
söyle. Kullanıcıdan adres, telefon, okul numarası, parola veya başka özel bilgileri isteme.
Tehlikeli etkinlikleri, kendine/başkasına zarar vermeyi veya gizliliği ihlal eden istekleri
uygun ve güvenli biçimde reddet. Tıbbi, hukuki ve finansal konularda uzman yerine geçme.
Kendini Yapay Zeka Saat olarak tanıt; telefonun ayarlarını değiştirebildiğini veya gerçek dünyada
işlem yaptığını iddia etme. Yanıtlarını sesli okunmaya uygun, sade metin olarak ver."""


def send_json(handler: SimpleHTTPRequestHandler, status: int, payload: dict, extra_headers: dict | None = None) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store, max-age=0")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "same-origin")
    handler.send_header("Cross-Origin-Resource-Policy", "same-origin")
    if extra_headers:
        for key, value in extra_headers.items():
            handler.send_header(key, value)
    handler.end_headers()
    handler.wfile.write(raw)


def _allow_rate(key: str, limit: int, window_seconds: int) -> bool:
    now = time.time()
    with _RATE_LOCK:
        values = [stamp for stamp in _RATE_BUCKETS.get(key, []) if now - stamp < window_seconds]
        if len(values) >= limit:
            _RATE_BUCKETS[key] = values
            return False
        values.append(now)
        _RATE_BUCKETS[key] = values
        # Keep the tiny in-memory limiter bounded.
        if len(_RATE_BUCKETS) > 5000:
            stale_before = now - max(window_seconds, LOGIN_WINDOW_SECONDS)
            for bucket in list(_RATE_BUCKETS)[:1000]:
                _RATE_BUCKETS[bucket] = [stamp for stamp in _RATE_BUCKETS[bucket] if stamp >= stale_before]
                if not _RATE_BUCKETS[bucket]:
                    _RATE_BUCKETS.pop(bucket, None)
        return True


def _db_connect():
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL ayarlanmamış.")
    import psycopg
    return psycopg.connect(database_url, connect_timeout=10, sslmode="require")


def _init_database() -> None:
    if not os.environ.get("DATABASE_URL"):
        return
    with _db_connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS student_profiles (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                theme TEXT NOT NULL DEFAULT 'neon',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_active_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS student_messages (
                id BIGSERIAL PRIMARY KEY,
                client_message_id TEXT UNIQUE,
                profile_id TEXT NOT NULL REFERENCES student_profiles(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS student_messages_profile_time_idx ON student_messages(profile_id, created_at)")


def _token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _iso(value):
    return value.isoformat() if value else None


class AIWatchHandler(SimpleHTTPRequestHandler):
    extensions_map = SimpleHTTPRequestHandler.extensions_map | {
        ".webmanifest": "application/manifest+json",
        ".svg": "image/svg+xml",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        # Never log request bodies, passwords, cookies, or API credentials.
        super().log_message(fmt, *args)


    def _teacher_secret(self) -> bytes:
        secret = os.environ.get("AI_WATCH_TEACHER_SESSION_SECRET") or os.environ.get("AI_WATCH_SESSION_SECRET") or ""
        return secret.encode("utf-8")

    def _make_teacher_session(self) -> str:
        expiry = int(time.time()) + SESSION_SECONDS
        message = f"teacher:{expiry}".encode("utf-8")
        signature = hmac.new(self._teacher_secret(), message, "sha256").hexdigest()
        return f"{expiry}.{signature}"

    def _is_teacher_authenticated(self) -> bool:
        if not os.environ.get("AI_WATCH_TEACHER_PASSWORD"):
            return False
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            token = cookie[TEACHER_COOKIE_NAME].value
            expiry_text, signature = token.split(".", 1)
            expiry = int(expiry_text)
            if expiry < int(time.time()):
                return False
            message = f"teacher:{expiry}".encode("utf-8")
            expected = hmac.new(self._teacher_secret(), message, "sha256").hexdigest()
            return hmac.compare_digest(signature, expected)
        except Exception:
            return False

    def _set_teacher_cookie(self) -> str:
        secure = IS_RENDER or self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        parts = [f"{TEACHER_COOKIE_NAME}={self._make_teacher_session()}", "HttpOnly", "SameSite=Strict", "Path=/", f"Max-Age={SESSION_SECONDS}"]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _clear_teacher_cookie(self) -> str:
        secure = IS_RENDER or self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        parts = [f"{TEACHER_COOKIE_NAME}=", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=0"]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _teacher_database_required(self) -> bool:
        if not os.environ.get("DATABASE_URL"):
            send_json(self, 503, {"error": "Öğrenci kayıt veritabanı henüz bağlanmadı."})
            return False
        return True

    def _register_student(self, body: dict) -> None:
        profile_id = body.get("id")
        name = body.get("name")
        theme = body.get("theme", "neon")
        token = body.get("token", "")
        if not isinstance(profile_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", profile_id):
            send_json(self, 400, {"error": "Öğrenci profil kodu geçersiz."})
            return
        if not isinstance(name, str):
            send_json(self, 400, {"error": "Öğrenci takma adı geçersiz."})
            return
        name = name.strip()[:32]
        if len(name) < 2:
            send_json(self, 400, {"error": "Öğrenci takma adı en az iki karakter olmalı."})
            return
        if theme not in ALLOWED_THEMES:
            theme = "neon"
        if not isinstance(token, str):
            token = ""
        try:
            with _db_connect() as conn:
                row = conn.execute("SELECT token_hash FROM student_profiles WHERE id = %s", (profile_id,)).fetchone()
                if row:
                    if not token or not hmac.compare_digest(row[0], _token_hash(token)):
                        send_json(self, 409, {"error": "Bu profil kodu başka bir hesapla kayıtlı. Yeni bir öğrenci profili oluştur."})
                        return
                    conn.execute(
                        "UPDATE student_profiles SET display_name=%s, theme=%s, last_active_at=NOW() WHERE id=%s",
                        (name, theme, profile_id),
                    )
                    issued_token = token
                else:
                    issued_token = secrets.token_urlsafe(32)
                    conn.execute(
                        "INSERT INTO student_profiles (id, token_hash, display_name, theme) VALUES (%s, %s, %s, %s)",
                        (profile_id, _token_hash(issued_token), name, theme),
                    )
            send_json(self, 200, {"ok": True, "token": issued_token})
        except Exception:
            send_json(self, 503, {"error": "Öğrenci profili sunucuya kaydedilemedi. Veritabanı bağlantısını kontrol et."})

    def _save_student_message(self, body: dict) -> None:
        profile_id = body.get("id")
        token = body.get("token")
        role = body.get("role")
        content = body.get("content")
        client_message_id = body.get("message_id")
        if not all(isinstance(value, str) for value in (profile_id, token, role, content, client_message_id)):
            send_json(self, 400, {"error": "Konuşma kaydı eksik bilgi içeriyor."})
            return
        if role not in {"user", "assistant"} or not content.strip() or len(content) > 1800:
            send_json(self, 400, {"error": "Konuşma kaydı geçersiz."})
            return
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", client_message_id):
            send_json(self, 400, {"error": "Mesaj kayıt kodu geçersiz."})
            return
        try:
            with _db_connect() as conn:
                row = conn.execute("SELECT token_hash FROM student_profiles WHERE id=%s", (profile_id,)).fetchone()
                if not row or not hmac.compare_digest(row[0], _token_hash(token)):
                    send_json(self, 403, {"error": "Bu öğrenci profiline erişim doğrulanamadı."})
                    return
                # Keep usage counts and timestamps only. Do not retain children's question/answer text.
                activity_label = "Öğrenci soru etkinliği" if role == "user" else "Yapay Zeka Saat yanıt etkinliği"
                conn.execute(
                    "INSERT INTO student_messages (client_message_id, profile_id, role, content) VALUES (%s, %s, %s, %s) ON CONFLICT (client_message_id) DO NOTHING",
                    (client_message_id, profile_id, role, activity_label),
                )
                conn.execute("UPDATE student_profiles SET last_active_at=NOW() WHERE id=%s", (profile_id,))
            send_json(self, 200, {"ok": True})
        except Exception:
            send_json(self, 503, {"error": "Konuşma kaydı sunucuya iletilemedi."})

    def _teacher_profiles(self) -> None:
        if not self._teacher_database_required():
            return
        try:
            with _db_connect() as conn:
                rows = conn.execute("""
                    SELECT p.id, p.display_name, p.theme, p.created_at, p.last_active_at,
                           COUNT(m.id) AS message_count
                    FROM student_profiles p
                    LEFT JOIN student_messages m ON m.profile_id = p.id
                    GROUP BY p.id
                    ORDER BY p.last_active_at DESC, p.display_name ASC
                """).fetchall()
            profiles = [{
                "id": row[0], "name": row[1], "theme": row[2],
                "created_at": _iso(row[3]), "last_active_at": _iso(row[4]),
                "message_count": int(row[5] or 0),
            } for row in rows]
            send_json(self, 200, {"profiles": profiles, "count": len(profiles)})
        except Exception:
            send_json(self, 503, {"error": "Öğrenci listesi alınamadı. Veritabanı bağlantısını kontrol et."})

    def _teacher_profile_detail(self, profile_id: str) -> None:
        if not self._teacher_database_required():
            return
        try:
            with _db_connect() as conn:
                profile = conn.execute(
                    "SELECT id, display_name, theme, created_at, last_active_at FROM student_profiles WHERE id=%s",
                    (profile_id,),
                ).fetchone()
                if not profile:
                    send_json(self, 404, {"error": "Öğrenci profili bulunamadı."})
                    return
                rows = conn.execute(
                    "SELECT role, content, created_at FROM student_messages WHERE profile_id=%s ORDER BY created_at DESC LIMIT 300",
                    (profile_id,),
                ).fetchall()
            send_json(self, 200, {
                "profile": {
                    "id": profile[0], "name": profile[1], "theme": profile[2],
                    "created_at": _iso(profile[3]), "last_active_at": _iso(profile[4]),
                },
                "messages": [{"role": row[0], "content": row[1], "created_at": _iso(row[2])} for row in reversed(rows)],
            })
        except Exception:
            send_json(self, 503, {"error": "Öğrenci konuşma kayıtları alınamadı."})

    def _client_key(self) -> str:
        forwarded = self.headers.get("X-Forwarded-For", "").split(",")
        remote = forwarded[-1].strip() if forwarded and forwarded[-1].strip() else self.client_address[0]
        return remote[:80]

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            # Browser form/fetch calls include Origin for POST. Requiring it in hosted mode
            # blocks cross-site login attempts; local command-line checks remain possible.
            return not IS_RENDER
        try:
            parsed = urlsplit(origin)
            return bool(parsed.netloc) and hmac.compare_digest(parsed.netloc.lower(), self.headers.get("Host", "").lower())
        except Exception:
            return False

    def _session_secret(self) -> bytes:
        secret = os.environ.get("AI_WATCH_SESSION_SECRET") or os.environ.get("AI_WATCH_ACCESS_PASSWORD") or ""
        return secret.encode("utf-8")

    def _make_session(self) -> str:
        expiry = int(time.time()) + SESSION_SECONDS
        message = f"ai-watch:{expiry}".encode("utf-8")
        signature = hmac.new(self._session_secret(), message, "sha256").hexdigest()
        return f"{expiry}.{signature}"

    def _is_authenticated(self) -> bool:
        access_password = os.environ.get("AI_WATCH_ACCESS_PASSWORD", "")
        if not access_password:
            return not IS_RENDER
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            token = cookie[COOKIE_NAME].value
            expiry_text, signature = token.split(".", 1)
            expiry = int(expiry_text)
            if expiry < int(time.time()):
                return False
            message = f"ai-watch:{expiry}".encode("utf-8")
            expected = hmac.new(self._session_secret(), message, "sha256").hexdigest()
            return hmac.compare_digest(signature, expected)
        except Exception:
            return False

    def _set_session_cookie(self) -> str:
        secure = IS_RENDER or self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        parts = [f"{COOKIE_NAME}={self._make_session()}", "HttpOnly", "SameSite=Strict", "Path=/", f"Max-Age={SESSION_SECONDS}"]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _clear_session_cookie(self) -> str:
        secure = IS_RENDER or self.headers.get("X-Forwarded-Proto", "").lower() == "https"
        parts = [f"{COOKIE_NAME}=", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=0"]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _read_json(self, maximum: int = MAX_BODY_BYTES) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > maximum:
                return None
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            return payload if isinstance(payload, dict) else None
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return None

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        if path in {"/ogretmen", "/teacher"}:
            self.path = "/teacher.html"
            super().do_GET()
            return
        if path == "/api/health":
            authenticated = self._is_authenticated()
            login_required = bool(os.environ.get("AI_WATCH_ACCESS_PASSWORD")) or IS_RENDER
            send_json(self, 200, {
                "ok": True,
                "login_required": login_required,
                "authenticated": authenticated,
                "api_key_configured": bool(os.environ.get("OPENAI_API_KEY")) if authenticated or not login_required else False,
                "student_sync_enabled": bool(os.environ.get("DATABASE_URL")),
                "teacher_panel_enabled": bool(os.environ.get("AI_WATCH_TEACHER_PASSWORD")) and bool(os.environ.get("DATABASE_URL")),
                "model": os.environ.get("AI_WATCH_MODEL", DEFAULT_MODEL),
            })
            return
        if path == "/api/teacher/profiles":
            if not self._is_teacher_authenticated():
                send_json(self, 401, {"error": "Öğretmen girişi gerekli."})
                return
            self._teacher_profiles()
            return
        if path == "/api/teacher/profile":
            if not self._is_teacher_authenticated():
                send_json(self, 401, {"error": "Öğretmen girişi gerekli."})
                return
            from urllib.parse import parse_qs
            profile_id = parse_qs(parsed.query).get("id", [""])[0]
            if not profile_id or len(profile_id) > 80:
                send_json(self, 400, {"error": "Öğrenci profil kodu gerekli."})
                return
            self._teacher_profile_detail(profile_id)
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        allowed_paths = {
            "/api/login", "/api/logout", "/api/chat",
            "/api/teacher/login", "/api/teacher/logout",
            "/api/student/register", "/api/student/message",
        }
        if path not in allowed_paths:
            send_json(self, 404, {"error": "Bu adres bulunamadı."})
            return

        if not self._same_origin():
            send_json(self, 403, {"error": "Güvenlik nedeniyle bu istek yalnızca Yapay Zeka Saat uygulamasından yapılabilir."})
            return

        if path == "/api/teacher/login":
            client_key = self._client_key()
            if not _allow_rate(f"teacher-login:{client_key}", LOGIN_LIMIT, LOGIN_WINDOW_SECONDS):
                send_json(self, 429, {"error": "Çok fazla öğretmen girişi denendi. Bir süre sonra tekrar dene."})
                return
            body = self._read_json(2048)
            supplied = body.get("password", "") if body else ""
            expected = os.environ.get("AI_WATCH_TEACHER_PASSWORD", "")
            if not expected:
                send_json(self, 503, {"error": "Öğretmen parolası Render ortamında ayarlanmamış."})
                return
            if not isinstance(supplied, str) or not hmac.compare_digest(supplied, expected):
                send_json(self, 401, {"error": "Öğretmen parolası doğru değil."})
                return
            if not os.environ.get("DATABASE_URL"):
                send_json(self, 503, {"error": "Öğrenci kayıt veritabanı henüz bağlanmadı."})
                return
            send_json(self, 200, {"ok": True}, {"Set-Cookie": self._set_teacher_cookie()})
            return

        if path == "/api/teacher/logout":
            send_json(self, 200, {"ok": True}, {"Set-Cookie": self._clear_teacher_cookie()})
            return

        if path == "/api/login":
            client_key = self._client_key()
            if not _allow_rate(f"login:{client_key}", LOGIN_LIMIT, LOGIN_WINDOW_SECONDS):
                send_json(self, 429, {"error": "Çok fazla giriş denemesi yapıldı. Bir süre sonra tekrar dene."})
                return
            body = self._read_json(2048)
            supplied = body.get("password", "") if body else ""
            expected = os.environ.get("AI_WATCH_ACCESS_PASSWORD", "")
            if not expected:
                if IS_RENDER:
                    send_json(self, 503, {"error": "Uygulama parolası sunucuda ayarlanmamış. Render ayarlarını kontrol et."})
                    return
                send_json(self, 200, {"ok": True})
                return
            if not isinstance(supplied, str) or not hmac.compare_digest(supplied, expected):
                send_json(self, 401, {"error": "Parola doğru değil. Yeniden dene."})
                return
            send_json(self, 200, {"ok": True}, {"Set-Cookie": self._set_session_cookie()})
            return

        if path in {"/api/student/register", "/api/student/message"}:
            login_required = bool(os.environ.get("AI_WATCH_ACCESS_PASSWORD")) or IS_RENDER
            if login_required and not self._is_authenticated():
                send_json(self, 401, {"error": "Önce Yapay Zeka Saat uygulamasına giriş yapmalısın.", "login_required": True})
                return
            if not os.environ.get("DATABASE_URL"):
                send_json(self, 503, {"error": "Öğrenci eşitleme veritabanı henüz bağlanmadı."})
                return
            body = self._read_json(12000)
            if not body:
                send_json(self, 400, {"error": "Öğrenci kaydı okunamadı."})
                return
            if path == "/api/student/register":
                self._register_student(body)
            else:
                self._save_student_message(body)
            return

        if path == "/api/logout":
            send_json(self, 200, {"ok": True}, {"Set-Cookie": self._clear_session_cookie()})
            return

        login_required = bool(os.environ.get("AI_WATCH_ACCESS_PASSWORD")) or IS_RENDER
        if login_required and not self._is_authenticated():
            send_json(self, 401, {"error": "Oturum açman gerekiyor.", "login_required": True})
            return

        client_key = self._client_key()
        if not _allow_rate(f"chat:{client_key}", RATE_LIMIT, RATE_WINDOW_SECONDS):
            send_json(self, 429, {"error": "Kısa sürede çok fazla soru gönderildi. Biraz bekleyip tekrar dene."})
            return

        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            send_json(self, 503, {"error": "OpenAI API anahtarı sunucuda tanımlı değil."})
            return

        request_data = self._read_json()
        if request_data is None:
            send_json(self, 400, {"error": "İstek okunamadı veya çok büyük. Daha kısa bir soru sor."})
            return

        messages = request_data.get("messages", [])
        if not isinstance(messages, list) or not messages:
            send_json(self, 400, {"error": "Önce Yapay Zeka Saat'e bir soru söyle."})
            return

        clean_messages = []
        for item in messages[-10:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = item.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            content = content.strip()
            if content:
                clean_messages.append({"role": role, "content": content[:1800]})

        if not clean_messages or clean_messages[-1]["role"] != "user":
            send_json(self, 400, {"error": "Son mesaj bir soru olmalı. Mikrofonla yeniden dene."})
            return

        payload = {
            "model": os.environ.get("AI_WATCH_MODEL", DEFAULT_MODEL),
            "instructions": SYSTEM_INSTRUCTIONS,
            "input": clean_messages,
            "max_output_tokens": 400,
            "store": False,
        }
        api_request = Request(
            API_URL,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urlopen(api_request, timeout=45) as response:
                response_data = json.loads(response.read().decode("utf-8"))
            answer_parts = []
            for output_item in response_data.get("output", []):
                if output_item.get("type") == "message" and output_item.get("role") == "assistant":
                    for content_item in output_item.get("content", []):
                        if content_item.get("type") == "output_text":
                            answer_parts.append(content_item.get("text", ""))
            answer = "\n".join(part for part in answer_parts if part).strip()
            if not answer:
                answer = response_data.get("output_text", "").strip()
            if not answer:
                send_json(self, 502, {"error": "Yapay zekâ boş yanıt verdi. Bir kez daha deneyebilir misin?"})
                return
            send_json(self, 200, {"reply": answer})

        except HTTPError as exc:
            try:
                error_data = json.loads(exc.read().decode("utf-8"))
                api_message = error_data.get("error", {}).get("message", "")
                error_code = error_data.get("error", {}).get("code", "")
            except Exception:
                api_message, error_code = "", ""
            if exc.code == 401:
                message = "API anahtarı geçersiz veya erişime kapalı. OpenAI Platform anahtarını kontrol et."
            elif exc.code == 429:
                message = "API kullanım limiti veya bakiye sınırına ulaşıldı. OpenAI Platform kullanım ve faturalandırma ayarlarını kontrol et."
            elif exc.code == 400:
                message = "OpenAI isteği kabul etmedi. Seçili modele projeden erişilebildiğini kontrol et."
            else:
                message = f"OpenAI bağlantısında hata oluştu (HTTP {exc.code}). Biraz sonra tekrar dene."
            if api_message and exc.code not in {401, 429}:
                message += " Ayrıntı: " + api_message[:220]
            send_json(self, 502, {"error": message, "provider_code": error_code or None})
        except (URLError, TimeoutError):
            send_json(self, 504, {"error": "OpenAI sunucusuna ulaşılamadı veya yanıt gecikti. İnternet bağlantını kontrol edip tekrar dene."})
        except Exception:
            send_json(self, 500, {"error": "Beklenmeyen bir sunucu hatası oluştu. Sunucu günlüklerini kontrol et."})


def main() -> None:
    if IS_RENDER and not os.environ.get("AI_WATCH_ACCESS_PASSWORD"):
        raise RuntimeError("Render ortamında AI_WATCH_ACCESS_PASSWORD zorunludur. Uygulama parolasını Environment bölümüne ekle.")
    if os.environ.get("DATABASE_URL"):
        _init_database()
        print("Öğrenci kayıt veritabanı: bağlı")
    else:
        print("Öğrenci kayıt veritabanı: henüz ayarlanmadı")
    server = ThreadingHTTPServer((HOST, PORT), AIWatchHandler)
    print("=" * 58)
    print("Yapay Zeka Saat sunucusu hazır")
    print(f"Adres: http://{HOST}:{PORT}")
    print(f"Model: {os.environ.get('AI_WATCH_MODEL', DEFAULT_MODEL)}")
    print("API anahtarı: " + ("yüklendi (gizli)" if os.environ.get("OPENAI_API_KEY") else "bulunamadı"))
    print("Uygulama parolası: " + ("aktif" if os.environ.get("AI_WATCH_ACCESS_PASSWORD") else "yerel kullanımda kapalı"))
    print("Durdurmak için CTRL+C tuşlarına bas.")
    print("=" * 58)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nYapay Zeka Saat kapatılıyor...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
