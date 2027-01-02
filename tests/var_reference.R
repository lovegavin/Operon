args <- commandArgs(trailingOnly=TRUE)
options(digits=17)
if (args[1] == "data") {
    x <- diff(EuStockMarkets)
    sets <- list(markets=x[1:97, 1:2], euro=x[200:290, 1:3], indices=x[451:600, ],
                 jobs=diff(ts(as.matrix(longley[, c("Unemployed", "Employed")]))),
                 traffic=diff(Seatbelts[, c("DriversKilled", "front", "rear")]))
    for (id in names(sets)) {
        tab <- sets[[id]]
        for (j in seq_len(nrow(tab)))
            cat(paste(c(id, sprintf("%.17g", tab[j, ])), collapse="\t"), "\n", sep="")
    }
} else {
    cat(as.character(getRversion()), as.character(packageVersion("stats")), sep="\t")
    cat("\n")
    for (file in list.files(args[1], pattern="[.]tsv$", full.names=TRUE)) {
        header <- strsplit(readLines(file, n=1), "\t", fixed=TRUE)[[1]]
        key <- header[1]
        p <- as.integer(header[2])
        trend <- header[3]
        obs <- as.matrix(read.delim(file, header=FALSE, skip=1, colClasses="numeric"))
        k <- ncol(obs)
        z <- embed(obs, p+1)
        y <- z[, seq_len(k), drop=FALSE]
        x <- z[, -seq_len(k), drop=FALSE]
        if (trend=="ct") x <- cbind(seq.int(p+1,nrow(obs)), x)
        if (trend!="n") x <- cbind(1, x)
        m <- nrow(y)
        fit <- stats::lm(y ~ x - 1)
        stopifnot(fit$rank==ncol(x), fit$df.residual>=k)
        summaries <- summary(fit)
        statistics <- unlist(lapply(summaries, function(obj) {
            mat <- obj$coefficients
            c(t(cbind(mat[, 1:3], 2*stats::pnorm(-abs(mat[, 3])))))
        }))
        e <- residuals(fit)
        ld <- determinant(crossprod(e)/m, logarithm=TRUE)
        stopifnot(ld$sign==1)
        logdet <- as.numeric(ld$modulus)
        df <- k*ncol(x)
        metrics <- c(-m*(k*(1+log(2*pi))+logdet)/2, logdet+df/m*c(2, log(m), 2*log(log(m))))
        stopifnot(all(is.finite(c(statistics, metrics))))
        cat(paste(c(key, nrow(y), k, fit$rank, fit$df.residual,
                    sprintf("%.17g", c(statistics, metrics))), collapse="\t"), "\n", sep="")
    }
}
