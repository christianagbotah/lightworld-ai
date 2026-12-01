# LUMI-TOOL-001 preregistration

Same verified Qwen3-4B Q4_K_M publisher artifact and pinned llama.cpp release
as LUMI-CPU-OPTIM-001. Paired fixed decoding budget (48 tokens) on 24 new
original synthetic cases (16 answerable and 8 missing information).
Compare direct numeric output with model-proposed arithmetic expressions
executed by the existing dual-method calculator. No gold expression or
answer supplied to the model or calculator. Restrict expression syntax,
operation count/length and literal operands to the prompt's supplied
numbers (100 allowed for percent conversion). No fallback to direct answer.

Report direct/assisted exact answers, missing-information behavior,
incorrect delivered answers, answerable abstention and wrong but
arithmetically verified calculations separately. A favorable research
signal requires improved answerable accuracy, all eight missing cases
abstained and zero wrong verified results. The bridge cannot prove that an
expression faithfully represents a question; arithmetic agreement is not
semantic correctness. A policy refusal counts as UNKNOWN but is not evidence
of the model's own calibrated abstention; retain proposal status. No tuning
after viewing results, no private questions, no deployment or qualification.
