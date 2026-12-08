"""Distance-weighted three-neighbor reasoning from labeled replica gauges."""
from collections import defaultdict
from math import sqrt

from core.errors import DomainError

AXES = (("angle_deg", 15, 2.4), ("gap_mm", 4, 3.0), ("loss_mm", 8, 1.5))


def distance(query, gauge):
    return sqrt(sum(weight * (float(query[axis] - gauge[axis]) / scale)**2
                    for axis, scale, weight in AXES))


def nearest(query, gauges):
    if len(gauges) < 6 or len({gauge["profile"] for gauge in gauges}) != 3:
        raise DomainError(409, "Weighted k nearest neighbors needs a library spanning all three profiles")
    nearby = sorted(((gauge, distance(query, gauge)) for gauge in gauges),
                    key=lambda pair: (pair[1], pair[0]["ref"]))[:3]
    votes = defaultdict(float)
    for gauge, discrepancy in nearby:
        votes[gauge["profile"]] += 1 / (0.025 + discrepancy)
    label = max(votes, key=votes.get)
    return label, votes[label] / sum(votes.values()), nearby
