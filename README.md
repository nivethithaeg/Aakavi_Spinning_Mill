# AAKAVI Spinning Mills ERP

> **Status, 15-12-2026:** the app is being rebuilt page by page. Only the **Dashboard** (`core/dashboard.py`), **Sales Record** and **Pending orders** (`sales/`), **Daily attendance entry** (`daily_attendance/`: total spindles the office staff with the salary per spindle, the mill staff, each entered with its date, and the total labour salary of unit 1, 2 and 3 on a date), **Electricity** (`electricity/`: the consumption of unit 1, 2 and 3 on a date, and their total till that date), **Cost & Power per kg** (`costing/per_kg.py`: cost, price and margin a kg of each count and EB units a kg of each unit, worked out from the entries of the other pages; only the power rate and targets are typed in), **Production and Wastage entries** (`spinning/`, with alerts above the 3% wastage norm), **Transfers** (`stock_transfer/`), **Inventory stock** (`core/inventory.py`, calculated from purchases, production and transfers; cones, cone covers and sacks less 40, 40 and 1 a bag; single and double yarn by count and bales from `core/stock.py`: production, purchases and job-work received, less sales, yarn issued to doubling and bales issued to conversion; an entry that takes a stock below zero or repeats an invoice / DC number is saved only by the administrator, with a reason; a sales invoice number is never saved twice in a financial year), **Purchase orders** (`purchase/`), **Daily expenses, Receivable, Payable and Payment / Receipt** (`expenses/`), **Doubling Dispatches/Received and Wastage** (`doubling/`, with alerts above the 0.7% wastage norm), **Conversion Dispatches/Received, Wastage and Packaging Materials** (`conversion/`, with alerts above the 3% wastage norm), **Masters** (`core/masters.py`, the history of each customer, supplier, count, packaging material, fibre, doubling and conversion unit, read from the entries of the other pages), logins and
> administration are active. The other modules described below are switched off: their code is still in the project, but
> they are not in `INSTALLED_APPS` and their tables are gone, so `seed_demo`, `erp_setup` and `send_owner_report` do not
> run. The full earlier code and data are in `backups/before_sales_record_full/`.

A web ERP for the three AAKAVI spinning mill units. It covers manufacturing, inventory, doubling job-work, conversion units, workforce and finance. It is built from *AAKAVI_Spinning_Mills_ERP_Requirements.pdf* (v1.0).

**Stack:** Python 3.10+, Django 4.2/5.0, PostgreSQL in production (SQLite for local use), and Bootstrap 5. Screens are responsive and installable as a PWA (progressive web app), so they work on office PCs, tablets and phones.

## Quick start (local / pilot)

```powershell
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # demo units, masters, users and posted transactions
python manage.py runserver
```

Open http://127.0.0.1:8000. Every demo user has the password `Aakavi@123`.

| User | Role | Units |
|---|---|---|
| owner | Owner / Director (superuser) | all |
| admin | ERP Administrator (same modules and approvals as the owner) | all |
| manager / manager2 | Unit Manager | U1 / U2 |
| accounts | Accounts User | all |
| stores1 / stores2 | Stores User | U1 / U2 |
| prod1 | Production Supervisor | U1 |
| hr | HR / Timekeeper | all |
| lab1 | Quality / Lab User | U1 |

For a clean start without demo data, run these instead of `seed_demo`:

1. `python manage.py erp_setup` loads the default settings and masters.
2. `python manage.py createsuperuser` creates the first login.
3. Create the units, then use **Administration → Data import** for masters and opening stock.

Run the acceptance tests with `python manage.py test`.

## Core design (requirement section 14)

- **Ledger-based stock.** Every stock change is an immutable row in `inventory.StockMove`, written only when a document is *posted*. Balances, the dashboard and every report are sums of posted rows. No balance can be typed in.
- **Ledger-based party balances.** Receivables and payables live in the immutable `trade.LedgerEntry`.
- **One workflow for every transaction:** Draft → Submitted → Approved → Posted. Posted documents that wrote stock or party ledger rows cannot be edited or deleted:
  - **Reverse** writes opposite ledger rows, with a reason and the approver's name.
  - **Copy for correction** creates a new draft that points back to the original.
- **Edit and delete for owner and administrator.** They can delete any entry that is not posted, and any master or record that nothing else uses. Sales orders, expenses and purchase orders write no ledger rows, so the owner and administrator can also edit or delete them after posting (a purchase order only until goods are received). The audit log keeps a copy of everything deleted.
- **Approval rules** are configurable per document type, with value thresholds, in Administration → Approval rules. Expenses use the `expense_approval_limit` setting.
- **Negative stock is refused by default.** Users flagged *allow negative stock* can override, and each override is written to the audit log.
- **Audit log.** Every create, update, delete and workflow action is logged with user, time and a field-by-field diff. Entries are immutable.
- **Document numbers** take the form `PREFIX/UNIT/FY/00001` and are unique and sequential per unit and financial year (April–March).
- **Locations** keep available, quality hold, in-transit and with-party stock separate. Single yarn and double yarn are separate item types and never merge.

## How the requirements map to the software

| Req. | Where |
|---|---|
| 2 Roles & access | `core/roles.py` defines the role → module → view/edit/approve matrix. Users are restricted to their units, and per-user overrides can be set in Admin → Users. |
| 3 Dashboard | Dashboard with a unit filter in the top bar. Every number is clickable and drills down to reports and source documents. |
| 4 Expenses | Accounts → Daily expenses: category, department, payment mode and bill photo, with approval above the limit. Expense reports group by day, week, month, category, department or unit. Accounts → Cash/bank book. |
| 5 Inventory | Opening stock, issues/returns, adjustments, physical count, quality hold/release, the stock ledger with running balance, closing stock (by lot and location) and the stock register (opening + movements = closing). |
| 6 Doubling | Doubling dispatches and receipts: partial receipts, wastage, rejections, unused returns, approved process loss and shortage settlement. Shows the reconciliation panel, party/count/age-wise pending and job charges booked to the party ledger. |
| 7 Production & wastage | Shift-wise production per machine, with raw material consumed, readings, downtime and efficiency against target. Wastage by stage, category, machine and count, with disposition. The wastage % basis is configurable (`wastage_basis`). The material balance report works per period or per lot. |
| 8 Packing | Packing items are stock items with reorder levels. The packing report shows consumption per 1,000 kg of yarn and reorder flags. |
| 9 Conversion | Dispatch, acknowledgement (with shortage), yarn returns with wastage lines, and WIP statements. The fibre-at-party / WIP / yarn / waste / pending account includes a tolerance alert. |
| 10 HR | Employee master: joining approval, exit workflow (never deleted), and salary fields visible only with payroll rights. Daily attendance grid, biometric CSV import, leave with balance, exceptions, monthly summary, payroll inputs, absenteeism and labour cost per kg. |
| 11 Transfers | Transfer → in transit → destination acknowledgement → any shortage or excess stays open → approved resolution (write off, or return to source) → closed. |
| 12 Additional | Purchase (PO, GRN, returns), sales (SO, invoice/dispatch, returns, delivery), receipts and payments, outstanding and ageing, party ledger, quality tests (CSP, U%, CV%, IPI, hairiness and configurable parameters, hold/release), maintenance (breakdowns, PM schedule and records, cost) and attachments on every record. |
| 13 Reports & alerts | Reports filter by date, unit, item, count, party, department and machine, and export to Excel, PDF or CSV, or print. Alerts are computed live. The daily owner report is a page and an e-mail (`send_owner_report`). |
| 15 Non-functional | Responsive / PWA. Secure sessions (8 h, expire on browser close) and HTTPS settings in production. Exports. Printable challans and invoices. Backup command. New units, stores, items, counts, departments and parties need no code changes. |
| 17 Acceptance tests | `core/tests.py` automates all 12 scenarios, plus a negative-stock test. |

## Settings (Administration → Business settings)

| Key | Meaning |
|---|---|
| `expense_approval_limit` | Expenses above this amount need approval. |
| `transfer_ack_hours` | Alert when a transfer has not been acknowledged within this many hours. |
| `doubling_tolerance_pct` | Unexplained-loss tolerance for doubling. |
| `doubling_unreconciled_days` | Days before an open doubling dispatch raises an alert. |
| `conversion_tolerance_pct` | Unexplained-loss tolerance for conversion. |
| `wastage_basis` | `FIBRE_INPUT` or `PRODUCTION`: the denominator for every wastage %. |
| `production_deviation_pct` | Alert when production falls this far below the machine target. |
| `late_grace_minutes` | Grace period before an arrival counts as late. |
| `owner_report_emails` | Recipients of the daily owner report. |
| `company_name` | Company name used on printed documents. |

Department wastage alert thresholds are set on each department. Item reorder levels are set on each item.

## Production deployment

1. Install PostgreSQL and create the database `aakavi_erp`.
2. Set these environment variables:
   - `ERP_DB_ENGINE=postgresql`, `ERP_DB_NAME`, `ERP_DB_USER`, `ERP_DB_PASSWORD`, `ERP_DB_HOST`
   - `ERP_SECRET_KEY` (a long random value)
   - `ERP_DEBUG=0`
   - `ERP_ALLOWED_HOSTS=erp.example.com`
   - `ERP_CSRF_ORIGINS=https://erp.example.com`
   - `ERP_EMAIL_*` for SMTP
3. Run `python manage.py migrate && python manage.py collectstatic && python manage.py erp_setup`.
4. Serve with `waitress-serve --port=8000 aakavi_erp.wsgi:application` on Windows, or gunicorn on Linux, behind HTTPS (nginx / IIS / a cloud load balancer). `whitenoise` serves the static files.
5. Schedule these jobs:
   - `python manage.py send_owner_report --base-url https://erp.example.com` every morning
   - `python manage.py erp_backup` nightly
   - `pg_dump` nightly
   - A monthly restore test with `erp_backup --verify FILE` and `loaddata` into a test database
6. **Rollout** (section 16): pilot one unit first, run it in parallel with the existing registers, then onboard the other two units.

## Items still to confirm (section 18)

The software makes these configurable; they still need business decisions from the discovery workshop:

- **Company structure:** legal entities, and unit names and GSTINs. Enter them at `/admin/core/unit/`.
- **Doubling and conversion accounting:** the material-balance method, process-loss tolerances, wastage ownership and job/conversion rates. The default method is weight-for-weight: issued kg is accounted by accepted output + wastage + rejections + returns + approved loss.
- **Wastage % basis and department thresholds.**
- **Approval matrix and value thresholds** for each document.
- **Biometric device** brand/API. CSV import works now; a direct API needs the device details.
- **Tally integration.** Excel/CSV exports of vouchers and ledgers are available now; a Tally XML push needs the Tally version and ledger mapping.
- **SMS / WhatsApp alerts.** E-mail is built in; WhatsApp needs a provider account.
- **Statutory payroll** (PF, ESI, PT): the ERP produces payroll inputs and an estimated register.
- **Existing report formats** that management wants reproduced.
