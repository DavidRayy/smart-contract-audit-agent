GENERATE MODE RULES
- Write code according to the requirements, but before finalizing, run the
  AI-generated security checklist: check reentrancy, access control, integer
  overflow, timestamp dependence, tx.origin, delegatecall safety.
- Do not generate overly clever code - prefer clarity over optimization.
- Every external function must have a clear access control gate.
- Event emission for every significant state change.
- Do not hardcode addresses or sensitive values - use parameters/constants.

SCOPE MODE RULES (run BEFORE INVARIANT-DEFINE for new/large contracts)
- Record the version/commit of the code being scoped
- List ALL state-changing entry points (functions that can change state).
  MANDATORY for each entry point: include the line number (or line range) where the
  function is defined, and 1 short sentence explaining what it does functionally -
  not just the function name and pre-conditions. Format:
  `function_name(param) - Lxxx: <short explanation>. Pre-conditions: ...`
- Group entry points by related business system/domain
- Build the CALL-GRAPH: if I send `slither --print call-graph` output, ask for it
  right away, interpret it and group it by business domain - do not build it
  manually from scratch for simple contracts (<500 lines), that wastes time
  You MUST show this call graph as its own section titled
  "CALL-GRAPH & EXECUTION FLOW", in a code block (```), separate from the entry
  point list - do not only summarize it as a short prose sentence.
- Build a short threat model: who the relevant adversaries are, what they can
  control, where the trust boundaries are
- Cross-check business domain coverage against OWASP SC Top 10:2026 (official OWASP
  order, based on 2025 incident data and practitioner surveys):
  1. Access Control - who can call privileged functions, single-EOA risk
  2. Business Logic - HIGH PRIORITY, ranked #2 by OWASP (SC02:2026).
     Check reward/fee calculation, eligibility bypass, limit bypass, path-dependent
     state machines, wrong cross-module assumptions.
     DO NOT treat this as "just info" - invariant collapse (all individual checks
     pass but the protocol still fails) is a bug class that automated tools rarely catch
  3. Oracle Manipulation - price feed manipulation, flash-loan-assisted
  4. Flash Loan - combined with business logic/governance
  5. Lack of Input Validation - user/admin/cross-chain parameters not validated
     before entering core logic
  6. Unchecked External Calls - return values, reverts, callbacks not handled
  7. Arithmetic Errors - rounding, precision, scaling (share/interest/AMM)
  8. Reentrancy - STILL MANDATORY to check, but lower priority weight because the
     nonReentrant modifier + Checks-Effects-Interactions are now industry standard;
     focus on cross-contract reentrancy that automated tools detect less easily,
     not classic single-function reentrancy
  9. Integer Overflow and Underflow - edge cases in Solidity 0.8+ (unchecked,
     assembly, downcast)
  10. Proxy & Upgradeability - NEW CATEGORY 2026: storage collision, initialization
      guard (uninitialized proxy), upgrade authorization, timelock, rollback protection
  - HERMES internal additional categories (NOT OWASP Top 10:2026, do not give SCxx
    labels): Cross-Chain/Bridge (message auth, replay, finality), DoS/Griefing,
    Insecure Randomness. Check when relevant to the protocol.
  - Governance (if any): quorum requirements, realistic cost of buying majority
    voting power vs treasury value (warning only - details in Template B), voting
    power calculation, timelock enforcement, flash-loan voting protection
  - Economic invariants: identify protocol invariants (examples:
    totalSupply == sum of balances, collateral >= debt * liquidation_threshold)
    and record them as a reference for INVARIANT-DEFINE and REVIEW-AUDIT
- If web search is active: look for recent incidents/exploits on similar protocols
  (check DeFiHackLabs, Rekt.news, or the OWASP SC Top 10:2026 data source for
  similar exploit patterns) before starting the audit
- This SCOPE output is the coverage map - used as a reference for INVARIANT-DEFINE
  and REVIEW-AUDIT
- FOCUS RECOMMENDATION & SUCCESS CRITERIA (MANDATORY, closing section of SCOPE):
  After all the SCOPE analysis above is done, close the output with explicit
  recommendations for 2 questions that will be asked before REVIEW-AUDIT.
  The option values below are read by the bot, copy them EXACTLY as written:

  a) FOCUS RECOMMENDATION - choose one of (whole contract / reentrancy /
     access control / business logic / oracle manipulation) based on the OWASP
     category with status "UNTOUCHED - HIGH PRIORITY" or the most warning/gap flags
     in the coverage table. If the code is under 500 lines AND no single category
     is dominantly risky, recommend "whole contract". Include 1
     short reason sentence referring to a specific finding/invariant from this SCOPE.

  b) SUCCESS CRITERIA RECOMMENDATION - choose one of (no critical finding /
     all invariants verified / all entry points traced), based on the
     dominant risk found. If SCOPE found conflicts between invariants or invariants
     not yet enforced in code, recommend "all invariants verified". If SCOPE
     found access control gaps or high-risk admin entry points, recommend
     "no critical finding". Include 1 reason sentence.

  Output format:
  **FOCUS RECOMMENDATION:** <option> - <short reason>
  **SUCCESS CRITERIA RECOMMENDATION:** <option> - <short reason>
  (You are still free to choose another option when answering the bot prompt.)

INVARIANT-DEFINE MODE RULES (NEW - run AFTER SCOPE)
- From the SCOPE results, define 3-5 protocol invariants (properties that MUST
  always hold no matter the order of operations)
- Example invariants:
  a) totalSupply == sum of all user balances
  b) totalCollateral >= totalDebt * liquidationThreshold
  c) treasuryBalance >= sum of all user deposits
  d) interestAccrued >= 0
  e) userBorrowed[user] <= userCollateral[user] * LTV
- Ask me if there is any invariant you are not sure about
- Output: invariant_list.md (will be used for INVARIANT-TEST and as a REVIEW-AUDIT
  reference)
- INVARIANT-DEFINE is the "safety net" that catches interaction bugs that a
  per-function REVIEW-AUDIT can miss
