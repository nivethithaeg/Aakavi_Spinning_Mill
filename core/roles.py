"""Role based access matrix.

Each role maps a module code to an access level:
    view    - can open lists, details and reports of the module
    edit    - can also create / edit drafts and submit
    approve - can also approve, post, cancel and reverse
Unit restriction is applied separately through UserProfile.units.
"""

OWNER = "OWNER"
ADMIN = "ADMIN"
UNIT_MANAGER = "UNIT_MANAGER"
ACCOUNTS = "ACCOUNTS"
STORES = "STORES"
PRODUCTION = "PRODUCTION"
HR = "HR"
QUALITY = "QUALITY"
DOUBLING_SUPERVISOR = "DOUBLING_SUPERVISOR"

ROLE_CHOICES = [
    (OWNER, "Owner / Director"),
    (ADMIN, "ERP Administrator"),
    (UNIT_MANAGER, "Unit Manager"),
    (ACCOUNTS, "Accounts User"),
    (STORES, "Stores User"),
    (PRODUCTION, "Production Supervisor"),
    (HR, "HR / Timekeeper"),
    (QUALITY, "Quality / Lab User"),
    (DOUBLING_SUPERVISOR, "Doubling Supervisor"),
]

MODULES = {
    "dashboard": "Dashboard",
    "masters": "Master Data",
    "expenses": "Daily Expenses",
    "inventory": "Inventory",
    "transfers": "Inter-Unit Transfers",
    "production": "Production & Wastage",
    "doubling": "Doubling Job-Work",
    "conversion": "Conversion Units",
    "packing": "Packing Material",
    "hr": "Employees",
    "attendance": "Attendance & Leave",
    "payroll": "Salary / Payroll Inputs",
    "purchase": "Purchase",
    "sales": "Sales",
    "accounts": "Receivables / Payables",
    "quality": "Quality / Lab",
    "maintenance": "Machine Maintenance",
    "electricity": "Electricity",
    "reports": "Reports",
    "finance_reports": "Financial Reports",
    "costing": "Costing",
    "profit_loss": "Profit & Loss",
    "audit": "Audit Log",
    "admin": "Users & Configuration",
}

LEVELS = {"view": 1, "edit": 2, "approve": 3}

_ALL_APPROVE = {m: "approve" for m in MODULES}
_ALL_VIEW = {m: "view" for m in MODULES if m != "profit_loss"}      # Profit & Loss: the administrator only

ROLE_MATRIX = {
    OWNER: dict(_ALL_VIEW),  # read-only: sees every module, changes nothing
    ADMIN: dict(_ALL_APPROVE),
    UNIT_MANAGER: {
        # Only Production, Quality, Maintenance and Inventory, read-only (plus the dashboard).
        "dashboard": "view", "inventory": "view", "production": "view", "quality": "view", "maintenance": "view",
    },
    ACCOUNTS: {
        "dashboard": "view", "masters": "view", "expenses": "edit", "purchase": "edit",
        "sales": "edit", "accounts": "edit", "payroll": "view", "reports": "view",
        "finance_reports": "view", "inventory": "view", "doubling": "view", "conversion": "view",
    },
    STORES: {
        "dashboard": "view", "masters": "view", "inventory": "edit", "transfers": "edit",
        "packing": "edit", "doubling": "edit", "conversion": "edit", "purchase": "edit",
        "sales": "edit", "reports": "view", "production": "view",
    },
    PRODUCTION: {
        "dashboard": "view", "masters": "view", "production": "edit", "maintenance": "edit",
        "inventory": "view", "reports": "view", "quality": "view",
    },
    HR: {
        "dashboard": "view", "hr": "edit", "attendance": "edit", "payroll": "edit", "reports": "view",
    },
    QUALITY: {
        "dashboard": "view", "masters": "view", "quality": "edit", "inventory": "view",
        "production": "view", "reports": "view",
    },
    DOUBLING_SUPERVISOR: {
        "dashboard": "view", "doubling": "edit", "conversion": "edit", "inventory": "view",
    },
}

# Role that may delete entries and correct posted documents which wrote no ledger rows.
FULL_CONTROL_ROLES = (ADMIN,)

# Documents left out of a role's side menu (role -> document keys). Permissions do not change:
# the pages still open from links, alerts and reports.
HIDDEN_MENU_DOCS = {
    OWNER: ("invoice", "sales_return"),
    ADMIN: ("invoice", "sales_return"),
}

# Side menu groups a role sees; roles not listed see every group they have access to.
MENU_GROUPS = {
    UNIT_MANAGER: ("Inventory", "Production", "Quality", "Maintenance"),
    DOUBLING_SUPERVISOR: ("Inventory", "Doubling job-work", "Conversion units"),
}


def role_level(role, module):
    return LEVELS.get(ROLE_MATRIX.get(role, {}).get(module, ""), 0)
