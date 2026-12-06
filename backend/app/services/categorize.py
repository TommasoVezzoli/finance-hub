"""Rules-based transaction categorization."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.db.models import CategoryRule, RuleMatchType, Transaction


def load_rules(db: Session) -> list[CategoryRule]:
    return list(
        db.scalars(
            select(CategoryRule)
            .options(joinedload(CategoryRule.category))
            .order_by(CategoryRule.priority, CategoryRule.id)
        )
    )


def match_category(rules: list[CategoryRule], description: str, counterparty: str | None) -> int | None:
    haystack = f"{description or ''} {counterparty or ''}".lower()
    for rule in rules:
        if rule.match_type == RuleMatchType.regex:
            try:
                if re.search(rule.pattern, haystack, re.IGNORECASE):
                    return rule.category_id
            except re.error:
                continue
        elif rule.pattern.lower() in haystack:
            return rule.category_id
    return None


def categorize_transactions(db: Session, transactions: list[Transaction]) -> int:
    """Assign categories to transactions that don't have one. Returns count categorized."""
    rules = load_rules(db)
    count = 0
    for tx in transactions:
        if tx.category_id is None:
            category_id = match_category(rules, tx.description, tx.counterparty)
            if category_id is not None:
                tx.category_id = category_id
                count += 1
    return count


def apply_rule_retroactively(db: Session, rule: CategoryRule) -> int:
    """Apply a new rule to existing uncategorized transactions."""
    uncategorized = db.scalars(
        select(Transaction).where(Transaction.category_id.is_(None))
    ).all()
    count = 0
    for tx in uncategorized:
        if match_category([rule], tx.description, tx.counterparty) is not None:
            tx.category_id = rule.category_id
            count += 1
    db.commit()
    return count
