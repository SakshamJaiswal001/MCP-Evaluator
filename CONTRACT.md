# Data contracts

Two files connect the stages. Change them only by agreement.

## config.json (Stage 2 output, Stage 3 input)

| Key | Meaning |
|---|---|
| `target.command`, `target.args` | How to start the MCP server over stdio |
| `safety.read_only`, `safety.blocked_tool_name_patterns` | Tools matching a pattern are never called |
| `weights` | Category weights (normalised to 100 if they do not sum to 100) |
| `thresholds.max_response_ms` | Target per response |
| `thresholds.pass_score` / `warn_score` | Below `pass_score` gives WARNING; below `warn_score` gives FAIL |
| `thresholds.category_pass` | A category under this (0..1) is flagged |
| `mandatory_tools` | Missing tool gives FAIL |
| `test_cases[]` | `id`, `name`, `category`, `tool`, `input`, `expect` |

Supported `expect` rules (all deterministic):

| Rule | Passes when |
|---|---|
| `fields_equal: {k: v}` | Output object has each field with exactly that value |
| `text_equals: "..."` | Text output is exactly this string |
| `result_contains: {k: v}` | Some item of a list result has these fields |
| `error: true` (+ `error_mentions`) | Call returns an error, optionally mentioning a phrase |
| `repeat: N`, `same_output: true` | N identical calls return identical output |

## raw_results.json (engine output, evaluator input)
`connected`, `connect_error`, `tools[]` (name, description, schema, blocked),
`cases[]` each with `calls[]` (`is_error`, `text`, `texts`, `structured`, `ms`, `exception`).

## results.json (evaluator output, report input)
`flag` (PASS / WARNING / FAIL), `flag_reasons[]`, `overall_score`, `categories{}`
(weight, performance 0..1, points, detail), `tests[]`, `tools[]`, `discrepancies[]`
(severity, test, category, message, expected, actual), `summary{}`.
