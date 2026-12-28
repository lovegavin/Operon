def _phi2(data, rows, cols, n):
    # Evaluate the squared deviations as integer cross-products before division.
    return fsum((x*n - r*c)**2 / (n*n*r*c)
                for row, r in zip(data, rows) for x, c in zip(row, cols))
