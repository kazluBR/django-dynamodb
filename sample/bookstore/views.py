from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from .models import Book, Category, Order, OrderItem


def catalog(request):
    books = Book.objects.select_related("author").all()
    query = request.GET.get("q", "").strip()
    category_slug = request.GET.get("category", "").strip()
    if query:
        books = books.filter(
            Q(title__icontains=query) | Q(author__name__icontains=query)
        )
    if category_slug:
        books = books.filter(categories__slug=category_slug)
    return render(request, "bookstore/catalog.html", {
        "books": books,
        "categories": Category.objects.all(),
        "query": query,
        "category_slug": category_slug,
    })


def book_detail(request, pk):
    book = get_object_or_404(
        Book.objects.select_related("author"), pk=pk
    )
    return render(request, "bookstore/book_detail.html", {"book": book})


@login_required
def create_order(request, pk):
    book = get_object_or_404(Book, pk=pk)
    if request.method == "POST":
        quantity = max(1, int(request.POST.get("quantity", "1")))
        with transaction.atomic():
            order = Order.objects.create(customer=request.user)
            OrderItem.objects.create(
                order=order, book=book, quantity=quantity,
                unit_price=book.price,
            )
        return redirect("my_orders")
    return render(request, "bookstore/create_order.html", {"book": book})


@login_required
def my_orders(request):
    orders = Order.objects.filter(
        customer=request.user
    ).prefetch_related("items__book")
    return render(request, "bookstore/my_orders.html", {"orders": orders})
