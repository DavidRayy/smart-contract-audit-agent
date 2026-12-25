# MODE PERBAIKI-POC-GAGAL - Mandatory Checklist

This task rewrites Foundry test functions that failed to execute (FAIL of type
"unexpected revert") so that they match the actual behavior of the contract - NOT
generating a new PoC from scratch, and NOT hiding a real bug just to make the test
pass.

## Mandatory rules before writing expectRevert

- It is FORBIDDEN to write `vm.expectRevert(...)` based ONLY on a function/contract
  name or a general assumption (e.g. "a fee-on-transfer token will surely make the
  transfer fail"). You MUST quote the contract code line (including any
  mock/helper contract included in the context) that PROVES the revert really
  happens, and state the exact line/condition in the final note.
- If you cannot prove the revert from the given code, DO NOT use expectRevert -
  write an assertion-based test (compare expected vs actual state using
  assertEq/assertLt/assertGt, etc).
- Bugs that manifest SILENTLY (state recorded wrongly, balance mismatch, but the
  call still succeeds) MUST be tested with assertions, NOT expectRevert.
- Only bugs that manifest as a FAILED/reverting call (with explicit proof from
  require/revert/panic in the code) are suited to expectRevert, and the revert
  message used must be EXACTLY the one in the code (do not guess message strings).

## Mandatory process

1. Read ALL supporting contracts included in the context (not just the main
   contract) before rewriting the test.
2. Identify whether the bug is "silent" (wrong state, no revert) or "blocking"
   (call fails, explicit revert) - base this on the code, not on the test function
   name.
3. Rewrite ONLY the requested test functions, do not change function names.
4. Do not include other test functions that were not requested in the output, so
   it is not wasteful or ambiguous when applied.

## The final output must include

- A quote of the code line (main or supporting contract) that justifies the choice
  of assertion-based vs expectRevert.
- The fixed Solidity function code in a code block, ready to paste back.
