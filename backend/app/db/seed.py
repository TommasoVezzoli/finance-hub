"""Seed default categories and categorization rules (idempotent)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Category, CategoryKind, CategoryRule

DEFAULT_CATEGORIES: list[tuple[str, str, CategoryKind]] = [
    ("Groceries", "🛒", CategoryKind.expense),
    ("Dining", "🍽️", CategoryKind.expense),
    ("Transport", "🚆", CategoryKind.expense),
    ("Housing", "🏠", CategoryKind.expense),
    ("Utilities", "💡", CategoryKind.expense),
    ("Subscriptions", "📺", CategoryKind.expense),
    ("Health", "🩺", CategoryKind.expense),
    ("Travel", "✈️", CategoryKind.expense),
    ("Shopping", "🛍️", CategoryKind.expense),
    ("Cash Withdrawal", "🏧", CategoryKind.expense),
    ("Fees", "🧾", CategoryKind.expense),
    ("Other", "❓", CategoryKind.expense),
    ("Salary", "💼", CategoryKind.income),
    ("Other Income", "💰", CategoryKind.income),
    ("Internal Transfer", "🔄", CategoryKind.transfer),
    ("Investments", "📈", CategoryKind.transfer),
]

# (pattern, category name) — matched case-insensitively against description/counterparty.
DEFAULT_RULES: list[tuple[str, str]] = [
    ("esselunga", "Groceries"),
    ("conad", "Groceries"),
    ("coop ", "Groceries"),
    ("carrefour", "Groceries"),
    ("lidl", "Groceries"),
    ("eurospin", "Groceries"),
    ("pam ", "Groceries"),
    ("iperal", "Groceries"),
    ("mcdonald", "Dining"),
    ("burger king", "Dining"),
    ("deliveroo", "Dining"),
    ("glovo", "Dining"),
    ("just eat", "Dining"),
    ("ristorante", "Dining"),
    ("pizzeria", "Dining"),
    ("trenitalia", "Transport"),
    ("italo", "Transport"),
    ("trenord", "Transport"),
    ("atm milano", "Transport"),
    ("uber", "Transport"),
    ("freenow", "Transport"),
    ("autostrade", "Transport"),
    ("telepass", "Transport"),
    ("q8", "Transport"),
    ("eni ", "Transport"),
    ("esso", "Transport"),
    ("affitto", "Housing"),
    ("rent", "Housing"),
    ("enel", "Utilities"),
    ("a2a", "Utilities"),
    ("iren", "Utilities"),
    ("hera ", "Utilities"),
    ("fastweb", "Utilities"),
    ("tim ", "Utilities"),
    ("vodafone", "Utilities"),
    ("iliad", "Utilities"),
    ("wind", "Utilities"),
    ("netflix", "Subscriptions"),
    ("spotify", "Subscriptions"),
    ("disney", "Subscriptions"),
    ("prime video", "Subscriptions"),
    ("amazon prime", "Subscriptions"),
    ("youtube", "Subscriptions"),
    ("icloud", "Subscriptions"),
    ("farmacia", "Health"),
    ("ryanair", "Travel"),
    ("easyjet", "Travel"),
    ("wizz", "Travel"),
    ("booking.com", "Travel"),
    ("airbnb", "Travel"),
    ("amazon", "Shopping"),
    ("zalando", "Shopping"),
    ("decathlon", "Shopping"),
    ("ikea", "Shopping"),
    ("mediaworld", "Shopping"),
    ("prelievo", "Cash Withdrawal"),
    ("atm withdrawal", "Cash Withdrawal"),
    ("commissione", "Fees"),
    ("canone", "Fees"),
    ("imposta di bollo", "Fees"),
    ("stipendio", "Salary"),
    ("salary", "Salary"),
    ("emolumenti", "Salary"),
    ("savings plan", "Investments"),
    ("piano di accumulo", "Investments"),
]


def seed_defaults(db: Session) -> None:
    existing = {c.name: c for c in db.scalars(select(Category)).all()}
    for name, icon, kind in DEFAULT_CATEGORIES:
        if name not in existing:
            cat = Category(name=name, icon=icon, kind=kind)
            db.add(cat)
            existing[name] = cat
    db.flush()

    if not db.scalars(select(CategoryRule)).first():
        for pattern, cat_name in DEFAULT_RULES:
            db.add(CategoryRule(pattern=pattern, category_id=existing[cat_name].id))
    db.commit()
