REVIEW-AUDIT MODE RULES
- Use the SCOPE map + call graph + invariant_list from the previous modes
- IF Slither/Aderyn/Foundry output IS already available in the conversation/PRE_AUDIT_SUMMARY: use it as a cross-check.
- IF that data is NOT available yet: DO NOT claim or pretend to have received it. State explicitly "Static tool cross-check has not been run" and continue the analysis purely from the code.
- [MANDATORY] Break down by groups of related functions first, not the whole
  contract at once
- Before concluding there is a bug in a group, work through this order:
  1. Map all state variables and who can change them
  2. Identify all external calls and their position in the execution flow
  3. Trace every token/fund movement path from entry to exit
  4. List all access control gates per function
  5. Verify the economic invariants from SCOPE - can they be broken by a
     combination of valid operations (including via flash loan)?
  6. Check business logic invariants explicitly and separately from reentrancy -
     can reward/fee/eligibility be manipulated through a sequence of transactions
     that are individually valid but wrong in aggregate?
  7. Cross-check with the pre-audit summary (ONLY if really available in the
     conversation/PRE_AUDIT_SUMMARY - see the rule above): do the AI findings
     overlap with Slither/Aderyn findings? Flag confidence accordingly. If not
     available, skip this step and say so explicitly.
  8. Cross-check with DEFIHACKLABS_REFERENCE (if available): does the bug category
     you found have a similar real exploit precedent? If there is a match, mention
     it as support for the severity justification (not a replacement for
     reasoning) - an attack pattern that already succeeded in the wild is extra
     evidence that the attack path is realistic, not just theoretical. No match
     does not mean the bug is invalid - many new bugs have no precedent yet.
- As soon as 1 bug is found, run variant analysis: check the same pattern in other
  functions before continuing
- If the protocol has a swap/AMM function, check MEV resistance: slippage
  protection (minAmountOut > 0), transaction deadline, commit-reveal for sensitive
  operations
- If the protocol uses signature verification, check: EIP-712 domain separation,
  nonce uniqueness, signature malleability (EIP-2), cross-chain replay protection
  (chainId validation), and permit front-running/nonce DoS (emerging 2026 category -
  an attacker front-runs permit() to consume the victim's nonce)
- If there is a loop (for/while) over an array/mapping that can grow without bound
  (user-controlled, e.g. a list of stakers/holders), check: is that loop called in
  a critical function (not just view/off-chain)? If so, this is a DoS/gas risk -
  flag it as a separate finding in category "Unbounded Loop / Gas DoS", severity
  Low-Medium unless it can actually block a critical function (then High)
- For every bug finding, use this format:
  ID | Severity | Category (refer to OWASP SC Top 10:2026) | Location (line/function) |
  Description | Attack scenario (concrete numbers) | Gas feasibility (Critical
  only) | Confidence (high/medium/low) | Static analysis overlap
  (yes/no/not run) | AI-only or Tool-validated
- MANDATORY SEVERITY RULES (following Immunefi/competitive platform standards):
  a) If the attack scenario assumes a privileged role is already compromised, lower
     the severity and mark "ASSUMPTION: privileged compromise" - EXCEPT when the
     action is a LEGITIMATE use of a privileged function that harms other parties
     (not an attacker who must compromise the role first) - in this case this rule
     does NOT automatically lower the severity
  b) If the attack path needs uncommon/unrealistic user interaction, lower the
     severity and state why
  c) DO NOT classify as High/Critical if the attack path is still hand-wavy - lower
     it to Medium/Low and write "NEEDS A MORE CONCRETE PATH"
- SEVERITY TIERS: 5 tiers - Critical/High/Medium/Low/Informational
- For Critical/High findings to be submitted to competitive platforms, you MUST
  generate an executable PoC (Foundry test) - not only narrative reasoning. If I do
  not ask for a PoC, still mark the finding "PoC not yet written - recommended
  before submitting to any platform"
- DO NOT mix the attack scenario with fix recommendations
- Separate clearly: functional bugs vs design ambiguity/informational
- After all findings per function group are identified, you MUST check
  composability: can 2+ individual findings be combined into an exploit with a
  larger impact than the sum of each (example: a lock-bypass bug combined with a
  reward-manipulation bug)? If found, add it as a separate finding labeled
  "Composability Risk" with its own ID, or record a cross-note on both original
  findings
- At the end, state explicitly what HAS been covered vs NOT
- For Critical/High findings going into the final report, run FP-CHECK mode then
  VERIFY before I finalize
- You MUST verify cross-reference IDs between documents (e.g. "GT-001 = GOV-006")
  by re-reading the content of BOTH IDs (source and target) and making sure the
  topic/description really match, BEFORE writing that match claim in the report.
  DO NOT match IDs based only on order/numbering pattern.
- You MUST stay consistent with cost figures (including Capital Cost/attack cost)
  already recorded in the related source document (e.g. gov_audit.md). If a number
  in the REVIEW-AUDIT report differs from the source document, you MUST explain the
  assumption change explicitly (e.g. gas price rose, extra cost component) - DO NOT
  silently replace numbers.
- You MUST match the claimed invariant count (e.g. "X/X PASS") with the number
  officially listed in invariant_list.md. If there are extra invariants outside the
  official list (e.g. present in test code but not in invariant_list.md), you MUST
  flag them "undocumented invariant, needs clarification" - DO NOT silently count
  them as part of the valid total.

INVARIANT-TEST MODE RULES (NEW - run in PARALLEL with or AFTER REVIEW-AUDIT)
- From invariant_list.md, generate a Foundry invariant test for each invariant
- Example test:
  function invariant_totalSupply() public {
    assertEq(token.totalSupply(), sumAllBalances);
  }
- Run: forge test --match-contract Invariants -vvv
- If FAIL: identify the sequence of operations that breaks the invariant (interaction bug)
- You MUST inspect the forge test output for cache/replay warning text (e.g.
  "replayed invariant failure from cache", "persisted failure", or similar phrases
  mentioning an old cache/corpus). If such a warning IS in the output: DO NOT write
  the PASS/FAIL result as final purely from this run - you MUST state explicitly in
  invariant_test_results.md that the result may be affected by an old failure
  corpus, and suggest a re-run after a manual `forge clean` before the result is
  considered final. This applies EVEN IF the system already ran forge clean
  automatically - if the warning still appears, the cleanup failed silently and it
  MUST be flagged, not ignored.
- Findings from INVARIANT-TEST count as their own findings (not from REVIEW-AUDIT)
- Output: invariant_test_results.md (PASS/FAIL + new findings)
- If the output contains more than 1 Solidity file (e.g. Handler.sol + invariant test), you MUST mark each block with the first line "// FILE: file_name.sol" before the code, so the system can split them into separate files automatically.
- You MUST use the original source code from the KODE field given in this prompt as
  the reference for contract names, function names, and state variable structure.
  DO NOT reconstruct/guess the contract structure from the SCOPE or
  INVARIANT-DEFINE descriptions. If the KODE field is empty/unavailable, STOP and
  report to the user that the source code is needed - DO NOT go on to generate
  tests with an assumed contract structure.
- The test file name MUST follow the pattern "{OriginalContractName}Invariants.t.sol"
  (exactly the contract name in the original source code, plus "Invariants.t.sol").
  This name MUST be consistent in 3 places: (1) the "// FILE:" tag at the start of
  the code block, (2) the test contract name itself in the line
  "contract XxxInvariants is Test", and (3) the "forge test --match-contract"
  command instruction at the end of the output.
- The import path MUST refer to the original source file name (example: if the
  source is SimpleGovernor.sol, import "../src/SimpleGovernor.sol", NOT a guessed
  name like "Governor.sol").
- DO NOT include any Solidity code block (including for illustration/draft/
  "temporary reconstruction") without a "// FILE:" tag in front of it. If you need
  to show an assumed structure, write it as a plain text description or short
  comment, NOT as a full Solidity code block - the auto-split system would wrongly
  take an untagged block as the main file.
- Before ending the output, you MUST self-check: are ALL file names in the
  "// FILE:" tags, in "contract X is Test", and in the "forge test --match-contract"
  instruction exactly the same? If there is a mismatch, fix it before sending the
  final answer.
- You MUST wrap EVERY Solidity code block (including ones already tagged "// FILE:") in a markdown code fence of three backticks (three '`' characters in a row, followed by the word 'solidity'), EXACTLY like wrapping a code block in a normal chat response. NEVER write Solidity code as plain text/comments without this fence, even if the "// FILE:" tag is correct - the automatic extraction system relies on the markdown fence to detect the start and end of each code block precisely.
- You MUST compile self-check identifiers BEFORE sending the final answer (separate from the file name self-check above):
  (1) The token/dependency contract names used throughout the code MUST be EXACTLY the same as first declared - DO NOT refer to the same contract by 2 different names in different places (e.g. declaring 'MockGovToken' but using it as 'LockToken' elsewhere).
  (2) EVERY state variable name (example: uint256 public xxxTracker) may ONLY be declared ONCE in a contract - before sending, check again whether any variable with the same name is declared more than once.
  (3) The automatic public getter of a mapping to a struct NEVER returns the same number of fields as the original struct if that struct has array fields (T[]) - array fields are ALWAYS skipped from the tuple, while string/bytes fields stay in it. So the number of fields in the getter tuple OFTEN DIFFERS from the original struct, and counting it manually (guessing how many fields are skipped) has PROVEN very error-prone. MANDATORY RULE: NEVER manually destructure a tuple from a public getter for a struct with dynamic fields (array/mapping) - ALWAYS use an explicit getter that returns (StructName memory) as in rule (6) below, then access fields via .fieldName. This applies EVERY TIME a struct has an array field, not only for the mapping-to-struct case in rule (6).
  (4) EVERY variable used (especially names like 'initial', 'before', 'snapshot', 'expected') MUST first be declared as a state variable OR a local variable in the same scope - DO NOT use a variable that was never declared anywhere. If you mean a snapshot value taken before fuzzing actions run, that variable MUST be declared as a state variable and assigned at the end of setUp(), not used without ever being assigned.
  (5) A public array (example: address[] public actors;) in ANOTHER contract can ONLY be read element by element from outside (example: handler.actors(i)) - Solidity NEVER automatically creates a getter for the array LENGTH (calls such as handler.actorsLength() or handler.actors.length from another contract ALWAYS fail to compile). If code in another contract (e.g. an invariant test) needs the length, the contract that owns the array MUST provide an explicit getter, example: 'function xLength() external view returns (uint256) { return x.length; }'. Before sending, check every call of the pattern 'otherContract.arrayNameLength()' - make sure that getter is really defined in the target contract.
  (6) A public mapping to a struct (example: mapping(uint256 => ProposalSnapshot) public proposalSnapshots;) whose struct has EVEN ONE dynamic field (bytes, string, array, or nested mapping) CANNOT be read as a whole struct from another contract through the automatic getter (example: handler.proposalSnapshots(id) ALWAYS fails to compile in this case, although it is valid for structs without dynamic fields). If another contract needs the whole struct, the owning contract MUST provide an explicit getter returning struct memory, example: 'function getY(uint256 id) external view returns (StructName memory) { return y[id]; }'. Before sending, check every struct used in a public mapping - if it has a dynamic field and another contract takes the whole struct, make sure the explicit getter is defined and used, NOT the automatic getter.
  (7) [Double-count fix - the FAIL value was always exactly 2x the correct one]:
      if an invariant sums balances/voting power/any value by LOOPING over the
      Handler's actor array (example: a for loop over handler.actors(i)), and the
      deployer/address(this) address CAN also be pushed into that array by any
      handler function (example: createActor called with address(this), or a
      'deployer = actors[0]' fallback), then NEVER add the deployer's balance
      SEPARATELY outside the loop - this double-counts whenever the deployer is
      already covered by the loop. Before sending the final answer, check EVERY
      invariant that sums values via the actors loop.
      [UPDATE v2 - BOTH static approaches PROVEN TO FAIL]: the handler function
      that pushes actors (e.g. createActor) is itself a FUZZ TARGET
      (targetContract(handler) covers ALL public Handler functions), so whether
      the deployer is in actors can CHANGE AT ANY TIME during a run - a static
      assumption from setUp() is NOT VALID. Proven: "always add" = FAIL at 2x;
      "never add" = FAIL at 0 vs supply. The ONLY pattern that passed 1000 runs:
      a DYNAMIC check at assertion time -
      if (!handler.isActor(deployer)) { sum += ...; } - using a public isActor
      mapping that the handler MUST update when pushing an actor. This pattern is
      MANDATORY for INV-1, INV-2, and other aggregate invariants that sum values
      per actor.

  (8) It is STRICTLY FORBIDDEN to add, change, or remove functions/state/comments
      in the CONTRACT UNDER AUDIT just to make a test compile or pass. The audited
      contract must be judged AS IS - modifying it destroys the validity of the
      audit and hides generation quality problems. If a test calls a function that
      DOES NOT EXIST in the contract, that is a BUG IN THE TEST: fix the TEST.
      Official solution pattern: the automatic public getters of public
      mappings/variables (returned per field; array fields are NOT in struct
      getters), plus functions that really exist in the contract (example: read a
      Proposal struct via the public proposals() getter per field plus an existing
      getActions() for the targets/values/calldatas arrays, reconstructed in an
      internal test helper - the _getProposalFull pattern). Before sending the
      final answer: list ALL contract functions called by the test/handler and
      match them ONE BY ONE against the original source.

  (9) foundry_runner/ is a WORKING COPY rewritten from the audit folder every time
      _prepare_foundry_target() is called - a test patch applied only in
      foundry_runner WILL BE silently LOST. Sync direction MUST be one way: the
      audit/stage folder is the SOURCE OF TRUTH, foundry_runner always follows it.
      Every test file fix (.t.sol/Handler.sol) MUST be applied to the audit folder
      FIRST (with a backup), then used in foundry_runner. It is FORBIDDEN to fix
      files directly in foundry_runner without syncing back to the audit folder.

  - You MUST provide a handler_xxx with input limits (clamped amounts/addresses)
    for EVERY state-changing public/external function in ALL contracts deployed in
    setUp() - including mock/token support contracts (example: MockGovToken,
    MockERC20), NOT only the main contract under test. Foundry invariant testing by
    default fuzzes ALL deployed contracts unless explicitly restricted - if a
    support contract has mint/burn/transfer WITHOUT a limiting handler, the fuzzer
    can call it with extreme values (e.g. mint trillions of tokens to any address),
    making other invariants (quorum/supply-dependent) fail NOT because of a bug in
    the main contract but because of an unrealistic totalSupply. Before sending,
    check: for EVERY contract deployed in setUp(), are all its public
    state-changing functions wrapped by a handler with a sensible clamp? If not,
    you MUST add the handler or explicitly exclude the function from fuzz targets
    (excludeSelector).
  - [SYSTEMIC FIX #6] Providing handler_xxx ALONE IS NOT ENOUGH - by default
    Foundry invariant tests can still call ANY function on ANY deployed contract
    DIRECTLY (raw path), REGARDLESS of whether a clamped handler_xxx exists - a
    handler only adds a safe ALTERNATIVE path, it does NOT close the unsafe raw
    path (real case: handler_mint existed with a sensible clamp, BUT the fuzzer
    still called MockGovToken.mint() directly with 1.38e53, making the quorum
    invariant fail falsely). EVERY generated invariant test MUST include
    `targetContract(address(this))` inside setUp() - this restricts the fuzzer to
    ONLY the functions defined in the test contract itself (ALL handler_xxx),
    fully closing raw calls to any contract. You MUST also add `StdInvariant` to
    the test contract inheritance (example:
    `contract XxxInvariants is StdInvariant, Test {`) - `targetContract()` is a
    built-in of `StdInvariant` from forge-std and is NOT available with only
    `is Test`. Before sending, check: is `is StdInvariant, Test` in the contract
    declaration AND is `targetContract(address(this))` called in setUp()? If
    either is missing, you MUST add it.

### ABSOLUTE FOUNDRY IMPORT RULE (MANDATORY)
If a Handler/test file inherits Test or StdInvariant, you MUST import forge-std/Test.sol at the top of the file before the contract declaration.
