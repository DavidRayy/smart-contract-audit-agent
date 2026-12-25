# HERMES: Telegram Assistant for Smart Contract Security Review

HERMES is a Telegram bot that helps auditors review Solidity contracts using LLMs, static analysis and Foundry.

> **Status:** work in progress. Messages, prompts and skills have been translated to English, but some command names (such as `/panduan`, `/catatan`, `/kirim`, `/cabut`), field names and status values remain in Indonesian.

## Features
- Submit Solidity code as text or as a `.sol` file
- Staged workflows for scope, review, verification and reporting, including governance and OpSec
- Foundry-based PoC, fuzz and invariant runs
- Optional Slither and Aderyn static analysis
- LLM providers: OpenRouter, Cloudflare Workers AI, NVIDIA

## Requirements
- Python 3.12
- Foundry (tested with forge 1.11.0)
- Optional: Slither, Aderyn

## Setup
> **Note:** this public version has not yet been run end to end. These steps are untested; please report problems in Issues.

```bash
python3 -m venv venv && . venv/bin/activate
pip install -r requirements.txt
git clone --depth 1 --branch v5.6.1 https://github.com/OpenZeppelin/openzeppelin-contracts foundry_runner/lib/openzeppelin-contracts
git clone --depth 1 --branch v1.16.2 https://github.com/foundry-rs/forge-std foundry_runner/lib/forge-std
cp .env.example .env   # set TELEGRAM_TOKEN, ADMIN_CHAT_IDS and at least one provider
python hermes_bot.py
```

If `ADMIN_CHAT_IDS` is empty, the bot rejects everyone.

## Security notes
- The bot compiles and runs code, including AI-generated tests. Run it in an isolated VM as a non-root user.
- Keep Foundry `ffi` disabled.
- Contract code you submit is sent to third-party LLM providers. Do not submit confidential code without permission.

## Known issues
- `/gov_scope`, `/gov_audit`, `/opsec_scope` and `/opsec_audit` fail when called without an audit_id.
- Some commands crash when triggered by an edited message.
- Validation of audit_id input is incomplete. Give access only to people you trust.

## Disclaimer
This tool assists a human auditor. It does not replace a professional audit. AI findings can be wrong or incomplete and must be verified manually.

## License
MIT
