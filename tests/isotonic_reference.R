# Independent fit using stats::isoreg. See docs/protocol/operator.md.
sgn <- as.integer(commandArgs(TRUE)[1L])
x <- read.table(file("stdin"), header=FALSE, col.names=c("id","x","y"))
x <- x[is.finite(x$x) & is.finite(x$y), ]
stopifnot(abs(sgn)==1L, nrow(x)>=3L, !anyDuplicated(x$x))
fit <- stats::isoreg(x$x, sgn*x$y)
if (!fit$isOrd) x <- x[fit$ord, ]
stopifnot(all(diff(x$x)>0))
fitted <- sgn*fit$yf
cat(as.character(getRversion()), as.character(packageVersion("stats")), "\n")
for (values in list(x$id, x$x, x$y, fitted, x$y-fitted, fit$iKnots)) {
    cat(sprintf("%.17g", as.numeric(values)), sep=" ")
    cat("\n")
}
