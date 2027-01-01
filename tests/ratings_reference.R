# Direct unweighted estimates for the comparisons in docs/protocol/operator.md.
suppressPackageStartupMessages(library(irrCAC))
options(warn = 2)
if (identical(commandArgs(trailingOnly = TRUE), "datasets")) {
    for (id in c("cac.raw4raters", "cac.raw5obser", "x.raw10x4")) {
        ratings <- get(id)
        raters <- grep("^(rater|observer)[0-9]+$", names(ratings), ignore.case = TRUE)
        x <- as.matrix(ratings[, raters, drop = FALSE])
        for (i in seq_len(nrow(x))) cat(paste(c(id, x[i, ]), collapse = "\t"), "\n", sep = "")
    }
} else {
    cat(as.character(getRversion()), as.character(packageVersion("irrCAC")), "\n", sep = "\t")
    for (line in readLines(file("stdin", open = "r"))) {
        fields <- strsplit(line, "\t", fixed = TRUE)[[1]]
        cells <- fields[-(1:3)]
        cells[cells == "NA"] <- NA_character_
        x <- matrix(as.numeric(cells), nrow = as.integer(fields[2]),
                    ncol = as.integer(fields[3]), byrow = TRUE)
        colnames(x) <- paste0("rater", seq_len(ncol(x)))
        categories <- sort(unique(as.vector(x)), na.last = NA)
        counts <- t(apply(x, 1, function(row) tabulate(match(row, categories), nbins = length(categories))))
        for (method in c("brennan_prediger", "gwet_ac1")) {
            if (method == "gwet_ac1") {
                raw <- gwet.ac1.raw(x, weights = "unweighted")$est
                dist <- gwet.ac1.dist(counts, weights = "unweighted")
            } else {
                raw <- bp.coeff.raw(x, weights = "unweighted")$est
                dist <- bp.coeff.dist(counts, weights = "unweighted")
            }
            numbers <- c(dist$coeff, dist$pa, dist$pe, dist$n, ncol(x), dist$q,
                         raw$coeff.val, raw$pa, raw$pe)
            stopifnot(length(numbers) == 9L, all(is.finite(numbers)))
            cat(paste(c(fields[1], method, sprintf("%.17g", numbers)), collapse = "\t"), "\n", sep = "")
        }
    }
}
