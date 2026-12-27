import unittest
from decimal import Decimal
from unittest.mock import patch

from mesa.routes import (
    _active_menu_titles_by_ingredient,
    _active_menu_labels_by_dish,
    _estimate_purchase_cost,
    _group_menu_entries_by_day,
    _menu_nutrition_summary,
    _nutrition_quantity_factor,
    _paginate,
    _read_active_menu,
)


class FakeResponse:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, client, table):
        self.client = client
        self.table = table
        self.filters = {}
        self.in_filters = {}
        self.orders = []

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def in_(self, key, values):
        self.in_filters[key] = set(values)
        return self

    def order(self, key, desc=False):
        self.orders.append((key, desc))
        return self

    def execute(self):
        rows = list(self.client.data.get(self.table, []))
        for key, value in self.filters.items():
            rows = [row for row in rows if row.get(key) == value]
        for key, values in self.in_filters.items():
            rows = [row for row in rows if row.get(key) in values]
        for key, desc in reversed(self.orders):
            rows.sort(key=lambda row: row.get(key) or "", reverse=desc)
        return FakeResponse(rows)


class FakeSupabase:
    def __init__(self, data):
        self.data = data

    def table(self, name):
        return FakeQuery(self, name)


class MenuCalculationsTest(unittest.TestCase):
    def test_purchase_cost_rounds_up_to_full_packages(self):
        ingredient = {
            "base_unit": "g",
            "package_unit": "kg",
            "package_quantity": 1,
            "price": 8.25,
        }
        self.assertEqual(_estimate_purchase_cost(1200, ingredient), Decimal("16.50"))

    def test_pack_cost_uses_number_of_base_units(self):
        ingredient = {
            "base_unit": "ud",
            "package_unit": "pack",
            "package_quantity": 4,
            "price": 6,
        }
        self.assertEqual(_estimate_purchase_cost(5, ingredient), Decimal("12"))

    def test_individual_ingredient_uses_weight_for_nutrition_and_cost(self):
        ingredient = {
            "base_unit": "g",
            "package_unit": "ud",
            "package_quantity": 1,
            "weight_per_unit_g": 500,
            "price": 4,
        }
        self.assertEqual(_estimate_purchase_cost(600, ingredient), Decimal("8"))
        self.assertEqual(
            _nutrition_quantity_factor(2, "ud", {"weight_per_unit_g": 50}),
            Decimal("1"),
        )
        self.assertIsNone(_nutrition_quantity_factor(2, "ud", {}))

    def test_nutrition_is_summed_by_day_and_week(self):
        entries = [
            {
                "planned_for": "2026-12-14",
                "nutrition": {
                    "total": {"kcal": Decimal("300"), "proteins": Decimal("20"), "fat": Decimal("10"), "carbohydrates": Decimal("30")},
                    "complete": True,
                },
            },
            {
                "planned_for": "2026-12-14",
                "nutrition": {
                    "total": {"kcal": Decimal("200"), "proteins": Decimal("15"), "fat": Decimal("5"), "carbohydrates": Decimal("20")},
                    "complete": True,
                },
            },
        ]
        summary = _menu_nutrition_summary(entries)
        self.assertEqual(summary["days"]["2026-12-14"]["kcal"], Decimal("500"))
        self.assertEqual(summary["total"]["proteins"], Decimal("35"))
        self.assertTrue(summary["complete"])

    def test_menu_list_groups_entries_under_each_weekday(self):
        entries = [
            {"planned_for": "2026-12-14", "dish": {"title": "Desayuno"}},
            {"planned_for": "2026-12-14", "dish": {"title": "Cena"}},
            {"planned_for": "2026-12-15", "dish": {"title": "Almuerzo"}},
        ]
        nutrition = {"days": {"2026-12-14": {"kcal": Decimal("900")}}}
        grouped = _group_menu_entries_by_day(entries, nutrition)
        self.assertEqual([len(day["entries"]) for day in grouped], [2, 1])
        self.assertEqual(grouped[0]["nutrition"]["kcal"], Decimal("900"))
        self.assertEqual(grouped[1]["nutrition"], None)

    def test_pagination_supports_custom_sizes_and_all_items(self):
        products = list(range(65))
        page = _paginate(products, "shopping", 2, 50)
        all_products = _paginate(products, "shopping", 1, len(products))
        self.assertEqual(page["page_size"], 50)
        self.assertEqual(len(page["items"]), 15)
        self.assertEqual(all_products["total_pages"], 1)
        self.assertEqual(len(all_products["items"]), 65)

    def test_ingredient_origins_include_only_active_menus_and_dishes(self):
        client = FakeSupabase({
            "weekly_menus": [
                {"id": "menu-a", "title": "Ana", "week_start_date": "2026-12-14", "owner_user_id": "user-a", "status": "active"},
                {"id": "menu-b", "title": "Luis", "week_start_date": "2026-12-14", "owner_user_id": "user-b", "status": "active"},
                {"id": "menu-p", "title": "En preparación", "week_start_date": "2026-12-14", "owner_user_id": "user-a", "status": "planning"},
            ],
            "menu_entries": [
                {"weekly_menu_id": "menu-a", "dish_id": "dish-a"},
                {"weekly_menu_id": "menu-b", "dish_id": "dish-b"},
                {"weekly_menu_id": "menu-p", "dish_id": "dish-planning"},
            ],
            "dishes": [
                {"id": "dish-a", "is_active": True},
                {"id": "dish-b", "is_active": True},
                {"id": "dish-planning", "is_active": True},
            ],
            "recipe_ingredients": [
                {"dish_id": "dish-a", "ingredient_id": "ingredient-1"},
                {"dish_id": "dish-b", "ingredient_id": "ingredient-1"},
                {"dish_id": "dish-planning", "ingredient_id": "ingredient-2"},
            ],
            "ingredients": [
                {"id": "ingredient-1", "is_active": True},
                {"id": "ingredient-2", "is_active": True},
            ],
        })

        origins = _active_menu_titles_by_ingredient(client)
        personal_origins = _active_menu_titles_by_ingredient(client, "user-a")
        self.assertEqual(origins["ingredient-1"], ["Ana · 2026-12-14", "Luis · 2026-12-14"])
        self.assertNotIn("ingredient-2", origins)
        self.assertEqual(personal_origins["ingredient-1"], ["Ana · 2026-12-14"])

    def test_dish_menu_labels_include_only_active_menus(self):
        client = FakeSupabase({
            "weekly_menus": [
                {"id": "active", "title": "Menú verano", "week_start_date": "2026-12-14", "status": "active"},
                {"id": "planning", "title": "Borrador", "week_start_date": "2026-12-21", "status": "planning"},
            ],
            "menu_entries": [
                {"weekly_menu_id": "active", "dish_id": "dish-1"},
                {"weekly_menu_id": "planning", "dish_id": "dish-1"},
            ],
        })
        self.assertEqual(
            _active_menu_labels_by_dish(client, ["dish-1"])["dish-1"],
            ["Menú verano · 2026-12-14"],
        )

    def test_active_menus_of_the_same_week_are_combined(self):
        menus = [
            {"id": "menu-a", "title": "Ana", "week_start_date": "2026-12-14", "status": "active", "created_at": "1"},
            {"id": "menu-b", "title": "Luis", "week_start_date": "2026-12-14", "status": "active", "created_at": "2"},
            {"id": "menu-old", "title": "Otra semana", "week_start_date": "2026-12-07", "status": "active", "created_at": "3"},
        ]
        entries = [
            {"id": "entry-a", "weekly_menu_id": "menu-a", "dish_id": "dish-a", "planned_for": "2026-12-14", "meal_type": "lunch", "servings": 1, "position": 0},
            {"id": "entry-b", "weekly_menu_id": "menu-b", "dish_id": "dish-b", "planned_for": "2026-12-14", "meal_type": "dinner", "servings": 2, "position": 0},
            {"id": "entry-old", "weekly_menu_id": "menu-old", "dish_id": "dish-old", "planned_for": "2026-12-07", "meal_type": "lunch", "servings": 1, "position": 0},
        ]
        dishes = [
            {"id": "dish-a", "title": "Plato A", "default_servings": 1, "is_active": True},
            {"id": "dish-b", "title": "Plato B", "default_servings": 1, "is_active": True},
            {"id": "dish-old", "title": "Plato antiguo", "default_servings": 1, "is_active": True},
        ]
        client = FakeSupabase({"weekly_menus": menus, "menu_entries": entries, "dishes": dishes})
        with patch("mesa.routes._attach_menu_nutrition"):
            menu, loaded_entries = _read_active_menu(client)

        self.assertEqual(menu["menu_ids"], ["menu-a", "menu-b"])
        self.assertEqual(menu["menu_count"], 2)
        self.assertEqual([entry["id"] for entry in loaded_entries], ["entry-a", "entry-b"])


if __name__ == "__main__":
    unittest.main()
