# R comparisons under docs/protocol/operator.md.
options(warn=2)
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    panels <- list(cars=with(cars, cbind(speed, dist)),
                   women=with(women, cbind(height, weight)),
                   trees=with(trees, cbind(Girth, Volume)),
                   faithful=with(faithful, cbind(eruptions, waiting)),
                   mtcars=with(mtcars, cbind(wt, mpg)),
                   pressure=with(pressure, cbind(temperature, pressure)),
                   stackloss=with(stackloss, cbind(Air.Flow, stack.loss)))
    for (key in names(panels)) {
        d <- panels[[key]]
        for (i in seq_len(nrow(d)))
            cat(paste(c(key,i,sprintf("%.17g",d[i,])),collapse="\t"),"\n",sep="")
    }
} else {
    cat(paste(getRversion(),packageVersion("stats"),packageVersion("lmtest"),sep="\t"),"\n",sep="")
    con <- file("stdin",open="r")
    lines <- readLines(con)
    close(con)
    for (line in lines) {
        fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
        fraction <- as.numeric(fields[2])
        center <- as.numeric(fields[3])
        d <- as.data.frame(matrix(as.numeric(fields[-(1:3)]),ncol=3,byrow=TRUE))
        names(d) <- c("regressor","response","ordering")
        n <- nrow(d)
        i <- order(d$ordering)
        ans <- lmtest::raintest(response ~ regressor, fraction=fraction, order.by=~ordering,
                                center=center, data=d)
        begin <- ceiling(quantile(seq_len(n),center-fraction/2,type=7,names=FALSE))
        count <- floor(n*fraction)
        end <- begin+count-1
        rss <- deviance(lm(response ~ regressor,data=d))
        inner <- deviance(lm(response ~ regressor,data=d[i[begin:end],]))
        check <- ((rss-inner)/(n-count))/(inner/(count-2))
        stopifnot(all.equal(as.numeric(ans$statistic),check,tolerance=1e-10)==TRUE)
        values <- c(ans$statistic,ans$parameter,ans$p.value,n,count,begin,end)
        stopifnot(all(is.finite(values)))
        cat(paste(c(fields[1],sprintf("%.17g",values),i),collapse="\t"),"\n",sep="")
    }
}
