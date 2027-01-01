# Check competing event probabilities per docs/protocol/operator.md.
options(warn=2, digits=17)
library(survival)
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    data(reliability)
    first <- subset(braking, day1 == 0)
    samples <- list(cap_voltage=with(capacitor, cbind(time, status, voltage)),
                    cap_temperature=with(capacitor, cbind(time, status, temperature)),
                    motor=with(imotor, cbind(time, status, temp)),
                    fan=with(genfan, cbind(hours, status, 1)),
                    brake=with(first, cbind(day2, status, batch)))
    for (k in names(samples))
        cat(paste(c(k, sprintf("%a", as.vector(t(samples[[k]])))), collapse="\t"), "\n", sep="")
} else {
    cat(paste(getRversion(), packageVersion("survival"), sep="\t"), "\n", sep="")
    con <- file("stdin", "r")
    for (line in readLines(con)) {
        fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
        m <- matrix(as.numeric(fields[-c(1,2)]), ncol=2, byrow=TRUE)
        t <- m[,1]
        cause <- m[,2]
        if (all(cause == 0)) {
            fit <- survfit(Surv(t, cause) ~ 1, timefix=FALSE, se.fit=FALSE)
            stopifnot(all(fit$surv == 1))
            values <- cbind(fit$time, fit$surv, 1-fit$surv, 1-fit$surv)
            mode <- "no_events_KM"
        } else {
            state <- factor(cause, levels=0:2)
            fit <- survfit(Surv(t, state) ~ 1, timefix=FALSE, se.fit=FALSE)
            stopifnot(identical(fit$states, c("(s0)", "1", "2")))
            values <- cbind(fit$time, fit$pstate)
            mode <- "AJ"
        }
        cat(paste(c(fields[1:2], mode, paste(sprintf("%a", as.vector(t(m))), collapse=","),
                    paste(sprintf("%a", as.vector(t(values))), collapse=",")), collapse="\t"), "\n", sep="")
    }
}
