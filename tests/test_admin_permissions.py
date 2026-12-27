import os
import unittest
from unittest.mock import patch

from mesa import create_app
import mesa.routes as routes


class FakeResponse:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, client, table_name):
        self.client = client
        self.table_name = table_name
        self.filters = {}
        self.payload = None
        self.update_payload = None
        self.delete_mode = False
        self.single = False

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def order(self, *_args, **_kwargs):
        return self

    def maybe_single(self):
        self.single = True
        return self

    def insert(self, payload):
        self.payload = payload
        return self

    def update(self, payload):
        self.update_payload = payload
        return self

    def delete(self):
        self.delete_mode = True
        return self

    def execute(self):
        if self.payload is not None:
            self.client.inserts.append((self.table_name, self.payload))
            if isinstance(self.payload, list):
                created = [dict(row) for row in self.payload]
                for row in created:
                    if self.table_name != "household_members":
                        row["id"] = self.client.next_id
                return FakeResponse(created)
            created = dict(self.payload)
            if self.table_name != "household_members":
                created["id"] = self.client.next_id
            return FakeResponse([created])

        if self.delete_mode:
            self.client.deletes.append((self.table_name, self.filters))
            return FakeResponse([{"id": self.filters.get("id")}])

        if self.update_payload is not None:
            self.client.updates.append((self.table_name, self.update_payload))
            return FakeResponse([{"id": self.filters.get("id", self.filters.get("user_id"))}])

        if self.table_name == "household_members" and "user_id" in self.filters:
            return FakeResponse({
                "household_id": self.client.household_id,
                "role": self.client.role,
            })

        if self.table_name == "household_members":
            return FakeResponse([{"user_id": self.client.user_id, "role": self.client.role}])

        record = self.client.records.get(self.table_name)
        if isinstance(record, list):
            filtered_records = [
                row for row in record
                if all(row.get(key) == value for key, value in self.filters.items())
            ]
            if self.single:
                return FakeResponse(filtered_records[0] if filtered_records else None)
            return FakeResponse(filtered_records)
        if record and self.filters.get("id") == record.get("id"):
            return FakeResponse(record if self.single else [record])

        return FakeResponse([])


class FakeSupabase:
    def __init__(self, role):
        self.role = role
        self.household_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        self.user_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        self.next_id = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        self.inserts = []
        self.updates = []
        self.deletes = []
        self.records = {}

    def table(self, table_name):
        return FakeQuery(self, table_name)


class AdminPermissionsTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_PUBLISHABLE_KEY": "test-publishable-key",
        })
        self.env.start()
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test-secret"})
        self.client = self.app.test_client()
        self.fake = FakeSupabase("admin")
        self.supabase_patch = patch.object(routes, "create_user_client", return_value=self.fake)
        self.supabase_patch.start()
        with self.client.session_transaction() as user_session:
            user_session["access_token"] = "test-access-token"
            user_session["refresh_token"] = "test-refresh-token"
            user_session["user"] = {
                "id": self.fake.user_id,
                "email": "admin@example.com",
                # This client-side value must not grant admin access by itself.
                "role": "admin",
            }

    def tearDown(self):
        self.supabase_patch.stop()
        self.env.stop()

    def _csrf_token(self):
        with self.client.session_transaction() as user_session:
            return user_session["_csrf_token"]

    def test_admin_can_open_panel_and_create_supermarket(self):
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"admin-entity-grid", response.data)

        response = self.client.post("/admin/supermarkets", data={
            "csrf_token": self._csrf_token(),
            "name": "Tienda de prueba",
            "website_url": "",
            "logo_path": "",
            "is_active": "on",
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fake.inserts[0][0], "supermarkets")
        self.assertEqual(self.fake.inserts[0][1]["household_id"], self.fake.household_id)
        self.assertTrue(self.fake.inserts[0][1]["is_active"])

    def test_admin_can_quick_create_ingredient_from_dish_editor(self):
        panel = self.client.get("/admin?section=dishes")
        self.assertEqual(panel.status_code, 200)
        self.assertIn(b"data-quick-ingredient-form", panel.data)
        response = self.client.post("/admin/ingredients/quick-create", data={
            "csrf_token": self._csrf_token(),
            "mode": "create",
            "name": "Calabacín",
            "category": "Verduras",
            "base_unit": "g",
            "package_quantity": "1",
            "package_unit": "ud",
        }, headers={"Accept": "application/json"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["ingredient"]["name"], "Calabacín")
        self.assertEqual(response.json["mode"], "create")
        self.assertEqual(response.json["ingredient"]["id"], self.fake.next_id)
        table, payload = self.fake.inserts[0]
        self.assertEqual(table, "ingredients")
        self.assertEqual(payload["household_id"], self.fake.household_id)
        self.assertTrue(payload["is_active"])

    def test_dish_editor_can_update_ingredient_notes_and_nutrition_without_leaving(self):
        ingredient_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        self.fake.records["ingredients"] = [{
            "id": ingredient_id,
            "household_id": self.fake.household_id,
            "name": "Calabacín",
            "category": "Verduras",
            "notes": "Descripción anterior",
            "base_unit": "g",
            "calories_per_100g": 17,
            "protein_per_100g": 1,
            "fat_per_100g": 0.3,
            "carbohydrates_per_100g": 3,
            "package_quantity": 1,
            "package_unit": "ud",
            "is_active": True,
        }]
        panel = self.client.get("/admin?section=dishes")
        self.assertEqual(panel.status_code, 200)
        self.assertIn(b"data-ingredient-record=", panel.data)
        self.assertIn(b"data-edit-recipe-ingredient", panel.data)
        response = self.client.post("/admin/ingredients/quick-create", data={
            "csrf_token": self._csrf_token(),
            "mode": "update",
            "ingredient_id": ingredient_id,
            "name": "Calabacín",
            "category": "Verduras",
            "notes": "Descripción actualizada",
            "base_unit": "g",
            "calories_per_100g": "20",
            "protein_per_100g": "1.5",
            "fat_per_100g": "0.4",
            "carbohydrates_per_100g": "3.2",
            "package_quantity": "1",
            "package_unit": "ud",
        }, headers={"Accept": "application/json"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["ingredient"]["notes"], "Descripción actualizada")
        self.assertEqual(response.json["ingredient"]["calories_per_100g"], "20")
        self.assertEqual(response.json["ingredient"]["protein_per_100g"], "1.5")
        table, payload = self.fake.updates[0]
        self.assertEqual(table, "ingredients")
        self.assertEqual(payload["fat_per_100g"], "0.4")
        self.assertEqual(payload["carbohydrates_per_100g"], "3.2")
        self.assertTrue(payload["is_active"])

    def test_dish_editor_can_copy_an_ingredient_inline(self):
        ingredient_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        self.fake.records["ingredients"] = [{
            "id": ingredient_id,
            "household_id": self.fake.household_id,
            "name": "Calabacín",
            "category": "Verduras",
            "notes": "Fresco",
            "base_unit": "g",
            "is_active": True,
        }]
        self.client.get("/admin?section=dishes")
        response = self.client.post("/admin/ingredients/quick-create", data={
            "csrf_token": self._csrf_token(),
            "mode": "copy",
            "ingredient_id": ingredient_id,
            "name": "Calabacín amarillo",
            "category": "Verduras",
            "notes": "Fresco",
            "base_unit": "g",
            "package_quantity": "1",
            "package_unit": "ud",
        }, headers={"Accept": "application/json"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["mode"], "copy")
        self.assertEqual(response.json["ingredient"]["name"], "Calabacín amarillo")
        self.assertEqual(self.fake.inserts[0][1]["household_id"], self.fake.household_id)

    def test_planned_meals_section_renders_selected_menu_as_week_calendar(self):
        menu_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        dish_id = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        ingredient_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        self.fake.records.update({
            "weekly_menus": [{
                "id": menu_id,
                "title": "Menú de prueba",
                "week_start_date": "2026-12-21",
                "owner_user_id": None,
                "status": "active",
            }],
            "dishes": [{"id": dish_id, "title": "Ensalada de prueba", "default_servings": 1, "is_active": True}],
            "ingredients": [{"id": ingredient_id, "name": "Tomate", "base_unit": "g", "is_active": True}],
            "recipe_ingredients": [{
                "id": "ffffffff-ffff-4fff-8fff-ffffffffffff",
                "dish_id": dish_id,
                "ingredient_id": ingredient_id,
                "quantity": 100,
                "notes": None,
            }],
            "menu_entries": [{
                "id": "11111111-1111-4111-8111-111111111111",
                "weekly_menu_id": menu_id,
                "dish_id": dish_id,
                "planned_for": "2026-12-21",
                "meal_type": "lunch",
                "servings": 1,
                "position": 0,
            }],
        })

        response = self.client.get(f"/admin?section=menu-entries&menu_id={menu_id}")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Lunes".encode(), response.data)
        self.assertIn("Domingo".encode(), response.data)
        self.assertIn("Ensalada de prueba".encode(), response.data)
        self.assertIn("Tomate".encode(), response.data)
        self.assertIn(b"data-drop-target", response.data)

    def test_dish_editor_creates_dish_with_ingredients_and_quantities(self):
        ingredient_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        self.client.get("/admin?section=dishes")
        self.fake.records["ingredients"] = [{
            "id": ingredient_id,
            "household_id": self.fake.household_id,
        }]

        response = self.client.post("/admin/dishes/save", data={
            "csrf_token": self._csrf_token(),
            "dish_id": "",
            "title": "Tortilla de prueba",
            "summary": "",
            "default_servings": "2",
            "preparation_minutes": "10",
            "cooking_minutes": "5",
            "cover_image_path": "",
            "is_active": "on",
            "recipe_ingredient_id": ingredient_id,
            f"quantity_{ingredient_id}": "125",
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fake.inserts[0][0], "dishes")
        self.assertEqual(self.fake.inserts[1][0], "recipe_ingredients")
        self.assertEqual(self.fake.inserts[1][1][0]["ingredient_id"], ingredient_id)
        self.assertEqual(str(self.fake.inserts[1][1][0]["quantity"]), "125")

    def test_dish_editor_updates_amount_and_unlinks_removed_ingredient_only(self):
        dish_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        kept_ingredient_id = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
        removed_ingredient_id = "ffffffff-ffff-4fff-8fff-ffffffffffff"
        self.fake.records["dishes"] = [{
            "id": dish_id,
            "household_id": self.fake.household_id,
            "title": "Ensalada de prueba",
            "default_servings": 2,
            "is_active": True,
        }]
        self.fake.records["ingredients"] = [
            {"id": kept_ingredient_id, "household_id": self.fake.household_id, "name": "Tomate", "base_unit": "g", "category": "Verdura", "is_active": True},
            {"id": removed_ingredient_id, "household_id": self.fake.household_id, "name": "Pepino", "base_unit": "g", "category": "Verdura", "is_active": True},
        ]
        self.fake.records["recipe_ingredients"] = [
            {"id": "11111111-1111-4111-8111-111111111111", "dish_id": dish_id, "household_id": self.fake.household_id, "ingredient_id": kept_ingredient_id, "quantity": 100},
            {"id": "22222222-2222-4222-8222-222222222222", "dish_id": dish_id, "household_id": self.fake.household_id, "ingredient_id": removed_ingredient_id, "quantity": 50},
        ]
        self.client.get(f"/admin?section=dishes&dish_id={dish_id}")

        response = self.client.post("/admin/dishes/save", data={
            "csrf_token": self._csrf_token(),
            "dish_id": dish_id,
            "title": "Ensalada actualizada",
            "summary": "",
            "default_servings": "2",
            "preparation_minutes": "",
            "cooking_minutes": "",
            "cover_image_path": "",
            "is_active": "on",
            "recipe_ingredient_id": kept_ingredient_id,
            f"quantity_{kept_ingredient_id}": "125",
        })

        self.assertEqual(response.status_code, 302)
        self.assertIn(("recipe_ingredients", {"quantity": "125"}), self.fake.updates)
        self.assertEqual(self.fake.deletes[0][0], "recipe_ingredients")
        self.assertEqual(self.fake.deletes[0][1]["id"], "22222222-2222-4222-8222-222222222222")
        self.assertFalse(any(table == "ingredients" for table, _filters in self.fake.deletes))

    def test_admin_can_assign_a_menu_to_a_household_member(self):
        self.client.get("/admin")
        response = self.client.post("/admin/weekly-menus", data={
            "csrf_token": self._csrf_token(),
            "title": "Menú de prueba",
            "week_start_date": "2026-12-14",
            "owner_user_id": self.fake.user_id,
            "status": "planning",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fake.inserts[0][0], "weekly_menus")
        self.assertEqual(self.fake.inserts[0][1]["owner_user_id"], self.fake.user_id)

    def test_member_is_denied_even_if_session_claims_admin(self):
        self.fake.role = "member"

        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 403)

        response = self.client.post("/admin/supermarkets", data={
            "csrf_token": self._csrf_token(),
            "name": "No autorizado",
            "is_active": "on",
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.fake.inserts, [])

    def test_admin_can_edit_an_ingredient(self):
        ingredient_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        self.fake.records["ingredients"] = {
            "id": ingredient_id,
            "household_id": self.fake.household_id,
            "name": "Tomate",
            "category": "Verdura",
            "notes": None,
            "base_unit": "g",
            "calories_per_100g": 18,
            "protein_per_100g": 0.9,
            "fat_per_100g": 0.2,
            "carbohydrates_per_100g": 3.9,
            "rating": 8,
            "price": 3.5,
            "package_quantity": 250,
            "package_unit": "g",
            "preferred_supermarket_id": None,
            "image_path": None,
            "is_active": True,
        }
        page = self.client.get(f"/admin/ingredients/{ingredient_id}/edit")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Editar ingrediente", page.data)

        response = self.client.post(f"/admin/ingredients/{ingredient_id}/edit", data={
            "csrf_token": self._csrf_token(),
            "name": "Tomate cherry",
            "category": "Verdura",
            "base_unit": "g",
            "calories_per_100g": "18",
            "protein_per_100g": "0.9",
            "fat_per_100g": "0.2",
            "carbohydrates_per_100g": "3.9",
            "rating": "9",
            "price": "3.7",
            "package_quantity": "250",
            "package_unit": "g",
            "is_active": "on",
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fake.updates[0][0], "ingredients")
        self.assertEqual(self.fake.updates[0][1]["name"], "Tomate cherry")
        self.assertEqual(self.fake.updates[0][1]["rating"], "9")

    def test_editing_ingredient_from_dish_editor_cannot_deactivate_it(self):
        ingredient_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        self.fake.records["ingredients"] = {
            "id": ingredient_id,
            "household_id": self.fake.household_id,
            "name": "Tomate",
            "category": "Verdura",
            "notes": None,
            "base_unit": "g",
            "calories_per_100g": 18,
            "protein_per_100g": 0.9,
            "fat_per_100g": 0.2,
            "carbohydrates_per_100g": 3.9,
            "rating": 8,
            "price": 3.5,
            "package_quantity": 250,
            "package_unit": "g",
            "preferred_supermarket_id": None,
            "image_path": None,
            "is_active": True,
        }
        editor_query = "?return_section=dishes&return_dish_id=dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        page = self.client.get(f"/admin/ingredients/{ingredient_id}/edit{editor_query}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("no se puede desactivar".encode(), page.data)
        self.assertNotIn(b'name="is_active"', page.data)

        response = self.client.post(f"/admin/ingredients/{ingredient_id}/edit{editor_query}", data={
            "csrf_token": self._csrf_token(),
            "name": "Tomate actualizado",
            "category": "Verdura",
            "base_unit": "g",
            "calories_per_100g": "18",
            "protein_per_100g": "0.9",
            "fat_per_100g": "0.2",
            "carbohydrates_per_100g": "3.9",
            "package_quantity": "250",
            "package_unit": "g",
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.fake.updates[0][1]["is_active"])

    def test_admin_can_duplicate_a_supermarket(self):
        supermarket_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        self.fake.records["supermarkets"] = {
            "id": supermarket_id,
            "household_id": self.fake.household_id,
            "name": "ALDI",
            "website_url": "https://www.aldi.com.au/",
            "logo_path": None,
            "is_active": True,
        }
        page = self.client.get(f"/admin/supermarkets/{supermarket_id}/edit?return_section=supermarkets")
        self.assertEqual(page.status_code, 200)
        result = self.client.post(
            f"/admin/supermarkets/{supermarket_id}/edit?return_section=supermarkets",
            data={
                "csrf_token": self._csrf_token(),
                "mode": "duplicate",
                "name": "ALDI Express",
                "website_url": "https://www.aldi.com.au/",
                "logo_path": "",
                "is_active": "on",
            },
        )
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result.location, "/admin/supermarkets/dddddddd-dddd-4ddd-8ddd-dddddddddddd/edit?return_section=supermarkets&return_q=ALDI+Express")
        self.assertEqual(self.fake.inserts[0][1]["name"], "ALDI Express")


if __name__ == "__main__":
    unittest.main()
