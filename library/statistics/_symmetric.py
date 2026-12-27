def _half(successes, failures, side):
    n = successes + failures
    if n == 0:
        raise ValueError("At least one non-tied pair is required")
    # Sum the shorter tail as integers and use symmetry for the other side.
    total = 1 << n
    end = min(successes, failures)
    term = tail = 1
    for k in range(1, end + 1):
        term = term * (n - k + 1) // k
        tail += term
    if side == "two-sided":
        return min(total, 2 * tail) / total
    target = successes if side == "less" else failures
    return (tail if target == end else total - tail + term) / total
