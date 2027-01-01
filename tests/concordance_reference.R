# Reference driver for docs/protocol/operator.md.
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
        values <- matrix(as.numeric(fields[-1]), ncol=3, byrow=TRUE)
        valid <- which(complete.cases(values))
        dt <- data.frame(t=values[valid,1], flag=values[valid,2], risk=values[valid,3])
        evaluate <- function(adjust, fit=FALSE) {
            if (fit) z <- with(dt, concordancefit(Surv(t, flag), risk, reverse=TRUE, timewt="n", timefix=adjust))
            else z <- concordance(Surv(t, flag) ~ risk, data=dt, reverse=TRUE, timewt="n", timefix=adjust)
            stopifnot(identical(names(z$count), c("concordant","discordant","tied.x","tied.y","tied.xy")))
            paste(c(sprintf("%a", z$concordance), z$count), collapse=",")
        }
        raw <- paste(sprintf("%a", as.vector(t(values))), collapse=",")
        exact <- evaluate(FALSE, TRUE)
        formula <- tryCatch(evaluate(FALSE), error=function(err) paste("error",conditionMessage(err)))
        standard <- tryCatch(evaluate(TRUE), error=function(err) paste("error",conditionMessage(err)))
        cat(paste(fields[1], raw, paste(valid, collapse=","), exact, standard, formula, sep="\t"), "\n", sep="")
    }
    close(con)
}
