# Merge two MetaPhlAn profiles

## Purpose

Union taxa from two profiles and concatenate their sample columns. With the default `duplicate="concat"` the first profile's columns are prefixed `A:` so identical sample names in the two profiles stay distinct; `duplicate="sum"/"mean"/"first"` instead merges columns that share a sample name.
