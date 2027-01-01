# Direct stats references under docs/protocol/operator.md.
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    data("occupationalStatus", package="datasets")
    data("Titanic", package="datasets")
    data("UCBAdmissions", package="datasets")
    totals <- function(x) cbind(x[,1],rowSums(x))
    panels <- list(status=cbind(rowSums(occupationalStatus[,1:4]),rowSums(occupationalStatus)),
                   admissions=totals(t(apply(UCBAdmissions,c(1,3),sum))),
                   admissions_m=totals(t(UCBAdmissions[,1,])),
                   admissions_f=totals(t(UCBAdmissions[,2,])),
                   titanic=totals(apply(Titanic,c(1,4),sum)))
    for (panel in names(panels)) {
        x <- panels[[panel]]
        for (i in seq_len(nrow(x)))
            cat(paste(c(panel,rownames(x)[i],x[i,]),collapse="\t"),"\n",sep="")
    }
} else {
    cat(paste(getRversion(),packageVersion("stats"),packageVersion("datasets"),sep="\t"),"\n",sep="")
    con <- file("stdin",open="r")
    rows <- readLines(con)
    close(con)
    for (row in rows) {
        fields <- strsplit(row,"\t",fixed=TRUE)[[1]]
        x <- matrix(as.numeric(fields[-1]),ncol=3,byrow=TRUE)
        cases <- x[,1]
        total <- x[,2]
        scores <- x[,3]
        warnings <- character()
        ans <- withCallingHandlers(
            stats::prop.trend.test(cases,total,score=scores),
            warning=function(w) {
                msg <- conditionMessage(w)
                if (!identical(msg, "ANOVA F-tests on an essentially perfect fit are unreliable"))
                    stop(msg)
                warnings <<- c(warnings, paste(deparse1(conditionCall(w)), msg, sep=" | "))
                invokeRestart("muffleWarning")
            })
        for (notice in warnings)
            cat(paste("warning",fields[1],notice,sep="\t"),"\n",sep="")
        beta <- stats::coef(stats::lm(I(cases/total) ~ scores,weights=total))[2]
        values <- c(ans$statistic,ans$p.value,sign(beta)*sqrt(ans$statistic),beta,sum(total),length(scores))
        stopifnot(all(is.finite(values)))
        cat(paste(c(fields[1],sprintf("%.17g",values)),collapse="\t"),"\n",sep="")
    }
}
