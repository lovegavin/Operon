# Direct comparisons under docs/protocol/operator.md.
suppressPackageStartupMessages(library(vcd))
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    data("CoalMiners", package="vcd")
    panels <- list(miners=CoalMiners, admissions=UCBAdmissions,
                   titanic=aperm(apply(Titanic,c(1,2,4),sum),c(2,3,1)),
                   hair=HairEyeColor[c("Brown","Blond"),c("Brown","Blue"),],
                   miners_old=CoalMiners[,,6:9])
    for (panel in names(panels)) {
        x <- panels[[panel]]
        for (i in seq_len(dim(x)[3]))
            cat(paste(c(panel,dimnames(x)[[3]][i],as.vector(t(x[,,i]))), collapse="\t"), "\n", sep="")
    }
} else {
    cat(paste(getRversion(),packageVersion("stats"),packageVersion("vcd"),sep="\t"),"\n",sep="")
    con <- file("stdin",open="r")
    rows <- readLines(con)
    close(con)
    for (row in rows) {
        fields <- strsplit(row,"\t",fixed=TRUE)[[1]]
        k <- as.integer(fields[3])
        x <- aperm(array(as.numeric(fields[-(1:4)]),dim=c(2,2,k)),c(2,1,3))
        if (fields[1]=="woolf_test") {
            out <- vcd::woolf_test(x)
            direct <- out$p.value
            upper <- pchisq(out$statistic, out$parameter, lower.tail=FALSE)
            adjusted <- if (any(x==0)) x+0.5 else x
            weights <- apply(adjusted,3,function(a) 1/sum(1/a))
            values <- c(out$statistic,out$parameter,direct,k,sum(x),exp(out$expected),
                        exp(out$observed),weights,sum(adjusted))
        } else {
            stopifnot(fields[1]=="mantel_haenszel")
            out <- stats::mantelhaen.test(x, correct=FALSE, exact=FALSE, alternative="two.sided",
                                          conf.level=as.numeric(fields[4]))
            direct <- upper <- out$p.value
            values <- c(out$statistic,direct,out$estimate,out$conf.int,k,sum(x))
        }
        stopifnot(all(is.finite(values)),is.finite(upper))
        cat(paste(c(fields[1:2],sprintf("%.17g",c(upper,values))),collapse="\t"),"\n",sep="")
    }
}
