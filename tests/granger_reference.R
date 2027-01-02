args <- commandArgs(trailingOnly=TRUE)
options(digits=17, scipen=2)
if (args[1] == "data") {
    markets <- diff(EuStockMarkets)
    for (item in list(
        list("markets", markets[1:97, "DAX"], markets[1:97, "SMI"]),
        list("markets_rev", markets[1:97, "SMI"], markets[1:97, "DAX"]),
        list("freight", diff(Seatbelts[, "kms"]), diff(Seatbelts[, "PetrolPrice"])),
        list("prices", diff(Seatbelts[, "PetrolPrice"]), diff(Seatbelts[, "kms"])),
        list("markets_late", markets[231:360, "CAC"], markets[231:360, "FTSE"])
    )) {
        tab <- cbind(item[[1]], sprintf("%.17g", item[[2]]), sprintf("%.17g", item[[3]]))
        write.table(tab, file="", sep="\t", quote=FALSE, row.names=FALSE, col.names=FALSE)
    }
} else {
    cat(as.character(getRversion()), as.character(packageVersion("lmtest")), sep="\t")
    cat("\n")
    input <- read.delim(args[1], header=FALSE, stringsAsFactors=FALSE)
    for (key in unique(input$V1)) {
        group <- input[input$V1 == key, ]
        for (k in seq_len(group$V2[1])) {
            z <- lmtest::grangertest(group$V3, group$V4, order=k, test="F")
            values <- c(z[2, "F"], z[2, "Pr(>F)"], z[1, "Res.Df"], -z[2, "Df"])
            stopifnot(length(values) == 4L, all(is.finite(values)), values[4] == k)
            cat(paste(c(key, sprintf("%.17g", values)), collapse="\t"), "\n", sep="")
        }
    }
}
