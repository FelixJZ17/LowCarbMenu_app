from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
from math import ceil
from pathlib import PurePosixPath
import os
import re
from urllib.parse import urlparse
from uuid import UUID

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from supabase_auth.errors import AuthRetryableError
from werkzeug.exceptions import HTTPException

from .supabase_client import (
    InvalidSupabaseSession,
    SupabaseNotConfigured,
    SupabaseUnavailable,
    create_anon_client,
    create_user_client,
    is_supabase_configured,
    save_auth_session,
)


bp = Blueprint("main", __name__)

MEAL_TYPES = [
    {"id": "breakfast", "label": "Desayuno"},
    {"id": "snack", "label": "Snack"},
    {"id": "lunch", "label": "Almuerzo"},
    {"id": "dinner", "label": "Cena"},
    {"id": "other", "label": "Otros"},
]
MEAL_ORDER = {meal["id"]: index for index, meal in enumerate(MEAL_TYPES)}
MEAL_LABELS = {meal["id"]: meal["label"] for meal in MEAL_TYPES}
NUTRIENT_FIELDS = {
    "kcal": "calories_per_100g",
    "proteins": "protein_per_100g",
    "fat": "fat_per_100g",
    "carbohydrates": "carbohydrates_per_100g",
}
IMAGE_CATEGORIES = {"ingredients", "dishes", "steps", "supermarkets"}
PAGE_SIZES = {"menu": 8, "shopping": 20, "kitchen": 6, "ingredients": 25, "dishes": 25}
SHOPPING_PAGE_SIZES = {"20": 20, "50": 50, "100": 100, "all": None}
ADMIN_EDIT_TABLES = {
    "households": ("households", "id"),
    "supermarkets": ("supermarkets", "id"),
    "ingredients": ("ingredients", "id"),
    "dishes": ("dishes", "id"),
    "recipe-ingredients": ("recipe_ingredients", "id"),
    "recipe-steps": ("recipe_steps", "id"),
    "weekly-menus": ("weekly_menus", "id"),
    "menu-entries": ("menu_entries", "id"),
    "shopping-lists": ("shopping_lists", "id"),
    "members": ("household_members", "user_id"),
}
DUPLICABLE_ADMIN_RESOURCES = {
    "supermarkets", "ingredients", "dishes", "recipe-ingredients",
    "recipe-steps", "weekly-menus", "menu-entries",
}
ADMIN_SECTION_META = [
    {"id": "households", "label": "Hogar", "icon": "⌂", "description": "Nombre y configuración del hogar."},
    {"id": "supermarkets", "label": "Supermercados", "icon": "⌖", "description": "Tiendas y logos."},
    {"id": "ingredients", "label": "Ingredientes", "icon": "✳", "description": "Unidades, precios y nutrición."},
    {"id": "dishes", "label": "Platos", "icon": "♨", "description": "Platos activos y datos de preparación."},
    {"id": "recipe-ingredients", "label": "Ingredientes de recetas", "icon": "＋", "description": "Cantidades por plato."},
    {"id": "recipe-steps", "label": "Pasos de recetas", "icon": "☷", "description": "Instrucciones ordenadas."},
    {"id": "weekly-menus", "label": "Menús semanales", "icon": "▦", "description": "Semanas de planificación."},
    {"id": "menu-entries", "label": "Comidas planificadas", "icon": "◷", "description": "Platos, días, tipos y raciones."},
    {"id": "shopping-lists", "label": "Listas de compra", "icon": "☑", "description": "Listas generadas desde un menú."},
    {"id": "shopping-items", "label": "Artículos de compra", "icon": "＋", "description": "Añade artículos manuales a una lista."},
    {"id": "members", "label": "Miembros", "icon": "♧", "description": "Cuentas y roles del hogar."},
]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_supabase_configured():
            return render_template("setup.html"), 503
        if not session.get("access_token") or not session.get("user"):
            return redirect(url_for("main.login"))

        try:
            g.supabase = create_user_client()
        except SupabaseNotConfigured:
            return render_template("setup.html"), 503
        except SupabaseUnavailable:
            return render_template("unavailable.html"), 503
        except InvalidSupabaseSession:
            session.clear()
            flash("Tu sesión ha caducado. Inicia sesión de nuevo.", "warning")
            return redirect(url_for("main.login"))

        g.household = None
        g.household_error = ""
        g.active_menu_title = None
        try:
            response = (
                g.supabase.table("household_members")
                .select("household_id, role")
                .eq("user_id", session["user"]["id"])
                .maybe_single()
                .execute()
            )
            g.household = getattr(response, "data", None) if response is not None else None
            if g.household:
                household_response = (
                    g.supabase.table("households")
                    .select("name")
                    .eq("id", g.household["household_id"])
                    .maybe_single()
                    .execute()
                )
                household_record = getattr(household_response, "data", None) if household_response is not None else None
                g.household["name"] = household_record.get("name") if isinstance(household_record, dict) else "Hogar"
        except Exception:
            current_app.logger.exception("No se pudo consultar la membresía del hogar")
            g.household_error = "No se pudo cargar el hogar. Comprueba que has ejecutado el esquema de Supabase."

        if g.household:
            try:
                active_menus = (
                    g.supabase.table("weekly_menus")
                    .select("title, week_start_date, created_at")
                    .eq("status", "active")
                    .order("week_start_date", desc=True)
                    .order("created_at")
                    .execute()
                    .data
                    or []
                )
                if active_menus:
                    active_week = str(active_menus[0]["week_start_date"])[:10]
                    g.active_menu_title = " + ".join(
                        menu["title"] for menu in active_menus
                        if str(menu["week_start_date"])[:10] == active_week
                    )
            except Exception:
                current_app.logger.exception("No se pudo consultar el menú activo para el encabezado")

        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.household:
            return redirect(url_for("main.household_setup"))
        if g.household.get("role") != "admin":
            return render_template(
                "forbidden.html",
                active_section="admin",
                page_title="Acceso restringido",
                page_eyebrow="SOLO ADMINISTRADORES",
            ), 403
        return view(*args, **kwargs)

    return wrapped


def _form_text(name, label, *, required=False, max_length=None):
    value = request.form.get(name, "").strip()
    if required and not value:
        raise ValueError(f"El campo «{label}» es obligatorio.")
    if max_length and len(value) > max_length:
        raise ValueError(f"El campo «{label}» no puede superar {max_length} caracteres.")
    return value or None


def _form_household_owner():
    value = _form_text("owner_user_id", "propietario del menú")
    if not value:
        return None
    try:
        owner_user_id = str(UUID(value))
    except ValueError as error:
        raise ValueError("Selecciona un miembro válido como propietario del menú.") from error
    member_response = (
        g.supabase.table("household_members")
        .select("user_id")
        .eq("household_id", g.household["household_id"])
        .eq("user_id", owner_user_id)
        .maybe_single()
        .execute()
    )
    if not getattr(member_response, "data", None):
        raise ValueError("El propietario seleccionado no pertenece a este hogar.")
    return owner_user_id


def _form_decimal(name, label, *, required=False, minimum=None, maximum=None):
    value = request.form.get(name, "").strip().replace(",", ".")
    if not value:
        if required:
            raise ValueError(f"El campo «{label}» es obligatorio.")
        return None
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"El campo «{label}» debe ser un número válido.") from error
    if not number.is_finite():
        raise ValueError(f"El campo «{label}» debe ser un número válido.")
    if minimum is not None and number < minimum:
        raise ValueError(f"El campo «{label}» debe ser como mínimo {minimum}.")
    if maximum is not None and number > maximum:
        raise ValueError(f"El campo «{label}» no puede superar {maximum}.")
    return format(number, "f")


def _form_integer(name, label, *, required=False, minimum=None):
    value = request.form.get(name, "").strip()
    if not value:
        if required:
            raise ValueError(f"El campo «{label}» es obligatorio.")
        return None
    try:
        number = int(value)
    except ValueError as error:
        raise ValueError(f"El campo «{label}» debe ser un número entero.") from error
    if minimum is not None and number < minimum:
        raise ValueError(f"El campo «{label}» debe ser como mínimo {minimum}.")
    return number


def _form_choice(name, label, choices, *, required=True, default=None):
    value = request.form.get(name, default or "").strip()
    if not value and not required:
        return None
    if value not in choices:
        raise ValueError(f"Selecciona un valor válido para «{label}».")
    return value


def _form_image_path(name, category):
    path = _form_text(name, "ruta de imagen", max_length=500)
    if not path:
        return None
    parts = PurePosixPath(path).parts
    expected_household = str(g.household["household_id"])
    if "\\" in path or len(parts) != 3 or parts[0] != expected_household or parts[1] != category or any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"La imagen debe estar en la carpeta {expected_household}/{category}/ dentro del bucket privado.")
    return path


def _read_active_menu(client):
    response = (
        client.table("weekly_menus")
        .select("id, title, week_start_date, status, created_at")
        .eq("status", "active")
        .order("week_start_date", desc=True)
        .order("created_at")
        .execute()
    )
    active_menus = response.data or []
    if not active_menus:
        return None, []

    # Un menú visible representa todos los menús activos de esa misma semana.
    week_start = str(active_menus[0]["week_start_date"])[:10]
    active_menus = [menu for menu in active_menus if str(menu["week_start_date"])[:10] == week_start]
    menu_ids = [menu["id"] for menu in active_menus]
    menu = {
        **active_menus[0],
        "title": " + ".join(item["title"] for item in active_menus),
        "menu_count": len(active_menus),
        "menu_ids": menu_ids,
    }

    entries_response = (
        client.table("menu_entries")
        .select("id, weekly_menu_id, dish_id, planned_for, meal_type, servings, position, notes")
        .in_("weekly_menu_id", menu_ids)
        .order("planned_for")
        .order("position")
        .execute()
    )
    entries = entries_response.data or []
    dish_ids = list(dict.fromkeys(entry["dish_id"] for entry in entries))
    if not dish_ids:
        return menu, []

    dishes_response = (
        client.table("dishes")
        .select("id, title, summary, default_servings, preparation_minutes, cooking_minutes, cover_image_path")
        .eq("is_active", True)
        .in_("id", dish_ids)
        .execute()
    )
    dishes = {dish["id"]: dish for dish in (dishes_response.data or [])}
    result = []
    for entry in entries:
        dish = dishes.get(entry["dish_id"])
        if dish:
            result.append({**entry, "dish": dish})
    result.sort(key=lambda entry: (
        entry["planned_for"],
        MEAL_ORDER.get(entry["meal_type"], len(MEAL_ORDER)),
        entry.get("position", 0),
    ))
    _attach_menu_nutrition(client, result)
    return menu, result


def _nutrition_quantity_factor(quantity, unit, ingredient):
    """Convert recipe amounts to the stored per-100-g (or per-100-ml) nutrition basis."""
    amount = Decimal(str(quantity))
    if unit == "ud":
        unit_weight = ingredient.get("weight_per_unit_g")
        if unit_weight is None:
            return None
        return amount * Decimal(str(unit_weight)) / Decimal("100")
    # For ml, the catalog nutrition value is treated as per 100 ml (density ~= 1).
    if unit in {"g", "ml"}:
        return amount / Decimal("100")
    return None


def _attach_menu_nutrition(client, entries):
    dish_ids = list(dict.fromkeys(entry["dish_id"] for entry in entries))
    if not dish_ids:
        return
    links_response = (
        client.table("recipe_ingredients")
        .select("dish_id, ingredient_id, quantity")
        .in_("dish_id", dish_ids)
        .execute()
    )
    links = links_response.data or []
    ingredient_ids = list(dict.fromkeys(link["ingredient_id"] for link in links))
    if not ingredient_ids:
        for entry in entries:
            entry["nutrition"] = None
        return
    ingredient_response = (
        client.table("ingredients")
        .select("id, base_unit, weight_per_unit_g, calories_per_100g, protein_per_100g, fat_per_100g, carbohydrates_per_100g")
        .in_("id", ingredient_ids)
        .execute()
    )
    ingredient_map = {ingredient["id"]: ingredient for ingredient in (ingredient_response.data or [])}
    links_by_dish = {}
    for link in links:
        ingredient = ingredient_map.get(link["ingredient_id"])
        if ingredient:
            links_by_dish.setdefault(link["dish_id"], []).append((link, ingredient))

    for entry in entries:
        dish = entry["dish"]
        ratio = Decimal(str(entry["servings"])) / Decimal(str(dish["default_servings"]))
        totals = {key: Decimal("0") for key in NUTRIENT_FIELDS}
        complete = True
        for link, ingredient in links_by_dish.get(dish["id"], []):
            factor = _nutrition_quantity_factor(link["quantity"], ingredient["base_unit"], ingredient)
            if factor is None:
                complete = False
                continue
            for key, field in NUTRIENT_FIELDS.items():
                value = ingredient.get(field)
                if value is None:
                    complete = False
                else:
                    totals[key] += factor * Decimal(str(value)) * ratio
        entry["nutrition"] = {
            "total": totals,
            "per_serving": {key: value / Decimal(str(entry["servings"])) for key, value in totals.items()},
            "complete": complete,
        }


def _menu_nutrition_summary(entries):
    days = {}
    totals = {key: Decimal("0") for key in NUTRIENT_FIELDS}
    complete = True
    for entry in entries:
        day = str(entry["planned_for"])[:10]
        day_totals = days.setdefault(day, {key: Decimal("0") for key in NUTRIENT_FIELDS})
        nutrition = entry.get("nutrition")
        if not nutrition:
            complete = False
            continue
        complete = complete and nutrition["complete"]
        for key in NUTRIENT_FIELDS:
            day_totals[key] += nutrition["total"][key]
            totals[key] += nutrition["total"][key]
    return {
        "days": days,
        "total": totals,
        "complete": complete,
    }


def _group_menu_entries_by_day(entries, nutrition_summary):
    groups = {}
    for entry in entries:
        day_key = str(entry["planned_for"])[:10]
        if day_key not in groups:
            groups[day_key] = {
                "day": date.fromisoformat(day_key),
                "entries": [],
                "nutrition": nutrition_summary["days"].get(day_key),
            }
        groups[day_key]["entries"].append(entry)
    return list(groups.values())


def _package_quantity_in_base_unit(ingredient):
    base_unit = ingredient.get("base_unit")
    package_unit = ingredient.get("package_unit")
    quantity = Decimal(str(ingredient.get("package_quantity") or 0))
    if base_unit == "g" and package_unit == "g":
        return quantity
    if base_unit == "g" and package_unit == "kg":
        return quantity * Decimal("1000")
    if base_unit == "ml" and package_unit == "ml":
        return quantity
    if base_unit == "ml" and package_unit == "l":
        return quantity * Decimal("1000")
    if base_unit == "ud" and package_unit in {"ud", "pack"}:
        return quantity
    if base_unit == "g" and package_unit == "ud" and ingredient.get("weight_per_unit_g"):
        return quantity * Decimal(str(ingredient["weight_per_unit_g"]))
    return None


def _estimate_purchase_cost(quantity, ingredient):
    if quantity is None or ingredient.get("price") is None:
        return None
    package_size = _package_quantity_in_base_unit(ingredient)
    if not package_size or package_size <= 0:
        return None
    packages = ceil(Decimal(str(quantity)) / package_size)
    return Decimal(str(ingredient["price"])) * packages


def _active_menu_titles_by_ingredient(client, owner_user_id=None):
    menus_query = (
        client.table("weekly_menus")
        .select("id, title, week_start_date")
        .eq("status", "active")
    )
    if owner_user_id:
        menus_query = menus_query.eq("owner_user_id", owner_user_id)
    menus_response = menus_query.execute()
    menus = menus_response.data or []
    menu_ids = [menu["id"] for menu in menus]
    if not menu_ids:
        return {}

    entries_response = (
        client.table("menu_entries")
        .select("weekly_menu_id, dish_id")
        .in_("weekly_menu_id", menu_ids)
        .execute()
    )
    entries = entries_response.data or []
    dish_ids = list(dict.fromkeys(entry["dish_id"] for entry in entries))
    if not dish_ids:
        return {}

    active_dishes_response = (
        client.table("dishes")
        .select("id")
        .in_("id", dish_ids)
        .eq("is_active", True)
        .execute()
    )
    active_dish_ids = {dish["id"] for dish in (active_dishes_response.data or [])}
    entries = [entry for entry in entries if entry["dish_id"] in active_dish_ids]
    dish_ids = list(dict.fromkeys(entry["dish_id"] for entry in entries))
    if not dish_ids:
        return {}

    links_response = (
        client.table("recipe_ingredients")
        .select("dish_id, ingredient_id")
        .in_("dish_id", dish_ids)
        .execute()
    )
    ingredient_ids = list(dict.fromkeys(link["ingredient_id"] for link in (links_response.data or [])))
    active_ingredients_response = (
        client.table("ingredients")
        .select("id")
        .in_("id", ingredient_ids)
        .eq("is_active", True)
        .execute()
    ) if ingredient_ids else None
    active_ingredient_ids = {
        ingredient["id"] for ingredient in (active_ingredients_response.data or [])
    } if active_ingredients_response else set()
    menu_labels = {
        menu["id"]: f"{menu['title']} · {str(menu['week_start_date'])[:10]}"
        for menu in menus
    }
    menus_by_dish = {}
    for entry in entries:
        menus_by_dish.setdefault(entry["dish_id"], set()).add(menu_labels[entry["weekly_menu_id"]])

    titles_by_ingredient = {}
    for link in links_response.data or []:
        if link["ingredient_id"] in active_ingredient_ids:
            titles_by_ingredient.setdefault(link["ingredient_id"], set()).update(menus_by_dish.get(link["dish_id"], set()))
    return {ingredient_id: sorted(titles) for ingredient_id, titles in titles_by_ingredient.items()}


def _active_menu_labels_by_dish(client, dish_ids):
    if not dish_ids:
        return {}
    menus = (
        client.table("weekly_menus")
        .select("id, title, week_start_date")
        .eq("status", "active")
        .execute()
        .data
        or []
    )
    menu_ids = [menu["id"] for menu in menus]
    if not menu_ids:
        return {}
    entries = (
        client.table("menu_entries")
        .select("weekly_menu_id, dish_id")
        .in_("weekly_menu_id", menu_ids)
        .in_("dish_id", dish_ids)
        .execute()
        .data
        or []
    )
    labels = {
        menu["id"]: f"{menu['title']} · {str(menu['week_start_date'])[:10]}"
        for menu in menus
    }
    result = {}
    for entry in entries:
        result.setdefault(entry["dish_id"], set()).add(labels[entry["weekly_menu_id"]])
    return {dish_id: sorted(menu_labels) for dish_id, menu_labels in result.items()}


def _page_number(value):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def _paginate(items, section, requested_page, requested_size=None):
    page_size = max(requested_size or PAGE_SIZES[section], 1)
    total = len(items)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(_page_number(requested_page), total_pages)
    first = (page - 1) * page_size
    return {
        "items": items[first:first + page_size],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "has_previous": page > 1,
        "has_next": page < total_pages,
    }


def _build_calendar(entries, week_start):
    start = date.fromisoformat(str(week_start)[:10])
    days = [start + timedelta(days=index) for index in range(7)]
    rows = []
    for meal in MEAL_TYPES:
        cells = []
        for day in days:
            day_key = day.isoformat()
            cells.append({
                "date": day,
                "entries": [
                    entry for entry in entries
                    if str(entry["planned_for"])[:10] == day_key and entry["meal_type"] == meal["id"]
                ],
            })
        rows.append({"label": meal["label"], "cells": cells})
    return days, rows


def _current_menu_or_flash():
    try:
        return _read_active_menu(g.supabase)
    except Exception:
        current_app.logger.exception("No se pudo cargar el menú semanal")
        flash("No se pudo cargar el menú. Revisa la conexión y las políticas de Supabase.", "error")
        return None, []


@bp.get("/")
def index():
    if not is_supabase_configured():
        return render_template("setup.html"), 503
    if not session.get("access_token"):
        return redirect(url_for("main.login"))
    return redirect(url_for("main.menu"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not is_supabase_configured():
        return render_template("setup.html"), 503
    if session.get("access_token"):
        return redirect(url_for("main.index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        try:
            client = create_anon_client()
            response = client.auth.sign_in_with_password({"email": email, "password": password})
            if not response.session or not response.user:
                raise ValueError("La respuesta de autenticación no contiene una sesión.")
            session.clear()
            save_auth_session(response.session)
            session.permanent = True
            flash("Sesión iniciada. Bienvenido a DailyMealsApp.", "success")
            return redirect(url_for("main.index"))
        except AuthRetryableError:
            return render_template("unavailable.html"), 503
        except Exception:
            current_app.logger.info("No se pudo iniciar sesión con las credenciales proporcionadas")
            flash("No se pudo iniciar sesión. Revisa el correo, la contraseña y la configuración de Supabase.", "error")

    return render_template("login.html")


@bp.post("/logout")
@login_required
def logout():
    try:
        g.supabase.auth.sign_out()
    except Exception:
        current_app.logger.info("La sesión local se cerrará aunque Supabase no responda al sign-out")
    session.clear()
    flash("Has cerrado sesión.", "success")
    return redirect(url_for("main.login"))


@bp.route("/household", methods=["GET", "POST"])
@login_required
def household_setup():
    if g.household:
        return redirect(url_for("main.menu"))

    if request.method == "POST":
        action = request.form.get("action", "create")
        if g.household_error:
            flash(g.household_error, "error")
        elif action == "join":
            join_code = re.sub(r"\s+", "", request.form.get("join_code", "")).upper()
            if not re.fullmatch(r"[A-F0-9]{32}", join_code):
                flash("Introduce un código de invitación válido de 32 caracteres.", "error")
            else:
                try:
                    response = g.supabase.rpc("join_household", {"p_join_code": join_code}).execute()
                    if not response.data:
                        raise ValueError("Supabase no devolvió el identificador del hogar.")
                    flash("Te has unido al hogar. Ya puedes consultar el menú compartido.", "success")
                    return redirect(url_for("main.menu"))
                except Exception:
                    current_app.logger.exception("No se pudo unir el usuario al hogar mediante invitación")
                    flash("No se pudo unir al hogar. Comprueba el código o pide uno nuevo al administrador.", "error")
        elif action == "create":
            name = request.form.get("name", "").strip()
            if not name or len(name) > 100:
                flash("Escribe un nombre de hogar de entre 1 y 100 caracteres.", "error")
            else:
                try:
                    response = g.supabase.rpc("create_household", {"p_name": name}).execute()
                    if not response.data:
                        raise ValueError("Supabase no devolvió el identificador del hogar.")
                    flash("Hogar creado. Ya podéis empezar a organizar la semana.", "success")
                    return redirect(url_for("main.menu"))
                except Exception:
                    current_app.logger.exception("No se pudo crear el hogar")
                    flash("No se pudo crear el hogar. Comprueba que has ejecutado el esquema y que tu sesión sigue activa.", "error")
        else:
            flash("Selecciona si quieres crear un hogar o unirte a uno existente.", "error")

    return render_template(
        "household.html",
        page_title="Configura tu hogar",
        page_eyebrow="ESPACIO COMPARTIDO",
        join_code=request.form.get("join_code", ""),
    )


@bp.get("/menu")
@login_required
def menu():
    if not g.household:
        return redirect(url_for("main.household_setup"))

    view = request.args.get("view", "calendar")
    if view not in {"list", "calendar"}:
        view = "calendar"
    menu_data, entries = _current_menu_or_flash()
    try:
        available_menus = (
            g.supabase.table("weekly_menus")
            .select("id, title, week_start_date, owner_user_id, status")
            .order("week_start_date", desc=True)
            .order("title")
            .execute()
            .data
            or []
        )
    except Exception:
        current_app.logger.exception("No se pudieron cargar los menús disponibles para cambiar")
        available_menus = []
        flash("No se pudieron cargar los menús disponibles.", "error")
    nutrition_summary = _menu_nutrition_summary(entries)
    day_groups = _group_menu_entries_by_day(entries, nutrition_summary)
    pagination = _paginate(day_groups, "menu", request.args.get("page"))
    calendar_days, calendar_rows = _build_calendar(entries, menu_data["week_start_date"]) if menu_data else ([], [])
    return render_template(
        "menu.html",
        active_section="menu",
        page_title="Tu menú",
        page_eyebrow="PLANIFICACIÓN SEMANAL",
        menu_data=menu_data,
        day_groups=pagination["items"],
        pagination=pagination,
        view=view,
        calendar_days=calendar_days,
        calendar_rows=calendar_rows,
        nutrition_summary=nutrition_summary,
        available_menus=available_menus,
        menu_report_entries=[
            {
                "date": str(entry["planned_for"])[:10],
                "meal": MEAL_LABELS.get(entry["meal_type"], "Comida"),
                "dish": entry["dish"]["title"],
                "servings": str(entry["servings"]),
            }
            for entry in entries
        ],
    )


@bp.post("/menu/<menu_id>/status")
@login_required
def menu_status(menu_id):
    if not g.household:
        return redirect(url_for("main.household_setup"))

    target_status = request.form.get("status", "")
    if target_status not in {"planning", "active", "archived"}:
        flash("El estado solicitado no es válido.", "error")
        return redirect(url_for("main.menu"))

    try:
        result = g.supabase.rpc(
            "set_weekly_menu_status",
            {"p_weekly_menu_id": menu_id, "p_status": target_status},
        ).execute()
        if not result.data:
            flash("No se encontró ese menú en tu hogar.", "error")
            return redirect(url_for("main.menu"))
    except Exception:
        current_app.logger.exception("No se pudo cambiar el estado del menú %s", menu_id)
        flash("No se pudo cambiar el menú. Comprueba que sigue disponible y vuelve a intentarlo.", "error")
        return redirect(url_for("main.menu"))

    try:
        active_menus = (
            g.supabase.table("weekly_menus")
            .select("id")
            .eq("status", "active")
            .order("week_start_date", desc=True)
            .order("created_at")
            .execute()
            .data
            or []
        )
        if active_menus:
            g.supabase.rpc(
                "generate_shopping_list",
                {"p_weekly_menu_id": active_menus[0]["id"], "p_owner_user_id": None},
            ).execute()
    except Exception:
        current_app.logger.exception("El menú cambió, pero no se pudo actualizar la lista de compra")
        flash("El menú ha cambiado, pero no se pudo recalcular la compra. Actualízala desde Lista de la compra.", "warning")
    else:
        flash("El menú se ha actualizado y la compra se ha recalculado.", "success")
    return redirect(url_for("main.menu"))


@bp.get("/shopping")
@login_required
def shopping():
    if not g.household:
        return redirect(url_for("main.household_setup"))

    menu_data, _ = _current_menu_or_flash()
    stores = []
    shopping_list = None
    items = []
    shopping_per_page = request.args.get("per_page", "20")
    if shopping_per_page not in SHOPPING_PAGE_SIZES:
        shopping_per_page = "20"
    shopping_scope = request.args.get("scope", "household")
    if shopping_scope not in {"household", "personal"}:
        shopping_scope = "household"
    owner_user_id = session["user"]["id"] if shopping_scope == "personal" else None
    personal_menu_available = False
    initial_page_size = SHOPPING_PAGE_SIZES[shopping_per_page] or 1
    pagination = _paginate([], "shopping", request.args.get("page"), initial_page_size)
    checked_count = 0
    estimated_cost = Decimal("0")
    cost_complete = True
    store_filter = request.args.get("store", "")
    report_items = []
    share_ingredients = []

    try:
        stores_response = g.supabase.table("supermarkets").select("id, name, logo_path, is_active").order("name").execute()
        stores = stores_response.data or []
        store_map = {store["id"]: store for store in stores}

        if menu_data:
            if owner_user_id:
                personal_menus = (
                    g.supabase.table("weekly_menus")
                    .select("id")
                    .eq("status", "active")
                    .eq("owner_user_id", owner_user_id)
                    .execute()
                    .data
                    or []
                )
                personal_menu_available = bool(personal_menus)
            list_query = (
                g.supabase.table("shopping_lists")
                .select("id, weekly_menu_id, status")
                .eq("weekly_menu_id", menu_data["id"])
            )
            if owner_user_id:
                list_query = list_query.eq("owner_user_id", owner_user_id)
            else:
                list_query = list_query.is_("owner_user_id", "null")
            list_response = list_query.maybe_single().execute()
            shopping_list = list_response.data

        if shopping_list:
            summary_query = (
                g.supabase.table("shopping_list_items")
                .select("id, is_checked, name_snapshot, ingredient_id, quantity, unit, supermarket_id, is_custom")
                .eq("shopping_list_id", shopping_list["id"])
                .order("name_snapshot")
            )
            summary = summary_query.execute().data or []
            ingredient_ids = list(dict.fromkeys(item["ingredient_id"] for item in summary if item.get("ingredient_id")))
            ingredient_map = {}
            menu_titles_by_ingredient = {}
            if ingredient_ids:
                ingredient_response = (
                    g.supabase.table("ingredients")
                    .select("id, price, package_quantity, package_unit, base_unit, weight_per_unit_g")
                    .in_("id", ingredient_ids)
                    .execute()
                )
                ingredient_map = {ingredient["id"]: ingredient for ingredient in (ingredient_response.data or [])}
                menu_titles_by_ingredient = _active_menu_titles_by_ingredient(g.supabase, owner_user_id)
            for item in summary:
                ingredient = ingredient_map.get(item.get("ingredient_id"))
                item["estimated_cost"] = _estimate_purchase_cost(item.get("quantity"), ingredient) if ingredient else None
                item["menu_titles"] = menu_titles_by_ingredient.get(item.get("ingredient_id"), [])
                if item.get("ingredient_id"):
                    if item["estimated_cost"] is None:
                        cost_complete = False
                    else:
                        estimated_cost += item["estimated_cost"]
                elif item.get("is_custom"):
                    cost_complete = False
            filtered_items = [item for item in summary if not store_filter or item.get("supermarket_id") == store_filter]
            report_items = [
                {
                    "name": item["name_snapshot"],
                    "quantity": (
                        f"{format(Decimal(str(item['quantity'])).normalize(), 'f').replace('.', ',')} {item.get('unit') or ''}".strip()
                        if item.get("quantity") is not None else "A elección"
                    ),
                    "cost": (
                        f"{current_app.config['PRICE_CURRENCY']} {format(item['estimated_cost'].normalize(), 'f').replace('.', ',')}"
                        if item.get("estimated_cost") is not None else "—"
                    ),
                    "menus": ", ".join(item["menu_titles"]) or ("Artículo manual" if item.get("is_custom") else "—"),
                    "store": (store_map.get(item.get("supermarket_id")) or {}).get("name", "Sin supermercado"),
                    "checked": bool(item.get("is_checked")),
                }
                for item in filtered_items
            ]
            share_ingredients = list(dict.fromkeys(
                item["name_snapshot"] for item in filtered_items
                if item.get("ingredient_id") and item.get("name_snapshot")
            ))
            checked_count = sum(1 for item in filtered_items if item["is_checked"])
            requested_page_size = len(filtered_items) if shopping_per_page == "all" else SHOPPING_PAGE_SIZES[shopping_per_page]
            pagination = _paginate(filtered_items, "shopping", request.args.get("page"), requested_page_size or 1)
            page_ids = [item["id"] for item in pagination["items"]]
            if page_ids:
                items = [item for item in pagination["items"] if item["id"] in page_ids]
                for item in items:
                    item["store"] = store_map.get(item.get("supermarket_id"))
    except Exception:
        current_app.logger.exception("No se pudo cargar la lista de la compra")
        flash("No se pudo cargar la lista. Revisa la conexión y las políticas de Supabase.", "error")

    return render_template(
        "shopping.html",
        active_section="shopping",
        page_title="Lista de la compra",
        page_eyebrow="TODO LO QUE TE FALTA",
        menu_data=menu_data,
        shopping_list=shopping_list,
        items=items,
        stores=stores,
        store_filter=store_filter,
        checked_count=checked_count,
        pagination=pagination,
        estimated_cost=estimated_cost,
        cost_complete=cost_complete,
        shopping_per_page=shopping_per_page,
        shopping_scope=shopping_scope,
        personal_menu_available=personal_menu_available,
        report_items=report_items,
        share_ingredients=share_ingredients,
    )


@bp.post("/shopping/generate")
@login_required
def shopping_generate():
    if not g.household:
        return redirect(url_for("main.household_setup"))
    shopping_scope = request.form.get("scope", "household")
    if shopping_scope not in {"household", "personal"}:
        shopping_scope = "household"
    menu_data, _ = _current_menu_or_flash()
    if not menu_data:
        flash("No hay un menú activo del que generar la lista.", "warning")
        return redirect(url_for("main.shopping", scope=shopping_scope))

    owner_user_id = session["user"]["id"] if shopping_scope == "personal" else None

    try:
        if owner_user_id:
            personal_menus = (
                g.supabase.table("weekly_menus")
                .select("id")
                .eq("status", "active")
                .eq("owner_user_id", owner_user_id)
                .execute()
                .data
                or []
            )
            if not personal_menus:
                flash("No tienes un menú activo asignado. Pide al administrador que te asigne uno.", "warning")
                return redirect(url_for("main.shopping", scope=shopping_scope))
        g.supabase.rpc("generate_shopping_list", {
            "p_weekly_menu_id": menu_data["id"],
            "p_owner_user_id": owner_user_id,
        }).execute()
        flash("La lista se ha actualizado desde los menús seleccionados.", "success")
    except Exception:
        current_app.logger.exception("No se pudo generar la lista de la compra")
        flash("No se pudo generar la lista. Revisa que el menú y sus recetas tengan ingredientes activos.", "error")
    return redirect(url_for(
        "main.shopping",
        per_page=request.form.get("per_page", "20"),
        store=request.form.get("store", ""),
        scope=shopping_scope,
    ))


@bp.post("/shopping/items/<item_id>/toggle")
@login_required
def shopping_toggle(item_id):
    if not g.household:
        return redirect(url_for("main.household_setup"))
    is_checked = request.form.get("checked") == "true"
    checked_at = datetime.now(timezone.utc).isoformat() if is_checked else None
    page = _page_number(request.form.get("page"))
    store_filter = request.form.get("store", "")
    shopping_per_page = request.form.get("per_page", "20")
    if shopping_per_page not in SHOPPING_PAGE_SIZES:
        shopping_per_page = "20"
    shopping_scope = request.form.get("scope", "household")
    if shopping_scope not in {"household", "personal"}:
        shopping_scope = "household"
    try:
        result = (
            g.supabase.table("shopping_list_items")
            .update({"is_checked": is_checked, "checked_at": checked_at})
            .eq("id", item_id)
            .select("id")
            .execute()
        )
    except Exception:
        current_app.logger.exception("No se pudo actualizar el estado de compra")
        flash("No se pudo guardar el cambio. Inténtalo otra vez.", "error")
    else:
        if not result.data:
            abort(404)
    return redirect(url_for("main.shopping", page=page, store=store_filter, per_page=shopping_per_page, scope=shopping_scope))


@bp.get("/ingredients")
@login_required
def ingredients():
    if not g.household:
        return redirect(url_for("main.household_setup"))
    search_query = request.args.get("q", "").strip()
    try:
        rows = (
            g.supabase.table("ingredients")
            .select("id, name, category, base_unit, calories_per_100g, protein_per_100g, fat_per_100g, carbohydrates_per_100g, price, package_quantity, package_unit, preferred_supermarket_id, rating, is_active")
            .order("name")
            .execute()
            .data
            or []
        )
        stores = g.supabase.table("supermarkets").select("id, name").execute().data or []
    except Exception:
        current_app.logger.exception("No se pudo cargar el catálogo de ingredientes")
        rows, stores = [], []
        flash("No se pudo cargar el catálogo de ingredientes.", "error")
    if search_query:
        folded_query = search_query.casefold()
        rows = [
            row for row in rows
            if folded_query in " ".join(str(row.get(field) or "") for field in ("name", "category", "base_unit")).casefold()
        ]
    store_map = {store["id"]: store["name"] for store in stores}
    for row in rows:
        row["supermarket_name"] = store_map.get(row.get("preferred_supermarket_id"), "Sin asignar")
    pagination = _paginate(rows, "ingredients", request.args.get("page"))
    return render_template(
        "ingredients.html",
        active_section="ingredients",
        page_title="Ingredientes",
        page_eyebrow="CATÁLOGO DEL HOGAR",
        ingredients=pagination["items"],
        pagination=pagination,
        search_query=search_query,
    )


@bp.get("/ingredients/<ingredient_id>")
@login_required
def ingredient_detail(ingredient_id):
    if not g.household:
        return redirect(url_for("main.household_setup"))
    try:
        ingredient_response = (
            g.supabase.table("ingredients")
            .select("*")
            .eq("id", ingredient_id)
            .maybe_single()
            .execute()
        )
        ingredient = getattr(ingredient_response, "data", None) if ingredient_response is not None else None
        if not ingredient:
            abort(404)

        store = None
        if ingredient.get("preferred_supermarket_id"):
            store_response = (
                g.supabase.table("supermarkets")
                .select("id, name, website_url")
                .eq("id", ingredient["preferred_supermarket_id"])
                .maybe_single()
                .execute()
            )
            store = getattr(store_response, "data", None) if store_response is not None else None

        links = (
            g.supabase.table("recipe_ingredients")
            .select("dish_id, quantity, notes")
            .eq("ingredient_id", ingredient_id)
            .execute()
            .data
            or []
        )
        dish_ids = list(dict.fromkeys(link["dish_id"] for link in links))
        dishes_by_id = {}
        if dish_ids:
            dishes_response = (
                g.supabase.table("dishes")
                .select("id, title, summary, default_servings, is_active")
                .in_("id", dish_ids)
                .execute()
            )
            dishes_by_id = {dish["id"]: dish for dish in (dishes_response.data or [])}
        menu_labels = _active_menu_labels_by_dish(g.supabase, dish_ids)
        related_dishes = []
        for link in links:
            dish = dishes_by_id.get(link["dish_id"])
            if dish:
                related_dishes.append({
                    **dish,
                    "quantity": link["quantity"],
                    "notes": link.get("notes"),
                    "active_menus": menu_labels.get(dish["id"], []),
                })
        related_dishes.sort(key=lambda dish: dish["title"].casefold())
    except Exception:
        current_app.logger.exception("No se pudo cargar la ficha del ingrediente %s", ingredient_id)
        raise

    return render_template(
        "ingredient_detail.html",
        active_section="ingredients",
        page_title=ingredient["name"],
        page_eyebrow="FICHA DE INGREDIENTE",
        ingredient=ingredient,
        store=store,
        related_dishes=related_dishes,
    )


@bp.get("/dishes")
@login_required
def dishes():
    if not g.household:
        return redirect(url_for("main.household_setup"))
    search_query = request.args.get("q", "").strip()
    try:
        rows = (
            g.supabase.table("dishes")
            .select("id, title, summary, default_servings, preparation_minutes, cooking_minutes, is_active, cover_image_path")
            .order("title")
            .execute()
            .data
            or []
        )
        if search_query:
            folded_query = search_query.casefold()
            rows = [dish for dish in rows if folded_query in f"{dish.get('title') or ''} {dish.get('summary') or ''}".casefold()]
        nutrition_entries = [
            {"dish_id": dish["id"], "servings": dish["default_servings"], "dish": dish}
            for dish in rows
        ]
        _attach_menu_nutrition(g.supabase, nutrition_entries)
        nutrition_by_dish = {entry["dish_id"]: entry.get("nutrition") for entry in nutrition_entries}
        menu_labels_by_dish = _active_menu_labels_by_dish(g.supabase, [dish["id"] for dish in rows])
        for dish in rows:
            dish["nutrition"] = nutrition_by_dish.get(dish["id"])
            dish["active_menus"] = menu_labels_by_dish.get(dish["id"], [])
    except Exception:
        current_app.logger.exception("No se pudo cargar el catálogo de platos")
        rows = []
        flash("No se pudo cargar el catálogo de platos.", "error")
    pagination = _paginate(rows, "dishes", request.args.get("page"))
    return render_template(
        "dishes.html",
        active_section="dishes",
        page_title="Platos",
        page_eyebrow="CATÁLOGO DEL HOGAR",
        dishes=pagination["items"],
        pagination=pagination,
        search_query=search_query,
    )


@bp.get("/dishes/<dish_id>")
@login_required
def dish_detail(dish_id):
    if not g.household:
        return redirect(url_for("main.household_setup"))
    try:
        dish_response = (
            g.supabase.table("dishes")
            .select("*")
            .eq("id", dish_id)
            .maybe_single()
            .execute()
        )
        dish = getattr(dish_response, "data", None) if dish_response is not None else None
        if not dish:
            abort(404)

        links = (
            g.supabase.table("recipe_ingredients")
            .select("ingredient_id, quantity, notes")
            .eq("dish_id", dish_id)
            .execute()
            .data
            or []
        )
        ingredient_ids = list(dict.fromkeys(link["ingredient_id"] for link in links))
        ingredient_map = {}
        if ingredient_ids:
            ingredient_response = (
                g.supabase.table("ingredients")
                .select("id, name, base_unit, calories_per_100g, protein_per_100g, fat_per_100g, carbohydrates_per_100g, preferred_supermarket_id, is_active")
                .in_("id", ingredient_ids)
                .execute()
            )
            ingredient_map = {ingredient["id"]: ingredient for ingredient in (ingredient_response.data or [])}
        store_ids = list(dict.fromkeys(
            ingredient["preferred_supermarket_id"]
            for ingredient in ingredient_map.values()
            if ingredient.get("preferred_supermarket_id")
        ))
        store_map = {}
        if store_ids:
            stores_response = g.supabase.table("supermarkets").select("id, name").in_("id", store_ids).execute()
            store_map = {store["id"]: store["name"] for store in (stores_response.data or [])}
        recipe_ingredients = []
        for link in links:
            ingredient = ingredient_map.get(link["ingredient_id"])
            if ingredient:
                recipe_ingredients.append({
                    **ingredient,
                    "quantity": link["quantity"],
                    "notes": link.get("notes"),
                    "supermarket_name": store_map.get(ingredient.get("preferred_supermarket_id"), "Sin asignar"),
                })
        nutrition_entry = {"dish_id": dish_id, "servings": dish["default_servings"], "dish": dish}
        _attach_menu_nutrition(g.supabase, [nutrition_entry])
        active_menus = _active_menu_labels_by_dish(g.supabase, [dish_id]).get(dish_id, [])
    except Exception:
        current_app.logger.exception("No se pudo cargar la ficha del plato %s", dish_id)
        raise

    return render_template(
        "dish_detail.html",
        active_section="dishes",
        page_title=dish["title"],
        page_eyebrow="FICHA DE PLATO",
        dish=dish,
        recipe_ingredients=recipe_ingredients,
        nutrition=nutrition_entry.get("nutrition"),
        active_menus=active_menus,
    )


@bp.get("/admin")
@login_required
@admin_required
def admin_panel():
    household_id = g.household["household_id"]
    try:
        supermarkets = g.supabase.table("supermarkets").select("id, name, is_active").order("name").execute().data or []
        ingredients = g.supabase.table("ingredients").select("*").order("name").execute().data or []
        dishes = g.supabase.table("dishes").select("id, title, summary, default_servings, preparation_minutes, cooking_minutes, cover_image_path, is_active").order("title").execute().data or []
        menus = (
            g.supabase.table("weekly_menus")
            .select("id, title, week_start_date, owner_user_id, status")
            .order("week_start_date", desc=True)
            .execute()
            .data
            or []
        )
        shopping_lists = g.supabase.table("shopping_lists").select("id, weekly_menu_id, owner_user_id, status").execute().data or []
        recipe_ingredients = (
            g.supabase.table("recipe_ingredients")
            .select("id, dish_id, ingredient_id, quantity, notes")
            .execute()
            .data
            or []
        )
        recipe_steps = (
            g.supabase.table("recipe_steps")
            .select("id, dish_id, position, title, duration_minutes")
            .order("dish_id")
            .order("position")
            .execute()
            .data
            or []
        )
        menu_entries = (
            g.supabase.table("menu_entries")
            .select("id, weekly_menu_id, dish_id, planned_for, meal_type, servings, position")
            .order("planned_for", desc=True)
            .execute()
            .data
            or []
        )
        shopping_items = (
            g.supabase.table("shopping_list_items")
            .select("id, shopping_list_id, name_snapshot, quantity, unit, supermarket_id, is_checked, is_custom")
            .order("name_snapshot")
            .execute()
            .data
            or []
        )
        members = (
            g.supabase.table("household_members")
            .select("user_id, role, created_at")
            .eq("household_id", household_id)
            .execute()
            .data
            or []
        )
        household_response = (
            g.supabase.table("households")
            .select("id, name")
            .eq("id", household_id)
            .maybe_single()
            .execute()
        )
        household_record = getattr(household_response, "data", None) if household_response is not None else None
    except Exception:
        current_app.logger.exception("No se pudieron cargar los datos del panel de administración")
        flash("No se pudieron cargar los datos del panel. Revisa Supabase y las políticas RLS.", "error")
        supermarkets, ingredients, dishes, menus, shopping_lists = [], [], [], [], []
        recipe_ingredients, recipe_steps, menu_entries, shopping_items, members = [], [], [], [], []
        household_record = None

    menu_map = {menu["id"]: menu for menu in menus}
    for shopping_list in shopping_lists:
        menu = menu_map.get(shopping_list["weekly_menu_id"])
        scope_label = f" · {shopping_list['owner_user_id']}" if shopping_list.get("owner_user_id") else " · Hogar"
        shopping_list["menu_title"] = (menu["title"] if menu else "Menú archivado") + scope_label

    dish_map = {dish["id"]: dish for dish in dishes}
    ingredient_map = {ingredient["id"]: ingredient for ingredient in ingredients}
    store_map = {store["id"]: store for store in supermarkets}
    records = []

    def add_record(kind, label, detail, resource=None, record_id=None, section=None):
        records.append({
            "kind": kind,
            "label": str(label or "(sin nombre)"),
            "detail": str(detail or ""),
            "resource": resource,
            "record_id": record_id,
            "section": section or resource,
        })

    if household_record:
        add_record("Hogar", household_record["name"], "Nombre del hogar", "households", household_record["id"])
    for store in supermarkets:
        add_record("Supermercado", store["name"], "Activo" if store["is_active"] else "Inactivo", "supermarkets", store["id"])
    for ingredient in ingredients:
        add_record(
            "Ingrediente",
            ingredient["name"],
            f"{ingredient['base_unit']} · {'Activo' if ingredient['is_active'] else 'Inactivo'}",
            "ingredients",
            ingredient["id"],
        )
    for dish in dishes:
        add_record(
            "Plato",
            dish["title"],
            f"{dish['default_servings']} raciones · {'Activo' if dish['is_active'] else 'Inactivo'}",
            "dishes",
            dish["id"],
        )
    for row in recipe_ingredients:
        dish = dish_map.get(row["dish_id"], {})
        ingredient = ingredient_map.get(row["ingredient_id"], {})
        unit = ingredient.get("base_unit", "")
        add_record(
            "Ingrediente de receta",
            f"{dish.get('title', 'Plato')} · {ingredient.get('name', 'Ingrediente')}",
            f"{row['quantity']} {unit}",
            "recipe-ingredients",
            row["id"],
        )
    for step in recipe_steps:
        dish = dish_map.get(step["dish_id"], {})
        add_record(
            "Paso de receta",
            f"{dish.get('title', 'Plato')} · {step.get('title') or 'Paso ' + str(step['position'])}",
            f"Paso {step['position']} · {step.get('duration_minutes') or 0} min",
            "recipe-steps",
            step["id"],
        )
    for menu in menus:
        owner_label = f" · propietario {menu['owner_user_id']}" if menu.get("owner_user_id") else " · compartido"
        add_record(
            "Menú semanal",
            menu["title"],
            f"{menu['week_start_date']} · {menu['status']}{owner_label}",
            "weekly-menus",
            menu["id"],
        )
    for entry in menu_entries:
        dish = dish_map.get(entry["dish_id"], {})
        menu = menu_map.get(entry["weekly_menu_id"], {})
        add_record(
            "Comida planificada",
            f"{dish.get('title', 'Plato')} · {MEAL_LABELS.get(entry['meal_type'], 'Comida')}",
            f"{entry['planned_for']} · {menu.get('title', 'Menú')} · {entry['servings']} raciones",
            "menu-entries",
            entry["id"],
        )
    for shopping_list in shopping_lists:
        add_record(
            "Lista de compra",
            shopping_list["menu_title"],
            shopping_list["status"],
            "shopping-lists",
            shopping_list["id"],
        )
    for item in shopping_items:
        store = store_map.get(item.get("supermarket_id"))
        store_name = store["name"] if store else "Sin supermercado"
        add_record(
            "Artículo de compra",
            item["name_snapshot"],
            f"{item.get('quantity') or ''} {item.get('unit') or ''} · {store_name}",
            section="shopping-items",
        )
    for member in members:
        add_record("Miembro", member["user_id"], member["role"], "members", member["user_id"])

    admin_section = request.args.get("section", "").strip()
    if admin_section not in {section["id"] for section in ADMIN_SECTION_META}:
        admin_section = ""
    section_meta = next((section for section in ADMIN_SECTION_META if section["id"] == admin_section), None)
    section_records = [record for record in records if record["section"] == admin_section] if admin_section else []
    search_query = request.args.get("q", "").strip()
    visible_records = section_records
    records_limited = False
    admin_sections = [
        {**section, "count": sum(1 for record in records if record["section"] == section["id"])}
        for section in ADMIN_SECTION_META
    ]

    selected_dish_id = request.args.get("dish_id", "").strip() if admin_section == "dishes" else ""
    selected_dish = dish_map.get(selected_dish_id)
    if not selected_dish:
        selected_dish_id = ""
    selected_dish_ingredients = []
    if selected_dish:
        selected_dish_ingredients = [
            {**row, **ingredient_map[row["ingredient_id"]]}
            for row in recipe_ingredients
            if row["dish_id"] == selected_dish_id and row["ingredient_id"] in ingredient_map
        ]
        selected_dish_ingredients.sort(key=lambda row: row["name"].casefold())
    selected_dish_ingredient_ids = [str(row["ingredient_id"]) for row in selected_dish_ingredients]

    selected_menu_id = request.args.get("menu_id", "").strip()
    selected_menu = next((menu for menu in menus if menu["id"] == selected_menu_id), None)
    if admin_section == "menu-entries" and not selected_menu and menus:
        selected_menu = menus[0]
        selected_menu_id = selected_menu["id"]
    selected_menu_week_end = ""
    if selected_menu:
        selected_menu_week_end = (date.fromisoformat(str(selected_menu["week_start_date"])[:10]) + timedelta(days=6)).isoformat()

    ingredients_by_dish = {}
    for row in recipe_ingredients:
        ingredient = ingredient_map.get(row["ingredient_id"])
        if ingredient:
            ingredients_by_dish.setdefault(row["dish_id"], []).append(ingredient["name"])
    for dish in dishes:
        ingredient_names = sorted(ingredients_by_dish.get(dish["id"], []), key=str.casefold)
        dish["ingredient_preview"] = ", ".join(ingredient_names[:4]) + ("…" if len(ingredient_names) > 4 else "")
        dish["ingredient_search_text"] = ", ".join(ingredient_names)
        dish["ingredient_count"] = len(ingredient_names)

    selected_menu_entries = []
    planner_days = []
    if selected_menu:
        selected_menu_entries = [
            {**entry, "dish_title": dish_map.get(entry["dish_id"], {}).get("title", "Plato")}
            for entry in menu_entries
            if entry["weekly_menu_id"] == selected_menu_id
        ]
        selected_menu_entries.sort(
            key=lambda entry: (str(entry["planned_for"])[:10], MEAL_ORDER.get(entry["meal_type"], 99), entry.get("position", 0))
        )
        week_start = date.fromisoformat(str(selected_menu["week_start_date"])[:10])
        weekday_labels = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
        weekday_short_labels = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
        for day_offset in range(7):
            calendar_date = week_start + timedelta(days=day_offset)
            calendar_key = calendar_date.isoformat()
            day_meals = []
            for meal in MEAL_TYPES:
                slot_entries = [
                    entry for entry in selected_menu_entries
                    if str(entry["planned_for"])[:10] == calendar_key and entry["meal_type"] == meal["id"]
                ]
                day_meals.append({
                    **meal,
                    "entries": slot_entries,
                    "next_position": max((entry.get("position", -1) for entry in slot_entries), default=-1) + 1,
                })
            planner_days.append({
                "date": calendar_key,
                "day_number": calendar_date.strftime("%d"),
                "weekday": weekday_labels[calendar_date.weekday()],
                "weekday_short": weekday_short_labels[calendar_date.weekday()],
                "meals": day_meals,
            })

    return render_template(
        "admin.html",
        active_section="admin",
        page_title="Administración",
        page_eyebrow="GESTIÓN DEL HOGAR",
        admin_section=admin_section,
        section_meta=section_meta,
        admin_sections=admin_sections,
        supermarkets=supermarkets,
        ingredients=ingredients,
        dishes=dishes,
        menus=menus,
        shopping_lists=shopping_lists,
        members=members,
        household_record=household_record,
        admin_records=visible_records,
        record_count=len(section_records),
        search_query=search_query,
        records_limited=records_limited,
        meal_labels=MEAL_LABELS,
        selected_menu=selected_menu,
        selected_menu_id=selected_menu_id,
        selected_menu_week_end=selected_menu_week_end,
        selected_menu_entries=selected_menu_entries,
        planner_days=planner_days,
        planned_dish_id=request.args.get("dish", ""),
        selected_dish=selected_dish,
        selected_dish_id=selected_dish_id,
        selected_dish_ingredients=selected_dish_ingredients,
        selected_dish_ingredient_ids=selected_dish_ingredient_ids,
    )


@bp.post("/admin/<resource>")
@login_required
@admin_required
def admin_create(resource):
    allowed_resources = {
        "supermarkets", "ingredients", "dishes", "recipe-ingredients", "recipe-steps",
        "weekly-menus", "menu-entries", "shopping-items", "members",
    }
    if resource not in allowed_resources:
        abort(404)

    household_id = g.household["household_id"]
    payload = {"household_id": household_id}
    table_name = None

    try:
        if resource == "supermarkets":
            table_name = "supermarkets"
            payload.update({
                "name": _form_text("name", "nombre", required=True, max_length=80),
                "website_url": _form_text("website_url", "sitio web", max_length=500),
                "logo_path": _form_image_path("logo_path", "supermarkets"),
                "is_active": "is_active" in request.form,
            })
            if payload["website_url"]:
                parsed_url = urlparse(payload["website_url"])
                if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                    raise ValueError("El sitio web debe empezar por http:// o https://.")

        elif resource == "ingredients":
            table_name = "ingredients"
            payload.update({
                "name": _form_text("name", "nombre", required=True, max_length=120),
                "category": _form_text("category", "categoría", max_length=80),
                "notes": _form_text("notes", "notas", max_length=1000),
                "base_unit": _form_choice("base_unit", "unidad base", {"g", "ml", "ud"}),
                "calories_per_100g": _form_decimal("calories_per_100g", "calorías", minimum=Decimal("0")),
                "protein_per_100g": _form_decimal("protein_per_100g", "proteínas", minimum=Decimal("0")),
                "fat_per_100g": _form_decimal("fat_per_100g", "grasas", minimum=Decimal("0")),
                "carbohydrates_per_100g": _form_decimal("carbohydrates_per_100g", "carbohidratos", minimum=Decimal("0")),
                "weight_per_unit_g": _form_decimal("weight_per_unit_g", "peso por unidad (g)", minimum=Decimal("0.001")),
                "rating": _form_decimal("rating", "valoración", minimum=Decimal("0"), maximum=Decimal("10")),
                "price": _form_decimal("price", "precio", minimum=Decimal("0")),
                "package_quantity": _form_decimal("package_quantity", "cantidad del paquete", required=True, minimum=Decimal("0.001")),
                "package_unit": _form_choice("package_unit", "unidad del paquete", {"g", "kg", "ml", "l", "ud", "pack"}),
                "preferred_supermarket_id": _form_text("preferred_supermarket_id", "supermercado"),
                "image_path": _form_image_path("image_path", "ingredients"),
                "is_active": "is_active" in request.form,
            })

        elif resource == "dishes":
            table_name = "dishes"
            payload.update({
                "title": _form_text("title", "título", required=True, max_length=140),
                "summary": _form_text("summary", "descripción", max_length=2000),
                "default_servings": _form_decimal("default_servings", "raciones de referencia", required=True, minimum=Decimal("0.01")),
                "preparation_minutes": _form_integer("preparation_minutes", "minutos de preparación", minimum=0),
                "cooking_minutes": _form_integer("cooking_minutes", "minutos de cocción", minimum=0),
                "cover_image_path": _form_image_path("cover_image_path", "dishes"),
                "is_active": "is_active" in request.form,
            })

        elif resource == "recipe-ingredients":
            table_name = "recipe_ingredients"
            payload.update({
                "dish_id": _form_text("dish_id", "plato", required=True),
                "ingredient_id": _form_text("ingredient_id", "ingrediente", required=True),
                "quantity": _form_decimal("quantity", "cantidad", required=True, minimum=Decimal("0.001")),
                "notes": _form_text("notes", "notas", max_length=500),
            })

        elif resource == "recipe-steps":
            table_name = "recipe_steps"
            payload.update({
                "dish_id": _form_text("dish_id", "plato", required=True),
                "position": _form_integer("position", "número de paso", required=True, minimum=1),
                "title": _form_text("title", "título del paso", max_length=140),
                "instructions": _form_text("instructions", "instrucciones", required=True, max_length=5000),
                "duration_minutes": _form_integer("duration_minutes", "duración", minimum=0),
                "image_path": _form_image_path("image_path", "steps"),
            })

        elif resource == "weekly-menus":
            table_name = "weekly_menus"
            week_start = _form_text("week_start_date", "lunes de inicio", required=True)
            try:
                parsed_week_start = date.fromisoformat(week_start)
            except ValueError as error:
                raise ValueError("Indica una fecha válida para el inicio de la semana.") from error
            if parsed_week_start.weekday() != 0:
                raise ValueError("La fecha de inicio del menú debe ser lunes.")
            payload.update({
                "title": _form_text("title", "título", required=True, max_length=100),
                "week_start_date": week_start,
                "owner_user_id": _form_household_owner(),
                "status": _form_choice("status", "estado", {"planning", "active", "archived"}, default="planning"),
            })

        elif resource == "menu-entries":
            table_name = "menu_entries"
            weekly_menu_id = _form_text("weekly_menu_id", "menú semanal", required=True)
            dish_id = _form_text("dish_id", "plato", required=True)
            planned_for = _form_text("planned_for", "fecha", required=True)
            try:
                parsed_date = date.fromisoformat(planned_for)
            except ValueError as error:
                raise ValueError("Indica una fecha válida para la comida.") from error
            menu_response = (
                g.supabase.table("weekly_menus")
                .select("week_start_date")
                .eq("id", weekly_menu_id)
                .maybe_single()
                .execute()
            )
            menu_data = getattr(menu_response, "data", None) if menu_response is not None else None
            if not menu_data:
                raise ValueError("No se encontró ese menú en el hogar.")
            week_start = date.fromisoformat(str(menu_data["week_start_date"])[:10])
            if not week_start <= parsed_date < week_start + timedelta(days=7):
                raise ValueError("La fecha de la comida debe estar dentro de la semana seleccionada.")
            payload.update({
                "weekly_menu_id": weekly_menu_id,
                "dish_id": dish_id,
                "planned_for": planned_for,
                "meal_type": _form_choice("meal_type", "momento de comida", {meal["id"] for meal in MEAL_TYPES}),
                "servings": _form_decimal("servings", "raciones", required=True, minimum=Decimal("0.01")),
                "position": _form_integer("position", "orden", minimum=0) or 0,
                "notes": _form_text("notes", "notas", max_length=1000),
            })

        elif resource == "shopping-items":
            table_name = "shopping_list_items"
            shopping_list_id = _form_text("shopping_list_id", "lista de la compra", required=True)
            quantity = _form_decimal("quantity", "cantidad", minimum=Decimal("0.001"))
            unit = _form_choice("unit", "unidad", {"g", "ml", "ud"}, required=False)
            if quantity is not None and not unit:
                raise ValueError("Selecciona la unidad para la cantidad del artículo.")
            payload.update({
                "shopping_list_id": shopping_list_id,
                "name_snapshot": _form_text("name_snapshot", "artículo", required=True, max_length=140),
                "quantity": quantity,
                "unit": unit,
                "supermarket_id": _form_text("supermarket_id", "supermercado"),
                "is_custom": True,
            })

        elif resource == "members":
            table_name = "household_members"
            member_id = _form_text("user_id", "UUID de usuario", required=True)
            try:
                payload["user_id"] = str(UUID(member_id))
            except ValueError as error:
                raise ValueError("El UUID de usuario no tiene un formato válido.") from error
            payload["role"] = "member"

        else:
            abort(404)

        g.supabase.table(table_name).insert(payload).execute()
        flash("Registro creado correctamente.", "success")
    except ValueError as error:
        flash(str(error), "error")
    except HTTPException:
        raise
    except Exception:
        current_app.logger.exception("El administrador no pudo crear el registro %s", resource)
        flash("No se pudo crear el registro. Comprueba los campos y las políticas RLS.", "error")

    search_value = payload.get("name") or payload.get("title") or payload.get("user_id") or ""
    redirect_values = {"section": resource, "q": search_value}
    if resource == "menu-entries" and payload.get("weekly_menu_id"):
        redirect_values["menu_id"] = payload["weekly_menu_id"]
    return redirect(url_for("main.admin_panel", **redirect_values))


@bp.post("/admin/dishes/save")
@login_required
@admin_required
def admin_dish_save():
    household_id = g.household["household_id"]
    dish_id = _form_text("dish_id", "plato")
    editor_dish_id = dish_id or ""
    try:
        dish_payload = {
            "title": _form_text("title", "título", required=True, max_length=140),
            "summary": _form_text("summary", "descripción", max_length=2000),
            "default_servings": _form_decimal("default_servings", "raciones de referencia", required=True, minimum=Decimal("0.01")),
            "preparation_minutes": _form_integer("preparation_minutes", "minutos de preparación", minimum=0),
            "cooking_minutes": _form_integer("cooking_minutes", "minutos de cocción", minimum=0),
            "cover_image_path": _form_image_path("cover_image_path", "dishes"),
            "is_active": "is_active" in request.form,
        }

        ingredient_quantities = {}
        for raw_ingredient_id in request.form.getlist("recipe_ingredient_id"):
            try:
                ingredient_id = str(UUID(raw_ingredient_id))
            except ValueError as error:
                raise ValueError("Uno de los ingredientes seleccionados no tiene un identificador válido.") from error
            if ingredient_id in ingredient_quantities:
                raise ValueError("El mismo ingrediente no puede aparecer más de una vez en el plato.")
            ingredient_quantities[ingredient_id] = _form_decimal(
                f"quantity_{ingredient_id}", "cantidad del ingrediente", required=True, minimum=Decimal("0.001")
            )

        if ingredient_quantities:
            available_ingredients = (
                g.supabase.table("ingredients")
                .select("id")
                .eq("household_id", household_id)
                .execute()
                .data
                or []
            )
            available_ids = {str(ingredient["id"]) for ingredient in available_ingredients}
            if not set(ingredient_quantities).issubset(available_ids):
                raise ValueError("Uno de los ingredientes no está disponible en este hogar.")

        if dish_id:
            dish_response = (
                g.supabase.table("dishes")
                .select("id")
                .eq("id", dish_id)
                .eq("household_id", household_id)
                .maybe_single()
                .execute()
            )
            if not getattr(dish_response, "data", None):
                abort(404)
            updated = (
                g.supabase.table("dishes")
                .update(dish_payload)
                .eq("id", dish_id)
                .eq("household_id", household_id)
                .select("id")
                .execute()
            )
            if not updated.data:
                abort(404)
        else:
            created = (
                g.supabase.table("dishes")
                .insert({"household_id": household_id, **dish_payload})
                .select("id")
                .execute()
            )
            created_record = created.data[0] if isinstance(created.data, list) and created.data else created.data
            dish_id = created_record.get("id") if isinstance(created_record, dict) else None
            if not dish_id:
                raise ValueError("No se pudo obtener el identificador del plato creado.")
            editor_dish_id = dish_id

        existing_links = (
            g.supabase.table("recipe_ingredients")
            .select("id, ingredient_id, quantity")
            .eq("dish_id", dish_id)
            .eq("household_id", household_id)
            .execute()
            .data
            or []
        )
        existing_by_ingredient = {str(link["ingredient_id"]): link for link in existing_links}

        for ingredient_id, link in existing_by_ingredient.items():
            if ingredient_id not in ingredient_quantities:
                g.supabase.table("recipe_ingredients").delete().eq("id", link["id"]).eq("household_id", household_id).execute()
            elif Decimal(str(link["quantity"])) != Decimal(str(ingredient_quantities[ingredient_id])):
                g.supabase.table("recipe_ingredients").update({
                    "quantity": ingredient_quantities[ingredient_id],
                }).eq("id", link["id"]).eq("household_id", household_id).execute()

        new_links = [
            {
                "household_id": household_id,
                "dish_id": dish_id,
                "ingredient_id": ingredient_id,
                "quantity": quantity,
            }
            for ingredient_id, quantity in ingredient_quantities.items()
            if ingredient_id not in existing_by_ingredient
        ]
        if new_links:
            g.supabase.table("recipe_ingredients").insert(new_links).execute()

        flash("Plato e ingredientes guardados correctamente.", "success")
    except ValueError as error:
        flash(str(error), "error")
    except HTTPException:
        raise
    except Exception:
        current_app.logger.exception("No se pudo guardar el plato y sus ingredientes")
        flash("No se pudo guardar el plato. Revisa los datos y las políticas RLS.", "error")

    return redirect(url_for("main.admin_panel", section="dishes", dish_id=editor_dish_id))


@bp.post("/admin/ingredients/quick-create")
@login_required
@admin_required
def admin_quick_ingredient():
    household_id = g.household["household_id"]
    try:
        mode = _form_choice("mode", "acción", {"create", "update", "copy"})
        record = None
        record_id = None
        if mode != "create":
            try:
                record_id = str(UUID(_form_text("ingredient_id", "ingrediente", required=True)))
            except ValueError as error:
                raise ValueError("El ingrediente seleccionado no tiene un identificador válido.") from error
            record_response = (
                g.supabase.table("ingredients")
                .select("*")
                .eq("id", record_id)
                .eq("household_id", household_id)
                .maybe_single()
                .execute()
            )
            record = getattr(record_response, "data", None) if record_response is not None else None
            if not record:
                abort(404)

        ingredient_payload = _ingredient_editor_payload(record, preserve_active=True)
        existing = (
            g.supabase.table("ingredients")
            .select("id, name")
            .eq("household_id", household_id)
            .eq("name", ingredient_payload["name"])
            .execute()
            .data
            or []
        )
        if any(str(item["id"]) != record_id for item in existing):
            return jsonify({"error": "Ya existe un ingrediente con ese nombre en este hogar."}), 409
        if mode == "update":
            saved = (
                g.supabase.table("ingredients")
                .update(ingredient_payload)
                .eq("id", record_id)
                .eq("household_id", household_id)
                .select("*")
                .execute()
            )
            saved_data = saved.data[0] if isinstance(saved.data, list) and saved.data else saved.data
            ingredient = {**record, **ingredient_payload, **(saved_data or {}), "id": record_id}
        else:
            saved = (
                g.supabase.table("ingredients")
                .insert({"household_id": household_id, **ingredient_payload})
                .select("*")
                .execute()
            )
            ingredient = saved.data[0] if isinstance(saved.data, list) and saved.data else saved.data
        if not isinstance(ingredient, dict) or not ingredient.get("id"):
            raise ValueError("No se pudo guardar el ingrediente.")
        return jsonify({"ingredient": ingredient, "mode": mode}), (200 if mode == "update" else 201)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except HTTPException:
        raise
    except Exception:
        current_app.logger.exception("No se pudo guardar el ingrediente desde el editor de platos")
        return jsonify({"error": "No se pudo guardar el ingrediente. Comprueba los datos y las políticas RLS."}), 400


@bp.post("/admin/<resource>/<record_id>/delete")
@login_required
@admin_required
def admin_delete(resource, record_id):
    if resource not in {"menu-entries", "dishes"}:
        abort(404)

    household_id = g.household["household_id"]
    return_menu_id = request.form.get("menu_id", "").strip()
    try:
        if resource == "menu-entries":
            entry_response = (
                g.supabase.table("menu_entries")
                .select("id, weekly_menu_id")
                .eq("id", record_id)
                .eq("household_id", household_id)
                .maybe_single()
                .execute()
            )
            entry = getattr(entry_response, "data", None) if entry_response is not None else None
            if not entry:
                abort(404)
            return_menu_id = entry["weekly_menu_id"]
            g.supabase.table("menu_entries").delete().eq("id", record_id).eq("household_id", household_id).execute()
            flash("Comida eliminada del menú.", "success")
        else:
            planned_entries = (
                g.supabase.table("menu_entries")
                .select("id")
                .eq("dish_id", record_id)
                .eq("household_id", household_id)
                .execute()
                .data
                or []
            )
            if planned_entries:
                raise ValueError("No se puede eliminar este plato porque está incluido en uno o más menús.")
            delete_response = (
                g.supabase.table("dishes")
                .delete()
                .eq("id", record_id)
                .eq("household_id", household_id)
                .select("id")
                .execute()
            )
            if not delete_response.data:
                abort(404)
            flash("Plato eliminado correctamente.", "success")
    except ValueError as error:
        flash(str(error), "error")
    except HTTPException:
        raise
    except Exception:
        current_app.logger.exception("No se pudo eliminar %s %s", resource, record_id)
        flash("No se pudo eliminar el registro. Comprueba sus relaciones y las políticas RLS.", "error")

    return redirect(url_for("main.admin_panel", section="menu-entries", menu_id=return_menu_id))


def _ingredient_editor_payload(record=None, *, preserve_active=False):
    new_base_unit = _form_choice("base_unit", "unidad base", {"g", "ml", "ud"})
    if record and new_base_unit != record["base_unit"]:
        recipe_links = (
            g.supabase.table("recipe_ingredients")
            .select("id")
            .eq("ingredient_id", record["id"])
            .execute()
            .data
            or []
        )
        if recipe_links:
            raise ValueError("No cambies la unidad base mientras el ingrediente esté en recetas; primero actualiza esas cantidades.")
    is_active = record["is_active"] if record and preserve_active else ("is_active" in request.form if record else True)
    return {
        "name": _form_text("name", "nombre", required=True, max_length=120),
        "category": _form_text("category", "categoría", max_length=80),
        "notes": _form_text("notes", "notas", max_length=1000),
        "base_unit": new_base_unit,
        "calories_per_100g": _form_decimal("calories_per_100g", "calorías", minimum=Decimal("0")),
        "protein_per_100g": _form_decimal("protein_per_100g", "proteínas", minimum=Decimal("0")),
        "fat_per_100g": _form_decimal("fat_per_100g", "grasas", minimum=Decimal("0")),
        "carbohydrates_per_100g": _form_decimal("carbohydrates_per_100g", "carbohidratos", minimum=Decimal("0")),
        "weight_per_unit_g": _form_decimal("weight_per_unit_g", "peso por unidad (g)", minimum=Decimal("0.001")),
        "rating": _form_decimal("rating", "valoración", minimum=Decimal("0"), maximum=Decimal("10")),
        "price": _form_decimal("price", "precio", minimum=Decimal("0")),
        "package_quantity": _form_decimal("package_quantity", "cantidad del paquete", required=True, minimum=Decimal("0.001")),
        "package_unit": _form_choice("package_unit", "unidad del paquete", {"g", "kg", "ml", "l", "ud", "pack"}),
        "preferred_supermarket_id": _form_text("preferred_supermarket_id", "supermercado"),
        "image_path": _form_image_path("image_path", "ingredients"),
        "is_active": is_active,
    }


def _admin_edit_payload(resource, record, *, allow_week_move=False, preserve_active=False):
    if resource == "households":
        return {"name": _form_text("name", "nombre del hogar", required=True, max_length=100)}

    if resource == "supermarkets":
        website_url = _form_text("website_url", "sitio web", max_length=500)
        if website_url:
            parsed_url = urlparse(website_url)
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                raise ValueError("El sitio web debe empezar por http:// o https://.")
        return {
            "name": _form_text("name", "nombre", required=True, max_length=80),
            "website_url": website_url,
            "logo_path": _form_image_path("logo_path", "supermarkets"),
            "is_active": "is_active" in request.form,
        }

    if resource == "ingredients":
        return _ingredient_editor_payload(record, preserve_active=preserve_active)

    if resource == "dishes":
        return {
            "title": _form_text("title", "título", required=True, max_length=140),
            "summary": _form_text("summary", "descripción", max_length=2000),
            "default_servings": _form_decimal("default_servings", "raciones de referencia", required=True, minimum=Decimal("0.01")),
            "preparation_minutes": _form_integer("preparation_minutes", "minutos de preparación", minimum=0),
            "cooking_minutes": _form_integer("cooking_minutes", "minutos de cocción", minimum=0),
            "cover_image_path": _form_image_path("cover_image_path", "dishes"),
            "is_active": "is_active" in request.form,
        }

    if resource == "recipe-ingredients":
        return {
            "dish_id": _form_text("dish_id", "plato", required=True),
            "ingredient_id": _form_text("ingredient_id", "ingrediente", required=True),
            "quantity": _form_decimal("quantity", "cantidad", required=True, minimum=Decimal("0.001")),
            "notes": _form_text("notes", "notas", max_length=500),
        }

    if resource == "recipe-steps":
        return {
            "dish_id": _form_text("dish_id", "plato", required=True),
            "position": _form_integer("position", "número de paso", required=True, minimum=1),
            "title": _form_text("title", "título del paso", max_length=140),
            "instructions": _form_text("instructions", "instrucciones", required=True, max_length=5000),
            "duration_minutes": _form_integer("duration_minutes", "duración", minimum=0),
            "image_path": _form_image_path("image_path", "steps"),
        }

    if resource == "weekly-menus":
        week_start = _form_text("week_start_date", "lunes de inicio", required=True)
        try:
            parsed_week_start = date.fromisoformat(week_start)
        except ValueError as error:
            raise ValueError("Indica una fecha válida para el inicio de la semana.") from error
        if parsed_week_start.weekday() != 0:
            raise ValueError("La fecha de inicio del menú debe ser lunes.")
        if not allow_week_move and str(record["week_start_date"])[:10] != week_start:
            entries = (
                g.supabase.table("menu_entries")
                .select("planned_for")
                .eq("weekly_menu_id", record["id"])
                .execute()
                .data
                or []
            )
            if any(
                not parsed_week_start <= date.fromisoformat(str(entry["planned_for"])[:10]) < parsed_week_start + timedelta(days=7)
                for entry in entries
            ):
                raise ValueError("No muevas la semana: algunas comidas quedarían fuera de sus fechas. Cambia primero las comidas planificadas.")
        return {
            "title": _form_text("title", "título", required=True, max_length=100),
            "week_start_date": week_start,
            "owner_user_id": _form_household_owner(),
            "status": _form_choice("status", "estado", {"planning", "active", "archived"}),
        }

    if resource == "menu-entries":
        weekly_menu_id = _form_text("weekly_menu_id", "menú semanal", required=True)
        planned_for = _form_text("planned_for", "fecha", required=True)
        try:
            planned_date = date.fromisoformat(planned_for)
        except ValueError as error:
            raise ValueError("Indica una fecha válida para la comida.") from error
        menu_response = (
            g.supabase.table("weekly_menus")
            .select("week_start_date")
            .eq("id", weekly_menu_id)
            .maybe_single()
            .execute()
        )
        menu_data = getattr(menu_response, "data", None) if menu_response is not None else None
        if not menu_data:
            raise ValueError("No se encontró ese menú en el hogar.")
        week_start = date.fromisoformat(str(menu_data["week_start_date"])[:10])
        if not week_start <= planned_date < week_start + timedelta(days=7):
            raise ValueError("La fecha de la comida debe estar dentro de la semana seleccionada.")
        return {
            "weekly_menu_id": weekly_menu_id,
            "dish_id": _form_text("dish_id", "plato", required=True),
            "planned_for": planned_for,
            "meal_type": _form_choice("meal_type", "momento de comida", {meal["id"] for meal in MEAL_TYPES}),
            "servings": _form_decimal("servings", "raciones", required=True, minimum=Decimal("0.01")),
            "position": _form_integer("position", "orden", minimum=0) or 0,
            "notes": _form_text("notes", "notas", max_length=1000),
        }

    if resource == "shopping-lists":
        return {"status": _form_choice("status", "estado", {"open", "completed"})}

    if resource == "members":
        new_role = _form_choice("role", "rol", {"admin", "member"})
        if record.get("role") == "admin" and new_role != "admin":
            admins = (
                g.supabase.table("household_members")
                .select("user_id")
                .eq("household_id", g.household["household_id"])
                .eq("role", "admin")
                .execute()
                .data
                or []
            )
            if len(admins) <= 1:
                raise ValueError("El hogar debe conservar al menos un administrador.")
        return {"role": new_role}

    raise ValueError("Este tipo de registro no se puede editar desde el panel.")


def _create_admin_duplicate(resource, table_name, key_column, record_id, record, payload):
    household_id = g.household["household_id"]
    if resource == "supermarkets" and payload["name"] == record["name"]:
        raise ValueError("Cambia el nombre del supermercado para crear una copia.")
    if resource == "ingredients" and payload["name"] == record["name"]:
        raise ValueError("Cambia el nombre del ingrediente para crear una copia.")
    if resource == "dishes" and payload["title"] == record["title"]:
        raise ValueError("Cambia el título del plato para crear una copia.")
    if resource == "weekly-menus":
        if payload["week_start_date"] == str(record["week_start_date"])[:10]:
            raise ValueError("Elige otro lunes para crear una copia del menú.")
        if record["status"] == "active" and payload["status"] == "active":
            payload["status"] = "planning"
    if resource == "recipe-ingredients" and (
        payload["dish_id"] == record["dish_id"] and payload["ingredient_id"] == record["ingredient_id"]
    ):
        raise ValueError("Para duplicar esta relación, selecciona otro plato o ingrediente.")
    if resource == "recipe-steps" and payload["dish_id"] == record["dish_id"] and payload["position"] == record["position"]:
        raise ValueError("Para duplicar este paso, cambia el plato o su número de posición.")
    if resource == "menu-entries" and all(
        payload[key] == record[key]
        for key in ("weekly_menu_id", "dish_id", "planned_for", "meal_type", "position")
    ):
        raise ValueError("Para duplicar esta comida, cambia su fecha, plato, tipo u orden.")

    insert_payload = {"household_id": household_id, **payload}
    response = (
        g.supabase.table(table_name)
        .insert(insert_payload)
        .select(key_column)
        .execute()
    )
    created_rows = response.data or []
    created_record = created_rows[0] if isinstance(created_rows, list) and created_rows else created_rows
    new_id = created_record.get(key_column) if isinstance(created_record, dict) else None
    if not new_id:
        raise ValueError("DailyMealsApp no recibió el identificador de la copia creada.")

    if resource == "dishes":
        try:
            recipe_ingredients = (
                g.supabase.table("recipe_ingredients")
                .select("ingredient_id, quantity, notes")
                .eq("dish_id", record_id)
                .execute()
                .data
                or []
            )
            if recipe_ingredients:
                g.supabase.table("recipe_ingredients").insert([
                    {"household_id": household_id, "dish_id": new_id, **ingredient}
                    for ingredient in recipe_ingredients
                ]).execute()

            recipe_steps = (
                g.supabase.table("recipe_steps")
                .select("position, title, instructions, duration_minutes, image_path")
                .eq("dish_id", record_id)
                .execute()
                .data
                or []
            )
            if recipe_steps:
                g.supabase.table("recipe_steps").insert([
                    {"household_id": household_id, "dish_id": new_id, **step}
                    for step in recipe_steps
                ]).execute()
        except Exception as error:
            _delete_partial_duplicate(table_name, key_column, new_id, household_id)
            raise ValueError("No se pudo copiar toda la receta; se ha intentado revertir el plato duplicado.") from error

    if resource == "weekly-menus":
        try:
            original_week = date.fromisoformat(str(record["week_start_date"])[:10])
            copied_week = date.fromisoformat(str(payload["week_start_date"])[:10])
            shift_days = (copied_week - original_week).days
            entries = (
                g.supabase.table("menu_entries")
                .select("dish_id, planned_for, meal_type, servings, position, notes")
                .eq("weekly_menu_id", record_id)
                .execute()
                .data
                or []
            )
            if entries:
                copied_entries = []
                for entry in entries:
                    copied_entry = {
                        "household_id": household_id,
                        "weekly_menu_id": new_id,
                        **entry,
                        "planned_for": (date.fromisoformat(str(entry["planned_for"])[:10]) + timedelta(days=shift_days)).isoformat(),
                    }
                    copied_entries.append(copied_entry)
                g.supabase.table("menu_entries").insert(copied_entries).execute()
        except Exception as error:
            _delete_partial_duplicate(table_name, key_column, new_id, household_id)
            raise ValueError("No se pudo copiar todas las comidas; se ha intentado revertir el menú duplicado.") from error

    return new_id


def _delete_partial_duplicate(table_name, key_column, new_id, household_id):
    try:
        g.supabase.table(table_name).delete().eq(key_column, new_id).eq("household_id", household_id).execute()
    except Exception:
        current_app.logger.exception("No se pudo limpiar una copia parcial de %s", table_name)


@bp.route("/admin/<resource>/<record_id>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def admin_edit(resource, record_id):
    if resource not in ADMIN_EDIT_TABLES:
        abort(404)

    table_name, key_column = ADMIN_EDIT_TABLES[resource]
    household_id = g.household["household_id"]
    record_query = g.supabase.table(table_name).select("*").eq(key_column, record_id)
    if table_name != "households":
        record_query = record_query.eq("household_id", household_id)
    record_response = record_query.maybe_single().execute()
    record = getattr(record_response, "data", None) if record_response is not None else None
    if not record:
        abort(404)

    try:
        if resource == "households":
            invite_response = (
                g.supabase.table("household_invites")
                .select("join_code")
                .eq("household_id", household_id)
                .maybe_single()
                .execute()
            )
            invite = getattr(invite_response, "data", None) if invite_response is not None else None
            record["join_code"] = invite.get("join_code") if invite else "No disponible"
        supermarkets = g.supabase.table("supermarkets").select("id, name").order("name").execute().data or []
        ingredients = g.supabase.table("ingredients").select("id, name, base_unit").order("name").execute().data or []
        dishes = g.supabase.table("dishes").select("id, title").order("title").execute().data or []
        menus = g.supabase.table("weekly_menus").select("id, title, week_start_date, owner_user_id, status").order("week_start_date", desc=True).execute().data or []
        shopping_lists = g.supabase.table("shopping_lists").select("id, weekly_menu_id, owner_user_id, status").execute().data or []
        members = (
            g.supabase.table("household_members")
            .select("user_id, role")
            .eq("household_id", household_id)
            .execute()
            .data
            or []
        )
    except Exception:
        current_app.logger.exception("No se pudieron cargar las opciones del formulario de edición")
        flash("No se pudieron cargar las opciones relacionadas del formulario.", "error")
        return redirect(url_for("main.admin_panel", section=resource))

    menu_map = {menu["id"]: menu for menu in menus}
    for shopping_list in shopping_lists:
        menu = menu_map.get(shopping_list["weekly_menu_id"])
        scope_label = f" · {shopping_list['owner_user_id']}" if shopping_list.get("owner_user_id") else " · Hogar"
        shopping_list["menu_title"] = (menu["title"] if menu else "Menú archivado") + scope_label

    if request.method == "POST":
        try:
            mode = request.form.get("mode", "update")
            if mode not in {"update", "duplicate"}:
                raise ValueError("Acción de administración no válida.")
            if mode == "duplicate":
                if resource not in DUPLICABLE_ADMIN_RESOURCES:
                    raise ValueError("Este tipo de registro no se puede duplicar.")
                payload = _admin_edit_payload(
                    resource,
                    record,
                    allow_week_move=True,
                    preserve_active=resource == "ingredients" and request.args.get("return_section") == "dishes",
                )
                new_id = _create_admin_duplicate(resource, table_name, key_column, record_id, record, payload)
            else:
                payload = _admin_edit_payload(
                    resource,
                    record,
                    preserve_active=resource == "ingredients" and request.args.get("return_section") == "dishes",
                )
                update_query = g.supabase.table(table_name).update(payload).eq(key_column, record_id)
                if table_name != "households":
                    update_query = update_query.eq("household_id", household_id)
                result = update_query.select(key_column).execute()
        except ValueError as error:
            flash(str(error), "error")
        except Exception:
            current_app.logger.exception("No se pudo actualizar %s", resource)
            flash("No se pudieron guardar los cambios. Revisa las relaciones y las políticas RLS.", "error")
        else:
            if mode == "duplicate":
                flash("Copia creada. Revisa sus relaciones y termina de ajustarla.", "success")
                return redirect(url_for(
                    "main.admin_edit",
                    resource=resource,
                    record_id=new_id,
                    return_section=request.args.get("return_section") or resource,
                    return_q=payload.get("name") or payload.get("title") or "",
                    **({"return_menu_id": request.args["return_menu_id"]} if request.args.get("return_menu_id") else {}),
                    **({"return_dish_id": request.args["return_dish_id"]} if request.args.get("return_dish_id") else {}),
                ))
            if not result.data:
                abort(404)
            flash("Cambios guardados correctamente.", "success")
            if resource == "members" and record_id == session["user"]["id"] and payload["role"] != "admin":
                return redirect(url_for("main.menu"))
            return_section = request.args.get("return_section") or resource
            search_value = payload.get("name") or payload.get("title") or request.args.get("return_q", "")
            redirect_values = {"section": return_section, "q": search_value}
            if return_section == "menu-entries":
                redirect_values["menu_id"] = request.args.get("return_menu_id", "")
            if return_section == "dishes":
                redirect_values["dish_id"] = request.args.get("return_dish_id", "")
            return redirect(url_for("main.admin_panel", **redirect_values))

    titles = {
        "households": "Editar hogar",
        "supermarkets": "Editar supermercado",
        "ingredients": "Editar ingrediente",
        "dishes": "Editar plato",
        "recipe-ingredients": "Editar ingrediente de receta",
        "recipe-steps": "Editar paso de receta",
        "weekly-menus": "Editar menú semanal",
        "menu-entries": "Editar comida planificada",
        "shopping-lists": "Editar lista de compra",
        "members": "Editar miembro",
    }
    return render_template(
        "admin_edit.html",
        active_section="admin",
        page_title=titles[resource],
        page_eyebrow="ADMINISTRACIÓN",
        resource=resource,
        record=record,
        can_duplicate=resource in DUPLICABLE_ADMIN_RESOURCES,
        supermarkets=supermarkets,
        ingredients=ingredients,
        dishes=dishes,
        menus=menus,
        shopping_lists=shopping_lists,
        members=members,
        return_section=request.args.get("return_section") or resource,
        return_q=request.args.get("return_q", ""),
        return_menu_id=request.args.get("return_menu_id", ""),
        return_dish_id=request.args.get("return_dish_id", ""),
        copy_mode=request.args.get("copy") == "1",
    )


@bp.get("/kitchen")
@login_required
def kitchen():
    if not g.household:
        return redirect(url_for("main.household_setup"))
    menu_data, entries = _current_menu_or_flash()
    unique_dishes = list({entry["dish"]["id"]: entry["dish"] for entry in reversed(entries)}.values())
    unique_dishes.sort(key=lambda dish: dish["title"].casefold())
    search_query = request.args.get("q", "").strip()
    if search_query:
        folded_query = search_query.casefold()
        unique_dishes = [dish for dish in unique_dishes if folded_query in dish["title"].casefold()]
    focus_dish_id = request.args.get("dish", "")
    dish_index = next((index for index, dish in enumerate(unique_dishes) if dish["id"] == focus_dish_id), None)
    requested_page = request.args.get("page")
    if dish_index is not None:
        requested_page = dish_index // PAGE_SIZES["kitchen"] + 1
    elif focus_dish_id:
        flash("Ese plato no está en los resultados de búsqueda del menú activo.", "warning")
        focus_dish_id = ""
    pagination = _paginate(unique_dishes, "kitchen", requested_page)
    return render_template(
        "kitchen.html",
        active_section="kitchen",
        page_title="Preparación de platos (Cocinar)",
        page_eyebrow="MANOS A LA OBRA",
        menu_data=menu_data,
        dishes=pagination["items"],
        pagination=pagination,
        focus_dish_id=focus_dish_id,
        search_query=search_query,
    )


@bp.get("/kitchen/recipes/<dish_id>")
@login_required
def recipe_fragment(dish_id):
    if not g.household:
        abort(404)
    menu_data, entries = _current_menu_or_flash()
    active_dish_ids = {entry["dish"]["id"] for entry in entries}
    if not menu_data or dish_id not in active_dish_ids:
        abort(404)

    try:
        links_response = (
            g.supabase.table("recipe_ingredients")
            .select("ingredient_id, quantity, notes")
            .eq("dish_id", dish_id)
            .execute()
        )
        links = links_response.data or []
        ingredient_ids = list(dict.fromkeys(link["ingredient_id"] for link in links))
        ingredients = []
        if ingredient_ids:
            ingredient_response = (
                g.supabase.table("ingredients")
                .select("id, name, base_unit")
                .in_("id", ingredient_ids)
                .execute()
            )
            ingredient_map = {item["id"]: item for item in (ingredient_response.data or [])}
            ingredients = [
                {**ingredient_map[link["ingredient_id"]], "quantity": link["quantity"], "notes": link["notes"]}
                for link in links if link["ingredient_id"] in ingredient_map
            ]

        step_response = (
            g.supabase.table("recipe_steps")
            .select("id, position, title, instructions, duration_minutes, image_path")
            .eq("dish_id", dish_id)
            .order("position")
            .execute()
        )
    except Exception:
        current_app.logger.exception("No se pudo cargar la receta")
        return "<p class='form-error'>No se pudo cargar la receta. Inténtalo de nuevo.</p>", 503

    return render_template(
        "partials/recipe.html",
        ingredients=ingredients,
        steps=step_response.data or [],
    )


@bp.get("/media-url")
@login_required
def media_url():
    if not g.household:
        abort(404)
    object_path = request.args.get("path", "")
    parts = PurePosixPath(object_path).parts
    household_id = str(g.household["household_id"])
    if (
        "\\" in object_path
        or len(parts) != 3
        or parts[0] != household_id
        or parts[1] not in IMAGE_CATEGORIES
        or any(part in {"", ".", ".."} for part in parts)
    ):
        abort(404)

    try:
        result = g.supabase.storage.from_("recipe-media").create_signed_url(object_path, 300)
    except Exception:
        current_app.logger.exception("No se pudo firmar la ruta de imagen")
        abort(404)

    signed_url = result.get("signedURL") or result.get("signedUrl")
    if not signed_url:
        abort(404)
    if not signed_url.startswith(("https://", "http://")):
        base_url = os.getenv("SUPABASE_URL", "").rstrip("/")
        if signed_url.startswith("/storage/v1/"):
            signed_url = f"{base_url}{signed_url}"
        else:
            signed_url = f"{base_url}/storage/v1/{signed_url.lstrip('/')}"
    response = jsonify({"url": signed_url})
    response.headers["Cache-Control"] = "private, no-store"
    return response
