from __future__ import annotations

import hmac
import json
import os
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
        path = urlsplit(self.path).path
        if path == "/api/health":
            authenticated = self._is_authenticated()
            login_required = bool(os.environ.get("AI_WATCH_ACCESS_PASSWORD")) or IS_RENDER
            send_json(self, 200, {
                "ok": True,
                "login_required": login_required,
                "authenticated": authenticated,
                "api_key_configured": bool(os.environ.get("OPENAI_API_KEY")) if authenticated or not login_required else False,
                "model": os.environ.get("AI_WATCH_MODEL", DEFAULT_MODEL),
            })
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path not in {"/api/login", "/api/logout", "/api/chat"}:
            send_json(self, 404, {"error": "Bu adres bulunamadı."})
            return

        if not self._same_origin():
            send_json(self, 403, {"error": "Güvenlik nedeniyle bu istek yalnızca Yapay Zeka Saat uygulamasından yapılabilir."})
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
