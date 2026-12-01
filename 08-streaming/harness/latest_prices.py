"""Fixtures and independent row checks for latest-price materializations."""

from datetime import datetime
from math import isclose

from psycopg import sql


def latest_price_fixture(events):
    latest = {}
    for event in events:
        product = event["product_id"]
        if product not in latest or event["seq"] > latest[product]["seq"]:
            latest[product] = event

    # Simulate an earlier observation being published after a newer one.
    for i, event in enumerate(events):
        if event["seq"] < latest[event["product_id"]]["seq"]:
            return events[:i] + events[i + 1:] + [event], latest
    return events, latest


def latest_price_failures(conn, schema, table, expected):
    query = sql.SQL(
        "SELECT product_id, price, currency, in_stock, event_ts, seq FROM {}"
    ).format(sql.Identifier(schema, table))
    rows = {
        product: (price, currency, in_stock, event_ts, seq)
        for product, price, currency, in_stock, event_ts, seq in conn.execute(query)
    }

    failures = []
    missing = expected.keys() - rows.keys()
    extra = rows.keys() - expected.keys()
    if missing or extra:
        failures.append(f"latest-price products differ: missing {sorted(missing)[:5]}, unexpected {sorted(extra)[:5]}")

    actual_sum = sum(float(row[0]) for row in rows.values())
    expected_sum = sum(event["price"] for event in expected.values())
    if not isclose(actual_sum, expected_sum, rel_tol=0, abs_tol=0.05):
        failures.append(f"latest-price total {actual_sum:.2f}, expected {expected_sum:.2f}")

    for product in sorted(expected.keys() & rows.keys()):
        event = expected[product]
        price, currency, in_stock, event_ts, seq = rows[product]
        if seq != event["seq"]:
            failures.append(f"product {product}: latest seq {seq}, expected {event['seq']}")
        if event_ts != datetime.fromisoformat(event["event_ts"]):
            failures.append(f"product {product}: event_ts does not match its latest event")
        if not isclose(float(price), event["price"], rel_tol=0, abs_tol=0.005):
            failures.append(f"product {product}: price does not match its latest event")
        if currency != event["currency"] or in_stock != event["in_stock"]:
            failures.append(f"product {product}: currency or in_stock does not match its latest event")

    return failures
