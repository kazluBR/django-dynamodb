from django.urls import path

from . import views

urlpatterns = [
    path("", views.catalog, name="catalog"),
    path("books/<uuid:pk>/", views.book_detail, name="book_detail"),
    path("books/<uuid:pk>/order/", views.create_order, name="create_order"),
    path("my-orders/", views.my_orders, name="my_orders"),
]
