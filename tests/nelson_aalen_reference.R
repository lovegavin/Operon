# Direct survival reference for docs/protocol/operator.md.
suppressPackageStartupMessages(library(survival))
cat(as.character(getRversion()), as.character(packageVersion("survival")), "\n", sep="\t")
channel <- file("stdin", open="r")
records <- readLines(channel)
close(channel)
for (line in records) {
    fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
    cells <- fields[-1]
    cells[cells == "NA"] <- NA_character_
    x <- matrix(as.numeric(cells), ncol=2, byrow=TRUE)
    kept <- which(complete.cases(x))
    data <- data.frame(t=x[kept, 1], e=x[kept, 2])
    fit <- survival::survfit(survival::Surv(t, e) ~ 1, data=data, stype=2, ctype=2, timefix=FALSE)
    out <- cbind(fit$time, fit$n.risk, fit$n.event, fit$cumhaz, fit$std.chaz)
    stopifnot(ncol(out)==5L, all(is.finite(out)))
    cat(paste(c(fields[1], paste(kept, collapse=","), sprintf("%.17g", as.vector(t(out)))), collapse="\t"), "\n", sep="")
}
