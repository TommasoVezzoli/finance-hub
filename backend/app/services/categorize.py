"""Rules-based transaction categorization."""

import re
from decimal import Decimal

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


_NOT_AFTER_LETTER = r"(?<![^\W\d_])"
_NOT_BEFORE_LETTER = r"(?![^\W\d_])"


def _contains(pattern: str, haystack: str) -> bool:
    """Substring match anchored to word starts, so "rent" does not hit "corrente".

    Short patterns must also end the word. Digits don't count as part of a word,
    because banks often glue reference numbers to merchant names.
    """
    pattern = pattern.lower()
    if not pattern:
        return False
    regex = re.escape(pattern)
    if pattern[0].isalpha():
        regex = _NOT_AFTER_LETTER + regex
    if len(pattern) <= 4 and pattern[-1].isalpha():
        regex += _NOT_BEFORE_LETTER
    return re.search(regex, haystack) is not None


def match_category(
    rules: list[CategoryRule],
    description: str,
    counterparty: str | None,
    amount: Decimal | None = None,
) -> int | None:
    haystack = f"{description or ''} {counterparty or ''}".lower()
    for rule in rules:
        if rule.outgoing_only and amount is not None and amount >= 0:
            continue
        if rule.match_type == RuleMatchType.regex:
            try:
                if re.search(rule.pattern, haystack, re.IGNORECASE):
                    return rule.category_id
            except re.error:
                continue
        elif _contains(rule.pattern, haystack):
            return rule.category_id
    return None


def categorize_transactions(db: Session, transactions: list[Transaction]) -> int:
    """Assign categories to transactions that don't have one. Returns count categorized."""
    rules = load_rules(db)
    count = 0
    for tx in transactions:
        if tx.category_id is None:
            category_id = match_category(rules, tx.description, tx.counterparty, tx.amount)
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
        if match_category([rule], tx.description, tx.counterparty, tx.amount) is not None:
            tx.category_id = rule.category_id
            count += 1
    db.commit()
    return count
