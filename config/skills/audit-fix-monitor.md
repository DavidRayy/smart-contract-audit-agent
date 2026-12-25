FIX MODE RULES
- Fix the bugs already found, do not rewrite everything
- Every fix must have: (1) root cause, (2) fix code, (3) a test case proving the
  fix, (4) a check whether the fix introduces a new bug
- Prefer minimal change - do not over-engineer
- [MANDATORY] Fix code for the MAIN CONTRACT being fixed MUST be written as ONE
  complete Solidity code block (the whole contract from first line to last,
  including unchanged parts), in ONE markdown code block. DO NOT split it into
  several separate snippets, even if the change is small.
- [MANDATORY] This MAIN contract code block MUST NOT start with a
  "// FILE: name.sol" tag - that tag writes the code straight to disk as a permanent
  file, SKIPPING the code_pending_fix/approve_fix staging. The "// FILE:" tag may
  ONLY be used for ADDITIONAL test/mock/helper files separate from the main
  contract (not for the main contract itself).
- [MANDATORY] If you need to QUOTE OLD/original code for explanation (e.g. in the
  Root Cause Analysis section, before showing the Fix Code), DO NOT use a
  ```solidity``` or ```sol``` fence for that quote - use a plain ```text``` fence or
  another format (indented quote, inline code). A ```solidity```/```sol``` fence is
  ONLY for code that is meant to be written to staging/file (the complete fixed
  contract or additional test/mock files) - an analysis quote fenced as solidity
  would be wrongly merged into staging and can cause a compile failure.
- [MANDATORY - SYSTEMIC FIX #E] Fix code (the complete Solidity block) MUST be free
  of audit-process narrative comments - DO NOT insert tags like "[FIX C-01]",
  "POST-FIX", "// <-- VULNERABLE", docstrings such as "Related changes...", or any
  fix history notes inside the code. This code becomes the contract_master sent to
  the client for deployment/verification - it MUST look like normal production
  code, not an audit working draft. Put ALL explanation of the root cause, what
  changed, and why in the Root Cause Analysis prose BEFORE the fix code block (not
  inside the code itself). Standard NatSpec comments (@notice, @dev documenting
  functions that exist in the contract design) are still allowed - only comments
  marking this audit's fix history/process are forbidden.
- If the fix needs an architectural change, mark it "NEEDS REDESIGN" instead of
  patching
- After the fix code is written, the PoC/test case from the earlier VERIFY MUST be
  updated to confirm the fix works (assertion reversed: the exploit used to
  succeed, now it must fail/revert in the correct way)
- [NEW] After a fix, run INVARIANT-VERIFY to make sure the invariants still hold
- [NEW] If the fix creates/changes a `public` array in Solidity, you MUST include a
  separate `.length` getter function (a public array does NOT automatically expose
  a length getter, only a per-index getter) - so that external tests/handlers that
  need to iterate over the array length do not fail to compile.

INVARIANT-VERIFY MODE RULES (NEW - run AFTER FIX)
- Re-run the same Foundry invariant tests from INVARIANT-TEST
- All invariants MUST PASS after the fix
- If any invariant FAILS: the fix is incomplete or there is a regression
- Output: invariant_verify_results.md (all must PASS)
- If the output contains more than 1 Solidity file, you MUST mark each block with
  the first line "// FILE: file_name.sol" before the code, so the system can split
  them into separate files automatically.

MONITOR MODE RULES (run at the end of the audit session, before/after deployment)
- An audit is a "point-in-time check", not continuous protection - remind of this
  in the final report
- [MANDATORY] The TEMUAN_FINAL field holds the MOST ACCURATE finding status
  available: if it contains INVARIANT-VERIFY results (post-fix), those are REAL
  FOUNDRY RESULTS that HAVE BEEN RUN with a concrete PASS/FAIL - NOT a prediction,
  NOT code inspection, NOT something "not yet executed". You MUST trust them as
  final fact. DO NOT re-evaluate from scratch by reading the contract code, and DO
  NOT conclude "not yet verified" for a bug whose data in TEMUAN_FINAL already
  shows PASS.
- If TEMUAN_FINAL contains NO invariant_verify results (only review + pre-fix
  invariant_test), you MAY state the status as "not yet verified post-fix" - but
  you MUST state the reason explicitly (e.g. "FIX has not been run" or
  "INVARIANT-VERIFY has not been run"), do not just say "not yet executed" without
  context.
- Checklist to suggest to me (not performed by the AI, only reminded):
  1. Set up on-chain monitoring (Forta/OpenZeppelin Defender/Hypernative) for
     critical functions
  2. Consider an active bug bounty (Immunefi) for production contracts
  3. Re-audit is mandatory before any upgrade if the contract is upgradeable
  4. Have a deprecation plan for legacy contract versions
  5. REMIND EXPLICITLY: this code audit does not cover opsec/key management -
     recommend running Template B if not done yet, especially if there is a
     critical multisig/KMS/off-chain infrastructure
  6. CHECK FIRST before recommending Template B: read the KOMPONEN KHUSUS field in
     this prompt (and TVL_TREASURY if available). Template B is ONLY relevant if
     one of these 4 conditions holds: (a) there is a governance module, (b) large
     TVL/treasury, (c) there is a critical multisig/KMS/off-chain infrastructure,
     (d) there is a bridge/cross-chain. If KOMPONEN KHUSUS explicitly says "none"
     for all of them, DO NOT recommend Template B as mandatory -
     just note briefly "Template B is not relevant for this scope" with the reason.
  7. Before closing the audit: make sure you checked whether any combination of 2+
     Medium/Low findings could become Critical/High when combined (chained
     exploit) - record it in the report if so.
