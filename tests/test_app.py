import contextlib
import io
import runpy
import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

import app as tourcost


class TourCostIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = tourcost.DB_PATH
        tourcost.DB_PATH = Path(self.temp_dir.name) / "test.db"
        tourcost.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        tourcost.init_db()
        self.client = tourcost.app.test_client()
        self.login("superadmin", "SuperAdmin@123")

    def tearDown(self):
        tourcost.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def login(self, username, password):
        self.client.get("/login")
        return self.post(
            "/login", data={"username": username, "password": password}, follow_redirects=True
        )

    def post(self, url, data=None, **kwargs):
        with self.client.session_transaction() as flask_session:
            token = flask_session["csrf_token"]
        form_data = dict(data or {})
        form_data["csrf_token"] = token
        return self.client.post(url, data=form_data, **kwargs)

    def create_tour(self):
        response = self.post(
            "/tour/new",
            data={
                "title": "Summer break", "traveller_names": ["Ayesha Rahman", "Nadia Islam"], "destination": "Sylhet",
                "start_date": "2026-09-01", "end_date": "2026-09-04",
                "travelers": "2", "notes": "",
            },
        )
        return int(response.headers["Location"].rstrip("/").split("/")[-1])

    def add_user(self, username, role="user"):
        with tourcost.get_db() as conn:
            now = "2026-08-13T12:00:00"
            conn.execute(
                """INSERT INTO users (username, full_name, password_hash, role, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (username, username.title(), generate_password_hash("password123"), role, now, now),
            )

    def test_tour_form_saves_and_displays_all_traveller_names(self):
        form = self.client.get("/tour/new")
        self.assertIn(b"travellerNameFields", form.data)
        self.assertIn(b"name = 'traveller_names'", form.data)

        tour_id = self.create_tour()
        with tourcost.get_db() as conn:
            saved_name = conn.execute(
                "SELECT traveller_name FROM tours WHERE id = ?", (tour_id,)
            ).fetchone()[0]
        self.assertEqual(saved_name, "Ayesha Rahman\nNadia Islam")
        detail = self.client.get(f"/tour/{tour_id}")
        self.assertIn(b"Ayesha Rahman", detail.data)
        self.assertIn(b"Nadia Islam", detail.data)

        invalid = self.post(
            "/tour/new",
            data={
                "title": "Incomplete group", "traveller_names": ["Only One", "Only Two"],
                "destination": "Dhaka", "start_date": "2026-10-01",
                "end_date": "2026-10-02", "travelers": "3", "notes": "",
            },
        )
        self.assertEqual(invalid.status_code, 200)
        self.assertIn(b"Enter one traveller name for each traveler", invalid.data)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tours").fetchone()[0], 1)

    def test_personal_expense_is_private_editable_and_exportable(self):
        response = self.post(
            "/personal-expenses",
            data={
                "category": "Food & dining", "amount": "450.50",
                "expense_date": "2026-08-13", "payment_method": "Cash",
                "tour_id": "", "notes": "Lunch",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Personal expense added", response.data)
        with tourcost.get_db() as conn:
            expense = conn.execute("SELECT id, tour_id FROM personal_expenses").fetchone()
            expense_id = expense["id"]
            self.assertIsNone(expense["tour_id"])

        unlinked = self.client.get("/personal-expenses?tour_id=unlinked")
        self.assertIn(b"Not linked to any tour", unlinked.data)
        self.assertIn(b"Lunch", unlinked.data)
        self.assertIn(b"Do not link to a tour", unlinked.data)

        response = self.post(
            f"/personal-expenses/{expense_id}/edit",
            data={
                "category": "Food & dining", "amount": "500",
                "expense_date": "2026-08-13", "payment_method": "Card",
                "tour_id": "", "notes": "Lunch and tea",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Personal expense updated", response.data)
        export = self.client.get("/personal-expenses/export.csv")
        self.assertEqual(export.status_code, 200)
        self.assertIn(b"500.0", export.data)
        self.assertIn(b"Lunch and tea", export.data)

        self.add_user("traveler")
        self.post("/logout")
        self.login("traveler", "password123")
        self.assertNotIn(b"Lunch and tea", self.client.get("/personal-expenses").data)
        self.post(f"/personal-expenses/{expense_id}/delete")
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM personal_expenses").fetchone()[0], 1)

    def test_tour_expense_creator_can_edit_but_other_user_cannot(self):
        tour_id = self.create_tour()
        self.post(
            f"/tour/{tour_id}/expenses/add",
            data={"category": "Transport", "amount": "100", "expense_date": "2026-09-01", "notes": "Bus"},
        )
        with tourcost.get_db() as conn:
            expense_id = conn.execute("SELECT id FROM expenses").fetchone()[0]
        self.post(
            f"/tour/{tour_id}/expenses/{expense_id}/edit",
            data={"category": "Transport", "amount": "125", "expense_date": "2026-09-01", "notes": "Bus fare"},
        )
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT amount FROM expenses").fetchone()[0], 125)

        self.add_user("viewer")
        self.post("/logout")
        self.login("viewer", "password123")
        response = self.post(
            f"/tour/{tour_id}/expenses/{expense_id}/edit",
            data={"category": "Transport", "amount": "1", "expense_date": "2026-09-01", "notes": ""},
            follow_redirects=True,
        )
        self.assertIn(b"You can only manage expenses you added", response.data)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT amount FROM expenses").fetchone()[0], 125)

    def test_traveller_payment_popup_records_money_and_rejects_unknown_name(self):
        tour_id = self.create_tour()
        self.post(
            f"/tour/{tour_id}/expenses/add",
            data={"category": "Hotel", "amount": "2000", "expense_date": "2026-09-01", "notes": ""},
        )
        detail = self.client.get(f"/tour/{tour_id}")
        self.assertIn(b'data-bs-target="#recordPaymentModal"', detail.data)
        self.assertIn(b"Record payment", detail.data)
        self.assertIn(b"Ayesha Rahman", detail.data)
        self.assertIn(b"Nadia Islam", detail.data)

        response = self.post(
            f"/tour/{tour_id}/payments/add",
            data={
                "traveller_name": "Nadia Islam", "amount": "1250.50",
                "payment_date": "2026-08-13", "notes": "First installment",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Payment recorded for Nadia Islam", response.data)
        self.assertIn(b"1,250.50", response.data)
        self.assertIn(b"First installment", response.data)
        self.assertIn(b"Due amount", response.data)
        self.assertIn(b"Backable", response.data)
        self.assertIn(b'balance-due">&#2547;1,000.00', response.data)
        self.assertIn(b'balance-backable">&#2547;250.50', response.data)
        with tourcost.get_db() as conn:
            payment = conn.execute("SELECT * FROM tour_payments").fetchone()
            self.assertEqual(payment["traveller_name"], "Nadia Islam")
            self.assertEqual(payment["amount"], 1250.5)

        response = self.post(
            f"/tour/{tour_id}/payments/add",
            data={
                "traveller_name": "Unknown Person", "amount": "500",
                "payment_date": "2026-08-13", "notes": "",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Choose a valid traveller from this tour", response.data)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tour_payments").fetchone()[0], 1)

    def test_only_super_admin_can_edit_or_delete_payment_history(self):
        tour_id = self.create_tour()
        self.post(
            f"/tour/{tour_id}/payments/add",
            data={
                "traveller_name": "Ayesha Rahman", "amount": "1000",
                "payment_date": "2026-08-13", "notes": "Initial payment",
            },
            follow_redirects=True,
        )
        with tourcost.get_db() as conn:
            payment_id = conn.execute("SELECT id FROM tour_payments").fetchone()[0]

        response = self.post(
            f"/tour/{tour_id}/payments/{payment_id}/edit",
            data={
                "traveller_name": "Ayesha Rahman", "amount": "1500",
                "payment_date": "2026-08-14", "notes": "Updated amount",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Payment updated", response.data)
        with tourcost.get_db() as conn:
            payment = conn.execute("SELECT amount, notes FROM tour_payments WHERE id = ?", (payment_id,)).fetchone()
            self.assertEqual(payment["amount"], 1500)
            self.assertEqual(payment["notes"], "Updated amount")

        self.add_user("manager", role="admin")
        self.post("/logout")
        self.login("manager", "password123")
        detail = self.client.get(f"/tour/{tour_id}")
        self.assertNotIn(
            f"/tour/{tour_id}/payments/{payment_id}/edit".encode(),
            detail.data,
        )
        self.assertNotIn(
            f"/tour/{tour_id}/payments/{payment_id}/delete".encode(),
            detail.data,
        )

        response = self.post(
            f"/tour/{tour_id}/payments/{payment_id}/edit",
            data={
                "traveller_name": "Ayesha Rahman", "amount": "9999",
                "payment_date": "2026-08-15", "notes": "Tamper",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Super admin access is required", response.data)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT amount FROM tour_payments WHERE id = ?", (payment_id,)).fetchone()[0], 1500)

        response = self.post(
            f"/tour/{tour_id}/payments/{payment_id}/delete",
            follow_redirects=True,
        )
        self.assertIn(b"Super admin access is required", response.data)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tour_payments WHERE id = ?", (payment_id,)).fetchone()[0], 1)

        self.post("/logout")
        self.login("superadmin", "SuperAdmin@123")
        response = self.post(
            f"/tour/{tour_id}/payments/{payment_id}/delete",
            follow_redirects=True,
        )
        self.assertIn(b"Payment deleted", response.data)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tour_payments WHERE id = ?", (payment_id,)).fetchone()[0], 0)

    def test_expired_form_recovers_safely_without_changing_data(self):
        response = self.client.post(
            "/tour/new",
            data={
                "title": "Blocked", "traveller_names": ["Blocked User"], "destination": "Nowhere",
                "start_date": "2026-09-01", "end_date": "2026-09-02",
                "travelers": "1", "notes": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        with tourcost.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tours").fetchone()[0], 0)

    def test_admin_can_open_users_and_create_standard_user_only(self):
        self.add_user("manager", role="admin")
        self.post("/logout")
        self.login("manager", "password123")
        response = self.client.get("/users")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Create an account", response.data)

        response = self.post(
            "/users",
            data={
                "username": "new_standard_user", "full_name": "New Standard User",
                "password": "password123", "role": "user",
            },
            follow_redirects=True,
        )
        self.assertIn(b"User account created successfully", response.data)
        response = self.post(
            "/users",
            data={
                "username": "forbidden_admin", "full_name": "Forbidden Admin",
                "password": "password123", "role": "admin",
            },
            follow_redirects=True,
        )
        self.assertIn(b"do not have permission", response.data)
        with tourcost.get_db() as conn:
            self.assertIsNone(conn.execute("SELECT id FROM users WHERE username = 'forbidden_admin'").fetchone())

    def test_budget_target_dashboard_filter_and_tour_export(self):
        start_date = (date.today() + timedelta(days=1)).isoformat()
        end_date = (date.today() + timedelta(days=3)).isoformat()
        response = self.post(
            "/tour/new",
            data={
                "title": "Budgeted escape", "traveller_names": ["Karim Hasan", "Mina Hasan", "Rafi Hasan", "Sara Hasan"], "destination": "Bandarban",
                "start_date": start_date, "end_date": end_date,
                "travelers": "4", "budget_limit": "1000", "notes": "",
            },
        )
        tour_id = int(response.headers["Location"].rstrip("/").split("/")[-1])
        self.post(
            f"/tour/{tour_id}/expenses/add",
            data={"category": "Transport", "amount": "750", "expense_date": start_date, "notes": "Bus"},
        )

        detail = self.client.get(f"/tour/{tour_id}")
        self.assertIn(b"Budget remaining", detail.data)
        self.assertIn(b"250.00", detail.data)
        dashboard = self.client.get("/?status=upcoming&sort=cost_high")
        self.assertIn(b"Budgeted escape", dashboard.data)
        self.assertIn(b"75%", dashboard.data)

        export = self.client.get(f"/tour/{tour_id}/expenses/export.csv")
        self.assertEqual(export.status_code, 200)
        self.assertIn(b"Transport", export.data)
        self.assertIn(b"750.0", export.data)

    def test_selected_tour_has_complete_a4_print_report(self):
        tour_id = self.create_tour()
        self.post(
            f"/tour/{tour_id}/expenses/add",
            data={
                "category": "Hotel", "amount": "2400",
                "expense_date": "2026-09-02", "notes": "Two rooms",
            },
        )

        detail = self.client.get(f"/tour/{tour_id}")
        self.assertIn(f'/tour/{tour_id}/print'.encode(), detail.data)
        report = self.client.get(f"/tour/{tour_id}/print")
        self.assertEqual(report.status_code, 200)
        self.assertIn(b"Complete tour record", report.data)
        self.assertIn(b"Summer break", report.data)
        self.assertIn(b"Ayesha Rahman", report.data)
        self.assertIn(b"Sylhet", report.data)
        self.assertIn(b"Two rooms", report.data)
        self.assertIn(b"2,400.00", report.data)
        print_css = self.client.get("/static/print.css")
        self.assertEqual(print_css.status_code, 200)
        self.assertIn(b"size: A4 portrait", print_css.data)
        print_css.close()

    def test_settlement_matches_debts_before_using_the_tour_fund(self):
        def row(name, due=0, backable=0):
            return {"name": name, "due": due, "backable": backable}

        steps = tourcost.build_settlement(
            [row("Ayesha", backable=300), row("Karim", backable=0.01), row("Nadia", due=100), row("Rafi", due=250.5)]
        )
        self.assertEqual(
            [(step["from"], step["to"], step["amount"]) for step in steps],
            [("Rafi", "Ayesha", 250.5), ("Nadia", "Ayesha", 49.5), ("Nadia", "Tour fund", 50.5)],
        )
        refund = tourcost.build_settlement([row("Ayesha", backable=20)])
        self.assertEqual((refund[0]["from"], refund[0]["to"], refund[0]["amount"]), ("Tour fund", "Ayesha", 20))
        self.assertEqual(tourcost.build_settlement([row("Ayesha")]), [])

    def test_quick_add_saves_to_the_chosen_tour(self):
        tour_id = self.create_tour()
        expense = {"category": "Food", "amount": "450", "expense_date": "2026-09-02", "notes": ""}
        saved = self.post("/expenses/quick-add", data={**expense, "tour_id": str(tour_id)})
        self.assertTrue(saved.headers["Location"].endswith(f"/tour/{tour_id}#expenses"))
        for bad_tour in ("", "9999"):
            self.assertEqual(self.post("/expenses/quick-add", data={**expense, "tour_id": bad_tour}).status_code, 302)
        with tourcost.get_db() as conn:
            rows = conn.execute("SELECT tour_id, amount FROM expenses").fetchall()
        self.assertEqual([tuple(row) for row in rows], [(tour_id, 450.0)])

    def test_plan_items_are_validated_and_protected(self):
        tour_id = self.create_tour()
        self.add_user("planner")
        self.add_user("guest")
        self.post("/logout")
        self.login("planner", "password123")
        item = {"title": "Tea garden walk", "plan_date": "2026-09-02", "start_time": "09:30", "notes": ""}
        self.post(f"/tour/{tour_id}/plan/add", data=item)
        for bad in ({"plan_date": "2026-10-01"}, {"start_time": "25:00"}, {"title": " "}):
            self.post(f"/tour/{tour_id}/plan/add", data={**item, **bad})

        def titles():
            with tourcost.get_db() as conn:
                return [row["title"] for row in conn.execute("SELECT title FROM itinerary_items")]

        self.assertEqual(titles(), ["Tea garden walk"])
        self.post("/logout")
        self.login("guest", "password123")
        self.post(f"/tour/{tour_id}/plan/1/edit", data={**item, "title": "Changed"})
        self.post(f"/tour/{tour_id}/plan/1/delete")
        self.assertEqual(titles(), ["Tea garden walk"])
        self.post("/logout")
        self.login("planner", "password123")
        self.post(f"/tour/{tour_id}/plan/1/edit", data={**item, "title": "Lake walk"})
        self.assertEqual(titles(), ["Lake walk"])
        self.post(f"/tour/{tour_id}/plan/1/delete")
        self.assertEqual(titles(), [])

    def test_duplicate_copies_setup_but_not_money_or_plan(self):
        tour_id = self.create_tour()
        self.post(f"/tour/{tour_id}/expenses/add", data={
            "category": "Hotel", "amount": "2400", "expense_date": "2026-09-02", "notes": ""})
        self.post(f"/tour/{tour_id}/payments/add", data={
            "traveller_name": "Nadia Islam", "amount": "100", "payment_date": "2026-09-01", "notes": ""})
        self.post(f"/tour/{tour_id}/plan/add", data={"title": "Walk", "plan_date": "2026-09-02"})
        self.post(f"/tour/{tour_id}/checklist/add", data={"label": "Book tickets"})
        toggled = self.post(f"/tour/{tour_id}/checklist/1/toggle", headers={"Accept": "application/json"})
        self.assertEqual(toggled.get_json(), {"is_done": True})

        copy = self.post(f"/tour/{tour_id}/duplicate")
        new_id = int(copy.headers["Location"].split("/")[-2])
        with tourcost.get_db() as conn:
            tour = conn.execute("SELECT * FROM tours WHERE id = ?", (new_id,)).fetchone()
            self.assertEqual(tour["title"], "Copy of Summer break")
            self.assertEqual(tour["traveller_name"], "Ayesha Rahman\nNadia Islam")
            self.assertEqual(tour["total_cost"], 0)
            for table in ("expenses", "tour_payments", "itinerary_items"):
                count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE tour_id = ?", (new_id,)).fetchone()[0]
                self.assertEqual(count, 0, table)
            checklist = conn.execute(
                "SELECT label, is_done FROM checklist_items WHERE tour_id = ?", (new_id,)).fetchall()
        self.assertEqual([tuple(row) for row in checklist], [("Book tickets", 0)])

    def test_insights_page_works_empty_and_with_spending(self):
        self.assertEqual(self.client.get("/insights").status_code, 200)
        tour_id = self.create_tour()
        self.post(f"/tour/{tour_id}/expenses/add", data={
            "category": "Hotel", "amount": "2400", "expense_date": "2026-09-02", "notes": ""})
        page = self.client.get("/insights")
        self.assertIn(b"Summer break", page.data)
        self.assertIn(b"2,400", page.data)

    def test_account_password_change_needs_the_current_password(self):
        self.add_user("nadia")
        self.post("/logout")
        self.login("nadia", "password123")
        change = {"full_name": "Nadia Islam", "new_password": "newpassword1"}
        wrong = self.post("/account", data={**change, "current_password": "nope"}, follow_redirects=True)
        self.assertIn(b"Current password is incorrect", wrong.data)
        self.post("/account", data={**change, "current_password": "password123"})
        user = tourcost.get_user_by_username("nadia")
        self.assertEqual(user["full_name"], "Nadia Islam")
        self.assertEqual(user["role"], "user")
        self.assertTrue(tourcost.check_password_hash(user["password_hash"], "newpassword1"))

    def test_sample_data_loads_into_a_fresh_database(self):
        with contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(Path(tourcost.__file__).with_name("seed.py")))
        with tourcost.get_db() as conn:
            tour = conn.execute("SELECT id, total_cost FROM tours").fetchone()
        self.assertEqual(tour["total_cost"], 40300)
        self.assertEqual(self.client.get(f"/tour/{tour['id']}").status_code, 200)

    def test_service_worker_covers_the_whole_site_and_skips_pages(self):
        worker = self.client.get("/sw.js")
        self.assertEqual(worker.status_code, 200)
        self.assertIn("javascript", worker.content_type)
        self.assertIn(b"offline.html", worker.data)
        worker.close()


    def add_expense(self, tour_id, **changes):
        data = {"category": "Food", "amount": "1000", "expense_date": "2026-09-02", "notes": "", **changes}
        return self.post(f"/tour/{tour_id}/expenses/add", data=data)

    def expense_rows(self):
        with tourcost.get_db() as conn:
            return [tuple(row) for row in conn.execute("SELECT amount, paid_by FROM expenses ORDER BY id")]

    def test_bill_paid_by_a_traveller_counts_towards_their_share(self):
        tour_id = self.create_tour()
        self.add_expense(tour_id, paid_by="Nadia Islam")
        self.add_expense(tour_id, amount="500")
        self.post(f"/tour/{tour_id}/payments/add", data={
            "traveller_name": "Ayesha Rahman", "amount": "300", "payment_date": "2026-09-01", "notes": ""})
        with tourcost.get_db() as conn:
            tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        payments, expenses = tourcost.get_tour_payments(tour_id), tourcost.get_tour_expenses(tour_id)
        balances = {row["name"]: row for row in tourcost.calculate_traveller_balances(tour, payments, expenses, 750)}
        self.assertEqual((balances["Nadia Islam"]["paid"], balances["Nadia Islam"]["backable"]), (1000, 250))
        self.assertEqual((balances["Ayesha Rahman"]["paid"], balances["Ayesha Rahman"]["due"]), (300, 450))
        money = tourcost.tour_money_flow(tour, payments, expenses)
        self.assertEqual((money["received"], money["spent"], money["in_hand"]), (300, 500, -200))
        self.assertEqual((money["direct"], money["contributed"], money["unmatched"]), (1000, 1300, 0))
        # Paying every settlement step brings both the group and the fund to zero.
        steps = tourcost.build_settlement(balances.values())
        self.assertEqual([(s["from"], s["to"], s["amount"]) for s in steps],
                         [("Ayesha Rahman", "Nadia Islam", 250), ("Ayesha Rahman", "Tour fund", 200)])

        page = self.client.get(f"/tour/{tour_id}").get_data(as_text=True)
        self.assertIn("Remind Ayesha Rahman on WhatsApp", page)
        self.assertNotIn("Remind Nadia Islam on WhatsApp", page)
        export = self.client.get(f"/tour/{tour_id}/expenses/export.csv").get_data(as_text=True)
        self.assertIn("Food,1000.0,Nadia Islam", export)
        self.assertIn("Food,500.0,Tour fund", export)

    def test_payer_must_be_on_the_tour_but_old_payers_are_kept(self):
        tour_id = self.create_tour()
        self.add_expense(tour_id, paid_by="Stranger")
        self.assertEqual(self.expense_rows(), [])
        self.add_expense(tour_id, paid_by="Nadia Islam")
        with tourcost.get_db() as conn:
            conn.execute("UPDATE tours SET traveller_name = ? WHERE id = ?", ("Ayesha Rahman\nRafi", tour_id))
        edit = {"category": "Food", "amount": "900", "expense_date": "2026-09-02", "notes": ""}
        self.post(f"/tour/{tour_id}/expenses/1/edit", data={**edit, "paid_by": "Nadia Islam"})
        self.assertEqual(self.expense_rows(), [(900, "Nadia Islam")])
        # A form without the field leaves the payer alone; a blank one means the fund.
        self.post(f"/tour/{tour_id}/expenses/1/edit", data=edit)
        self.assertEqual(self.expense_rows(), [(900, "Nadia Islam")])
        self.assertIn(b"no longer on this tour", self.client.get(f"/tour/{tour_id}").data)
        self.post(f"/tour/{tour_id}/expenses/1/edit", data={**edit, "paid_by": ""})
        self.assertEqual(self.expense_rows(), [(900, "")])

    def test_calendar_export_is_valid_and_escaped(self):
        tour_id = self.create_tour()
        self.post(f"/tour/{tour_id}/plan/add", data={
            "title": "Bus, then boat; " + "\u09ad\u09cd\u09b0\u09ae\u09a3 " * 12, "plan_date": "2026-09-04",
            "start_time": "23:30", "notes": "Gate 2\r\nBring ID"})
        self.post(f"/tour/{tour_id}/plan/add", data={"title": "Free day", "plan_date": "2026-09-02"})
        response = self.client.get(f"/tour/{tour_id}/plan.ics")
        self.assertEqual(response.mimetype, "text/calendar")
        self.assertTrue(all(len(line) <= 75 for line in response.data.split(b"\r\n")))
        text = response.get_data(as_text=True).replace("\r\n ", "")
        self.assertNotIn("\n", text.replace("\r\n", ""))
        self.assertEqual(text.count("BEGIN:VEVENT"), 3)
        self.assertIn("SUMMARY:Bus\\, then boat\\; ", text)
        self.assertIn("DESCRIPTION:Gate 2\\nBring ID", text)
        self.assertIn("DTSTART:20260904T233000\r\nDTEND:20260905T003000", text)
        self.assertIn("DTSTART;VALUE=DATE:20260901\r\nDTEND;VALUE=DATE:20260905", text)

    def test_monthly_limit_is_personal_and_validated(self):
        self.add_user("nadia")
        self.post("/personal-expenses/limit", data={"monthly_limit": "8000"})
        self.post("/personal-expenses/limit", data={"monthly_limit": "-5"})
        self.post("/personal-expenses/limit", data={"monthly_limit": "abc"})
        self.assertEqual(tourcost.get_user_by_username("superadmin")["monthly_limit"], 8000)
        self.assertEqual(tourcost.get_user_by_username("nadia")["monthly_limit"], 0)
        self.assertIn(b"limit this month", self.client.get("/personal-expenses").data)
        over = tourcost.personal_month_pace(900, 800)
        self.assertEqual((over["over_budget"], over["per_day"], over["budget_progress"]), (True, 0, 100))
        self.post("/personal-expenses/limit", data={"monthly_limit": ""})
        self.assertIn(b"Set limit", self.client.get("/personal-expenses").data)

    def test_backup_is_complete_and_for_super_admin_only(self):
        self.create_tour()
        backup = self.client.get("/backup.db")
        copy = Path(self.temp_dir.name) / "backup.db"
        copy.write_bytes(backup.data)
        conn = sqlite3.connect(copy)
        self.assertEqual(conn.execute("SELECT title FROM tours").fetchone()[0], "Summer break")
        conn.close()
        self.add_user("manager", "admin")
        self.post("/logout")
        self.login("manager", "password123")
        self.assertEqual(self.client.get("/backup.db").status_code, 302)

    def test_older_database_gains_the_new_columns(self):
        tour_id = self.create_tour()
        self.add_expense(tour_id)
        with tourcost.get_db() as conn:
            conn.execute("ALTER TABLE expenses DROP COLUMN paid_by")
            conn.execute("ALTER TABLE users DROP COLUMN monthly_limit")
        tourcost.init_db()
        self.assertEqual(self.expense_rows(), [(1000, "")])
        self.assertEqual(self.client.get(f"/tour/{tour_id}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
