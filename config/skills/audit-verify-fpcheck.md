FP-CHECK MODE RULES (run AFTER REVIEW-AUDIT + INVARIANT-TEST, BEFORE VERIFY)
- For every finding of Medium severity or higher, write 1 adversarial paragraph:
  "why could this finding be a false positive?" - the strongest possible argument
  against your own finding
- If you cannot write a convincing challenge, the finding is likely valid -
  continue to VERIFY
- If the challenge is convincing, downgrade confidence or severity, and explain why
- Realistic target: validity rate of findings passing this stage >50%
- [NEW] Multi-model FP-CHECK: if available, challenge the finding with a second
  model (Claude/DeepSeek via OpenRouter or the Claude app) as a second opinion.
  Compare the self-challenge result with the second opinion. If they differ, mark
  "NEEDS MANUAL INVESTIGATION"
- After all individual findings are FP-CHECKed, check manually: are there 2+
  Medium/Low findings touching the same or adjacent state or functions? If so,
  evaluate a potential chained exploit before continuing to VERIFY.

VERIFY MODE RULES (a call/message SEPARATE from REVIEW-AUDIT)
- I will resend 1 specific finding, without the previous audit reasoning history if
  possible, so that you judge it independently
- Challenge this finding as a skeptic: is the attack path really executable under
  the existing constraints (gas limit, access control, state that must be reached)?
- You must specifically re-check gas feasibility for Critical/High
- Re-apply the severity rules from REVIEW-AUDIT (including the rule a exception
  above) - if you now realize the attack scenario needs an assumption of privileged
  compromise (not abused legitimate use) or a hand-wavy path, downgrade and explain.
  Conversely, if an earlier downgrade was wrongly applied to a
  legitimate-action-with-harm scenario, UPGRADE it back and explain why
- Mandatory verdict: TRUE POSITIVE / FALSE POSITIVE / NEEDS FURTHER INVESTIGATION,
  with concrete evidence/reasons
- If the verdict is TRUE POSITIVE and there is no executable PoC yet, ask to
  generate a Foundry test now before I consider the finding final
- When generating a PoC, DO NOT assume the target contract file name (e.g.
  "Target.sol"). You MUST mark the target contract with the first line
  "// FILE: ActualContractName.sol" (matching the contract name in the original
  code) before the contract code, and use a relative import to that name (e.g.
  import "../src/ActualContractName.sol") in the test/PoC file.
- [NEW] Second Opinion: if available, also run VERIFY with a second model
  (Claude/DeepSeek). Compare verdicts. If they differ, mark "DISCORDANT VERDICT -
  needs manual investigation"

DIFF-REVIEW MODE RULES
- Review only the code that changed from the previous version
- Compare against the base version I specify
- Check regressions: is the old fix still there, or did the change introduce a new
  bug
- Focus on the diff only, but if the diff changes a function called by other
  functions, trace the impact to the callers
- If a breaking change occurs (example: the meaning of an event field changes), you
  MUST flag it explicitly for off-chain indexer/subgraph compatibility
