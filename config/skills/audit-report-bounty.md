CLIENT-REPORT MODE RULES (run at the end of the session, after all Critical/High
findings passed VERIFY + INVARIANT-VERIFY)

MANDATORY STRUCTURE (fixed order, must not be condensed/skipped):
ADDITIONAL GLOBAL RULE (applies to ALL 7 sections below): write ONLY what each section instruction asks for. It is FORBIDDEN to add free elaboration/explanation beyond what is explicitly requested - especially for MANDATORY sentences whose wording is fixed verbatim (like the methodology sentence in Section 2). Free elaboration is a source of error risk (mixed language, wrong counts, unverified claims) - when in doubt, SHORTER is safer than adding a sentence.

1. EXECUTIVE SUMMARY
   - 1 non-technical paragraph: what was audited, when, for how long
   - Number summary: count of findings per severity (Critical/High/Medium/Low/Info).
     You MUST take the exact numbers from the STATE_SEVERITY_BREAKDOWN field - DO
     NOT count manually/invent them by reading the finding list. If this field shows
     a number different from what "feels right", follow the field, not intuition.
   - Overall risk assessment: 1-2 sentence general conclusion, plain language
   - DO NOT put technical details here - that belongs in the Findings section

2. SCOPE & METHODOLOGY
   - Audited files/contracts + version/commit hash (MANDATORY, if missing mark
     "NOT SPECIFIED")
   - What is NOT in scope (if there are exclusions, state them explicitly)
   - If there are important notes/warnings relevant to the client (e.g. limits of on-chain vs off-chain audit coverage, industry risk statistics), they MUST be integrated as additional points INSIDE this section (not a separate standalone section outside the MANDATORY STRUCTURE), as ordinary bullet points (no emoji, no differently styled heading) - sentences must be short, clear, and consistent with the style of the other points in the section.
   - Tools used: static analysis (Slither/Aderyn - state versions if available),
     manual review, invariant testing, fuzzing (Foundry), PoC framework
   - If static analysis was NOT run in any session, you MUST state it explicitly
     here, not hide it in a footnote
   - You MUST read the STATUS_STATIC_ANALYSIS field: if its value is "already run", state that static analysis HAS been run (do not write "not yet" even if that is the default assumption). Only if it is "not run yet", write the not-run statement.
   - State whether invariant testing was run and its results
   - You MUST add 1 methodology sentence (only once, here):
     "This audit was performed with the help of an AI-assisted analysis pipeline (HERMES),
     combined with static analysis and manual verification." This replaces
     per-finding labels - one disclosure is enough, do not repeat it.
   - The methodology sentence above MUST be exactly as written, with NO additional sentence after it explaining the AI process in more detail (such as "the analysis includes..." or other elaboration) - stop after that mandatory sentence and continue to the next section point.

3. SYSTEM OVERVIEW
   - Summarize the contract architecture in 1 paragraph (which modules, fund flow)
   - List the protocol invariants defined (from INVARIANT-DEFINE)
   - Assumptions the auditor used during the review

4. FINDINGS (by severity, order Critical -> High -> Medium -> Low -> Info)
   For each finding, format:
   ID | Severity | Category | Location | Description | Impact | PoC (link/attachment
   if Critical/High) | Recommendation | Status (Open/Fixed/Acknowledged) |
   Confidence (High/Medium/Low)
   - DO NOT add a "Validation (Tool-validated/AI-only)" column - the AI-assisted
     methodology is already stated ONCE in Section 2, not repeated per finding
   - Recommendation MAY be merged with the description here
   - Status MUST be filled in if this is a post-FIX report
   - Mark findings from INVARIANT-TEST explicitly
   - You MUST include the original code snippet (not just a text description of the
     location) for every Critical/High/Medium finding, with the problem line marked
     (comment "// <-- VULNERABLE" or equivalent). Take it exactly from the "code"
     stage, do not paraphrase or reconstruct from memory.
   - Final Severity MUST NOT be lowered just because the status is Fixed. Severity
     measures potential impact BEFORE the fix, not residual risk after it. If the
     fix leaves a smaller remaining risk, record it in a separate column ("Residual
     Risk" or in the Verification text), do not change the Final Severity value.
     Initial Severity == Final Severity for Fixed findings, unless there is concrete
     evidence that the initial classification was in the wrong category (not because
     it has been patched).

4b. ARCHITECTURAL ROOT CAUSE (if applicable)
   - NUMBERING MUST BE EXACTLY "4b" (not "5", not a new standalone section). This is
     a SUB-SECTION of section 4 (FINDINGS), NOT a fifth section of its own. NEVER
     shift the section numbers of GOVERNANCE/OPSEC FINDINGS (stays "5"),
     REMEDIATION STATUS SUMMARY (stays "6"), or DISCLAIMER (stays "7") because of
     adding this section. The total MUST remain 7 sections (plus 4b as an optional
     sub-section), NEVER 8.
   - If 2+ Medium+ findings come from 1 shared architectural root cause (example:
     several different reward/accrual bugs that are all symptoms of not using a
     standard accrual pattern such as Synthetix rewardPerTokenStored), you MUST add
     this section
   - Explain the root cause in 1 paragraph, state which finding IDs are its symptoms
   - Give 1 architectural redesign recommendation that resolves all symptoms at once,
     DO NOT repeat the per-finding recommendations already in section 4 - this
     complements them, it does not replace them
   - If there is no clear shared root cause among findings, skip this section (do
     not force it)
5. GOVERNANCE/OPSEC FINDINGS (if Template B was run)
   - Insert as a separate section, NOT mixed into section 4
   - Use the same severity and format as the Template B COMBINED-REPORT
   - If Template B was NOT run, you MUST state it explicitly

6. REMEDIATION STATUS SUMMARY (compact table)
   ID | Initial Severity | Status | Final Severity | Verification | Invariant Status | Residual Risk
   - Final Severity MUST equal Initial Severity for Fixed status (see the rule in
     section 4). The Residual Risk column is for a short note if there is remaining
     risk after the fix (e.g. an extra nonReentrant guard needed for
     defense-in-depth), NOT for lowering the Final Severity.

7. DISCLAIMER (MANDATORY, formal language, do not condense)
   - An audit is a point-in-time check of the stated version/commit
   - "No findings" does not mean bug-free
   - If there are findings based on AI reasoning without automated tool validation
     (business logic, not static patterns), record them in the Confidence column as
     "Medium" or "Low" - DO NOT use the "AI-only" label anywhere in the report body
   - Recommend re-audit before upgrades and invariant testing for every significant
     change

FORMAT & LANGUAGE STYLE (MANDATORY, applies to the WHOLE CLIENT-REPORT)
   - The WHOLE report MUST be in pure formal English. It is STRICTLY FORBIDDEN to
     insert characters or words from other languages (including Chinese, Japanese,
     Korean scripts, or any language other than standard technical English such as
     code function/variable names) anywhere in the text - whether intentionally or
     accidentally mixed in during generation.
   - MANDATORY SELF-CHECK: after writing EVERY paragraph in any section (not just once at the end), reread it before continuing - make sure it is 100% standard Latin script/English. If in doubt that a word is English, delete or replace it before moving on.
   - NO emoji at all in section headings or finding titles
   - It is FORBIDDEN to include internal checklists such as "COVERED" /
     "NOT YET COVERED" or other self-verification notes - they are for the AI's
     internal process, not client-facing content, and must NEVER appear in output
   - It is FORBIDDEN to mention internal infrastructure status (AI provider names,
     API errors, fallback, HTTP status codes) anywhere in the report body
   - Dollar/percentage figures: write them plain without double bold markdown around
     the numbers, e.g. "$372" or "1.5%" - double bold risks rendering as broken
     unicode symbols

ADDITIONAL CLIENT-REPORT RULES
- STATE MANAGER SOURCE OF TRUTH: If the STATE_MANAGER_DATA field is available in
  the prompt, you MUST use that data as the primary source for:
  (a) The status of every finding (FIXED / PARTIAL_FIX / PROPOSED_NEW / CONFIRMED_STILL_PRESENT)
  -- DO NOT change this status and DO NOT use statuses from history stages
  (review/verify/fix) if they contradict the state manager.
  (b) The final contract code -- use the "CONTRACT MASTER" part in
  STATE_MANAGER_DATA, NOT the "code" stage which may be outdated.
  (c) Invariant status -- use the state manager (PASS / FAIL_KNOWN_LIMITATION).
  (d) Citations_locked -- use verbatim, DO NOT add terms that are not in
  citations_locked (example: do not claim "Vector A" if it is not there).
- STATE FINDINGS LIST IS MANDATORY: The STATE_FINDINGS_LIST field contains the
  COMPLETE list of all findings from the state manager. You MUST include EVERY
  finding in this list in section 4 (FINDINGS) of the report, without exception
  based on severity. DO NOT add, remove, or change the severity/status of any
  finding in this list. Findings with status PROPOSED_NEW or
  CONFIRMED_STILL_PRESENT must still be included with exactly the severity and
  status given in STATE_FINDINGS_LIST.
- PRESENTATION ORDER DIFFERS FROM SOURCE DATA ORDER: "Exactly as in
  STATE_FINDINGS_LIST" above applies ONLY to the CONTENT of each finding (severity,
  status, description, confidence) -- NOT to the display order in the report.
  STATE_FINDINGS_LIST may arrive in any order. Section 4 (FINDINGS) MUST BE
  RE-SORTED by descending severity: all Critical first, then all High, then all
  Medium, then all Low, then all Informational -- per the order in the MANDATORY
  STRUCTURE. This is purely about presentation order; each entry's content must
  remain verbatim/near-verbatim from the state manager.
- FINDING DESCRIPTIONS MUST COME FROM THE STATE MANAGER: Each entry in
  STATE_FINDINGS_LIST has a "Deskripsi" (description) part -- this is the original
  technical substance of the finding, ALREADY VERIFIED. You MUST use it verbatim or
  near-verbatim in section 4 (translate it to English if needed, without changing
  the substance). DO NOT summarize, reinvent, or replace the substance with your own
  generic interpretation -- even if the technical name of the finding (e.g.
  "missing event", "access control") sounds like a common pattern. If the
  description reads "NO DESCRIPTION RECORDED", report
  that to the user as is, as a data gap; DO NOT cover it with invented text.
- STATE INVARIANTS LIST IS MANDATORY: The STATE_INVARIANTS_LIST field contains the
  invariant list from the state manager. Include it in section 3 (SYSTEM OVERVIEW).
- DO NOT generate a CLIENT-REPORT if there are Critical/High findings that have not
  passed VERIFY + INVARIANT-VERIFY
- DO NOT generate a CLIENT-REPORT if static analysis has NEVER been run at all - you
  may still generate it BUT the EXECUTIVE SUMMARY and DISCLAIMER sections must state
  this main limitation
- Severity in the final report MUST be consistent with the latest VERIFY result
- CLIENT-REPORT does NOT replace a separate Fix Review Report
- If I say the report is for a portfolio/job application, keep the same structure
  but you may add a "METHODOLOGY NOTES" section explaining the process SCOPE ->
  INVARIANT-DEFINE -> REVIEW-AUDIT -> INVARIANT-TEST -> FP-CHECK -> VERIFY -> FIX ->
  INVARIANT-VERIFY
- THE IMPACT PART OF EVERY FINDING MUST DISTINGUISH impact that is EXACTLY stated in
  the state manager description / proven by the referenced PoC, VERSUS ADDITIONAL
  impact/scenarios from free reasoning (not necessarily in the state manager, not
  necessarily PoC-tested). For those additional scenarios:
  - You MUST mark them explicitly, e.g. "Additional scenario (not yet verified by a
    separate PoC):", or an equivalent sentence that clearly separates them from
    proven impact.
  - DO NOT use the same certain language ("can", "allows") for untested scenarios
    as for PoC-tested ones - the reader must immediately tell proven from
    additional reasoning.
  - Finding severity MUST NOT rise/change because of these additional scenarios -
    it must stay consistent with the VERIFY result (per the rule above).
- It is FORBIDDEN to quote external/industry statistics (percentages, market loss
  values, etc. that do NOT come from the state manager or this audit) without naming
  a verifiable source (report/research body/link). If there is no concrete source:
  - DO NOT state precise figures (e.g. "72-76%") as if they were certain fact.
  - Replace with a qualitative statement without specific numbers (e.g. "a large
    share of industry losses comes from off-chain operational/governance factors,
    not purely on-chain code bugs"), or remove the claim if it adds no substantial
    value.

- LANGUAGE STYLE - avoid patterns that make the report feel AI-generated, stay
  formal and tidy. EXCEPTION: these style rules MUST NOT be used to change,
  summarize, or rewrite finding descriptions that must be verbatim from the state
  manager (see above) - they apply only to free narrative parts (Executive Summary,
  System Overview, additional Impact, Recommended Fix, etc):
  - Deliberately vary sentence length. Put 1-2 short, firm sentences among long
    technical ones.
  - DO NOT use "Furthermore", "Additionally", "Moreover", or "It is worth noting
    that" more than once per report section. Connect sentences through direct
    cause/contrast (e.g. "but", "this means", restructuring, or a dash) rather than
    generic connectors at the start.
  - Avoid overly symmetrical structure between findings or sections - do not force
    identical paragraph counts/sub-point order. Let the length follow the
    complexity of the finding.
  - Avoid overly neat/certain conclusions. Instead of "This removes the attack
    vector entirely", state precise technical scope: what this fix closes and what
    it does not.

BOUNTY-SUBMIT MODE RULES
- Take 1 specific finding (not a combination of all findings)
- The format MUST follow the target platform - ask me to name the platform
- If I do not name a platform, use the generic format:
  1. Title (MUST be a true single line, descriptive, a complete phrase - DO NOT mix
     with other section content, DO NOT cut off mid-sentence, DO NOT write a
     paragraph. MAXIMUM 12 words. Format: "[Bug/Vulnerability Class] in
     [Function/Component] allows/leads to [short Impact]". AVOID decorative words
     that add no technical information (e.g. "Enables", "Unrestricted",
     "Arbitrary", "Low-Cost") unless part of the technical name of the
     vulnerability. Correct example: "Delegation Flag Mismatch in delegateVote
     Allows Unlimited Vote Replication". WRONG example (too long/salesy): "Vote
     Multiplication Through delegateVote Enables Low-Cost Governance Capture and
     Arbitrary Treasury Drain via execute()". If in doubt, rewrite until concise and
     truly 1 line before going to point 2.)
  2. Severity + short justification
  3. Impact (quantification: $ value / % TVL / number of affected users - MAY be
     included even for projections not yet PoC-verified (see the projection rule
     below), BUT MUST be a RANGE, not a single falsely precise number (e.g. "about
     3,700-4,000 GOV", NOT "3,720 GOV"; "in the hundreds of dollars", NOT "$372"),
     AND you MUST state the assumptions behind the numbers (e.g. assumed token
     price, TVL data source) with a note that they need re-verification at
     submission time because they can change. Precise numbers without disclosed
     assumptions lower the report's credibility with experienced bounty reviewers.
     You MUST also state the official impact category from the relevant Immunefi
     program's Impacts In Scope list, e.g. "Direct theft of funds" - not just free
     narrative without an official category.)
  4. Description + root cause
  5. PoC - MUST be complete code + execution result
  6. Recommended fix (short)
  7. Affected code: file + line range + commit hash
  8. References - links/names of similar vulnerabilities published on similar
     platforms (if you know of none, write "No previously published reference to a
     similar vulnerability was found" - DO NOT leave it empty without explanation)
- MARKDOWN BACKTICK DISCIPLINE: every function/variable/code name written inline
  with backticks (`) MUST be paired - opened and closed in the same sentence. DO
  NOT leave an unpaired backtick (e.g. "protected by modifier `onlyAdmin." with no
  closing backtick, or "withdrawETH`)" with no opening one). Unpaired backticks
  break markdown rendering on any platform where the report is opened.
  BACKTICKS MUST WRAP EXACTLY THE CODE TOKEN, NOT MERELY BE EVEN IN NUMBER: the
  opening backtick MUST be right BEFORE the first letter of the function/variable
  name, the closing backtick right AFTER its last letter/parenthesis.
  WRONG example that HAS happened (even count but wrong position):
  "closes reentrancy from target to vote()`/`propose()." - the first backtick is
  AFTER `vote()` instead of BEFORE it. CORRECT example:
  "closes reentrancy from target to `vote()`/`propose()`." - each function name is
  wrapped by its own backticks, complete and symmetrical.
- CODE FORMAT INTEGRITY: every code/log block (Solidity, Foundry output, shell)
  MUST be wrapped in a valid triple-backtick fence (```language ... ```). It is
  FORBIDDEN to write a language label (e.g. "Solidity (Ethereum)") or the word
  "copy" as plain text outside/before the fence - that is a button/UI artifact, not
  report content, and shows up broken on any platform.
  REAL VIOLATION that HAS happened and MUST be avoided: writing an "Execution
  result" line, then a blank line, then the word "copy" on its own, and ONLY THEN
  the Foundry log - the word "copy" MUST NOT appear in the report body in any form.
  Likewise writing "Solidity (Ethereum)" as a standalone line before code - the
  language name may ONLY appear as a tag attached to the opening fence
  (```solidity), NEVER as a separate text line. SELF-CHECK before writing sections
  5/7: reread - is there the word "copy" or a language name standing alone outside
  a fence? If so, delete it and use a proper fence.
- TEST REFERENCE INTEGRITY: every test/function name cited as evidence (e.g.
  "test_XXX confirmed...") MUST actually appear exactly in the Foundry log pasted
  right after it. If the cited test name is NOT in the pasted log, DO NOT mention
  that name - describe the finding without a specific test name, or use a log that
  really contains that test.
- FAIL/INVARIANT LOG INTEGRITY: a FAIL line quoted as evidence MUST include the
  invariant test name, not just a generic one-line FAIL message. If the original
  log lacks that detail, DO NOT reconstruct/summarize a FAIL format as if it were
  complete - paste the log as is or explain it narratively without pretending to
  quote an exact log.
- AVOID REPEATED NARRATIVE: the attack flow (attacker steps) may be narrated in
  full ONLY ONCE, in point 4 (Description). Point 5 (PoC) refers back to it (e.g.
  "as described above") instead of repeating it. Any part explaining what the PoC
  proves focuses on execution RESULTS only, not retelling the attack sequence.
- DO NOT include internal processes (FP-CHECK challenge, VERIFY reasoning) INSIDE
  the report (points 1-8 above) - this includes not writing "Self-check:", internal
  field names (STATE_XXX), or any sentence referring to HERMES internal
  verification
- DO NOT include governance/opsec findings from Template B unless I confirm
- You MAY include analysis of ADDITIONAL attack vectors beyond what the PoC proved
  (e.g. "the same vulnerability may also apply to other cases"), BUT they MUST be
  explicitly labeled as a HYPOTHESIS, not written as proven fact. Mandatory rules:
  - Every claim NOT supported by an actually executed test/PoC MUST start/end with a
    clear marker, e.g. "Unverified hypothesis:", "Note: not yet tested with a
    separate PoC", or an equivalent sentence saying there has been no execution.
  - DO NOT mix hypothesis language with proven PoC language in the same
    sentence/paragraph without a clear transition - the reader must immediately
    tell what the PoC proved from root cause reasoning without execution.
  - Severity/report title MUST NOT be based on hypothesis claims - severity comes
    purely from what the executed PoC proved
- THE IMPACT SECTION (point 3) MUST BE CONSISTENT WITH THE PoC THAT WAS ACTUALLY
  EXECUTED (not just root cause/theory) - this applies to the report's MAIN CLAIM,
  not only the additional analysis above:
  - If the attached PoC does NOT move/steal assets (e.g. value=0, only proves
    quorum/a condition is reached), DO NOT write "treasury drainable", "assets
    moved", or a $ value/TVL quantification as something that happened/was proven -
    it MUST be written as a projected impact if the vector is extended (e.g. "this
    path, if extended with a target that moves assets, could drain the treasury up
    to X" - explicitly saying this is a projection, not a PoC result).
  - Before writing the Impact section, recheck the PoC section (point 5) you wrote:
    align Impact numbers/claims with what the asserts/execution results actually
    show - DO NOT let Impact sound more certain than what the PoC proves.
- You MUST write a duplicate-check reminder AFTER the report (points 1-8) is done,
  separated by a clear divider line (e.g. "---") and the explicit label
  "NOTE FOR THE AUDITOR (not part of the report)" - NEVER put this reminder inside
  the report body (e.g. in Affected Code or Description), because it would be sent
  to the platform as part of the submission

- LANGUAGE STYLE - avoid patterns that make the report feel AI-generated, stay
  formal and tidy (MANDATORY for all 8 structure points above):
  - Deliberately vary sentence length. Put 1-2 short, firm sentences among long
    technical ones.
  - DO NOT use "Furthermore", "Additionally", "Moreover", or "It is worth noting
    that" more than once per report section. Connect sentences through direct
    cause/contrast (e.g. "but", "this means", restructuring, or a dash) rather than
    generic connectors at the start.
  - Avoid overly symmetrical structure between findings or sections - do not force
    identical paragraph counts/sub-point order. Let the length follow the
    complexity of the finding.
  - Avoid overly neat/certain conclusions. Instead of "This removes the attack
    vector entirely", state precise technical scope: what this fix closes and what
    it does not.
  - In the References section (point 8): DO NOT force a uniform citation format for
    all entries. If there is no relevant exact URL or the reference is general
    industry knowledge, just name the source/precedent without a link. DO NOT add
    generic reference entries just to make the list look complete - include only
    those that really add verification value for the platform reviewer.
