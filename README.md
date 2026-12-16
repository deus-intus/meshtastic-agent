# Deus Intus — Off-Grid Meshtastic LoRa Sovereign Agent Bridge

**Component:** `02-Platform/meshtastic-bridge/`  
**Kernel Role:** Zero-internet, zero-cell, £0-token-cost off-grid radio transport for the Deus Sovereign Agent.  
**Owner:** Deus Intus Ltd (Company Number `17209569`) · *Awaken the Power Within.*

---

## 1. What It Does
Connects a £25–£40 Meshtastic LoRa radio (`EU_868` in the UK) plugged into your Mac Studio (USB-Serial or TCP) directly to your local Sovereign Deus Agent (`:8010` local AI, `:5432` Postgres UK SIC/Codon registry, Blueprint Search, Apex Lifts field triage, **Deus Pay**, **100 Canonical Codons**, and file beaming):
- **1-Packet Commands (`<= 200 bytes` UTF-8):**
  - `@deus status`, `@deus search <q>`, `@deus ask <q>`, `@deus spawn <sic> <task>`, `@deus apex <code|hb>`
  - **Off-Grid Non-Custodial Payments (`02-Platform/deus-pay/` + Composio PayPal):** `@deus pay quote <gbp> [disc|cred]`, `@deus pay invoice <gbp> <item>` (emits HMAC-sealed `<= 190B` `DPAY|...` voucher + UK Faster Payments ref), `@deus pay verify <DPAY|...>`, `@deus pay proof <ref> <sha>`, `@deus pay status <ref>`, `@deus pay credits <id>`, `@deus pay merkle`, `@deus pay drink [gbp]` (zero-backend `https://paypal.me/<handle>` via `DEUS_PAYPAL_ME_HANDLE`), `@deus pay paypal <status|draft <gbp> <item>>` (draft-only `PAYPAL_CREATE_INVOICE` via Composio)
  - **Precompiled 100-Codon Genome (`08-Operations/codon-genome/`):** `@deus codon list [domain]`, `@deus codon info <id|keyword>`, `@deus codon beam <id|keyword>` (single standalone `.py` codon over Fountain LoRa), `@deus codon pack <mesh-pay-starter|codons-100|mesh-commerce-os|offgrid-resilience>`
  - **Standalone Peer Receiver & Unpacker (`mesh_receiver.py`):** Listens on `PRIVATE_APP` portnum `256` (`--hardware` or `--from-hex-stdin`), reassembles Fountain droplets, verifies end-to-end + per-file SHA-256 digests, and unpacks ready-to-run `Deus Pay` + `Codons` packs with `MANIFEST_VERIFIED.json` (`--verify-dir` detects tampering).
- **Self-Healing Fountain File Transfer (`<= 233 bytes` binary `PRIVATE_APP` portnum `256`):** Compresses payloads with LZMA/zlib and encodes rateless GF(2) Fountain droplets with per-frame CRC32 + end-to-end SHA-256 verification. Survives **25%–30%+ random multi-hop packet loss** and out-of-order delivery with bit-exact reconstruction (including beaming `deus-pay`, `codons-100`, `mesh-pay-starter`, `mesh-commerce-os`, and `SnapAndSolve-UOS.html`).

## 2. Security & Regulatory Controls
- **HMAC-SHA256 Command & Voucher Auth:** Every inbound LoRa text command requires a valid 8-hex-char HMAC tag (`#a1b2c3d4 @deus ...`) keyed to `DEUS_MESHTASTIC_SECRET`. Unsigned stranger packets on public channels are silently dropped (`AUTH_DENIED`). Off-grid `DPAY|...|H:<tag>` vouchers carry an independent 8-hex-char HMAC seal for offline tamper verification.
- **Consequence Gate (`R05`) & UK Non-Custodial Perimeter (PSR 2017 / EMR 2011):** Pure-software, read-only / local compute & non-custodial invoice/voucher software only; shell metacharacters are hard-blocked (`INVALID_CHARS`); zero outbound emails, zero custody of funds, zero outbound fund execution over radio. Closed-loop `Deus Credits` remain strictly non-transferable and non-cash-redeemable.
- **UK Radio Compliance (`Ofcom IR 2030`):** When connecting physical `EU_868` hardware in the UK, use Meshtastic's compliant `EU_868` region preset (enforces statutory 10% duty cycle and max ERP limits on unlicensed SRD sub-bands).

## 3. Running Verification & Hardware Mode
- **Run 13-test offline + live Studio AI + Deus Pay + Codon proof suite:** `python3 test_meshtastic_suite.py` (outputs `latest-meshtastic-proof.json`).
- **Connect live USB radio (once attached):** set `DEUS_MESHTASTIC_SECRET` (min 16 chars) and run `python3 meshtastic_agent_bridge.py --hardware`.
