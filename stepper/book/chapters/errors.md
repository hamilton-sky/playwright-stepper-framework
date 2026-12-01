# Errors

Every issue `validate_flow` returns has a `code`, a `path` into the flow, a
`message`, usually a `fix`, and sometimes `did_you_mean`. `see` names the
chapter that explains the block or rule.

| code | means | fix |
|---|---|---|
| `missing_action` | a step has no `action` | add one; `find_blocks` lists them |
| `unknown_action` | no block has that name | take `did_you_mean`, or search |
| `missing_description` | a step has no `description` | say what it does |
| `unknown_param` | the block has no such key in `extra` | take `did_you_mean`; the block chapter lists params |
| `missing_param` | a required param is absent | add it |
| `missing_one_of` | none of a group is given (e.g. `expected` / `expected_from_context`) | give one |
| `bad_type` | a value is the wrong type | see `types` |
| `bad_enum` | a value is not one of the allowed ones | take `did_you_mean` |
| `bad_value` | the type is right but the value breaks the param's rule (an http `path` without a leading `/`, two SQL statements in one step) | the `fix` says the rule; the block chapter lists it |
| `unknown_condition` | a `when` names a condition no domain of this flow has | take `did_you_mean`; see `conditions` |
| `not_allowed_here` | a sub-step `parallel` cannot run: it changes state, or acts on another domain | move it out of the `parallel` block |
| `unknown_field` | a top-level key that is not a step field, beside `extra` — it would be ignored | move it into `extra`, or fix the spelling |
| `element_not_accepted` | an `element` on a block that resolves none | remove it |
| `selector_in_flow` | a selector key in a site block's `extra` | remove it; the POM owns selectors |
| `domain_mismatch` | the step's `domain` is not the block's | set it to the block's, or drop it |
| `not_a_step`, `not_a_list`, `not_a_flow` | the JSON has the wrong shape | |
| `missing_steps`, `no_steps` | nothing to run | |

## Things that are not errors

| code | why it is only a warning |
|---|---|
| `deprecated_domain_key` | the top-level `domain` is ignored; the flow still runs |
| `unknown_flow_key` | an unknown key at the top of the file is ignored |
| `domain_mismatch` on an any-domain block | `load_test_data` and `run_workflow` run anywhere |
| `bad_value` with severity `warning` | a likely mistake the step can still run with — `db_assert_count` on a query with no `COUNT(...)` |

A `?` beside a valid workflow in `stepper validate` is not an error either: a
domain it uses is not ready on this machine (no browser, no base URL).
`run` refuses; `validate` only reports.
