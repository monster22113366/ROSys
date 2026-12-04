"""Half-open byte ranges [start, end).

``sum`` counts multiplicity and ``union`` counts each address once. Empty ranges
(start == end) are legal and contribute nothing; reversed ranges are a caller
bug and raise instead of disappearing silently (A09).
"""


def check(ranges):
    out = []
    for a, b in ranges:
        if not (isinstance(a, int) and isinstance(b, int)):
            raise TypeError(f"区间端点必须是整数: {(a, b)!r}")
        if b < a:
            raise ValueError(f"反向区间 [{a:#x}, {b:#x})")
        out.append((a, b))
    return out


def merge(ranges):
    merged = []
    for a, b in sorted(r for r in check(ranges) if r[1] > r[0]):
        if merged and a <= merged[-1][1]:          # adjacency merges: [0,4)+[4,8) = [0,8)
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def metrics(ranges):
    ranges = check(ranges)
    merged = merge(ranges)
    total = sum(b - a for a, b in ranges)
    occupied = sum(b - a for a, b in merged)
    span = merged[-1][1] - merged[0][0] if merged else 0
    return dict(sum=total, union=occupied, span=span, gaps=span - occupied,
                overlap=total - occupied, intervals=merged)


def clipped(ranges, start, stop):
    """Intersect each range with [start, stop); pieces outside vanish, empties are dropped."""
    if stop < start:
        raise ValueError("裁剪窗口反向")
    return [(max(start, a), min(stop, b)) for a, b in check(ranges) if a < stop and b > start]


def subtract(ranges, holes):
    """Bytes of ``ranges`` (merged) not covered by ``holes``."""
    out = []
    holes = merge(holes)
    for a, b in merge(ranges):
        cursor = a
        for h0, h1 in holes:
            if h1 <= cursor or h0 >= b:
                continue
            if h0 > cursor:
                out.append([cursor, h0])
            cursor = max(cursor, h1)
            if cursor >= b:
                break
        if cursor < b:
            out.append([cursor, b])
    return out


def length(ranges):
    return sum(b - a for a, b in merge(ranges))
