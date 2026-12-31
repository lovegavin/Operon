# Archived entry comparisons under docs/protocol/operator.md.
args <- commandArgs(TRUE)
kind <- args[1L]
if (kind == "occupationalStatus") {
    tab <- datasets::occupationalStatus
    stopifnot(identical(dim(tab), c(8L, 8L)), sum(tab) == 3498)
    cat(as.integer(t(tab)), sep=" ")
    quit(save="no")
}
emit <- function(x) {
    cat(sprintf("%.17g", as.numeric(x)), sep=" ")
    cat("\n")
}
cat(as.character(getRversion()), as.character(packageVersion("stats")),
    as.character(packageVersion("datasets")), "\n")
x <- as.matrix(read.table(file("stdin"), header=FALSE))
storage.mode(x) <- "double"
k <- nrow(x)
if (kind == "cochran_armitage") {
    stopifnot(ncol(x)==3, k>=2)
    successes <- x[,1]
    totals <- x[,2]
    scores <- x[,3]
    test <- stats::prop.trend.test(successes, totals, scores)
    slope <- unname(coef(stats::lm(I(successes/totals) ~ scores, weights=totals))[2])
    emit(c(test$statistic, test$p.value, sign(slope)*sqrt(test$statistic), slope, sum(totals), k))
} else if (kind == "mantel_haenszel") {
    stopifnot(ncol(x)==4, k>=2)
    tab <- aperm(array(t(x), c(2L, 2L, k)), c(2L, 1L, 3L))
    fit <- stats::mantelhaen.test(tab, correct=FALSE, exact=FALSE, conf.level=as.numeric(args[2L]))
    emit(c(fit$statistic, fit$p.value, fit$estimate, fit$conf.int, k, sum(x)))
} else {
    stopifnot(kind=="woolf_test", ncol(x)==4, k>=2)
    # Residual deviance of an intercept-only weighted model is the homogeneity statistic.
    fit <- function(m) {
        log_or <- log(m) %*% c(1, -1, -1, 1)
        w <- 1/rowSums(1/m)
        model <- stats::lm(drop(log_or) ~ 1, weights=w)
        q <- deviance(model)
        df <- df.residual(model)
        c(q, df, stats::pchisq(q, df, lower.tail=FALSE), k, sum(m), exp(coef(model)), exp(log_or), w)
    }
    emit(fit(if (any(x==0)) x + 0.5 else x))
    # Retain the unconditional half-cell convention used in the R stats Mantel-Haenszel example.
    emit(fit(x + 0.5))
}
