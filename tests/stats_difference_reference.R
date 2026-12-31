# See docs/protocol/operator.md. Emit raw package results and direct tails separately.
args <- commandArgs(TRUE)
stopifnot(length(args) == 1, as.character(packageVersion("randtests")) == "1.0.2",
          as.character(packageVersion("Kendall")) == "2.2.2")
for (name in c("grubbs.test.R", "pgrubbs.R", "qgrubbs.R"))
    source(file.path(args[1L], name))
cat(as.character(getRversion()), as.character(packageVersion("stats")),
    as.character(packageVersion("randtests")), as.character(packageVersion("Kendall")), "\n")

reference <- function(kind, tail, m, values) {
    x <- values[seq_len(m)]
    if (kind == "grubbs_test") {
        g <- grubbs.test(x, type = 10, two.sided = TRUE)
        a <- grubbs.test(x, type = 10, two.sided = FALSE)
        levels <- c(0.001, 0.01, 0.05, 0.1, 0.5)
        critical <- qgrubbs(1 - levels/2, m, type = 10)
        G <- unname(g$statistic["G"])
        t <- G * sqrt(m*(m-2) / ((m-1)^2 - m*G^2))
        p <- min(1, 2*m*pt(t, df = m-2, lower.tail = FALSE))
        return(c(g$statistic, g$p.value, a$p.value, p, critical))
    }
    if (kind %in% c("mood_scale", "mood_median")) {
        y <- values[-seq_len(m)]
        q <- stats::mood.test(x, y, alternative = chartr("-", ".", tail))
        return(c(q$statistic, q$p.value))
    }
    if (kind == "mann_kendall") {
        q <- Kendall::MannKendall(x)
        r <- stats::cor.test(seq_along(x), x, method = "kendall", exact = FALSE, continuity = TRUE)
        return(c(q$S, q$tau, q$varS, q$sl, r$statistic, r$p.value, r$estimate))
    }
    if (kind == "rank_test") {
        q <- randtests::rank.test(x)
        b <- stats::cor.test(seq_along(x), x, method = "kendall", exact = FALSE, continuity = FALSE)
        return(c(q$P, q$statistic, q$p.value, 2*pnorm(-abs(q$statistic)), q$parameter,
                 b$statistic, b$p.value))
    }
    stopifnot(kind %in% c("turning_point", "turning_point_test"))
    q <- randtests::turning.point.test(x)
    c(q$tp, q$statistic, q$p.value, 2*pnorm(-abs(q$statistic)), q$n)
}

for (line in readLines(file("stdin"), warn = FALSE)) {
    fields <- strsplit(line, " ", fixed = TRUE)[[1L]]
    result <- reference(fields[1L], fields[2L], as.integer(fields[3L]), as.numeric(fields[-(1L:3L)]))
    cat(sprintf("%.17g", as.numeric(result)), sep = " ")
    cat("\n")
}
