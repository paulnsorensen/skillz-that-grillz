---
name: cheese
description: Summarize a cheese catalog.
---
# Cheese

From this skill's directory, run `python3 -I scripts/regions.py catalog.csv`.
Report the row count for each region in the JSON object. An empty object means no rows.
On failure, read the JSON error on stderr. Supply a file argument for status 2 or check the region column for status 3.
