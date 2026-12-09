# Offline Silver window and batch sizing

The planner opens one local enriched Silver v2 DuckDB file read-only with
external access disabled. It reads PI turns in request order (project and
observation ID break ties), renders selected `int_turn_messages` in item order,
then appends the same generation's raw logged `output_payload_id` body from
`int_payloads`. Missing input does not drop the output. Non-PI turns are not
materialized by this schema. By default, retained items are skipped; use
`--checkpoint-after-compaction` to include them on turns marked with compactions.

The planner sizes rendered text, not historical usage or a model's native
context, using the verified local `o200k_base` proxy. It uses windows of at
most 250,000 tokens with 25,000 overlap, omits overlap-only tails, and drops
partial UTF-8 code points at slice boundaries. Windows can cross turn
boundaries. It prints only aggregate counts and byte sizes, never window text,
identifiers, or requests.

Proxy batches pack one escaped JSON string per window with commas and a minimal
`{"windows":[]}` envelope. The ceiling is 200,000,000 UTF-8 bytes, not a target
minimum. This is **not** provider wire size: no model/rubric fan-out, prompt,
request ID, callback, or provider envelope is included. The planner does not
submit requests, upload data, or alter any dispatch cap. Exact planning would
require measuring the native per-model envelope and checking full prompt and
output headroom against model-specific context limits. Keep any future plan
separate from Silver and from dispatch state; retain source references rather
than copying bodies.

## Historical MLLM dry run

The earlier scanner prototype measured 2,497 PI records (2,464 usable with
logged outputs), using the same proxy window sizes. Its native-envelope sizing
included three model routes and five rubrics; it estimated 33 size-based batches
for each variant. These are historical measurements, not dispatch counts or
output from the standalone proxy batching above.

| Input | Windows | Stream tokens | Tokens with overlap | Planned requests |
| --- | ---: | ---: | ---: | ---: |
| Deltas only | 446 | 100,320,505 | 111,445,505 | 6,690 |
| Compaction checkpoints | 451 | 101,308,153 | 112,558,153 | 6,765 |

## Tokenizer attribution

The `o200k_base` split pattern is from tiktoken, under the MIT License:

Copyright (c) 2022 OpenAI, Shantanu Jain

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.