"""Side menu. Each entry: (label, module needed, url name[, 1 = indented under the heading above]).

Entries without a url name open a "not set up yet" page. When a page is built, put its url name here.
"""
from django.utils.text import slugify

HEADING = "heading"   # a label without a link

TOP = [  # label, module, url name, icon
    ("Dashboard", "dashboard", "home", "bi-speedometer2"),
    ("Alerts", "dashboard", "alerts", "bi-exclamation-triangle"),
    ("Reports", "reports", None, "bi-bar-chart"),
    ("Daily owner report", "reports", None, "bi-file-earmark-text"),
]


def _soon(module, *labels):
    return [(label, module, None) for label in labels]


MENU = [
    ("Accounts", [("Daily expenses", "expenses", "expense_list"), ("Outstanding & ageing", "accounts", HEADING),
                  ("Receivable", "accounts", "receivable", 1), ("Payable", "accounts", "payable", 1),
                  ("Payment / Receipt", "accounts", "payment_list")]),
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
    ("Sales", [("Sales Record", "sales", "sales_list")]),
    ("Quality", _soon("quality", "Quality hold / releases", "Quality tests")),
    ("Maintenance", _soon("maintenance", "Breakdown log", "Preventive maintenance")),
    ("HR & Attendance", _soon("hr", "Employees", "Employee exits")
     + _soon("attendance", "Leave applications", "Daily attendance entry", "Biometric import", "Attendance records",
             "Attendance exceptions")),
    ("Masters", [("Units", "masters", "admin:core_unit_changelist"),
                 ("Stores / locations", "masters", "admin:core_store_changelist"),
                 ("Departments", "masters", "admin:core_department_changelist")]
     + _soon("masters", "Units of measure", "Yarn counts", "Items", "Parties", "Shifts", "Machines", "Waste categories")
     + [("Expense categories", "masters", "expense_categories")] + _soon("masters", "Quality parameters", "Leave types")),
    ("Administration", [("Business settings", "admin", "admin:core_config_changelist"),
                        ("Approval rules", "admin", "admin:core_approvalrule_changelist"),
                        ("Users & permissions", "admin", "admin:auth_user_changelist"),
                        ("Data import", "masters", None),
                        ("Audit log", "audit", "admin:core_auditlog_changelist")]),
]

# slug -> (label, module) of every entry, for the "not set up yet" page
PAGES = {slugify(label): (label, module) for label, module, *_ in TOP + [e for _, entries in MENU for e in entries]
         if HEADING not in _}
