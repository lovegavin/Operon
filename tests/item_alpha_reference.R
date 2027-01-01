# Direct comparisons for docs/protocol/operator.md using the selected columns in their requested order.
suppressPackageStartupMessages(library(psych))
if (identical(commandArgs(trailingOnly = TRUE), "data")) {
    for (group in c("A", "N", "C")) {
        scores <- bfi[1:72, paste0(group, 1:5)]
        for (i in seq_len(nrow(scores)))
            cat(paste(c(group, unlist(scores[i, ])), collapse = "\t"), "\n", sep = "")
    }
} else {
    cat(as.character(getRversion()), as.character(packageVersion("psych")), "\n", sep = "\t")
    channel <- file("stdin", open = "r")
    records <- readLines(channel)
    close(channel)
    for (line in records) {
        fields <- strsplit(line, "\t", fixed = TRUE)[[1]]
        cells <- fields[-(1:4)]
        cells[cells == "NA"] <- NA_character_
        x <- matrix(as.numeric(cells), nrow = as.integer(fields[2]), ncol = as.integer(fields[3]), byrow = TRUE)
        selection <- as.integer(strsplit(fields[4], ",", fixed = TRUE)[[1]])
        selected <- x[, selection, drop = FALSE]
        kept <- which(complete.cases(selected))
        used <- as.data.frame(selected[kept, , drop = FALSE])
        names(used) <- paste0("item", selection)
        fit <- withCallingHandlers(suppressMessages(psych::alpha(used, check.keys = FALSE, delete = FALSE, use = "complete.obs",
                                             n.iter = 1, discrete = FALSE, warnings = FALSE)),
                                    warning = function(w) {
                                        cat(fields[1], deparse(conditionCall(w)), conditionMessage(w),
                                            "\n", sep = "\t", file = stderr())
                                        invokeRestart("muffleWarning")
                                    })
        fields.out <- c(fit$total$raw_alpha, fit$total$std.alpha, fit$total$average_r, ncol(used), nrow(used))
        stopifnot(length(fields.out) == 5L, all(is.finite(fields.out)))
        cat(paste(c(fields[1], paste(kept, collapse = ","), sprintf("%.17g", fields.out)), collapse = "\t"), "\n", sep = "")
    }
}
