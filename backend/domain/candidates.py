from decimal import Decimal

from domain.benches import stock


def alternatives(conn, query, bench_code, profile):
    for insert in stock(conn, bench_code):
        if insert["profile"] != profile or insert["trial_ref"] is not None:
            continue
        angle = abs(query["angle_deg"] - insert["angle_deg"])
        padding = abs(query["gap_mm"] - insert["pad_mm"])
        if angle <= Decimal("0.8") and padding <= Decimal("0.25"):
            yield insert["code"], angle, padding
