"""Seed default categories and categorization rules (idempotent)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Category, CategoryKind, CategoryRule, Transaction
from app.services.categorize import categorize_transactions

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
    # German and international merchants
    ("rewe", "Groceries"),
    ("edeka", "Groceries"),
    ("aldi", "Groceries"),
    ("kaufland", "Groceries"),
    ("penny", "Groceries"),
    ("alnatura", "Groceries"),
    ("despar", "Groceries"),
    ("supermercato", "Groceries"),
    ("supermarkt", "Groceries"),
    ("supermarket", "Groceries"),
    ("uber eats", "Dining"),
    ("lieferando", "Dining"),
    ("wolt", "Dining"),
    ("starbucks", "Dining"),
    ("kfc", "Dining"),
    ("kebab", "Dining"),
    ("sushi", "Dining"),
    ("trattoria", "Dining"),
    ("osteria", "Dining"),
    ("gelateria", "Dining"),
    ("pasticceria", "Dining"),
    ("bäckerei", "Dining"),
    ("bakery", "Dining"),
    ("restaurant", "Dining"),
    ("cafe", "Dining"),
    ("café", "Dining"),
    ("caffè", "Dining"),
    ("deutsche bahn", "Transport"),
    ("db vertrieb", "Transport"),
    ("bvg", "Transport"),
    ("flixbus", "Transport"),
    ("bolt", "Transport"),
    ("lime", "Transport"),
    ("shell", "Transport"),
    ("aral", "Transport"),
    ("parking", "Transport"),
    ("parcheggio", "Transport"),
    ("miete", "Housing"),
    ("telekom", "Utilities"),
    ("apple.com/bill", "Subscriptions"),
    ("openai", "Subscriptions"),
    ("apotheke", "Health"),
    ("pharmacy", "Health"),
    ("mcfit", "Health"),
    ("rossmann", "Shopping"),
    ("dm-drogerie", "Shopping"),
    ("mediamarkt", "Shopping"),
    ("zara", "Shopping"),
    ("primark", "Shopping"),
    ("lufthansa", "Travel"),
    ("trainline", "Travel"),
    ("hotel", "Travel"),
    ("hostel", "Travel"),
    ("bargeldauszahlung", "Cash Withdrawal"),
    ("gehalt", "Salary"),
]

# Lower number wins. Rules you create get 100, so they beat the built-in ones.
BUILTIN_PRIORITY = 200
# Built-in patterns that must be tried before a shorter one they contain.
SPECIFIC_PATTERNS = {"uber eats"}


BUILTIN_CATEGORIES = {name for name, _, _ in DEFAULT_CATEGORIES}


def seed_defaults(db: Session) -> None:
    existing = {c.name: c for c in db.scalars(select(Category)).all()}
    for name, icon, kind in DEFAULT_CATEGORIES:
        if name not in existing:
            cat = Category(name=name, icon=icon, kind=kind)
            db.add(cat)
            existing[name] = cat
    db.flush()

    _add_builtin_rules(db, existing)
    db.commit()


def _add_builtin_rules(db: Session, categories: dict[str, Category]) -> None:
    """Add built-in rules the database doesn't have yet, so upgrades get new merchants.

    Existing uncategorized transactions are categorized when anything was added.
    """
    rules = db.scalars(select(CategoryRule)).all()
    by_pattern = {(r.pattern, r.category_id) for r in rules}
    patterns = {r.pattern for r in rules}
    added = False
    for pattern, cat_name in DEFAULT_RULES:
        category_id = categories[cat_name].id
        priority = BUILTIN_PRIORITY - 10 if pattern in SPECIFIC_PATTERNS else BUILTIN_PRIORITY
        if pattern not in patterns:
            db.add(CategoryRule(pattern=pattern, category_id=category_id, priority=priority))
            added = True
        elif (pattern, category_id) in by_pattern:
            # Older databases stored built-ins at the same priority as your own rules.
            for rule in rules:
                if (rule.pattern, rule.category_id, rule.priority) == (pattern, category_id, 100):
                    rule.priority = priority
    if added:
        db.flush()
        uncategorized = db.scalars(
            select(Transaction).where(Transaction.category_id.is_(None))
        ).all()
        categorize_transactions(db, uncategorized)
