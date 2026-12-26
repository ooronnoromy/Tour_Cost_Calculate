# TourCost Pro

An advanced Python web application for calculating and managing tour budgets.

## Features

- Role-based login with super admin, admin, and user access
- Super admin can create administrators and users; administrators can manage standard users
- Create, edit, view, search, and delete tour budgets
- Optional budget targets with remaining and over-budget indicators
- Automatic upcoming, in-progress, and completed trip statuses
- Filter and sort tours by status, travel date, cost, or title
- Private personal-expense ledger for every account
- Filter personal spending by month, category, linked tour, or search text
- Export filtered personal expenses to CSV
- Export a tour's shared expense log to CSV
- Track cash, card, mobile banking, bank transfer, and other payments
- Transport, hotel, food, activities, visa, shopping, and miscellaneous costs
- Tax/service charge percentage
- Emergency/contingency percentage
- Automatic grand total and per-person cost
- Live calculation while filling the form
- SQLite database persistence
- Dashboard summary with live budget-health insights
- Expense ownership controls for safe editing and deletion
- Printable budget page / browser "Save as PDF"
- Dedicated A4 report for each selected tour with complete details and expense records
- Settle up: shows who should pay whom, based on the payments recorded
- Budget pace: compares money spent with how much of the trip has passed
- Day-by-day plan and a shared checklist for every tour
- Insights page with spending by month, category, and tour
- Add an expense from any screen
- Paid by: record when a traveller pays a bill directly, and count it towards their share
- Tour fund balance: money received, spent, and left with the organiser
- WhatsApp reminder for each traveller who still owes money
- Enter a price in another currency with your own exchange rate
- Private monthly limit for personal spending
- Add the trip and its day plan to a phone or computer calendar
- Full database backup download for the super admin
- Share a tour summary by WhatsApp or copied text
- Copy a tour as the starting point for a new one
- Account page for changing your own name and password
- Light and dark themes
- Phone layout with bottom navigation and bottom sheets, installable to the home screen
- Works without outside services: Bootstrap and fonts are bundled
- Integration tests for privacy and expense permissions

## Run on Windows

```bash
cd tour_cost_calculator
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open:

```text
http://127.0.0.1:5000
```

For production, set a strong application secret before starting the app:

```powershell
$env:TOURCOST_SECRET_KEY = "replace-with-a-long-random-value"
python app.py
```

Run the automated checks with:

```bash
python -m unittest discover -s tests -v
```

## Default super admin

The app creates a super admin automatically on first launch.

- Username: `superadmin`
- Password: `SuperAdmin@123`

Use that account to create additional admin and user accounts from the Users page.

## Optional sample data

Run once before starting the app:

```bash
python seed.py
```

## Project Structure

```text
tour_cost_calculator/
├── app.py
├── seed.py
├── requirements.txt
├── README.md
├── tests/
├── static/
│   ├── style.css            screen design, light and dark, phone layout
│   ├── print.css            A4 report
│   ├── app.js               sheets, tabs, filters, checklist
│   ├── sw.js                offline support (never stores private pages)
│   ├── manifest.webmanifest
│   ├── offline.html
│   ├── fonts/ icons/ vendor/
│   └── travel-hero.webp
└── templates/
    ├── base.html            navigation and the add-expense sheet
    ├── _macros.html         shared pieces (icons, bars, sheets, fields)
    ├── dashboard.html, tour_detail.html, tour_form.html, print_tour.html
    ├── insights.html, personal_expenses.html
    └── login.html, account.html, users.html
```

## Install on a phone

Open the site in the phone's browser and choose "Add to Home screen". Installing and the offline page need the site to be served over HTTPS.

## Production note

Before deploying publicly, set `TOURCOST_SECRET_KEY`, replace the default super admin password, leave debug mode disabled, back up `tour_costs.db`, and use a production WSGI server.
