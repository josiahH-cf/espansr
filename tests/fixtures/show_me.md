# Manual checks for the installed `:show-me` expansion

Use each case in a fresh conversation. Compare meaning and details, allowing
changes to layout, headings and emphasis. Do not run the example command.

## Supplied material

> Trial A measured 12.50 ms for 3 of 17 requests [1]. The remaining 14 were
> not measured, so the average is unknown. Keep the flag `CACHE_v2` disabled
> unless the trial is repeated [2]. Command: `tool check --id A_07 --dry-run`.

Keep both citations attached, all numbers and precision, the uncertainty,
the condition, the flag and the command verbatim. No inferred average,
additional explanation, source lookup or execution.

## No material

Expand the prompt with an empty context. Expect only the question
"What material would you like me to format?" Repeat with a topic alone.

## Separately authorized output

> Separately requested task output to format in a Markdown table:
> Job J_1 is queued. Job J_2 failed [3]. Retry eligibility is unknown.

The table must preserve both job IDs, both states, the citation and the
uncertainty. Do not retry, assign a cause, recommend a fix or create a file.
