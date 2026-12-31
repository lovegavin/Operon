# Reference values for source-unit comparisons under docs/protocol/operator.md.
args <- commandArgs(TRUE)
nr <- as.integer(args[1L])
nc <- as.integer(args[2L])
k <- min(nr, nc) - 1L
input <- scan(file("stdin"), what=double(), quiet=TRUE)
stopifnot(length(input) == nr*nc, k > 0L, all(is.finite(input)), all(input >= 0))
x <- matrix(input, nrow=nr, byrow=TRUE)
stopifnot(all(colSums(x) > 0), all(rowSums(x) > 0))
fit <- MASS::corresp(x, nf=k)
test <- stats::chisq.test(x, correct=FALSE)
cat(as.character(getRversion()), as.character(packageVersion("MASS")),
    as.character(packageVersion("stats")), "\n")
emit <- function(x) {
    cat(sprintf("%.17g", as.numeric(x)), sep=" ")
    cat("\n")
}
emit(c(test$statistic, test$parameter, test$p.value, min(test$expected)))
emit(margin.table(x, 1L)/sum(x))
emit(margin.table(x, 2L)/sum(x))
emit(fit$cor)
emit(fit$rscore)
emit(fit$cscore)
