# Direct R controls for the archived sources in tests/test_source_univariate_statistics.py.
folder <- Sys.getenv("OPERONSI_R_SOURCE_DIR")
stopifnot(nzchar(folder))
for (name in c("qgrubbs.R", "pgrubbs.R", "grubbs.test.R", "chisq.out.test.R")) {
    sys.source(file.path(folder, name), envir = .GlobalEnv)
}
cat(as.character(getRversion()), as.character(packageVersion("nortest")), "\n")
input <- file("stdin", "r")
for (line in readLines(input)) {
    parts <- strsplit(line, ",", fixed = TRUE)[[1]]
    x <- as.numeric(parts[-c(1, 2, 3)])
    flag <- parts[2] == "1"
    stopifnot(all(is.finite(x)), length(x) >= 3, sd(x) > 0)
    values <- switch(parts[1],
        grubbs_test = {
            test <- grubbs.test(x, type = 10, two.sided = flag)
            c(test$statistic, test$p.value, qgrubbs(0.975, length(x), type = 10))
        },
        chisq_out_test = {
            v <- if (parts[3] == "-") var(x) else as.numeric(parts[3])
            test <- chisq.out.test(x, variance = v, opposite = flag)
            c(test$statistic, test$p.value, v)
        },
        shapiro_francia = {
            test <- nortest::sf.test(x)
            c(test$statistic, test$p.value)
        })
    stopifnot(length(values) >= 2, all(is.finite(values)))
    cat(paste(sprintf("%.17g", values), collapse = ","), "\n")
}
close(input)
