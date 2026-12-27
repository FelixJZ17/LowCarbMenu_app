import os
import unittest
from unittest.mock import patch

from mesa import create_app
import mesa.routes as routes


class FakeResponse:
    def __init__(self, data):
        self.data = data


class MembershipQuery:
    def __init__(self, client, table_name):
        self.client = client
        self.table_name = table_name
        self.filters = {}

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        if len(_args) >= 2:
            self.filters[_args[0]] = _args[1]
        return self

    def maybe_single(self):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def execute(self):
        if self.table_name == "household_members" and self.client.household_id:
            return FakeResponse({"household_id": self.client.household_id, "role": "member"})
        if self.table_name == "weekly_menus" and self.filters.get("status") == "active":
            if self.filters.get("owner_user_id"):
                return FakeResponse(self.client.personal_menus)
            if self.client.menu_status == "active":
                return FakeResponse([{"id": self.client.menu_id, "status": "active"}])
        return FakeResponse([] if self.table_name != "household_members" else None)


class FakeRPC:
    def __init__(self, client, name, args):
        self.client = client
        self.name = name
        self.args = args

    def execute(self):
        self.client.calls.append((self.name, self.args))
        if self.name == "set_weekly_menu_status":
            self.client.menu_status = self.args["p_status"]
        return FakeResponse("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


class FakeSupabase:
    def __init__(self):
        self.calls = []
        self.household_id = None
        self.user_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        self.menu_id = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
        self.menu_status = None
        self.personal_menus = []

    def table(self, table_name):
        return MembershipQuery(self, table_name)

    def rpc(self, name, args):
        return FakeRPC(self, name, args)


class HouseholdOnboardingTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_PUBLISHABLE_KEY": "test-publishable-key",
        })
        self.env.start()
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test-secret"})
        self.client = self.app.test_client()
        self.fake = FakeSupabase()
        self.supabase_patch = patch.object(routes, "create_user_client", return_value=self.fake)
        self.supabase_patch.start()
        with self.client.session_transaction() as user_session:
            user_session["access_token"] = "test-access-token"
            user_session["refresh_token"] = "test-refresh-token"
            user_session["user"] = {"id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "email": "new@example.com"}
        self.client.get("/household")

    def tearDown(self):
        self.supabase_patch.stop()
        self.env.stop()

    def _csrf_token(self):
        with self.client.session_transaction() as user_session:
            return user_session["_csrf_token"]

    def test_onboarding_offers_create_or_join(self):
        response = self.client.get("/household")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Crear un hogar", response.data)
        self.assertIn(b"Unirme a un hogar existente", response.data)

    def test_household_can_open_the_ingredient_and_dish_catalogs(self):
        self.fake.household_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        ingredients_page = self.client.get("/ingredients")
        dishes_page = self.client.get("/dishes")
        self.assertEqual(ingredients_page.status_code, 200)
        self.assertEqual(dishes_page.status_code, 200)
        self.assertIn(b"Ingredientes", ingredients_page.data)
        self.assertIn(b"Platos", dishes_page.data)
        self.assertIn(b"TU MEN\xc3\x9a", ingredients_page.data)

    def test_user_joins_with_invitation_code(self):
        code = "ab" * 16
        response = self.client.post("/household", data={
            "csrf_token": self._csrf_token(),
            "action": "join",
            "join_code": code,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/menu")
        self.assertEqual(self.fake.calls, [("join_household", {"p_join_code": code.upper()})])

    def test_invalid_invitation_code_does_not_call_supabase(self):
        response = self.client.post("/household", data={
            "csrf_token": self._csrf_token(),
            "action": "join",
            "join_code": "bad-code",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("código de invitación válido".encode(), response.data)
        self.assertEqual(self.fake.calls, [])

    def test_member_can_switch_menu_and_refresh_shared_shopping(self):
        self.fake.household_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        response = self.client.post(f"/menu/{self.fake.menu_id}/status", data={
            "csrf_token": self._csrf_token(),
            "status": "active",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fake.calls[0][0], "set_weekly_menu_status")
        self.assertEqual(self.fake.calls[0][1]["p_status"], "active")
        self.assertEqual(self.fake.calls[1][0], "generate_shopping_list")

    def test_personal_shopping_generation_is_scoped_to_logged_in_user(self):
        self.fake.household_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        self.fake.personal_menus = [{"id": self.fake.menu_id}]
        menu_data = {"id": self.fake.menu_id, "title": "Mi menú", "week_start_date": "2026-12-14"}
        with patch.object(routes, "_current_menu_or_flash", return_value=(menu_data, [])):
            response = self.client.post("/shopping/generate", data={
                "csrf_token": self._csrf_token(),
                "scope": "personal",
                "per_page": "20",
            })

        self.assertEqual(response.status_code, 302)
        self.assertIn(("generate_shopping_list", {
            "p_weekly_menu_id": self.fake.menu_id,
            "p_owner_user_id": self.fake.user_id,
        }), self.fake.calls)


if __name__ == "__main__":
    unittest.main()
