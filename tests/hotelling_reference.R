# Independent R reference for docs/protocol/operator.md
options(warn = 2)
args <- commandArgs(trailingOnly = TRUE)
if (identical(args, "data")) {
  for (id in c("fuel", "performance", "geography", "states", "braking")) {
    if (id %in% c("fuel", "performance")) {
      x <- as.matrix(mtcars[, if (id == "fuel") c("mpg", "wt") else c("hp", "disp", "qsec", "drat")])
      z <- ifelse(mtcars$am == 1, "manual", "automatic")
    } else if (id %in% c("geography", "states")) {
      x <- if (id == "states") state.x77[, c(1, 2, 5, 8)] else cbind(longitude = state.center$x, latitude = state.center$y)
      rownames(x) <- state.name
      z <- ifelse(state.region %in% c("Northeast", "South"), "eastern", "other")
    } else {
      x <- as.matrix(cars["dist"])
      rownames(x) <- rownames(cars)
      z <- ifelse(cars$speed >= 15, "higher", "lower")
    }
    for (i in seq_len(nrow(x))) {
      cat(id, rownames(x)[i], z[i], paste(colnames(x), collapse = "|"),
          paste(sprintf("%.17g", x[i, ]), collapse = "|"), sep = "\t")
      cat("\n")
    }
  }
} else {
  stopifnot(length(args) == 1)
  cat(as.character(getRversion()), as.character(packageVersion("stats")), sep = "\t")
  cat("\n")
  for (line in readLines(args[1])) {
    fields <- strsplit(line, "\t", fixed = TRUE)[[1]]
    m <- as.integer(fields[2])
    n <- as.integer(fields[3])
    p <- as.integer(fields[4])
    x <- matrix(as.numeric(fields[-(1:4)]), ncol = p, byrow = TRUE)
    stopifnot(nrow(x) == m+n, all(is.finite(x)))
    tag <- factor(rep(1:2, c(m, n)))
    if (p == 1) {
      fit <- t.test(x[,1] ~ tag, var.equal = TRUE)
      ref <- c(fit$statistic^2, fit$statistic^2, 1, fit$parameter, fit$p.value, m, n, p, fit$statistic)
    } else {
      fit <- summary(manova(x ~ tag), test = "Hotelling-Lawley")
      row <- fit$stats["tag", ]
      stopifnot(row[1] == 1, row[4] == p, row[5] == m+n-p-1)
      ref <- c(row[2]*(m+n-2), row[3:6], m, n, p, row[2])
    }
    cat(fields[1], sprintf("%.17g", ref), sep = "\t")
    cat("\n")
  }
}
