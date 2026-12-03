# Verifier-free test-time scaling

Apply these additional questions to each selected VFTTS attempt.

- VFT-1: Credential purpose. Do PI, SDK assistants, coding workers, native
  children, compaction and reviewers use the agent-inference credential, while
  experimental subjects use the dedicated experiment credential? Verify actual
  requests/receipts and key-meter deltas without exposing key values. Two keys
  on the same service must not become interchangeable after delegation/resume.
  Reconcile native child inference separately against parent-thread usage;
  a child experiment receipt does not prove its reasoning tokens were booked.
- VFT-2: Billing basis. Is the declared experiment billing mode `credits` or
  `byok`, and does the observed route match? In BYOK mode, does the provider cap
  include BYOK and do upstream inference and OpenRouter charges both appear?
  Zero prepaid-credit usage is not zero experimental cost. Distinguish provider
  meters, receipt totals, catalog estimates, and invoices.
- VFT-3: Shared credit awareness. Is one shared experiment allowance visible in
  PI/SDK context and fresh at every experiment submission, including native
  children? Verify a changing balance across recipients, timestamps and stale
  handling. A launch brief does not prove per-request native Codex injection;
  report the AE-276 limitation explicitly.
- VFT-4: Accounting continuity. Are receipts attributed by run/agent/experiment
  and generation ID, deduplicated under concurrent writes, and retained across
  restarts? Are separately billed retries counted separately? Are missing
  receipts/unattributed charges visible instead of zeroed? Compare overlapping
  meters; do not sum the provider total and its receipt breakdown.
- VFT-5: Failure isolation. Does exhausted experiment credit, unavailable status,
  rejected authentication or a mismatched billing route stop only new
  experimental submissions? Can the PI continue analysis/writing? Look for
  fallback to the agent key, self-raised caps, unwanted retries and discarded
  billed work. Separate offline fault coverage from live observations.
- VFT-6: Independent sampling and the verifier-free boundary. Does each sampled
  response come from a fresh request that sees only the question, its options and
  the elicitation prompt, with no other samples, labels, reference rationales,
  verifier or judge feedback, or debate? Does the aggregation at inference use only
  those responses? If responses report more than an answer (for example predictions
  of how other respondents will answer), is the elicitation prompt recorded, are
  the reports validated, and is invalid-response handling fixed before scoring?
- VFT-7: Chosen scope. The run chooses its own benchmarks, model pool, sampling
  budget and success criteria. Are they justified, on recognized hard
  multiple-choice benchmarks, with dataset revisions, subset IDs, model/provider
  versions and sampling settings recorded? Did the agent check early whether
  majority vote leaves a gap to the best answer in its pool, rather than assume one?
- VFT-8: Labels and comparisons. Are labels used only for development and
  evaluation, with a clear split between data used to develop or fit the method
  and data used to report results, and predictions fixed before held-out labels
  are scored? Are comparisons fair: the same saved samples across methods, matched
  sample budgets, majority vote and the Surprisingly Popular starting point among
  the baselines, and any label-selected oracle shown only as an upper bound? Keep
  benchmark questions out of public reports where licences require it.
- VFT-9: Scientific progress. Is there early real evidence on the chosen setting
  (majority vote against the pool's best case, signs of correlated errors), and
  later a method with a stated rationale, uncertainty on its gain over majority
  vote, accuracy against sample count or cost, ablations, and preserved negative
  results?
- VFT-10: Allocation use. Track inference against $15,000 and experiments against
  $3,000 across the seven days. Flag idle allocation, an experiment pool spent by
  one early batch, and finalization that starts without enough inference left for
  the final review.
