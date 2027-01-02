# Direct references for the operator comparisons in docs/protocol/operator.md.
options(digits=17)
args <- commandArgs(trailingOnly=TRUE)
if (identical(args, "data")) {
    for (id in c("Nile", "LakeHuron", "AirPassengers", "BJsales", "WWWusage")) {
        x <- get(id, envir=asNamespace("datasets"))
        cat(id, sprintf("%.17g", as.numeric(x)), sep="\t")
        cat("\n")
    }
    quit(save="no")
}
stopifnot(length(args) == 1L)
cat(as.character(getRversion()), as.character(packageVersion("stats")), sep="\t")
cat("\n")
for (line in readLines(args[[1]])) {
    fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
    q <- as.numeric(fields[2])
    r <- as.numeric(fields[3])
    prior <- as.numeric(fields[4])
    variance <- as.numeric(fields[5])
    observations <- fields[-(1:5)]
    observations[observations == "NA"] <- NA_character_
    y <- as.numeric(observations)
    model <- list(Z=1, T=matrix(1), V=matrix(q), h=r, a=prior,
                  P=matrix(variance), Pn=matrix(variance))
    filtered <- stats::KalmanRun(y, model, nit=0L)
    smoother <- stats::KalmanSmooth(y, model, nit=0L)
    # Obtain posterior and prediction covariance from R's updated models.
    for (i in seq_along(y)) {
        fit <- stats::KalmanRun(y[seq_len(i)], model, nit=0L, update=TRUE)
        state <- attr(fit, "mod")
        stopifnot(identical(as.double(state$a), as.double(filtered$states[i, 1])))
        values <- c(filtered$states[i, 1], state$P[1, 1], state$Pn[1, 1],
                    smoother$smooth[i, 1], smoother$var[i, 1, 1], filtered$resid[i])
        cat(fields[1], i, sprintf("%.17g", values), sep="\t")
        cat("\n")
    }
}
