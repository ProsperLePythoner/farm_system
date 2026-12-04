"""Named URL patterns for customer sales orders."""

from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("", views.OrderListView.as_view(), name="order-list"),
    path("orders/new/", views.OrderCreateView.as_view(), name="order-create"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<int:pk>/edit/", views.OrderUpdateView.as_view(), name="order-update"),
    path("orders/<int:pk>/delete/", views.OrderDeleteView.as_view(), name="order-delete"),
    path("orders/<int:pk>/payments/new/", views.PaymentCreateView.as_view(), name="payment-create"),
    path("orders/<int:pk>/payments/<int:payment_pk>/edit/", views.PaymentUpdateView.as_view(), name="payment-update"),
    path("orders/<int:pk>/payments/<int:payment_pk>/delete/", views.PaymentDeleteView.as_view(), name="payment-delete"),
]