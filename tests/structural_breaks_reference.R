# Fixed-break tests per docs/protocol/operator.md.
options(warn=2)
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    panels <- list(cars=with(cars, cbind(speed, dist)),
                   women=with(women, cbind(height, weight)),
                   trees=with(trees, cbind(Girth, Height, Volume)),
                   faithful=with(faithful, cbind(eruptions, waiting)),
                   mtcars=with(mtcars, cbind(wt, hp, mpg)),
                   pressure=with(pressure, cbind(temperature, pressure)),
                   stackloss=with(stackloss, cbind(Air.Flow, Water.Temp, Acid.Conc., stack.loss)))
    for (key in names(panels)) {
        d <- panels[[key]]
        for (i in seq_len(nrow(d)))
            cat(paste(c(key,i,sprintf("%.17g",d[i,])),collapse="\t"),"\n",sep="")
    }
} else {
    cat(paste(getRversion(),packageVersion("stats"),packageVersion("strucchange"),
              packageVersion("sandwich"),sep="\t"),"\n",sep="")
    con <- file("stdin",open="r")
    lines <- readLines(con)
    close(con)
    for (line in lines) {
        fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
        fraction <- as.numeric(fields[2])
        k <- as.integer(fields[3])
        z <- fields[-(1:3)]
        z[z == "null"] <- NA_character_
        raw <- as.data.frame(matrix(as.numeric(z),ncol=k,byrow=TRUE))
        names(raw) <- c(paste0("x",seq_len(k-1)),"y")
        keep <- complete.cases(raw)
        d <- raw[keep,,drop=FALSE]
        n <- nrow(d)
        m <- round(n*fraction)
        model <- reformulate(names(d)[-k],response="y")
        chow <- strucchange::sctest(model,type="Chow",point=m,data=d,asymptotic=FALSE)
        pooled <- lm(model,data=d)
        a <- lm(model,data=d[seq_len(m),,drop=FALSE])
        b <- lm(model,data=d[(m+1):n,,drop=FALSE])
        d$after <- seq_len(n) > m
        paired <- lm(update(model,. ~ . * after),data=d)
        check <- anova(pooled,paired,test="F")
        statistic <- as.numeric(chow$statistic)
        delta <- deviance(pooled)-deviance(paired)
        if (is.na(check$F[2])) {
            stopifnot(fields[1] == "equal", is.na(check$"Pr(>F)"[2]), statistic == 0,
                      delta < 0, abs(delta) <= 1e-12, chow$p.value == 1)
        } else {
            stopifnot(abs(check$F[2]-statistic) <= 2e-8)
        }
        stopifnot(a$rank == k,b$rank == k,paired$rank == 2*k,check$Df[2] == k,
                  check$Res.Df[2] == n-2*k,
                  abs(deviance(a)+deviance(b)-deviance(paired)) <= 2e-8,statistic >= -1e-12)
        f <- max(0,statistic)
        upper <- pf(f,k,n-2*k,lower.tail=FALSE)
        stopifnot(abs(chow$p.value-upper) <= 2e-15)
        values <- c(f,k,n-2*k,upper,deviance(pooled),deviance(a),deviance(b),n,m,
                    statistic,chow$p.value,delta)
        stopifnot(all(is.finite(values)))
        cat(paste(c(fields[1],sprintf("%.17g",values),sprintf("%.17g",c(check$F[2],check$"Pr(>F)"[2])),which(keep)),collapse="\t"),"\n",sep="")
    }
}
