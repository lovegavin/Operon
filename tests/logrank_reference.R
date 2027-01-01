# Direct unweighted reference for docs/protocol/operator.md.
suppressPackageStartupMessages(library(survival))
cat(as.character(getRversion()), as.character(packageVersion("survival")), "\n", sep="\t")
channel <- file("stdin", open="r")
records <- readLines(channel)
close(channel)
for (line in records) {
    fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
    x <- matrix(as.numeric(fields[-1]), ncol=3, byrow=TRUE)
    df <- data.frame(t=x[,1], e=x[,2], g=factor(x[,3]))
    # survival 3.8.3 forwards an explicit timefix argument to model.frame.
    # Call the fit on the original times and check survdiff on the equivalent ordered tie sets.
    raw <- survival:::survdiff.fit(survival::Surv(df$t, df$e), df$g, rho=0)
    df$ordered <- match(df$t, sort(unique(df$t)))
    fit <- survival::survdiff(Surv(ordered,e) ~ g, data=df, rho=0)
    stopifnot(all(raw$observed == fit$obs), all(raw$expected == fit$exp), all(raw$var == fit$var))
    delta <- (raw$observed - raw$expected)[-1]
    statistic <- sum(delta * solve(raw$var[-1,-1,drop=FALSE], delta))
    stopifnot(abs(fit$chisq - statistic) <= 2e-10)
    dof <- length(fit$n)-1L
    stopifnot(all(fit$exp>0), is.finite(fit$chisq), dof>0)
    tail <- pchisq(fit$chisq, df=dof, lower.tail=FALSE)
    values <- c(fit$chisq, dof, tail, fit$n, fit$obs)
    cat(paste(c(fields[1], sprintf("%.17g", values)), collapse="\t"), "\n", sep="")
}
