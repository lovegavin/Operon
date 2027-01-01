# Direct references under docs/protocol/operator.md.
suppressPackageStartupMessages(library(psych))
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    panels <- list(iris=iris[,1:4], first=iris[1:50,1:4], middle=iris[51:100,1:4],
                   last=iris[101:150,1:4], cars=mtcars[,c("mpg","wt","qsec","drat")])
    for (label in names(panels)) {
        for (i in seq_len(nrow(panels[[label]])))
            cat(paste(c(label, sprintf("%.17g", unlist(panels[[label]][i,]))), collapse="\t"), "\n", sep="")
    }
} else {
    cat(paste(getRversion(),packageVersion("stats"),packageVersion("psych"),sep="\t"),"\n",sep="")
    con <- file("stdin",open="r")
    rows <- readLines(con)
    close(con)
    for (row in rows) {
        fields <- strsplit(row,"\t",fixed=TRUE)[[1]]
        cells <- fields[-(1:4)]
        cells[cells=="NA"] <- NA_character_
        x <- matrix(as.numeric(cells),nrow=as.integer(fields[3]),ncol=as.integer(fields[4]),byrow=TRUE)
        keep <- which(complete.cases(x))
        p <- ncol(x)
        n <- length(keep)
        if (fields[1]=="mauchly_test") {
            stopifnot(n==nrow(x))
            fit <- stats::lm(x ~ 1)
            result <- stats::mauchly.test(fit,T=diag(p))
            r <- 1 - (2*p*p+p+2)/(6*p*(n-1))
            z <- -(n-1)*r*log(result$statistic)
            values <- c(result$statistic,z,p*(p+1)/2-1,result$p.value,p,n)
        } else {
            stopifnot(fields[1]=="mardia_test")
            result <- psych::mardia(x,na.rm=TRUE,plot=FALSE)
            stopifnot(n==result$n.obs,p==result$n.var)
            values <- c(result$b1p,result$b2p,result$skew,result$small.skew,result$p.skew,
                        result$p.small,result$kurtosis,result$p.kurt,p*(p+1)*(p+2)/6,n,p)
        }
        stopifnot(all(is.finite(values)))
        cat(paste(c(fields[1:2],paste(keep,collapse=","),sprintf("%.17g",values)),collapse="\t"),"\n",sep="")
    }
}
