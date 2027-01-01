# Matched R comparisons for docs/protocol/operator.md.
options(warn=2, digits=17)
if (identical(commandArgs(trailingOnly=TRUE), "data")) {
    groups <- list(
        PlantGrowth=with(PlantGrowth, list(weight[group=="ctrl"],weight[group=="trt1"])),
        InsectSprays=with(InsectSprays, list(count[spray=="A"],count[spray=="B"])),
        warpbreaks=with(warpbreaks, list(breaks[wool=="A"],breaks[wool=="B"])),
        chickwts=with(chickwts, list(weight[feed=="soybean"],weight[feed=="meatmeal"])),
        iris=with(iris, list(Sepal.Length[Species=="versicolor"],Sepal.Length[Species=="virginica"])),
        ToothGrowth=with(ToothGrowth, list(len[supp=="OJ"],len[supp=="VC"])),
        mtcars=with(mtcars, list(mpg[am==0],mpg[am==1])))
    for (key in names(groups)) {
        for (i in 1:2)
            cat(paste(c(key,i,sprintf("%.17g",groups[[key]][[i]])),collapse="\t"),"\n",sep="")
    }
} else {
    cat(paste(getRversion(),packageVersion("stats"),packageVersion("datasets"),sep="\t"),"\n",sep="")
    con <- file("stdin",open="r")
    lines <- readLines(con)
    close(con)
    for (line in lines) {
        fields <- strsplit(line, "\t", fixed=TRUE)[[1]]
        level <- as.numeric(fields[2])
        alternative <- sub("-", ".", fields[3], fixed=TRUE)
        len <- as.integer(fields[4])
        z <- fields[-(1:4)]
        z[z == "null"] <- NA_character_
        x <- as.numeric(z[seq_len(len)])
        y <- as.numeric(z[-seq_len(len)])
        ans <- stats::var.test(x, y, ratio=1, alternative=alternative, conf.level=level)
        dx <- which(is.finite(x))
        dy <- which(is.finite(y))
        stopifnot(ans$parameter[1]+1==length(dx),ans$parameter[2]+1==length(dy),
                  ans$estimate==ans$statistic,ans$alternative==alternative,ans$null.value==1,
                  identical(attr(ans$conf.int,"conf.level"),level))
        if (alternative=="greater") stopifnot(is.infinite(ans$conf.int[2]),ans$conf.int[2]>0)
        values <- c(ans$statistic, ans$parameter, ans$p.value, ans$conf.int, length(dx), length(dy))
        cat(paste(c(fields[1],sprintf("%.17g",values),dx,dy),collapse="\t"),"\n",sep="")
    }
}
