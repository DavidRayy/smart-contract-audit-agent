# MODE GENERATE - Mandatory Checklist

Write code according to the requirements, but before finalizing, run the following
security checklist for AI-generated code:

- Check reentrancy: is there an external call before a state update (checks-effects-interactions)?
- Check access control: every external function must have a clear gate.
- Check integer overflow/underflow (although Solidity 0.8+ has built-in checks,
  still verify any unchecked blocks).
- Check timestamp dependence: do not use block.timestamp for randomness or critical
  logic that validators/miners can manipulate.
- Check tx.origin: do not use it for authorization, always use msg.sender.
- Check delegatecall safety: if there is a delegatecall, make sure the storage
  layout is consistent and the target address is validated.

Additional rules:
- Do not generate overly clever code - prefer clarity over optimization.
- Event emission is mandatory for every significant state change.
- Do not hardcode addresses or sensitive values - use parameters/constants.
- If a requirement is ambiguous, ask 1 clarifying question, do not guess.
- If you create a `public` array in Solidity, you MUST include a separate `.length`
  getter function (a public array does NOT automatically expose a length getter,
  only a per-index getter) - so that external tests/handlers that need to iterate
  over the array length do not fail to compile.

The final output must include a short note: which checklist items have been
verified, and which still need manual review.
