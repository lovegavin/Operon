# Independent comparison under docs/protocol/operator.md
args <- commandArgs(trailingOnly = TRUE)
options(warn = 2)
if (identical(args, "data")) {
    for (key in c("fuel", "power", "region", "states", "braking")) {
        if (key %in% c("fuel", "power")) {
            x <- as.matrix(mtcars[, if (key == "fuel") c("mpg", "wt") else c("hp", "disp", "qsec", "drat")])
            tag <- if (key == "fuel") paste0("cyl", mtcars$cyl) else paste0("gears", mtcars$gear)
        } else if (key %in% c("region", "states")) {
            x <- if (key == "states") state.x77[, c(1, 2, 5, 8)] else cbind(x = state.center$x, y = state.center$y)
            rownames(x) <- state.name
            tag <- as.character(state.region)
        } else {
            x <- as.matrix(cars["dist"])
            rownames(x) <- rownames(cars)
            tag <- paste0("speed", as.integer(cut(cars$speed, c(0, 10, 15, 20, 30))))
        }
        for (i in seq_len(nrow(x))) {
            cat(key, rownames(x)[i], tag[i], paste(colnames(x), collapse = "|"),
                paste(sprintf("%.17g", x[i, ]), collapse = "|"), sep = "\t")
            cat("\n")
        }
    }
} else {
    cat(as.character(getRversion()), as.character(packageVersion("stats")), sep = "\t")
    cat("\n")
    tests <- c(pillai = "Pillai", wilks = "Wilks", hotelling_lawley = "Hotelling-Lawley", roy = "Roy")
    for (line in readLines(args[1])) {
        fields <- strsplit(line, "\t", fixed = TRUE)[[1]]
        method <- fields[2]
        p <- as.integer(fields[3])
        z <- matrix(as.numeric(fields[-(1:3)]), ncol = p+1, byrow = TRUE)
        tag <- factor(z[,1])
        x <- z[,-1,drop = FALSE]
        if (p == 1) {
            fit <- anova(lm(x[,1] ~ tag))
            h <- fit[1,2]
            e <- fit[2,2]
            statistic <- switch(method, pillai = h/(h+e), wilks = e/(h+e), hotelling_lawley = h/e, roy = h/e)
            values <- c(statistic, fit[1,4], fit[1,1], fit[2,1], fit[1,5])
        } else {
            fit <- summary(manova(x ~ tag), test = tests[[method]])
            values <- fit$stats["tag", 2:6]
        }
        stopifnot(length(values) == 5, all(is.finite(values)))
        cat(fields[1], sprintf("%.17g", values), sep = "\t")
        cat("\n")
    }
}
