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
        alternative <- sub("-", ".", fields[3], fixed=TRUE)
        z <- fields[-(1:3)]
        z[z == "null"] <- NA_character_
        raw <- as.data.frame(matrix(as.numeric(z),ncol=3,byrow=TRUE))
        names(raw) <- c("regressor","response","ordering")
        keep <- which(complete.cases(raw))
        d <- raw[keep,,drop=FALSE]
        n <- nrow(d)
        i <- order(d$ordering,method="radix")
        ans <- lmtest::gqtest(response ~ regressor, fraction=fraction, order.by=~ordering,
                              point=0.5, alternative=alternative, data=d)
        first <- ans$parameter[2]+2
        second <- ans$parameter[1]+2
        left <- lm(response ~ regressor,data=d[i[seq_len(first)],])
        right <- lm(response ~ regressor,data=d[i[(n-second+1):n],])
        ratio <- sigma(right)^2/sigma(left)^2
        low <- pf(ratio,df.residual(right),df.residual(left))
        high <- pf(ratio,df.residual(right),df.residual(left),lower.tail=FALSE)
        expected <- switch(alternative, greater=high,less=low,two.sided=min(1,2*min(low,high)))
        stopifnot(left$rank==2,right$rank==2,abs(expected-ans$p.value)<=2e-10,
                  abs(ratio-ans$statistic)<=2e-9,first>=3,second>=3,first+second<=n)
        values <- c(ans$statistic,ans$parameter,ans$p.value,n,first,second)
        stopifnot(all(is.finite(values)))
        cat(paste(c(fields[1],sprintf("%.17g",values),keep[i]),collapse="\t"),"\n",sep="")
    }
}
