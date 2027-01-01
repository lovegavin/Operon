# Check grouped restricted means per docs/protocol/operator.md.
options(warn=2, digits=17)
library(survival)
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    data(reliability)
    first <- subset(braking, day1 == 0)
    samples <- list(cap_voltage=with(capacitor, cbind(time, status, voltage)),
                    cap_temperature=with(capacitor, cbind(time, status, temperature)),
                    motor=with(imotor, cbind(time, status, temp)),
                    fluid=with(ifluid, cbind(time, 1, voltage)),
                    brake=with(first, cbind(day2, status, batch)))
    for (k in names(samples))
        cat(paste(c(k, sprintf("%a", as.vector(t(samples[[k]])))), collapse="\t"), "\n", sep="")
} else {
    cat(paste(getRversion(), packageVersion("survival"), sep="\t"), "\n", sep="")
    con <- file("stdin", "r")
    for (line in readLines(con)) {
        fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
        fields[fields == "NA"] <- NA_character_
        tau <- as.numeric(fields[2])
        conf <- as.numeric(fields[3])
        m <- matrix(as.numeric(fields[-(1:3)]), ncol=3, byrow=TRUE)
        valid <- which(complete.cases(m))
        dat <- data.frame(t=m[valid,1], e=m[valid,2], g=m[valid,3])
        levels <- sort(unique(dat$g))
        bound <- min(tapply(dat$t, dat$g, max))
        if (is.na(tau)) tau <- bound
        stopifnot(tau > 0, tau <= bound)
        z <- qnorm((1-conf)/2, lower.tail=FALSE)
        for (level in levels) {
            d <- dat[dat$g == level,]
            fit <- survfit(Surv(t,e) ~ 1, data=d, timefix=FALSE, conf.type="none")
            stopifnot(identical(sort(unique(d$t)), fit$time))
            if (tau < min(fit$time)) {
                mu <- tau
                se <- 0
                mode <- "before_first"
            } else {
                row <- summary(fit, rmean=tau)$table
                mu <- unname(row["rmean"])
                se <- unname(row["se(rmean)"])
                mode <- "summary"
            }
            vals <- c(mu, se, mu-z*se, mu+z*se, nrow(d), sum(d$e))
            stopifnot(all(is.finite(vals)))
            cat(paste(fields[1], sprintf("%a",tau), sprintf("%a",conf), level, mode,
                      paste(valid[dat$g == level], collapse=","), paste(sprintf("%a",as.vector(t(m))), collapse=","),
                      paste(sprintf("%a",vals), collapse=","), sep="\t"), "\n", sep="")
        }
    }
    close(con)
}
