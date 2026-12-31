# Independent summaries for docs/protocol/operator.md comparisons on a shared index stream.
args <- commandArgs(TRUE)
n <- as.integer(args[1L])
p <- as.integer(args[2L])
B <- as.integer(args[3L])
stat <- args[4L]
level <- as.numeric(args[5L])
stopifnot(n > 1, p >= 1, B >= 100, B <= 100000, stat %in% c("mean", "median"),
          0 < level, level < 1)
input <- file("stdin", "rb")
cat(as.character(getRversion()), as.character(packageVersion("stats")), "\n")
for (j in seq_len(p)) {
    x <- readBin(input, "double", n, size=8L, endian="little")
    idx <- readBin(input, "integer", B*n, size=4L, endian="little") + 1L
    stopifnot(length(x) == n, any(is.finite(x)), length(idx) == B*n, all(idx >= 1 & idx <= n))
    x[is.na(x)] <- mean(x, na.rm=TRUE)
    samples <- matrix(x[idx], nrow=B, byrow=TRUE)
    estimates <- if (stat == "mean") rowMeans(samples) else apply(samples, 1, stats::median)
    estimate <- if (stat == "mean") mean(x) else stats::median(x)
    ci <- stats::quantile(estimates, probs=c((1-level)/2, (1+level)/2), type=7, names=FALSE)
    cat(sprintf("%.17g", c(estimate, ci)), sep=" ")
    cat("\n")
}
stopifnot(length(readBin(input, "raw", 1L)) == 0L)
close(input)
