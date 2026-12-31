# Source controls for docs/protocol/operator.md. Input values use binary64 hex text.
arg <- commandArgs(trailingOnly = TRUE)
method <- arg[1]
args <- jsonlite::fromJSON(arg[2])
d <- read.csv(file("stdin"), colClasses = "character", check.names = FALSE)
x <- vapply(d, as.numeric, numeric(nrow(d)))
stopifnot(all(is.finite(x) | is.na(x)))
inputs <- list(rows = nrow(x), columns = colnames(x))
versions <- list(R = R.version.string, stats = as.character(packageVersion("stats")),
                 jsonlite = as.character(packageVersion("jsonlite")))

if (method == "quade_test") {
    z <- stats::quade.test(x)
    ans <- list(F = unname(z$statistic), df1 = unname(z$parameter[1]),
                df2 = unname(z$parameter[2]), p = z$p.value,
                n_blocks = nrow(x), n_treatments = ncol(x))
} else if (method == "goldfeld_quandt") {
    versions$lmtest <- as.character(packageVersion("lmtest"))
    fit <- data.frame(y = x[, args$response], regressor = x[, args$regressor], rank_by = x[, args$order_by])
    fit <- fit[complete.cases(fit), ]
    z <- lmtest::gqtest(y ~ regressor, point = 0.5, fraction = args$fraction,
                        alternative = sub("-", ".", args$alternative, fixed = TRUE),
                        order.by = ~ rank_by, data = fit)
    inputs$ordered_rows <- as.integer(row.names(fit)[order(fit$rank_by)])
    ans <- list(statistic = unname(z$statistic), df1 = unname(z$parameter[1]),
                df2 = unname(z$parameter[2]), p = z$p.value, n = nrow(fit),
                segment1_n = unname(z$parameter[2]) + 2, segment2_n = unname(z$parameter[1]) + 2)
} else if (method == "mauchly_test") {
    fit <- stats::lm(x ~ 1)
    z <- stats::mauchly.test(fit, T = diag(ncol(x)))
    q <- ncol(x)
    n <- df.residual(fit)
    # The htest exposes W and p. Recover the auxiliary chi-square from W.
    adj <- n - (2*q*q + q + 2)/(6*q)
    ans <- list(W = unname(z$statistic), chi2 = -adj*log(unname(z$statistic)),
                df = q*(q + 1)/2 - 1, p = z$p.value, n_features = q, n = nrow(x))
} else if (method == "hotelling_t2") {
    y <- x[, -1, drop = FALSE]
    keep <- complete.cases(x)
    g <- factor(x[keep, 1])
    y <- y[keep, , drop = FALSE]
    fit <- summary(stats::manova(y ~ g), test = "Hotelling-Lawley")$stats
    # A single between-group contrast gives T-squared = residual df times the trace.
    ans <- list(T2 = fit["g", "Hotelling-Lawley"]*fit["Residuals", "Df"],
                F = fit["g", "approx F"], df1 = fit["g", "num Df"], df2 = fit["g", "den Df"],
                p = fit["g", "Pr(>F)"], n_a = sum(g == "0"), n_b = sum(g == "1"), n_features = ncol(y))
} else if (method == "box_m") {
    pairs <- split(seq_len(nrow(x)), factor(x[, 1], levels = unique(x[, 1])))
    ans <- lapply(pairs, function(i) list(rows = i, covariance = stats::cov(x[i, -1, drop = FALSE])))
} else if (method == "tost_equivalence") {
    ans <- lapply(colnames(x)[-1], function(field) {
        a <- na.omit(x[x[, 1] == 0, field])
        b <- na.omit(x[x[, 1] == 1, field])
        lo <- stats::t.test(a, b, mu = -args$margin, alternative = "greater", var.equal = args$equal_var)
        hi <- stats::t.test(a, b, mu = args$margin, alternative = "less", var.equal = args$equal_var)
        ci <- stats::t.test(a, b, conf.level = 1 - 2*args$alpha, var.equal = args$equal_var)
        p <- max(lo$p.value, hi$p.value)
        delta <- unname(ci$estimate[1] - ci$estimate[2])
        c(delta, ci$stderr, unname(ci$parameter), unname(lo$statistic), lo$p.value,
          unname(hi$statistic), hi$p.value, p, as.integer(p < args$alpha),
          ci$conf.int[1], ci$conf.int[2], length(a), length(b), delta)
    })
} else {
    stop("Unknown method")
}
cat(jsonlite::toJSON(list(answer = ans, inputs = inputs, versions = versions),
                     digits = NA, auto_unbox = TRUE, na = "null"))
