# Independent controls for the public observations in docs/protocol/operator.md.
args <- commandArgs(trailingOnly = TRUE)
stopifnot(length(args) == 2)
src <- args[1]
dest <- args[2]
for (dataset in c("SC_test", "diagnoses")) {
    e <- new.env(parent = emptyenv())
    key <- load(file.path(src, paste0(dataset, ".rda")), envir = e)
    stopifnot(identical(dataset, key))
    d <- e[[key]]
    stopifnot(!anyNA(d))
    ids <- if (dataset == "diagnoses") rownames(d) else paste0("item-", seq_len(nrow(d)))
    write.csv(data.frame(id = ids, d), file.path(dest, paste0(dataset, ".csv")), row.names = FALSE)
}
teeth <- read.csv(file.path(src, "ToothGrowth.csv"))
p <- vapply(split(teeth, teeth$dose), function(t) {
    stopifnot(nrow(t) == 20, all(table(t$supp) == 10))
    t.test(len ~ supp, data = t, var.equal = FALSE)$p.value
}, numeric(1))
stopifnot(identical(names(p), c("0.5", "1", "2")))
p <- round(p, 12)
q <- qvalue::qvalue(p = p, lambda = 0.5, lfdr.out = FALSE)
cat(as.character(getRversion()), as.character(packageVersion("qvalue")), "\n")
cat(paste(sprintf("%.17g", c(p, q$pi0, q$qvalues)), collapse = ","), "\n")
