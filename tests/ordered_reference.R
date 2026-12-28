# Reference for two archived sources under docs/protocol/operator.md.
cat(as.character(getRversion()), as.character(packageVersion("nortest")), "\n")
input <- file("stdin", "r")
for (line in readLines(input)) {
    x <- as.numeric(strsplit(line, ",", fixed = TRUE)[[1]])
    stopifnot(all(is.finite(x)), length(x) >= 5, sd(x) > 0)
    fit <- nortest::lillie.test(x)
    stopifnot(is.finite(fit$statistic), is.finite(fit$p.value))
    cat(sprintf("%.17g,%.17g\n", fit$statistic, fit$p.value))
}
close(input)
