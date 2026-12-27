def _points(y, a):
    # A tied score enters once, including every observation at the boundary.
    blocks = {}
    for label, score in zip(y, a, strict=True):
        counts = blocks.setdefault(score, [0, 0])
        counts[label] += 1
    tp = fp = 0
    for score in sorted(blocks, reverse=True):
        neg, pos = blocks[score]
        tp += pos
        fp += neg
        yield score, tp, fp
