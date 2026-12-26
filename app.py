from functools import wraps
from contextlib import contextmanager
from flask import (
    Flask, Response, flash, g, jsonify, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from markupsafe import Markup
import sqlite3
import calendar
import csv
import io
import math
import os
import secrets
import hmac
from pathlib import Path
from datetime import datetime, date, timedelta, timezone
from urllib.parse import urlsplit
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "tour_costs.db"

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.config.update(
    SECRET_KEY=os.environ.get("TOURCOST_SECRET_KEY", "dev-only-change-this-secret-key"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DEFAULT_SUPER_ADMIN_USERNAME = "superadmin"
DEFAULT_SUPER_ADMIN_PASSWORD = "SuperAdmin@123"
ALLOWED_ROLES = ("super_admin", "admin", "user")
CREATABLE_ROLES = ("admin", "user")
EXPENSE_CATEGORIES = (
    "transport",
    "hotel",
    "food",
    "activities",
    "visa",
    "shopping",
    "other",
)
PERSONAL_EXPENSE_CATEGORIES = (
    "Food & dining",
    "Transport",
    "Shopping",
    "Accommodation",
    "Activities",
    "Health",
    "Communication",
    "Gifts",
    "Other",
)
PAYMENT_METHODS = ("Cash", "Card", "Mobile banking", "Bank transfer", "Other")
CATEGORY_DETAILS = {
    "transport": {"label": "Transport", "description": "Tickets and local travel", "icon": "transport"},
    "hotel": {"label": "Hotel", "description": "Accommodation", "icon": "hotel"},
    "food": {"label": "Food", "description": "Meals and refreshments", "icon": "food"},
    "activities": {"label": "Activities", "description": "Tours and experiences", "icon": "activities"},
    "visa": {"label": "Visa", "description": "Permits and processing", "icon": "visa"},
    "shopping": {"label": "Shopping", "description": "Personal purchases", "icon": "shopping"},
    "other": {"label": "Other", "description": "Additional costs", "icon": "other"},
}


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tours (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                traveller_name TEXT NOT NULL,
                destination TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                travelers INTEGER NOT NULL,
                budget_limit REAL NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                total_cost REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        tour_columns = {row[1] for row in conn.execute("PRAGMA table_info(tours)").fetchall()}
        if "traveller_name" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN traveller_name TEXT NOT NULL DEFAULT ''")
        if "total_cost" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN total_cost REAL NOT NULL DEFAULT 0")
        if "transport_cost" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN transport_cost REAL NOT NULL DEFAULT 0")
        if "hotel_cost_per_night" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN hotel_cost_per_night REAL NOT NULL DEFAULT 0")
        if "hotel_nights" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN hotel_nights INTEGER NOT NULL DEFAULT 0")
        if "food_cost_per_person_per_day" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN food_cost_per_person_per_day REAL NOT NULL DEFAULT 0")
        if "food_days" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN food_days INTEGER NOT NULL DEFAULT 0")
        if "activities_cost" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN activities_cost REAL NOT NULL DEFAULT 0")
        if "visa_cost" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN visa_cost REAL NOT NULL DEFAULT 0")
        if "shopping_cost" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN shopping_cost REAL NOT NULL DEFAULT 0")
        if "other_cost" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN other_cost REAL NOT NULL DEFAULT 0")
        if "tax_percent" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN tax_percent REAL NOT NULL DEFAULT 0")
        if "contingency_percent" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN contingency_percent REAL NOT NULL DEFAULT 0")
        if "budget_limit" not in tour_columns:
            conn.execute("ALTER TABLE tours ADD COLUMN budget_limit REAL NOT NULL DEFAULT 0")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK(role IN ('super_admin', 'admin', 'user'))
            )
            """
        )
        expense_table_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'expenses'"
        ).fetchone()
        if expense_table_sql and "CHECK(category" in (expense_table_sql[0] or ""):
            conn.execute("ALTER TABLE expenses RENAME TO expenses_legacy")
            conn.execute(
                """
                CREATE TABLE expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tour_id INTEGER NOT NULL,
                    created_by_id INTEGER,
                    category TEXT NOT NULL,
                    amount REAL NOT NULL,
                    expense_date TEXT NOT NULL,
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(tour_id) REFERENCES tours(id) ON DELETE CASCADE,
                    FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE SET NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO expenses (id, tour_id, category, amount, expense_date, notes, created_at, updated_at)
                SELECT id, tour_id, category, amount, expense_date, notes, created_at, updated_at
                FROM expenses_legacy
                """
            )
            conn.execute("DROP TABLE expenses_legacy")
        else:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tour_id INTEGER NOT NULL,
                    created_by_id INTEGER,
                    category TEXT NOT NULL,
                    amount REAL NOT NULL,
                    expense_date TEXT NOT NULL,
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(tour_id) REFERENCES tours(id) ON DELETE CASCADE,
                    FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE SET NULL
                )
                """
            )
        expense_columns = {row[1] for row in conn.execute("PRAGMA table_info(expenses)").fetchall()}
        if "created_by_id" not in expense_columns:
            conn.execute("ALTER TABLE expenses ADD COLUMN created_by_id INTEGER")
        if "paid_by" not in expense_columns:
            # Blank means the shared tour fund paid.
            conn.execute("ALTER TABLE expenses ADD COLUMN paid_by TEXT NOT NULL DEFAULT ''")
        user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "monthly_limit" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN monthly_limit REAL NOT NULL DEFAULT 0")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS personal_expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                tour_id INTEGER,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                expense_date TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'Cash',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(tour_id) REFERENCES tours(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_personal_expenses_user_date ON personal_expenses(user_id, expense_date DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_expenses_tour_date ON expenses(tour_id, expense_date DESC)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tour_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tour_id INTEGER NOT NULL,
                created_by_id INTEGER,
                traveller_name TEXT NOT NULL,
                amount REAL NOT NULL,
                payment_date TEXT NOT NULL,
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(tour_id) REFERENCES tours(id) ON DELETE CASCADE,
                FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tour_payments_tour_date ON tour_payments(tour_id, payment_date DESC)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS itinerary_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tour_id INTEGER NOT NULL,
                created_by_id INTEGER,
                plan_date TEXT NOT NULL,
                start_time TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(tour_id) REFERENCES tours(id) ON DELETE CASCADE,
                FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_itinerary_tour_date ON itinerary_items(tour_id, plan_date, start_time)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS checklist_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tour_id INTEGER NOT NULL,
                created_by_id INTEGER,
                label TEXT NOT NULL,
                is_done INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(tour_id) REFERENCES tours(id) ON DELETE CASCADE,
                FOREIGN KEY(created_by_id) REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_checklist_tour ON checklist_items(tour_id, id)")
        now = datetime.now().isoformat(timespec="seconds")
        default_super_admin = conn.execute(
            "SELECT id FROM users WHERE username = ? LIMIT 1",
            (DEFAULT_SUPER_ADMIN_USERNAME,),
        ).fetchone()
        if not default_super_admin:
            admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'super_admin'").fetchone()[0]
            if admin_count == 0:
                conn.execute(
                    """
                    INSERT INTO users (username, full_name, password_hash, role, created_at, updated_at)
                    VALUES (?, ?, ?, 'super_admin', ?, ?)
                    """,
                    (
                        DEFAULT_SUPER_ADMIN_USERNAME,
                        "Super Admin",
                        generate_password_hash(DEFAULT_SUPER_ADMIN_PASSWORD),
                        now,
                        now,
                    ),
                )


def safe_float(value, default=0.0):
    try:
        number = float(value or default)
        return max(number, 0.0) if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def safe_int(value, default=0):
    try:
        return max(int(value or default), 0)
    except (TypeError, ValueError):
        return default


def valid_iso_date(value):
    try:
        return bool(value) and date.fromisoformat(value) is not None
    except (TypeError, ValueError):
        return False


def get_traveller_names(tour):
    if not tour:
        return []
    keys = tour.keys() if hasattr(tour, "keys") else ()
    if "traveller_names" in keys:
        return list(tour["traveller_names"])
    return [name.strip() for name in (tour["traveller_name"] or "").splitlines() if name.strip()]


def form_to_data(form):
    travelers = max(safe_int(form.get("travelers"), 1), 1)
    submitted_names = form.getlist("traveller_names")
    # Accept the original single-name field from older clients and tests.
    if not submitted_names and form.get("traveller_name") is not None:
        submitted_names = [form.get("traveller_name", "")]
    traveller_names = [" ".join(name.strip().split()) for name in submitted_names]
    return {
        "title": form.get("title", "").strip(),
        "traveller_names": traveller_names,
        "traveller_name": "\n".join(traveller_names),
        "destination": form.get("destination", "").strip(),
        "start_date": form.get("start_date", "").strip(),
        "end_date": form.get("end_date", "").strip(),
        "travelers": travelers,
        "budget_limit": safe_float(form.get("budget_limit")),
        "notes": form.get("notes", "").strip(),
    }


def expense_form_to_data(form):
    return {
        # Keep the user's capitalization while removing accidental extra spaces.
        "category": " ".join(form.get("category", "").strip().split()),
        "amount": safe_float(form.get("amount")),
        "expense_date": form.get("expense_date", "").strip(),
        "notes": form.get("notes", "").strip(),
    }


def tour_expense_form_to_data(form):
    data = expense_form_to_data(form)
    data["paid_by"] = " ".join(form.get("paid_by", "").split())
    return data


def validate_tour_expense(data, tour, current_paid_by=""):
    errors = validate_expense(data)
    # A traveller who has since left the tour may stay on their old expense.
    if data["paid_by"] and data["paid_by"] not in (*get_traveller_names(tour), current_paid_by):
        errors.append("Choose who paid from this tour's travellers.")
    return errors


def personal_expense_form_to_data(form):
    tour_id = safe_int(form.get("tour_id")) or None
    return {
        "tour_id": tour_id,
        "category": " ".join(form.get("category", "").strip().split()),
        "amount": safe_float(form.get("amount")),
        "expense_date": form.get("expense_date", "").strip(),
        "payment_method": form.get("payment_method", "Cash").strip(),
        "notes": form.get("notes", "").strip(),
    }


def tour_payment_form_to_data(form):
    return {
        "traveller_name": " ".join(form.get("traveller_name", "").strip().split()),
        "amount": safe_float(form.get("amount")),
        "payment_date": form.get("payment_date", "").strip(),
        "notes": form.get("notes", "").strip(),
    }


def validate_tour(data):
    errors = []
    if not data["title"]:
        errors.append("Tour title is required.")
    elif len(data["title"]) > 120:
        errors.append("Tour title must be 120 characters or fewer.")
    if len(data["traveller_names"]) != data["travelers"]:
        errors.append("Enter one traveller name for each traveler.")
    elif any(not name for name in data["traveller_names"]):
        errors.append("Every traveller name is required.")
    elif any(len(name) > 120 for name in data["traveller_names"]):
        errors.append("Each traveller name must be 120 characters or fewer.")
    if not data["destination"]:
        errors.append("Destination is required.")
    elif len(data["destination"]) > 120:
        errors.append("Destination must be 120 characters or fewer.")
    if not valid_iso_date(data["start_date"]) or not valid_iso_date(data["end_date"]):
        errors.append("Start date and end date are required.")
    elif data["end_date"] < data["start_date"]:
        errors.append("End date cannot be before start date.")
    if data["travelers"] < 1:
        errors.append("At least one traveler is required.")
    elif data["travelers"] > 10000:
        errors.append("Travelers cannot exceed 10,000.")
    if data["budget_limit"] > 1_000_000_000:
        errors.append("Budget target cannot exceed 1,000,000,000.")
    if len(data["notes"]) > 1000:
        errors.append("Tour notes must be 1,000 characters or fewer.")
    return errors


def validate_expense(data):
    errors = []
    if not data["category"]:
        errors.append("Expense category is required.")
    elif len(data["category"]) > 60:
        errors.append("Expense category must be 60 characters or fewer.")
    if data["amount"] <= 0 or data["amount"] > 1_000_000_000:
        errors.append("Expense amount must be between 0.01 and 1,000,000,000.")
    if not valid_iso_date(data["expense_date"]):
        errors.append("Expense date is required.")
    if len(data["notes"]) > 500:
        errors.append("Expense notes must be 500 characters or fewer.")
    return errors


def itinerary_form_to_data(form):
    return {
        "plan_date": form.get("plan_date", "").strip(),
        "start_time": form.get("start_time", "").strip(),
        "title": " ".join(form.get("title", "").split()),
        "notes": form.get("notes", "").strip(),
    }


def validate_itinerary_item(data, tour):
    errors = []
    if not data["title"]:
        errors.append("Plan title is required.")
    elif len(data["title"]) > 120:
        errors.append("Plan title must be 120 characters or fewer.")
    if not valid_iso_date(data["plan_date"]):
        errors.append("Choose a day for this plan.")
    elif not tour["start_date"] <= data["plan_date"] <= tour["end_date"]:
        errors.append("The day must fall within the tour dates.")
    if data["start_time"]:
        try:
            datetime.strptime(data["start_time"], "%H:%M")
        except ValueError:
            errors.append("Enter a valid time, or leave it blank.")
    if len(data["notes"]) > 500:
        errors.append("Plan notes must be 500 characters or fewer.")
    return errors


def validate_tour_payment(data, traveller_names):
    errors = []
    if not data["traveller_name"] or data["traveller_name"] not in traveller_names:
        errors.append("Choose a valid traveller from this tour.")
    if data["amount"] <= 0 or data["amount"] > 1_000_000_000:
        errors.append("Payment amount must be between 0.01 and 1,000,000,000.")
    if not valid_iso_date(data["payment_date"]):
        errors.append("Payment date is required.")
    if len(data["notes"]) > 500:
        errors.append("Payment notes must be 500 characters or fewer.")
    return errors


def validate_personal_expense(data, conn):
    errors = validate_expense(data)
    if data["payment_method"] not in PAYMENT_METHODS:
        errors.append("Choose a valid payment method.")
    if data["tour_id"]:
        tour = conn.execute("SELECT id FROM tours WHERE id = ?", (data["tour_id"],)).fetchone()
        if not tour:
            errors.append("The selected tour no longer exists.")
    return errors


def legacy_cost_total(tour):
    travelers = max(int(tour["travelers"]), 1)
    transport_total = float(tour["transport_cost"] or 0)
    hotel_total = float(tour["hotel_cost_per_night"] or 0) * int(tour["hotel_nights"] or 0)
    food_total = float(tour["food_cost_per_person_per_day"] or 0) * int(tour["food_days"] or 0) * travelers
    extras_total = (
        float(tour["activities_cost"] or 0)
        + float(tour["visa_cost"] or 0)
        + float(tour["shopping_cost"] or 0)
        + float(tour["other_cost"] or 0)
    )
    base_total = transport_total + hotel_total + food_total + extras_total
    if base_total <= 0:
        return 0.0
    tax_amount = base_total * float(tour["tax_percent"] or 0) / 100
    contingency_amount = (base_total + tax_amount) * float(tour["contingency_percent"] or 0) / 100
    return base_total + tax_amount + contingency_amount


def sync_tour_total(conn, tour_id):
    total = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE tour_id = ?",
        (tour_id,),
    ).fetchone()[0]
    conn.execute("UPDATE tours SET total_cost = ?, updated_at = ? WHERE id = ?", (float(total or 0), datetime.now().isoformat(timespec="seconds"), tour_id))


def get_tour_expenses(tour_id):
    with get_db() as conn:
        return conn.execute(
            """
            SELECT expenses.*, users.full_name AS added_by_name, users.username AS added_by_username
            FROM expenses
            LEFT JOIN users ON users.id = expenses.created_by_id
            WHERE expenses.tour_id = ?
            ORDER BY expenses.expense_date DESC, expenses.id DESC
            """,
            (tour_id,),
        ).fetchall()


def get_tour_payments(tour_id):
    with get_db() as conn:
        return conn.execute(
            """
            SELECT tour_payments.*, users.full_name AS added_by_name,
                   users.username AS added_by_username
            FROM tour_payments
            LEFT JOIN users ON users.id = tour_payments.created_by_id
            WHERE tour_payments.tour_id = ?
            ORDER BY tour_payments.payment_date DESC, tour_payments.id DESC
            """,
            (tour_id,),
        ).fetchall()


def calculate_traveller_balances(tour, payments, expenses, per_person_cost):
    """What each traveller has put in: money given to the fund plus bills they paid themselves."""
    paid_by_traveller = {}
    for expense in expenses:
        name = expense["paid_by"]
        if name:
            paid_by_traveller[name] = paid_by_traveller.get(name, 0.0) + float(expense["amount"])
    for payment in payments:
        name = payment["traveller_name"]
        paid_by_traveller[name] = paid_by_traveller.get(name, 0.0) + float(payment["amount"])

    share = round(float(per_person_cost or 0), 2)
    balances = []
    for name in get_traveller_names(tour):
        paid = round(paid_by_traveller.get(name, 0.0), 2)
        balances.append(
            {
                "name": name,
                "share": share,
                "paid": paid,
                "due": round(max(share - paid, 0), 2),
                "backable": round(max(paid - share, 0), 2),
            }
        )
    return balances


def tour_money_flow(tour, payments, expenses):
    """Split tour money into the shared fund and bills travellers paid directly."""
    names = get_traveller_names(tour)
    received = sum(float(payment["amount"]) for payment in payments)
    direct = sum(float(expense["amount"]) for expense in expenses if expense["paid_by"])
    spent = sum(float(expense["amount"]) for expense in expenses if not expense["paid_by"])
    unmatched = sum(float(row["amount"]) for row in payments if row["traveller_name"] not in names)
    unmatched += sum(float(row["amount"]) for row in expenses if row["paid_by"] and row["paid_by"] not in names)
    return {
        "received": received,
        "direct": direct,
        "contributed": received + direct,
        "spent": spent,
        "in_hand": round(received - spent, 2),
        "unmatched": unmatched,
    }


def due_reminder(tour, balance):
    """Friendly message an organiser can send to one traveller."""
    return (
        f"Hi {balance['name']}, your share of {tour['title']} is ৳{balance['share']:,.2f}. "
        f"You have paid ৳{balance['paid']:,.2f}, so ৳{balance['due']:,.2f} is still due. Thank you!"
    )


def calendar_text(value):
    """Escape a value for an iCalendar text property."""
    value = str(value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return value.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")


def fold_calendar_line(line):
    """iCalendar lines may hold 75 bytes; longer ones continue after a space."""
    parts, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 74:
            parts.append(current)
            current, size = "", 0
        current += char
        size += width
    return "\r\n ".join([*parts, current])


def build_calendar(tour, itinerary):
    """The trip as an all-day event, plus one event for every planned item."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    day = lambda value, offset=0: (date.fromisoformat(value) + timedelta(days=offset)).strftime("%Y%m%d")

    def event(uid, title, notes, times):
        return [
            "BEGIN:VEVENT", f"UID:{uid}@tourcost", f"DTSTAMP:{stamp}", *times,
            f"SUMMARY:{calendar_text(title)}", f"LOCATION:{calendar_text(tour['destination'])}",
            *([f"DESCRIPTION:{calendar_text(notes)}"] if notes else []), "END:VEVENT",
        ]

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TourCost Pro//Trip plan//EN", "CALSCALE:GREGORIAN"]
    lines += event(f"tour-{tour['id']}", tour["title"], tour["notes"], [
        f"DTSTART;VALUE=DATE:{day(tour['start_date'])}", f"DTEND;VALUE=DATE:{day(tour['end_date'], 1)}",
    ])
    for item in itinerary:
        if item["start_time"]:
            # No time zone: a 9:00 bus stays at 9:00 wherever the phone is.
            start = datetime.fromisoformat(f"{item['plan_date']}T{item['start_time']}")
            times = [f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + timedelta(hours=1):%Y%m%dT%H%M%S}"]
        else:
            times = [f"DTSTART;VALUE=DATE:{day(item['plan_date'])}", f"DTEND;VALUE=DATE:{day(item['plan_date'], 1)}"]
        lines += event(f"plan-{item['id']}", item["title"], item["notes"], times)
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_calendar_line(line) for line in lines) + "\r\n"


def build_settlement(balances):
    """Match travellers who owe money with travellers who overpaid.

    Largest amounts are matched first. Anything that cannot be matched
    between two travellers goes through the shared tour fund.
    """
    # Work in whole paisa so repeated subtraction cannot leave float dust, and
    # ignore anything under one taka, which is only rounding from the split.
    debtors = [[row["name"], round(row["due"] * 100)] for row in balances if row["due"] >= 1]
    creditors = [[row["name"], round(row["backable"] * 100)] for row in balances if row["backable"] >= 1]
    debtors.sort(key=lambda row: row[1], reverse=True)
    creditors.sort(key=lambda row: row[1], reverse=True)
    steps = []
    while debtors and creditors:
        amount = min(debtors[0][1], creditors[0][1])
        steps.append({"from": debtors[0][0], "to": creditors[0][0], "amount": amount / 100, "kind": "transfer"})
        debtors[0][1] -= amount
        creditors[0][1] -= amount
        if not debtors[0][1]:
            debtors.pop(0)
        if not creditors[0][1]:
            creditors.pop(0)
    steps.extend({"from": name, "to": "Tour fund", "amount": amount / 100, "kind": "collect"} for name, amount in debtors)
    steps.extend({"from": "Tour fund", "to": name, "amount": amount / 100, "kind": "refund"} for name, amount in creditors)
    return steps


def daily_spending(tour, expenses):
    """Group shared expenses into one bar per trip day, plus before/after buckets."""
    start = date.fromisoformat(tour["start_date"])
    end = date.fromisoformat(tour["end_date"])
    totals = {}
    before = after = 0.0
    for expense in expenses:
        day, amount = expense["expense_date"], float(expense["amount"])
        if day < tour["start_date"]:
            before += amount
        elif day > tour["end_date"]:
            after += amount
        else:
            totals[day] = totals.get(day, 0.0) + amount
    bars = []
    if before:
        bars.append({"label": "Before", "title": "Before the trip", "amount": before})
    # Very long tours only list days that have spending, to stay readable.
    day_count = (end - start).days + 1
    for offset in range(min(day_count, 3660)):
        current = start + timedelta(days=offset)
        amount = totals.get(current.isoformat(), 0.0)
        if amount or day_count <= 31:
            bars.append({
                "label": str(current.day),
                "title": f"Day {offset + 1}, {current.day} {current.strftime('%b')}",
                "amount": amount,
            })
    if after:
        bars.append({"label": "After", "title": "After the trip", "amount": after})
    peak = max((bar["amount"] for bar in bars), default=0)
    for bar in bars:
        bar["percent"] = bar["amount"] / peak * 100 if peak else 0
        bar["is_peak"] = bool(peak and bar["amount"] == peak)
    return bars


def share_summary(tour, costs, insights, contributed, balances):
    """Plain-text trip summary that travellers can paste into a group chat."""
    lines = [
        tour["title"],
        f"{tour['destination']}, {format_date_range(tour['start_date'], tour['end_date'])}",
        "",
        f"Total spent: ৳{costs['grand_total']:,.2f}",
        f"Per person: ৳{costs['per_person']:,.2f} ({tour['travelers']} travellers)",
        f"Paid by travellers: ৳{contributed:,.2f}",
    ]
    if insights["budget_limit"] > 0:
        lines.append(f"Budget: ৳{insights['budget_limit']:,.2f} ({insights['budget_percent']:.0f}% used)")
    steps = build_settlement(balances)
    if steps:
        lines += ["", "To settle up:"]
        lines += [f"{step['from']} pays {step['to']} ৳{step['amount']:,.2f}" for step in steps]
    return "\n".join(lines)


def get_user_by_id(user_id):
    with get_db() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    with get_db() as conn:
        return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def can_manage_tour_record(record):
    if not g.current_user:
        return False
    return (
        g.current_user["role"] in ("super_admin", "admin")
        or record["created_by_id"] == g.current_user["id"]
    )


def personal_expense_query(user_id):
    month = request.args.get("month", "").strip()
    category = request.args.get("category", "").strip()
    tour_filter = request.args.get("tour_id", "").strip()
    tour_id = safe_int(tour_filter) or None
    q = request.args.get("q", "").strip()
    clauses = ["personal_expenses.user_id = ?"]
    params = [user_id]
    if month and len(month) == 7 and valid_iso_date(f"{month}-01"):
        clauses.append("substr(personal_expenses.expense_date, 1, 7) = ?")
        params.append(month)
    else:
        month = ""
    if category:
        clauses.append("personal_expenses.category = ?")
        params.append(category)
    if tour_filter == "unlinked":
        clauses.append("personal_expenses.tour_id IS NULL")
    elif tour_id:
        clauses.append("personal_expenses.tour_id = ?")
        params.append(tour_id)
    if q:
        clauses.append("(personal_expenses.notes LIKE ? OR personal_expenses.category LIKE ?)")
        params.extend((f"%{q}%", f"%{q}%"))
    return " AND ".join(clauses), params, {
        "month": month,
        "category": category,
        "tour_id": "unlinked" if tour_filter == "unlinked" else tour_id,
        "q": q,
    }


def format_date(value, with_year=True):
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return value or ""
    return f"{parsed.day} {parsed.strftime('%b %Y' if with_year else '%b')}"


def format_date_range(start, end):
    if start == end:
        return format_date(start)
    if start[:7] == end[:7]:
        return f"{int(start[8:10])}–{format_date(end)}"
    return f"{format_date(start, start[:4] != end[:4])} – {format_date(end)}"


@app.template_filter("taka")
def taka(value, decimals=2):
    amount = float(value or 0)
    sign = "−" if amount < 0 else ""
    return Markup(f"{sign}&#2547;{abs(amount):,.{int(decimals)}f}")


app.add_template_filter(format_date, "nice_date")
app.add_template_global(format_date_range, "date_range")


@app.template_filter("weekday")
def weekday(value):
    return date.fromisoformat(value).strftime("%A")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.current_user:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapped


def super_admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.current_user or g.current_user["role"] != "super_admin":
            flash("Super admin access is required.", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped


def user_manager_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.current_user or g.current_user["role"] not in ("super_admin", "admin"):
            flash("Administrator access is required.", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.before_request
def protect_from_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        supplied = request.form.get("csrf_token", "") or request.headers.get("X-CSRF-Token", "")
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            session.pop("csrf_token", None)
            get_csrf_token()
            flash("That form expired. Please try again; your page has been refreshed safely.", "warning")
            referrer = urlsplit(request.referrer or "")
            if referrer.netloc == request.host:
                location = referrer.path or "/"
                if referrer.query:
                    location = f"{location}?{referrer.query}"
                return redirect(location)
            return redirect(url_for("dashboard" if session.get("user_id") else "login"))


@app.before_request
def load_current_user():
    g.current_user = None
    user_id = session.get("user_id")
    if user_id:
        g.current_user = get_user_by_id(user_id)
        if g.current_user is None:
            session.clear()


@app.context_processor
def inject_user_state():
    current_user = g.current_user
    return {
        "current_user": current_user,
        "is_logged_in": current_user is not None,
        "is_super_admin": bool(current_user and current_user["role"] == "super_admin"),
        "can_manage_users": bool(current_user and current_user["role"] in ("super_admin", "admin")),
        "csrf_token": get_csrf_token,
    }


def calculate_costs(tour):
    travelers = max(int(tour["travelers"]), 1)
    category_totals = {category: 0.0 for category in EXPENSE_CATEGORIES}
    recorded_category_totals = {}
    expense_count = 0
    if "id" in tour.keys():
        with get_db() as conn:
            expense_rows = conn.execute(
                "SELECT category, amount FROM expenses WHERE tour_id = ? ORDER BY id",
                (tour["id"],),
            ).fetchall()
        expense_count = len(expense_rows)
        for row in expense_rows:
            category_label = " ".join((row["category"] or "").strip().split())
            category = category_label.casefold()
            amount = float(row["amount"] or 0)
            if not category:
                continue
            if category in category_totals:
                category_totals[category] += amount
            category_details = CATEGORY_DETAILS.get(category)
            recorded_category = recorded_category_totals.setdefault(
                category,
                {
                    "label": category_label,
                    "description": category_details["description"] if category_details else "Custom category",
                    "icon": category_details["icon"] if category_details else "tag",
                    "style": category if category_details else "custom",
                    "amount": 0.0,
                },
            )
            recorded_category["amount"] += amount

    if expense_count:
        category_breakdown = list(recorded_category_totals.values())
        expense_total = sum(category["amount"] for category in category_breakdown)
    else:
        category_totals = {
            "transport": float(tour["transport_cost"] or 0),
            "hotel": float(tour["hotel_cost_per_night"] or 0) * int(tour["hotel_nights"] or 0),
            "food": float(tour["food_cost_per_person_per_day"] or 0) * int(tour["food_days"] or 0) * travelers,
            "activities": float(tour["activities_cost"] or 0),
            "visa": float(tour["visa_cost"] or 0),
            "shopping": float(tour["shopping_cost"] or 0),
            "other": float(tour["other_cost"] or 0),
        }
        expense_total = sum(category_totals.values())
        category_breakdown = [
            {
                "label": CATEGORY_DETAILS[category]["label"],
                "description": CATEGORY_DETAILS[category]["description"],
                "icon": CATEGORY_DETAILS[category]["icon"],
                "style": category,
                "amount": amount,
            }
            for category, amount in category_totals.items()
            if amount > 0
        ]

        # Older tours may only have a saved total without individual category values.
        stored_total = float(tour["total_cost"] or 0)
        if not category_breakdown and stored_total > 0:
            category_breakdown = [{
                "label": "Other",
                "description": "Saved tour cost",
                "icon": CATEGORY_DETAILS["other"]["icon"],
                "style": "other",
                "amount": stored_total,
            }]

    if expense_total > 0:
        base_total = expense_total
        grand_total = expense_total
        tax_amount = 0.0
        contingency_amount = 0.0
    else:
        stored_total = float(tour["total_cost"] or 0)
        base_total = stored_total
        grand_total = stored_total if stored_total > 0 else legacy_cost_total(tour)
        tax_amount = 0.0
        contingency_amount = 0.0
    return {
        "transport_total": category_totals["transport"],
        "hotel_total": category_totals["hotel"],
        "food_total": category_totals["food"],
        "activities_total": category_totals["activities"],
        "visa_total": category_totals["visa"],
        "shopping_total": category_totals["shopping"],
        "other_total": category_totals["other"],
        "category_breakdown": category_breakdown,
        "base_total": base_total,
        "tax_amount": tax_amount,
        "contingency_amount": contingency_amount,
        "grand_total": grand_total,
        "per_person": grand_total / travelers,
        "expense_count": expense_count,
    }


def get_tour_insights(tour, grand_total=None):
    """Return presentation-friendly schedule and budget health information."""
    today = date.today()
    start = date.fromisoformat(tour["start_date"])
    end = date.fromisoformat(tour["end_date"])
    if today < start:
        status, status_label = "upcoming", "Upcoming"
        timing_label = f"Starts in {(start - today).days} day{'s' if (start - today).days != 1 else ''}"
    elif today > end:
        status, status_label = "completed", "Completed"
        timing_label = f"Ended {(today - end).days} day{'s' if (today - end).days != 1 else ''} ago"
    else:
        status, status_label = "active", "In progress"
        timing_label = "Happening now"

    total = float(grand_total if grand_total is not None else calculate_costs(tour)["grand_total"])
    budget_limit = float(tour["budget_limit"] or 0) if "budget_limit" in tour.keys() else 0.0
    budget_remaining = budget_limit - total if budget_limit > 0 else None
    budget_percent = (total / budget_limit * 100) if budget_limit > 0 else 0.0
    duration_days = (end - start).days + 1
    days_gone = min(max((today - start).days + 1, 0), duration_days)
    # Today still needs money, so it counts as a remaining day.
    days_left = min(max((end - today).days + 1, 0), duration_days)
    daily_allowance = None
    if budget_remaining is not None and budget_remaining > 0 and days_left:
        daily_allowance = budget_remaining / days_left
    return {
        "days_gone": days_gone,
        "days_left": days_left,
        "time_percent": days_gone / duration_days * 100,
        "daily_allowance": daily_allowance,
        "status": status,
        "status_label": status_label,
        "timing_label": timing_label,
        "duration_days": duration_days,
        "budget_limit": budget_limit,
        "budget_remaining": budget_remaining,
        "budget_percent": budget_percent,
        "budget_progress": min(budget_percent, 100),
        "over_budget": bool(budget_remaining is not None and budget_remaining < 0),
    }


def quick_add_tours():
    """Tours offered in the global add-expense sheet, current trips first."""
    today = date.today().isoformat()
    with get_db() as conn:
        return conn.execute(
            """
            SELECT id, title, traveller_name FROM tours
            ORDER BY CASE WHEN start_date <= ? AND end_date >= ? THEN 0
                          WHEN start_date > ? THEN 1 ELSE 2 END, id DESC
            """,
            (today, today, today),
        ).fetchall()


def tour_outstanding(tour, costs):
    """Money travellers still owe towards their share of a tour."""
    balances = calculate_traveller_balances(
        tour, get_tour_payments(tour["id"]), get_tour_expenses(tour["id"]), costs["per_person"]
    )
    return sum(row["due"] for row in balances)


@app.context_processor
def inject_helpers():
    return {
        "quick_add_tours": quick_add_tours,
        "today_iso": date.today().isoformat(),
        "EXPENSE_CATEGORY_DETAILS": CATEGORY_DETAILS,
        "PERSONAL_CATEGORIES": PERSONAL_EXPENSE_CATEGORIES,
        "PAYMENT_METHODS": PAYMENT_METHODS,
        "calculate_costs": calculate_costs,
        "get_tour_insights": get_tour_insights,
        "get_traveller_names": get_traveller_names,
        "can_manage_tour_record": can_manage_tour_record,
    }


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['full_name']}.", "success")
            next_url = request.args.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "danger")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("login"))


@app.route("/users", methods=["GET", "POST"])
@login_required
@user_manager_required
def manage_users():
    allowed_roles = CREATABLE_ROLES if g.current_user["role"] == "super_admin" else ("user",)
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        full_name = request.form.get("full_name", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "user")

        errors = []
        if not username:
            errors.append("Username is required.")
        if not full_name:
            errors.append("Full name is required.")
        if not password or len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if role not in allowed_roles:
            errors.append("You do not have permission to create that account type.")
        if username and get_user_by_username(username):
            errors.append("Username already exists.")

        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            now = datetime.now().isoformat(timespec="seconds")
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO users (username, full_name, password_hash, role, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (username, full_name, generate_password_hash(password), role, now, now),
                )
            flash(f"{role.replace('_', ' ').title()} account created successfully.", "success")
            return redirect(url_for("manage_users"))

    with get_db() as conn:
        users = conn.execute(
            "SELECT * FROM users ORDER BY CASE role WHEN 'super_admin' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, id ASC"
        ).fetchall()
    editable_user_ids = {
        user["id"] for user in users
        if g.current_user["role"] == "super_admin" or user["role"] == "user"
    }
    return render_template(
        "users.html",
        users=users,
        creatable_roles=allowed_roles,
        editable_user_ids=editable_user_ids,
    )


@app.route("/users/<int:user_id>/edit", methods=["POST"])
@login_required
@user_manager_required
def edit_user_account(user_id):
    username = request.form.get("username", "").strip().lower()
    password = request.form.get("password", "")

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not user:
            flash("User account not found.", "danger")
            return redirect(url_for("manage_users"))
        if g.current_user["role"] == "admin" and user["role"] != "user":
            flash("Administrators can only update standard user accounts.", "danger")
            return redirect(url_for("manage_users"))

        errors = []
        if not username:
            errors.append("Username is required.")
        elif len(username) > 60:
            errors.append("Username must be 60 characters or fewer.")
        duplicate = conn.execute(
            "SELECT id FROM users WHERE LOWER(username) = ? AND id != ? LIMIT 1",
            (username, user_id),
        ).fetchone()
        if duplicate:
            errors.append("Username already exists.")
        if password and len(password) < 8:
            errors.append("New password must be at least 8 characters.")

        if errors:
            for error in errors:
                flash(error, "danger")
            return redirect(url_for("manage_users"))

        now = datetime.now().isoformat(timespec="seconds")
        if password:
            conn.execute(
                "UPDATE users SET username = ?, password_hash = ?, updated_at = ? WHERE id = ?",
                (username, generate_password_hash(password), now, user_id),
            )
        else:
            conn.execute(
                "UPDATE users SET username = ?, updated_at = ? WHERE id = ?",
                (username, now, user_id),
            )

    flash(f"Login details updated for {user['full_name']}.", "success")
    return redirect(url_for("manage_users"))


@app.route("/")
@login_required
def dashboard():
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip().lower()
    sort = request.args.get("sort", "newest").strip().lower()
    if status_filter not in ("all", "upcoming", "active", "completed"):
        status_filter = "all"
    if sort not in ("newest", "soonest", "cost_high", "cost_low", "title"):
        sort = "newest"
    with get_db() as conn:
        if q:
            tours = conn.execute(
                "SELECT * FROM tours WHERE title LIKE ? OR destination LIKE ? OR traveller_name LIKE ? ORDER BY id DESC",
                (f"%{q}%", f"%{q}%", f"%{q}%"),
            ).fetchall()
        else:
            tours = conn.execute("SELECT * FROM tours ORDER BY id DESC").fetchall()

    tour_items = []
    for tour in tours:
        costs = calculate_costs(tour)
        insights = get_tour_insights(tour, costs["grand_total"])
        if status_filter != "all" and insights["status"] != status_filter:
            continue
        tour_items.append({
            "tour": tour,
            "costs": costs,
            "insights": insights,
            "outstanding": tour_outstanding(tour, costs),
        })

    # Highlight the trip happening now, otherwise the next one to start.
    featured = None
    if not q and status_filter == "all":
        current = [item for item in tour_items if item["insights"]["status"] == "active"]
        upcoming = [item for item in tour_items if item["insights"]["status"] == "upcoming"]
        featured = min(current or upcoming, key=lambda item: item["tour"]["start_date"], default=None)

    if sort == "soonest":
        tour_items.sort(key=lambda item: (item["tour"]["start_date"], item["tour"]["id"]))
    elif sort == "cost_high":
        tour_items.sort(key=lambda item: item["costs"]["grand_total"], reverse=True)
    elif sort == "cost_low":
        tour_items.sort(key=lambda item: item["costs"]["grand_total"])
    elif sort == "title":
        tour_items.sort(key=lambda item: item["tour"]["title"].casefold())
    else:
        tour_items.sort(key=lambda item: item["tour"]["id"], reverse=True)

    total_budget = sum(item["costs"]["grand_total"] for item in tour_items)
    total_travelers = sum(int(item["tour"]["travelers"]) for item in tour_items)
    with get_db() as conn:
        current_month = date.today().strftime("%Y-%m")
        personal_month_total = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM personal_expenses WHERE user_id = ? AND substr(expense_date, 1, 7) = ?",
            (g.current_user["id"], current_month),
        ).fetchone()[0]
    return render_template(
        "dashboard.html",
        tour_items=tour_items,
        featured=featured,
        total_outstanding=sum(item["outstanding"] for item in tour_items),
        q=q,
        status_filter=status_filter,
        sort=sort,
        total_budget=total_budget,
        total_travelers=total_travelers,
        personal_month_total=float(personal_month_total or 0),
    )


@app.route("/personal-expenses", methods=["GET", "POST"])
@login_required
def personal_expenses():
    with get_db() as conn:
        if request.method == "POST":
            data = personal_expense_form_to_data(request.form)
            errors = validate_personal_expense(data, conn)
            if errors:
                for error in errors:
                    flash(error, "danger")
            else:
                now = datetime.now().isoformat(timespec="seconds")
                conn.execute(
                    """
                    INSERT INTO personal_expenses (
                        user_id, tour_id, category, amount, expense_date,
                        payment_method, notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        g.current_user["id"], data["tour_id"], data["category"],
                        data["amount"], data["expense_date"], data["payment_method"],
                        data["notes"], now, now,
                    ),
                )
                flash("Personal expense added to your private ledger.", "success")
                return redirect(url_for("personal_expenses"))

        where_sql, params, filters = personal_expense_query(g.current_user["id"])
        expenses = conn.execute(
            f"""
            SELECT personal_expenses.*, tours.title AS tour_title
            FROM personal_expenses
            LEFT JOIN tours ON tours.id = personal_expenses.tour_id
            WHERE {where_sql}
            ORDER BY personal_expenses.expense_date DESC, personal_expenses.id DESC
            """,
            params,
        ).fetchall()
        tours = conn.execute("SELECT id, title FROM tours ORDER BY title COLLATE NOCASE").fetchall()
        used_categories = [row[0] for row in conn.execute(
            "SELECT DISTINCT category FROM personal_expenses WHERE user_id = ? ORDER BY category COLLATE NOCASE",
            (g.current_user["id"],),
        )]
        all_time_total = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM personal_expenses WHERE user_id = ?",
            (g.current_user["id"],),
        ).fetchone()[0]
        current_month = date.today().strftime("%Y-%m")
        month_total = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM personal_expenses WHERE user_id = ? AND substr(expense_date, 1, 7) = ?",
            (g.current_user["id"], current_month),
        ).fetchone()[0]

    filtered_total = sum(float(item["amount"]) for item in expenses)
    category_totals = {}
    for item in expenses:
        category_totals[item["category"]] = category_totals.get(item["category"], 0) + float(item["amount"])
    category_breakdown = sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
    return render_template(
        "personal_expenses.html",
        expenses=expenses,
        tours=tours,
        filters=filters,
        # Custom categories must be filterable too.
        categories=list(dict.fromkeys((*PERSONAL_EXPENSE_CATEGORIES, *used_categories))),
        filtered_total=filtered_total,
        all_time_total=float(all_time_total or 0),
        month_total=float(month_total or 0),
        month_pace=personal_month_pace(float(month_total or 0), float(g.current_user["monthly_limit"] or 0)),
        category_breakdown=category_breakdown,
    )


def personal_month_pace(spent, limit):
    """This month's private spending against the user's own limit."""
    if limit <= 0:
        return None
    today = date.today()
    days = calendar.monthrange(today.year, today.month)[1]
    days_left = days - today.day + 1
    percent = spent / limit * 100
    return {
        "limit": limit, "left": limit - spent, "days_left": days_left,
        "per_day": max(limit - spent, 0) / days_left,
        "budget_percent": percent, "budget_progress": min(percent, 100),
        "over_budget": spent > limit, "status": "active", "time_percent": today.day / days * 100,
    }


@app.route("/personal-expenses/limit", methods=["POST"])
@login_required
def set_monthly_limit():
    raw = request.form.get("monthly_limit", "").strip()
    # safe_float turns bad input into 0, which here would silently remove the limit.
    try:
        limit = float(raw or 0)
    except ValueError:
        limit = -1
    if not 0 <= limit <= 1_000_000_000:
        flash("Enter a monthly limit between 0 and 1,000,000,000.", "danger")
    else:
        with get_db() as conn:
            conn.execute("UPDATE users SET monthly_limit = ? WHERE id = ?", (limit, g.current_user["id"]))
        flash("Monthly limit saved." if limit else "Monthly limit removed.", "success")
    return redirect(url_for("personal_expenses"))


@app.route("/personal-expenses/<int:expense_id>/edit", methods=["POST"])
@login_required
def edit_personal_expense(expense_id):
    with get_db() as conn:
        expense = conn.execute(
            "SELECT id FROM personal_expenses WHERE id = ? AND user_id = ?",
            (expense_id, g.current_user["id"]),
        ).fetchone()
        if not expense:
            flash("Personal expense not found.", "danger")
            return redirect(url_for("personal_expenses"))
        data = personal_expense_form_to_data(request.form)
        errors = validate_personal_expense(data, conn)
        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            conn.execute(
                """
                UPDATE personal_expenses SET tour_id = ?, category = ?, amount = ?,
                    expense_date = ?, payment_method = ?, notes = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    data["tour_id"], data["category"], data["amount"], data["expense_date"],
                    data["payment_method"], data["notes"], datetime.now().isoformat(timespec="seconds"),
                    expense_id, g.current_user["id"],
                ),
            )
            flash("Personal expense updated.", "success")
    return redirect(url_for("personal_expenses"))


@app.route("/personal-expenses/<int:expense_id>/delete", methods=["POST"])
@login_required
def delete_personal_expense(expense_id):
    with get_db() as conn:
        cursor = conn.execute(
            "DELETE FROM personal_expenses WHERE id = ? AND user_id = ?",
            (expense_id, g.current_user["id"]),
        )
    flash("Personal expense deleted." if cursor.rowcount else "Personal expense not found.", "success" if cursor.rowcount else "danger")
    return redirect(url_for("personal_expenses"))


@app.route("/personal-expenses/export.csv")
@login_required
def export_personal_expenses():
    where_sql, params, _ = personal_expense_query(g.current_user["id"])
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT personal_expenses.expense_date, personal_expenses.category,
                   personal_expenses.amount, personal_expenses.payment_method,
                   COALESCE(tours.title, '') AS tour_title, personal_expenses.notes
            FROM personal_expenses LEFT JOIN tours ON tours.id = personal_expenses.tour_id
            WHERE {where_sql}
            ORDER BY personal_expenses.expense_date DESC, personal_expenses.id DESC
            """,
            params,
        ).fetchall()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Date", "Category", "Amount (BDT)", "Payment method", "Linked tour", "Notes"))
    writer.writerows(tuple(row) for row in rows)
    filename = f"personal-expenses-{date.today().isoformat()}.csv"
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/tour/new", methods=["GET", "POST"])
@login_required
def new_tour():
    data = None
    if request.method == "POST":
        data = form_to_data(request.form)
        errors = validate_tour(data)
        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template("tour_form.html", tour=data, mode="Create")

        now = datetime.now().isoformat(timespec="seconds")
        with get_db() as conn:
            cursor = conn.execute(
                """
                INSERT INTO tours (
                    title, traveller_name, destination, start_date, end_date, travelers, budget_limit, notes, total_cost, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["title"], data["traveller_name"], data["destination"], data["start_date"], data["end_date"], data["travelers"], data["budget_limit"], data["notes"], 0, now, now,
                ),
            )
            tour_id = cursor.lastrowid
        flash("Tour created successfully. Add expenses next.", "success")
        return redirect(url_for("view_tour", tour_id=tour_id))

    return render_template("tour_form.html", tour=data, mode="Create")


@app.route("/tour/<int:tour_id>")
@login_required
def view_tour(tour_id):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
    if not tour:
        flash("Tour not found.", "danger")
        return redirect(url_for("dashboard"))
    costs = calculate_costs(tour)
    insights = get_tour_insights(tour, costs["grand_total"])
    expenses = get_tour_expenses(tour_id)
    payments = get_tour_payments(tour_id)
    traveller_names = get_traveller_names(tour)
    money = tour_money_flow(tour, payments, expenses)
    balances = calculate_traveller_balances(tour, payments, expenses, costs["per_person"])
    with get_db() as conn:
        itinerary = conn.execute(
            "SELECT * FROM itinerary_items WHERE tour_id = ? ORDER BY plan_date, start_time = '', start_time, id",
            (tour_id,),
        ).fetchall()
        checklist = conn.execute(
            "SELECT * FROM checklist_items WHERE tour_id = ? ORDER BY id", (tour_id,)
        ).fetchall()
    return render_template(
        "tour_detail.html",
        settlement=build_settlement(balances),
        outstanding=sum(row["due"] for row in balances),
        money=money,
        reminders={row["name"]: due_reminder(tour, row) for row in balances if row["due"] >= 1},
        daily_bars=daily_spending(tour, expenses),
        share_text=share_summary(tour, costs, insights, money["contributed"], balances),
        itinerary=itinerary,
        checklist=checklist,
        tour=tour,
        costs=costs,
        insights=insights,
        expenses=expenses,
        payments=payments,
        traveller_names=traveller_names,
        traveller_balances=balances,
    )


@app.route("/tour/<int:tour_id>/print")
@login_required
def print_tour(tour_id):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
    if not tour:
        flash("Tour not found.", "danger")
        return redirect(url_for("dashboard"))

    costs = calculate_costs(tour)
    insights = get_tour_insights(tour, costs["grand_total"])
    expenses = get_tour_expenses(tour_id)
    payments = get_tour_payments(tour_id)
    return render_template(
        "print_tour.html",
        tour=tour,
        costs=costs,
        insights=insights,
        expenses=expenses,
        payments=payments,
        contributed=tour_money_flow(tour, payments, expenses)["contributed"],
        traveller_balances=calculate_traveller_balances(tour, payments, expenses, costs["per_person"]),
        generated_at=datetime.now(),
    )


@app.route("/tour/<int:tour_id>/edit", methods=["GET", "POST"])
@login_required
def edit_tour(tour_id):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
    if not existing:
        flash("Tour not found.", "danger")
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        data = form_to_data(request.form)
        errors = validate_tour(data)
        if errors:
            for error in errors:
                flash(error, "danger")
            data["id"] = tour_id
            return render_template("tour_form.html", tour=data, mode="Edit")

        now = datetime.now().isoformat(timespec="seconds")
        with get_db() as conn:
            conn.execute(
                """
                UPDATE tours SET
                    title=?, traveller_name=?, destination=?, start_date=?, end_date=?, travelers=?, budget_limit=?, notes=?, updated_at=?
                WHERE id=?
                """,
                (
                    data["title"], data["traveller_name"], data["destination"], data["start_date"], data["end_date"], data["travelers"], data["budget_limit"], data["notes"], now, tour_id,
                ),
            )
        flash("Tour budget updated successfully.", "success")
        return redirect(url_for("view_tour", tour_id=tour_id))

    return render_template("tour_form.html", tour=existing, mode="Edit")


@app.route("/tour/<int:tour_id>/payments/add", methods=["POST"])
@login_required
def add_tour_payment(tour_id):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        if not tour:
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))

        data = tour_payment_form_to_data(request.form)
        errors = validate_tour_payment(data, get_traveller_names(tour))
        if errors:
            for error in errors:
                flash(error, "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="settle"))

        now = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            """
            INSERT INTO tour_payments (
                tour_id, created_by_id, traveller_name, amount, payment_date,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tour_id, g.current_user["id"], data["traveller_name"], data["amount"],
                data["payment_date"], data["notes"], now, now,
            ),
        )

    flash(f"Payment recorded for {data['traveller_name']}.", "success")
    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="settle"))


@app.route("/tour/<int:tour_id>/payments/<int:payment_id>/edit", methods=["POST"])
@login_required
@super_admin_required
def edit_tour_payment(tour_id, payment_id):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        if not tour:
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))

        payment = conn.execute(
            "SELECT * FROM tour_payments WHERE id = ? AND tour_id = ?",
            (payment_id, tour_id),
        ).fetchone()
        if not payment:
            flash("Payment record not found.", "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="settle"))

        data = tour_payment_form_to_data(request.form)
        errors = validate_tour_payment(data, get_traveller_names(tour))
        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            conn.execute(
                """
                UPDATE tour_payments
                SET traveller_name = ?, amount = ?, payment_date = ?, notes = ?, updated_at = ?
                WHERE id = ? AND tour_id = ?
                """,
                (
                    data["traveller_name"], data["amount"], data["payment_date"], data["notes"],
                    datetime.now().isoformat(timespec="seconds"), payment_id, tour_id,
                ),
            )
            flash("Payment updated.", "success")

    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="settle"))


@app.route("/tour/<int:tour_id>/payments/<int:payment_id>/delete", methods=["POST"])
@login_required
@super_admin_required
def delete_tour_payment(tour_id, payment_id):
    with get_db() as conn:
        payment = conn.execute(
            "SELECT id FROM tour_payments WHERE id = ? AND tour_id = ?",
            (payment_id, tour_id),
        ).fetchone()
        if not payment:
            flash("Payment record not found.", "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="settle"))

        conn.execute("DELETE FROM tour_payments WHERE id = ?", (payment_id,))

    flash("Payment deleted.", "success")
    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="settle"))


@app.route("/tour/<int:tour_id>/expenses/add", methods=["POST"])
@login_required
def add_expense(tour_id):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        if not tour:
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))

        data = tour_expense_form_to_data(request.form)
        errors = validate_tour_expense(data, tour)
        if errors:
            for error in errors:
                flash(error, "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))

        now = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            """
            INSERT INTO expenses (tour_id, created_by_id, category, amount, expense_date, paid_by, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (tour_id, g.current_user["id"], data["category"], data["amount"], data["expense_date"], data["paid_by"], data["notes"], now, now),
        )
        sync_tour_total(conn, tour_id)

    flash("Expense added successfully.", "success")
    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))


@app.route("/expenses/quick-add", methods=["POST"])
@login_required
def quick_add_expense():
    """Add an expense from any screen; the tour is picked in the form."""
    tour_id = safe_int(request.form.get("tour_id"))
    if not tour_id:
        flash("Choose a tour for this expense.", "danger")
        return redirect(url_for("dashboard"))
    return add_expense(tour_id)


@app.route("/tour/<int:tour_id>/expenses/<int:expense_id>/delete", methods=["POST"])
@login_required
def delete_expense(tour_id, expense_id):
    with get_db() as conn:
        expense = conn.execute(
            "SELECT * FROM expenses WHERE id = ? AND tour_id = ?", (expense_id, tour_id)
        ).fetchone()
        if not expense:
            flash("Expense not found.", "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))
        if not can_manage_tour_record(expense):
            flash("You can only manage expenses you added.", "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))
        conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        sync_tour_total(conn, tour_id)
    flash("Expense deleted.", "success")
    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))


@app.route("/tour/<int:tour_id>/expenses/<int:expense_id>/edit", methods=["POST"])
@login_required
def edit_expense(tour_id, expense_id):
    with get_db() as conn:
        expense = conn.execute(
            "SELECT * FROM expenses WHERE id = ? AND tour_id = ?", (expense_id, tour_id)
        ).fetchone()
        if not expense:
            flash("Expense not found.", "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))
        if not can_manage_tour_record(expense):
            flash("You can only manage expenses you added.", "danger")
            return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        data = tour_expense_form_to_data(request.form)
        if "paid_by" not in request.form:
            data["paid_by"] = expense["paid_by"]
        errors = validate_tour_expense(data, tour, expense["paid_by"])
        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            conn.execute(
                """
                UPDATE expenses SET category = ?, amount = ?, expense_date = ?, paid_by = ?, notes = ?, updated_at = ?
                WHERE id = ? AND tour_id = ?
                """,
                (
                    data["category"], data["amount"], data["expense_date"], data["paid_by"], data["notes"],
                    datetime.now().isoformat(timespec="seconds"), expense_id, tour_id,
                ),
            )
            sync_tour_total(conn, tour_id)
            flash("Expense updated.", "success")
    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="expenses"))


@app.route("/tour/<int:tour_id>/expenses/export.csv")
@login_required
def export_tour_expenses(tour_id):
    with get_db() as conn:
        tour = conn.execute("SELECT title FROM tours WHERE id = ?", (tour_id,)).fetchone()
        if not tour:
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))
        rows = conn.execute(
            """
            SELECT expenses.expense_date, expenses.category, expenses.amount,
                   COALESCE(NULLIF(expenses.paid_by, ''), 'Tour fund') AS paid_by,
                   COALESCE(users.full_name, '') AS added_by, expenses.notes
            FROM expenses
            LEFT JOIN users ON users.id = expenses.created_by_id
            WHERE expenses.tour_id = ?
            ORDER BY expenses.expense_date DESC, expenses.id DESC
            """,
            (tour_id,),
        ).fetchall()

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Date", "Category", "Amount (BDT)", "Paid by", "Added by", "Notes"))
    writer.writerows(tuple(row) for row in rows)
    safe_title = "".join(char if char.isalnum() else "-" for char in tour["title"]).strip("-").lower()
    filename = f"{safe_title or 'tour'}-expenses-{date.today().isoformat()}.csv"
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/tour/<int:tour_id>/delete", methods=["POST"])
@login_required
@super_admin_required
def delete_tour(tour_id):
    with get_db() as conn:
        conn.execute("DELETE FROM tours WHERE id = ?", (tour_id,))
    flash("Tour deleted.", "success")
    return redirect(url_for("dashboard"))


@app.route("/tour/<int:tour_id>/duplicate", methods=["POST"])
@login_required
def duplicate_tour(tour_id):
    now = datetime.now().isoformat(timespec="seconds")
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        if not tour:
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))
        cursor = conn.execute(
            """
            INSERT INTO tours (
                title, traveller_name, destination, start_date, end_date, travelers,
                budget_limit, notes, total_cost, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                f"Copy of {tour['title']}"[:120], tour["traveller_name"], tour["destination"],
                tour["start_date"], tour["end_date"], tour["travelers"], tour["budget_limit"],
                tour["notes"], now, now,
            ),
        )
        new_id = cursor.lastrowid
        conn.execute(
            """
            INSERT INTO checklist_items (tour_id, created_by_id, label, is_done, created_at, updated_at)
            SELECT ?, ?, label, 0, ?, ? FROM checklist_items WHERE tour_id = ? ORDER BY id
            """,
            (new_id, g.current_user["id"], now, now, tour_id),
        )
    flash("Tour copied without its expenses, payments, or day plan. Set the new dates.", "success")
    return redirect(url_for("edit_tour", tour_id=new_id))


def plan_redirect(tour_id):
    return redirect(url_for("view_tour", tour_id=tour_id, _anchor="plan"))


@app.route("/tour/<int:tour_id>/plan/add", methods=["POST"])
@app.route("/tour/<int:tour_id>/plan/<int:item_id>/edit", methods=["POST"])
@login_required
def save_itinerary_item(tour_id, item_id=None):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        if not tour:
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))
        if item_id is not None:
            item = conn.execute(
                "SELECT * FROM itinerary_items WHERE id = ? AND tour_id = ?", (item_id, tour_id)
            ).fetchone()
            if not item:
                flash("Plan not found.", "danger")
                return plan_redirect(tour_id)
            if not can_manage_tour_record(item):
                flash("You can only change plans you added.", "danger")
                return plan_redirect(tour_id)
        data = itinerary_form_to_data(request.form)
        errors = validate_itinerary_item(data, tour)
        if errors:
            for error in errors:
                flash(error, "danger")
            return plan_redirect(tour_id)
        now = datetime.now().isoformat(timespec="seconds")
        values = (data["plan_date"], data["start_time"], data["title"], data["notes"], now)
        if item_id is None:
            conn.execute(
                """
                INSERT INTO itinerary_items (
                    plan_date, start_time, title, notes, updated_at, created_at, tour_id, created_by_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*values, now, tour_id, g.current_user["id"]),
            )
        else:
            conn.execute(
                "UPDATE itinerary_items SET plan_date=?, start_time=?, title=?, notes=?, updated_at=? WHERE id=?",
                (*values, item_id),
            )
    flash("Plan added." if item_id is None else "Plan updated.", "success")
    return plan_redirect(tour_id)


@app.route("/tour/<int:tour_id>/plan/<int:item_id>/delete", methods=["POST"], defaults={"table": "itinerary_items"})
@app.route("/tour/<int:tour_id>/checklist/<int:item_id>/delete", methods=["POST"], defaults={"table": "checklist_items"})
@login_required
def delete_plan_record(tour_id, item_id, table):
    # `table` only ever comes from the route defaults above, never from the request.
    with get_db() as conn:
        item = conn.execute(f"SELECT * FROM {table} WHERE id = ? AND tour_id = ?", (item_id, tour_id)).fetchone()
        if not item:
            flash("That item no longer exists.", "danger")
        elif not can_manage_tour_record(item):
            flash("You can only delete items you added.", "danger")
        else:
            conn.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
            flash("Item deleted.", "success")
    return plan_redirect(tour_id)


@app.route("/tour/<int:tour_id>/plan.ics")
@login_required
def export_calendar(tour_id):
    with get_db() as conn:
        tour = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
        itinerary = conn.execute(
            "SELECT * FROM itinerary_items WHERE tour_id = ? ORDER BY plan_date, start_time, id", (tour_id,)
        ).fetchall()
    if not tour:
        flash("Tour not found.", "danger")
        return redirect(url_for("dashboard"))
    return Response(
        build_calendar(tour, itinerary),
        mimetype="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="tour-{tour_id}-plan.ics"'},
    )


@app.route("/tour/<int:tour_id>/checklist/add", methods=["POST"])
@login_required
def add_checklist_item(tour_id):
    label = " ".join(request.form.get("label", "").split())
    with get_db() as conn:
        if not conn.execute("SELECT id FROM tours WHERE id = ?", (tour_id,)).fetchone():
            flash("Tour not found.", "danger")
            return redirect(url_for("dashboard"))
        if not label or len(label) > 120:
            flash("Checklist items need between 1 and 120 characters.", "danger")
        else:
            now = datetime.now().isoformat(timespec="seconds")
            conn.execute(
                "INSERT INTO checklist_items (tour_id, created_by_id, label, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (tour_id, g.current_user["id"], label, now, now),
            )
    return plan_redirect(tour_id)


@app.route("/tour/<int:tour_id>/checklist/<int:item_id>/toggle", methods=["POST"])
@login_required
def toggle_checklist_item(tour_id, item_id):
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE checklist_items SET is_done = 1 - is_done, updated_at = ? WHERE id = ? AND tour_id = ?",
            (datetime.now().isoformat(timespec="seconds"), item_id, tour_id),
        )
        item = conn.execute("SELECT is_done FROM checklist_items WHERE id = ?", (item_id,)).fetchone()
    if not cursor.rowcount:
        flash("That item no longer exists.", "danger")
    elif request.accept_mimetypes.best == "application/json":
        return jsonify({"is_done": bool(item["is_done"])})
    return plan_redirect(tour_id)


@app.route("/insights")
@login_required
def insights_page():
    with get_db() as conn:
        tours = conn.execute("SELECT * FROM tours ORDER BY start_date DESC, id DESC").fetchall()
        expenses = conn.execute("SELECT category, amount, expense_date FROM expenses").fetchall()

    rows = []
    traveller_days = 0
    for tour in tours:
        costs = calculate_costs(tour)
        insights = get_tour_insights(tour, costs["grand_total"])
        if costs["grand_total"] > 0:
            traveller_days += int(tour["travelers"]) * insights["duration_days"]
        rows.append({
            "tour": tour, "costs": costs, "insights": insights,
            "outstanding": tour_outstanding(tour, costs),
        })
    total_spent = sum(row["costs"]["grand_total"] for row in rows)

    categories = {}
    months = {}
    for expense in expenses:
        label = " ".join((expense["category"] or "").split()) or "Other"
        key = label.casefold()
        details = CATEGORY_DETAILS.get(key)
        entry = categories.setdefault(key, {
            "label": details["label"] if details else label,
            "icon": details["icon"] if details else "tag",
            "amount": 0.0,
        })
        entry["amount"] += float(expense["amount"])
        month = expense["expense_date"][:7]
        months[month] = months.get(month, 0.0) + float(expense["amount"])
    category_rows = sorted(categories.values(), key=lambda row: row["amount"], reverse=True)

    # Twelve calendar months ending with the latest month that has spending.
    month_bars = []
    if months:
        year, month = (int(part) for part in max(months).split("-"))
        for offset in range(11, -1, -1):
            index = year * 12 + month - 1 - offset
            key = f"{index // 12:04d}-{index % 12 + 1:02d}"
            name = date(index // 12, index % 12 + 1, 1)
            month_bars.append({"label": name.strftime("%b"), "title": name.strftime("%B %Y"), "amount": months.get(key, 0.0)})
        peak = max(bar["amount"] for bar in month_bars)
        for bar in month_bars:
            bar["percent"] = bar["amount"] / peak * 100 if peak else 0
            bar["is_peak"] = bar["amount"] == peak

    return render_template(
        "insights.html",
        rows=rows,
        total_spent=total_spent,
        average_per_day=total_spent / traveller_days if traveller_days else 0,
        total_outstanding=sum(row["outstanding"] for row in rows),
        over_budget_count=sum(1 for row in rows if row["insights"]["over_budget"]),
        category_rows=category_rows,
        category_total=sum(row["amount"] for row in category_rows),
        month_bars=month_bars,
    )


@app.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        user = g.current_user
        full_name = " ".join(request.form.get("full_name", "").split())
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        errors = []
        if not full_name or len(full_name) > 120:
            errors.append("Full name must be between 1 and 120 characters.")
        if new_password:
            if len(new_password) < 8:
                errors.append("New password must be at least 8 characters.")
            if not check_password_hash(user["password_hash"], current_password):
                errors.append("Current password is incorrect.")
        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            password_hash = generate_password_hash(new_password) if new_password else user["password_hash"]
            with get_db() as conn:
                conn.execute(
                    "UPDATE users SET full_name = ?, password_hash = ?, updated_at = ? WHERE id = ?",
                    (full_name, password_hash, datetime.now().isoformat(timespec="seconds"), user["id"]),
                )
            flash("Account and password updated." if new_password else "Account updated.", "success")
        return redirect(url_for("account"))
    return render_template("account.html")


@app.route("/backup.db")
@login_required
@super_admin_required
def download_backup():
    """A consistent copy of the whole database, safe to take while the app runs."""
    with get_db() as conn:
        data = conn.serialize()
    return Response(
        data,
        mimetype="application/vnd.sqlite3",
        headers={
            "Content-Disposition": f'attachment; filename="tourcost-backup-{date.today().isoformat()}.db"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/sw.js")
def service_worker():
    # Served from the root so its scope covers the whole app.
    response = send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.route("/api/calculate", methods=["POST"])
@login_required
def api_calculate():
    payload = request.get_json(silent=True) or {}
    total_cost = safe_float(payload.get("total_cost"))
    travelers = max(safe_int(payload.get("travelers"), 1), 1)
    return jsonify({"grand_total": total_cost, "per_person": total_cost / travelers})


if __name__ == "__main__":
    init_db()
    # Local development reloads automatically. Set FLASK_DEBUG=0 in production.
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=safe_int(os.environ.get("PORT"), 5000) or 5000,
        debug=os.environ.get("FLASK_DEBUG", "1") == "1",
    )
