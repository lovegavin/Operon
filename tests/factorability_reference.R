# Direct numerical references for docs/protocol/operator.md.
suppressPackageStartupMessages(library(psych))
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    for (group in c("A", "C", "E", "N", "O")) {
        panel <- psych::bfi[1:96, paste0(group, 1:5)]
        for (i in seq_len(nrow(panel)))
            cat(paste(c(group, unlist(panel[i, ])), collapse="\t"), "\n", sep="")
    }
} else {
    cat(as.character(getRversion()), as.character(packageVersion("psych")), "\n", sep="\t")
    channel <- file("stdin", open="r")
    rows <- readLines(channel)
    close(channel)
    for (line in rows) {
        fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
        cells <- fields[-(1:3)]
        cells[cells=="NA"] <- NA_character_
        x <- matrix(as.numeric(cells), nrow=as.integer(fields[2]), ncol=as.integer(fields[3]), byrow=TRUE)
        kept <- which(complete.cases(x))
        used <- x[kept, , drop=FALSE]
        r <- stats::cor(used)
        k <- psych::KMO(r)
        b <- psych::cortest.bartlett(r, n=nrow(used))
        v <- c(k$MSA, k$MSAi, b$chisq, b$df, b$p.value, nrow(used), ncol(used), log(det(r)))
        stopifnot(length(v)==7L+ncol(used), all(is.finite(v)))
        cat(paste(c(fields[1], paste(kept, collapse=","), sprintf("%.17g", v)), collapse="\t"), "\n", sep="")
    }
}
