import os

from flask import session
from supabase import create_client
from supabase.client import ClientOptions
from supabase_auth.errors import AuthRetryableError


class SupabaseNotConfigured(RuntimeError):
    """Raised when the Supabase project settings have not been supplied."""


class InvalidSupabaseSession(RuntimeError):
    """Raised when a stored Supabase session can no longer be restored."""


class SupabaseUnavailable(RuntimeError):
    """Raised when Supabase cannot be reached while restoring a session."""


def is_supabase_configured():
    return bool(os.getenv("SUPABASE_URL", "").strip() and os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip())


def create_anon_client():
    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not url or not key:
        raise SupabaseNotConfigured("Configura SUPABASE_URL y SUPABASE_PUBLISHABLE_KEY en .env.")
    return create_client(
        url,
        key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def save_auth_session(auth_session):
    session["access_token"] = auth_session.access_token
    session["refresh_token"] = auth_session.refresh_token
    user = getattr(auth_session, "user", None)
    if user:
        session["user"] = {
            "id": str(user.id),
            "email": getattr(user, "email", None) or "",
        }


def create_user_client():
    access_token = session.get("access_token")
    refresh_token = session.get("refresh_token")
    if not access_token or not refresh_token:
        raise InvalidSupabaseSession("La sesión no está disponible.")

    client = create_anon_client()
    try:
        response = client.auth.set_session(access_token, refresh_token)
        auth_session = getattr(response, "session", None) or client.auth.get_session()
    except AuthRetryableError as error:
        raise SupabaseUnavailable("Supabase no está disponible temporalmente.") from error
    except Exception as error:
        raise InvalidSupabaseSession("La sesión de Supabase ha caducado o no es válida.") from error

    if not auth_session:
        raise InvalidSupabaseSession("Supabase no ha devuelto una sesión válida.")

    save_auth_session(auth_session)
    return client
