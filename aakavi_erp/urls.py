from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.urls import path, re_path
from django.views.generic import RedirectView
from django.views.static import serve

from conversion import views as conversion
from core import alerts, logins, views as cv
from core.activity import activity_log, restore_entry
from core.dashboard import dashboard
from core.inventory import inventory, inventory_transfers
from core.masters import MASTERS, master_history
from core.names import name_add
from core.warm import SignIn
from costing import views as costing
from costing.per_kg_page import cost_per_kg
from costing.profit_loss_page import profit_loss, profit_loss_entry, profit_loss_lock
from daily_attendance import views as attendance
from daily_quality import views as quality
from doubling import views as doubling
from electricity import views as electricity
from expenses import views as accounts
from machine_maintenance import views as maintenance
from purchase import views as purchase
from sales import orders, views as sales
from spinning import views as spinning
from stock_transfer import views as transfer

admin.site.site_header = "AAKAVI Spinning Mills ERP - Administration"
admin.site.site_title = "AAKAVI ERP admin"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", SignIn.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password/", auth_views.PasswordChangeView.as_view(success_url="/"), name="password_change"),

    path("", dashboard, name="home"),
    path("page/dashboard/", RedirectView.as_view(pattern_name="home")),
    path("page/cash-bank-book/", RedirectView.as_view(pattern_name="payment_list")),
    path("page/purchase-orders/", RedirectView.as_view(pattern_name="purchase_list")),
    path("page/production-entries/", RedirectView.as_view(pattern_name="production_list")),
    path("page/wastage-entries/", RedirectView.as_view(pattern_name="wastage_entry_list")),
    path("page/daily-attendance-entry/", RedirectView.as_view(pattern_name="daily_attendance")),
    path("page/<slug:slug>/", sales.page, name="page"),
    path("sales-record/", sales.sales_list, name="sales_list"),
    path("costing/conversion-cost/", costing.conversion_cost, name="conversion_cost"),
    path("costing/conversion-cost/entry/", costing.cost_entry, name="conversion_cost_entry"),
    path("costing/conversion-cost/<int:pk>/delete/", costing.sheet_delete, name="conversion_cost_delete"),
    path("costing/conversion-cost/amount/<int:pk>/delete/", costing.amount_delete, name="conversion_cost_amount_delete"),
    path("costing/cost-per-kg/", cost_per_kg, name="cost_per_kg"),
    path("costing/profit-loss/", profit_loss, name="profit_loss"),
    path("costing/profit-loss/entry/", profit_loss_entry, name="profit_loss_entry"),
    path("costing/profit-loss/lock/", profit_loss_lock, name="profit_loss_lock"),
    path("sales-record/new/", sales.sales_form, name="sales_new"),
    path("sales-record/<int:pk>/edit/", sales.sales_form, name="sales_edit"),
    path("sales-record/<int:pk>/paid/", sales.sales_paid, name="sales_paid"),
    path("sales-record/<int:pk>/delete/", sales.sales_delete, name="sales_delete"),
    path("pending-orders/", orders.order_list, name="pending_order_list"),
    path("pending-orders/new/", orders.order_form, name="pending_order_new"),
    path("pending-orders/<int:pk>/edit/", orders.order_form, name="pending_order_edit"),
    path("pending-orders/<int:pk>/delete/", orders.order_delete, name="pending_order_delete"),
    path("sales-category/add/", sales.category_add, name="category_add"),

    path("purchase-orders/", purchase.purchase_list, name="purchase_list"),
    path("purchase-orders/new/", purchase.purchase_form, name="purchase_new"),
    path("purchase-orders/<int:pk>/edit/", purchase.purchase_form, name="purchase_edit"),
    path("purchase-orders/<int:pk>/delete/", purchase.purchase_delete, name="purchase_delete"),
    re_path(r"^purchase-orders/add/(?P<kind>supplier|item|category)/$", purchase.option_add, name="purchase_option_add"),

    path("production-entries/", spinning.production_list, name="production_list"),
    path("production-entries/new/", spinning.production_form, name="production_new"),
    path("production-entries/<int:pk>/edit/", spinning.production_form, name="production_edit"),
    path("production-entries/<int:pk>/delete/", spinning.production_delete, name="production_delete"),
    path("production-entries/count/add/", spinning.count_add, name="yarn_count_add"),
    path("wastage-entries/", spinning.wastage_list, name="wastage_entry_list"),
    path("wastage-entries/new/", spinning.wastage_form, name="wastage_entry_new"),
    path("wastage-entries/<int:pk>/edit/", spinning.wastage_form, name="wastage_entry_edit"),
    path("wastage-entries/<int:pk>/delete/", spinning.wastage_delete, name="wastage_entry_delete"),
    path("wastage-entries/department/add/", spinning.wastage_department_add, name="wastage_department_add"),
    path("wastage-entries/category/add/", spinning.wastage_category_add, name="wastage_category_add"),

    path("inventory/", inventory, name="inventory"),
    path("inventory/transfers/", inventory_transfers, name="inventory_transfers"),

    path("quality/", quality.quality_list, name="quality_list"),
    path("quality/new/", quality.quality_form, name="quality_new"),
    path("quality/<int:pk>/edit/", quality.quality_form, name="quality_edit"),
    path("quality/<int:pk>/delete/", quality.quality_delete, name="quality_delete"),
    path("maintenance/", maintenance.maintenance_list, name="maintenance_list"),
    path("maintenance/new/", maintenance.maintenance_form, name="maintenance_new"),
    path("maintenance/<int:pk>/edit/", maintenance.maintenance_form, name="maintenance_edit"),
    path("maintenance/<int:pk>/delete/", maintenance.maintenance_delete, name="maintenance_delete"),
    path("daily-attendance/", attendance.attendance, name="daily_attendance"),
    path("daily-attendance/spindles/<int:pk>/edit/", attendance.attendance, name="total_spindles_edit"),
    path("daily-attendance/spindles/<int:pk>/delete/", attendance.spindles_delete, name="total_spindles_delete"),
    path("daily-attendance/staff/new/", attendance.staff_form, {"kind": "office_staff"}, name="office_staff_new"),
    path("daily-attendance/staff/<int:pk>/edit/", attendance.staff_form, {"kind": "office_staff"}, name="office_staff_edit"),
    path("daily-attendance/staff/<int:pk>/delete/", attendance.staff_delete, {"kind": "office_staff"}, name="office_staff_delete"),
    path("daily-attendance/mill-staff/new/", attendance.staff_form, {"kind": "mill_staff"}, name="mill_staff_new"),
    path("daily-attendance/mill-staff/<int:pk>/edit/", attendance.staff_form, {"kind": "mill_staff"}, name="mill_staff_edit"),
    path("daily-attendance/mill-staff/<int:pk>/delete/", attendance.staff_delete, {"kind": "mill_staff"}, name="mill_staff_delete"),
    path("daily-attendance/labour-salary/new/", attendance.labour_form, name="labour_salary_new"),
    path("daily-attendance/labour-salary/<int:pk>/edit/", attendance.labour_form, name="labour_salary_edit"),
    path("daily-attendance/labour-salary/<int:pk>/delete/", attendance.labour_delete, name="labour_salary_delete"),
    path("electricity/", electricity.electricity, name="electricity"),
    path("electricity/<int:pk>/edit/", electricity.electricity, name="electricity_edit"),
    path("electricity/<int:pk>/delete/", electricity.electricity_delete, name="electricity_delete"),
    path("transfers/", transfer.transfer_list, name="transfer_list"),
    path("transfers/new/", transfer.transfer_form, name="transfer_new"),
    path("transfers/<int:pk>/edit/", transfer.transfer_form, name="transfer_edit"),
    path("transfers/<int:pk>/delete/", transfer.transfer_delete, name="transfer_delete"),
    path("transfers/category/add/", transfer.category_add, name="transfer_category_add"),

    path("conversion/", conversion.conversion_list, name="conversion_list"),
    path("conversion/count/add/", conversion.conversion_count_add, name="conversion_count_add"),
    path("conversion/new/", conversion.conversion_form, name="conversion_new"),
    path("conversion/<int:pk>/edit/", conversion.conversion_form, name="conversion_edit"),
    path("conversion/<int:pk>/delete/", conversion.conversion_delete, name="conversion_delete"),
    path("conversion-wastage/", conversion.wastage_list, name="conversion_wastage_list"),
    path("conversion-wastage/new/", conversion.wastage_form, name="conversion_wastage_new"),
    path("conversion-wastage/<int:pk>/edit/", conversion.wastage_form, name="conversion_wastage_edit"),
    path("conversion-wastage/<int:pk>/delete/", conversion.wastage_delete, name="conversion_wastage_delete"),
    path("packaging-materials/", conversion.packaging_list, name="packaging_list"),
    path("packaging-materials/new/", conversion.packaging_form, name="packaging_new"),
    path("packaging-materials/<int:pk>/edit/", conversion.packaging_form, name="packaging_edit"),
    path("packaging-materials/<int:pk>/delete/", conversion.packaging_delete, name="packaging_delete"),

    path("doubling/", doubling.doubling_list, name="doubling_list"),
    path("doubling/new/", doubling.doubling_form, name="doubling_new"),
    path("doubling/count/add/", doubling.doubling_count_add, name="doubling_count_add"),
    path("doubling/<int:pk>/edit/", doubling.doubling_form, name="doubling_edit"),
    path("doubling/<int:pk>/delete/", doubling.doubling_delete, name="doubling_delete"),
    path("doubling-wastage/", doubling.wastage_list, name="wastage_list"),
    path("doubling-wastage/new/", doubling.wastage_form, name="wastage_new"),
    path("doubling-wastage/<int:pk>/edit/", doubling.wastage_form, name="wastage_edit"),
    path("doubling-wastage/<int:pk>/delete/", doubling.wastage_delete, name="wastage_delete"),
    path("doubling-wastage/name/add/", doubling.wastage_name_add, name="wastage_name_add"),

    *[path(f"masters/{key}/", master_history, {"key": key}, name=f"master_{key}") for key in MASTERS],

    path("activity-log/", activity_log, name="activity_log"),
    path("activity-log/<int:pk>/restore/", restore_entry, name="restore_entry"),
    path("logins/", logins.login_list, name="login_list"),
    path("logins/<int:pk>/", logins.login_change, name="login_change"),
    path("names/add/", name_add, name="name_add"),
    path("alerts/", alerts.alerts_page, name="alerts"),
    path("alerts/menu/", alerts.alerts_menu, name="alerts_menu"),

    path("d/expense/", cv.doc_list, {"key": "expense"}, name="expense_list"),
    path("expense-category/add/", accounts.category_add, name="expense_category_add"),
    path("r/expcat/", cv.rec_list, {"key": "expcat"}, name="expense_categories"),
    path("accounts-report/receivable/", accounts.receivable, name="receivable"),
    path("accounts-report/receivable/party/", accounts.receivable_party, name="receivable_party"),
    path("accounts-report/payable/", accounts.payable, name="payable"),
    path("accounts-report/payable/party/", accounts.payable_party, name="payable_party"),
    path("current-balance/", accounts.current_balance, name="current_balance"),
    path("current-balance/transfer/", accounts.cash_transfer, name="cash_transfer"),
    path("current-balance/transfer/<int:pk>/delete/", accounts.cash_transfer_delete, name="cash_transfer_delete"),
    path("payment-receipt/", accounts.payment_list, name="payment_list"),
    path("payment-receipt/new/", accounts.payment_form, name="payment_new"),
    path("payment-receipt/<int:pk>/edit/", accounts.payment_form, name="payment_edit"),
    path("payment-receipt/<int:pk>/delete/", accounts.payment_delete, name="payment_delete"),
    path("payment-receipt/name/add/", accounts.payment_name_add, name="payment_name_add"),

    # bookmarks to pages of the earlier version
    path("d/so/new/", RedirectView.as_view(pattern_name="sales_new")),
    re_path(r"^d/(?!expense/)", RedirectView.as_view(url="/")),
    re_path(r"^r/(?!expcat/)", RedirectView.as_view(url="/")),
    path("reports/receivables/", RedirectView.as_view(pattern_name="receivable")),
    path("reports/payables/", RedirectView.as_view(pattern_name="payable")),
    re_path(r"^(?:reports|owner-report|stock-ledger|attendance|import)/", RedirectView.as_view(url="/")),

    # workflow documents and master records listed in core.registry
    path("d/<str:key>/", cv.doc_list, name="doc_list"),
    path("d/<str:key>/new/", cv.doc_form, name="doc_create"),
    path("d/<str:key>/<int:pk>/", cv.doc_detail, name="doc_detail"),
    path("d/<str:key>/<int:pk>/edit/", cv.doc_form, name="doc_edit"),
    path("d/<str:key>/<int:pk>/print/", cv.doc_print, name="doc_print"),
    path("d/<str:key>/<int:pk>/do/<str:action>/", cv.doc_action, name="doc_action"),
    path("r/<str:key>/", cv.rec_list, name="rec_list"),
    path("r/<str:key>/new/", cv.rec_form, name="rec_create"),
    path("r/<str:key>/<int:pk>/", cv.rec_detail, name="rec_detail"),
    path("r/<str:key>/<int:pk>/edit/", cv.rec_form, name="rec_edit"),
    path("r/<str:key>/<int:pk>/do/<str:action>/", cv.rec_action, name="rec_action"),
    path("attach/<int:ct>/<int:pk>/", cv.attach, name="attach"),
    # uploaded bills are served only to logged-in users (LoginRequiredMiddleware)
    re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
]
