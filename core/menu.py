"""Side menu. Each entry: (label, module needed, url name[, 1 = indented under the heading above]).

Entries without a url name open a "not set up yet" page. When a page is built, put its url name here.
"""
from django.utils.text import slugify

HEADING = "heading"   # a label without a link

TOP = [  # label, module, url name, icon
    ("Dashboard", "dashboard", "home", "bi-speedometer2"),
    ("Alerts", "dashboard", "alerts", "bi-exclamation-triangle"),
    ("Activity log", "audit", "activity_log", "bi-clock-history"),
    ("Reports", "reports", None, "bi-bar-chart"),
    ("Daily owner report", "reports", None, "bi-file-earmark-text"),
]


def _soon(module, *labels):
    return [(label, module, None) for label in labels]


MENU = [
    ("Accounts", [("Daily expenses", "expenses", "expense_list"), ("Outstanding & ageing", "accounts", HEADING),
                  ("Receivable", "accounts", "receivable", 1), ("Payable", "accounts", "payable", 1),
                  ("Payment / Receipt", "accounts", "payment_list"),
                  ("Current balance", "accounts", "current_balance")]),
    ("Inventory", [("Inventory stock", "inventory", "inventory")]),
    ("Transfers", [("Transfers", "transfers", "transfer_list")]),
    ("Production", [("Production entries", "production", "production_list"),
                    ("Wastage entries", "production", "wastage_entry_list")]),
    ("Doubling job-work", [("Dispatches/Received", "doubling", "doubling_list"),
                           ("Doubling Wastage", "doubling", "wastage_list")]),
    ("Conversion units", [("Dispatches/Received", "conversion", "conversion_list"),
                          ("Conversion Wastage", "conversion", "conversion_wastage_list"),
                          ("Packaging Materials", "conversion", "packaging_list")]),
    ("Purchase", [("Purchase orders", "purchase", "purchase_list")]),
    ("Sales", [("Sales Record", "sales", "sales_list"), ("Pending orders", "sales", "pending_order_list")]),
    ("Costing", [("Conversion cost", "costing", "conversion_cost"),
                 ("Cost & Power per kg", "costing", "cost_per_kg"),
                 ("Profit & Loss", "profit_loss", "profit_loss")]),
    ("Quality", [("Quality report", "quality", "quality_list")]),
    ("Maintenance", [("Maintenance report", "maintenance", "maintenance_list")]),
    ("Electricity", [("Electricity", "electricity", "electricity")]),
    ("HR & Attendance", [("Daily attendance entry", "attendance", "daily_attendance")]),
    ("Masters", [("Customer", "sales", "master_customer"), ("Supplier", "purchase", "master_supplier"),
                 ("Count", "production", "master_count"),
                 ("Packaging material", "conversion", "master_packaging-material"),
                 ("Fibre", "purchase", "master_fibre"), ("Doubling", "doubling", "master_doubling"),
                 ("Conversion unit", "conversion", "master_conversion-unit")]),
    ("Administration", [("Logins", "admin", "login_list"), ("Business settings", "admin", "admin:core_config_changelist"),
                        ("Approval rules", "admin", "admin:core_approvalrule_changelist"),
                        ("Users & permissions", "admin", "admin:auth_user_changelist"),
                        ("Data import", "masters", None)]),
]

# slug -> (label, module) of every entry, for the "not set up yet" page
PAGES = {slugify(label): (label, module) for label, module, *_ in TOP + [e for _, entries in MENU for e in entries]
         if HEADING not in _}
