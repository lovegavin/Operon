def _kurtosis_z(n, kurtosis):
    # Anscombe-Glynn transform of Pearson kurtosis. Beyond the pole the
    # transform no longer orders observations with respect to the null.
    with localcontext() as ctx:
        ctx.prec = 36
        mean = Decimal(3*(n-1))/(n+1)
        variance = Decimal(24*n*(n-2)*(n-3))/((n+1)**2*(n+3)*(n+5))
        skew = (Decimal(6*(n*n-5*n+2))/((n+7)*(n+9))
                * (Decimal(6*(n+3)*(n+5))/(n*(n-2)*(n-3))).sqrt())
        inverse = 2/skew
        a = 6 + 4*inverse*(inverse + (1+inverse*inverse).sqrt())
        denominator = 1 + (Decimal(kurtosis) - mean) * (2/(variance*(a-4))).sqrt()
        if denominator <= 0:
            raise ValueError("Kurtosis outside the monotone range of the approximation")
        root = (((1-2/a)/denominator).ln()/3).exp()
        scale = 2/(9*a)
        return float((1-scale-root)/scale.sqrt())
