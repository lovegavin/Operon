# Independent fixed-lambda controls for docs/protocol/operator.md.
cat(as.character(getRversion()), as.character(packageVersion("qvalue")), "\n")
input <- file("stdin", "r")
for (line in readLines(input)) {
    v <- as.numeric(strsplit(line, ",", fixed = TRUE)[[1]])
    stopifnot(length(v) > 1, all(is.finite(v)))
    fit <- tryCatch(qvalue::qvalue(p = v[-1], lambda = v[1], lfdr.out = FALSE),
                    error = function(e) {
                        if (!grepl("estimated pi0 <= 0", conditionMessage(e), fixed = TRUE)) stop(e)
                        NULL
                    })
    if (is.null(fit)) {
        cat("no_positive_pi0\n")
    } else {
        cat(paste(sprintf("%.17g", c(fit$pi0, fit$qvalues)), collapse = ","), "\n", sep = "")
    }
}
close(input)
