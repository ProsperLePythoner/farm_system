"""Named URL patterns for customer sales orders."""

from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("export/orders.csv", views.OrderExportView.as_view(), name="order-export"),
    path("export/payments.csv", views.PaymentRegisterExportView.as_view(), name="payment-register-export"),
    path("export/report.csv", views.SalesReportExportView.as_view(), name="report-export"),
    path("", views.OrderListView.as_view(), name="order-list"),
    path("reports/", views.SalesReportView.as_view(), name="reports"),
    path("payments/", views.PaymentRegisterView.as_view(), name="payment-register"),
    path("audit/", views.FinancialAuditView.as_view(), name="financial-audit"),
    path("orders/new/", views.OrderCreateView.as_view(), name="order-create"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<int:pk>/edit/", views.OrderUpdateView.as_view(), name="order-update"),
    path("orders/<int:pk>/delete/", views.OrderDeleteView.as_view(), name="order-delete"),
    path("orders/<int:pk>/payments/new/", views.PaymentCreateView.as_view(), name="payment-create"),
    path("orders/<int:pk>/payments/<int:payment_pk>/edit/", views.PaymentUpdateView.as_view(), name="payment-update"),
    path("orders/<int:pk>/payments/<int:payment_pk>/delete/", views.PaymentDeleteView.as_view(), name="payment-delete"),
]