import hmac
import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, request, session


def _as_date(value):
    from datetime import date, datetime

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def create_app(test_config=None):
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")

    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    secret_key = os.getenv("FLASK_SECRET_KEY", "").strip()
    if not secret_key and os.getenv("FLASK_ENV", "").lower() == "production":
        raise RuntimeError("Define FLASK_SECRET_KEY antes de iniciar DailyMealsApp en producción.")

    app.config.from_mapping(
        SECRET_KEY=secret_key or secrets.token_urlsafe(48),
        DEBUG=os.getenv("FLASK_DEBUG", "false").lower() in {"1", "true", "yes"},
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("FLASK_COOKIE_SECURE", "false").lower() in {"1", "true", "yes"},
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=1 * 1024 * 1024,
        PRICE_CURRENCY=os.getenv("PRICE_CURRENCY", "AUD").strip().upper() or "AUD",
    )
    if test_config:
        app.config.update(test_config)

    @app.before_request
    def protect_forms_from_csrf():
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token

        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            submitted = request.form.get("csrf_token", "") or request.headers.get("X-CSRF-Token", "")
            if not submitted or not hmac.compare_digest(token, submitted):
                abort(400, description="El formulario ha caducado. Recarga la página e inténtalo de nuevo.")

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if session.get("access_token") and request.endpoint != "static":
            response.headers.setdefault("Cache-Control", "private, no-store")
        return response

    @app.context_processor
    def inject_template_globals():
        from flask import g

        return {
            "csrf_token": session.get("_csrf_token", ""),
            "current_user": session.get("user"),
            "current_household": getattr(g, "household", None),
            "active_menu_title": getattr(g, "active_menu_title", None),
            "household_error": getattr(g, "household_error", ""),
            "active_endpoint": request.endpoint or "",
            "price_currency": app.config["PRICE_CURRENCY"],
        }

    @app.template_filter("weekday_es")
    def weekday_es(value):
        return ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")[_as_date(value).weekday()]

    @app.template_filter("weekday_short_es")
    def weekday_short_es(value):
        return ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")[_as_date(value).weekday()]

    @app.template_filter("date_long_es")
    def date_long_es(value):
        months = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
        date_value = _as_date(value)
        return f"{date_value.day} de {months[date_value.month - 1]}"

    @app.template_filter("quantity_es")
    def quantity_es(value):
        try:
            from decimal import Decimal

            return format(Decimal(str(value)).normalize(), "f").replace(".", ",")
        except Exception:
            return str(value)

    @app.template_filter("meal_label")
    def meal_label(value):
        labels = {"breakfast": "Desayuno", "snack": "Snack", "lunch": "Almuerzo", "dinner": "Cena", "other": "Otros"}
        return labels.get(value, "Comida")

    from .routes import bp

    app.register_blueprint(bp)
    return app
