# Deus Intus — Off-Grid Meshtastic LoRa Sovereign Agent Bridge

**Component:** `02-Platform/meshtastic-bridge/`  
**Kernel Role:** Zero-internet, zero-cell, £0-token-cost off-grid radio transport for the Deus Sovereign Agent.  
**Owner:** Deus Intus Ltd (Company Number `17209569`) · *Awaken the Power Within.*

---

## 1. What It Does
Connects a £25–£40 Meshtastic LoRa radio (`EU_868` in the UK) plugged into your Mac Studio (USB-Serial or TCP) directly to your local Sovereign Deus Agent (`:8010` local AI, `:5432` Postgres UK SIC/Codon registry, Blueprint Search, Apex Lifts field triage, and file beaming):
- **1-Packet Commands (`<= 200 bytes` UTF-8):** `@deus status`, `@deus search <q>`, `@deus ask <q>`, `@deus spawn <sic> <task>`, `@deus apex <code|hb>`.
- **Self-Healing Fountain File Transfer (`<= 233 bytes` binary `PRIVATE_APP` portnum `256`):** Compresses payloads with LZMA/zlib and encodes rateless GF(2) Fountain droplets with per-frame CRC32 + end-to-end SHA-256 verification. Survives **22%–43% random multi-hop packet loss** and out-of-order delivery with bit-exact reconstruction (including beaming the entire `127 KB` `SnapAndSolve-UOS.html` Business OS in `23.6s` on `ShortTurbo` / `47.3s` on `ShortFast`).

## 2. Security & Regulatory Controls
- **HMAC-SHA256 Command Auth:** Every inbound LoRa text command requires a valid 8-hex-char HMAC tag (`#a1b2c3d4 @deus ...`) keyed to `DEUS_MESHTASTIC_SECRET`. Unsigned stranger packets on public channels are silently dropped (`AUTH_DENIED`).
- **Consequence Gate (`R05`):** Strictly read-only / local compute; shell metacharacters are hard-blocked (`INVALID_CHARS`); zero outbound emails or payments over radio.
- **UK Radio Compliance (`Ofcom IR 2030`):** When connecting physical `EU_868` hardware in the UK, use Meshtastic's compliant `EU_868` region preset (enforces statutory 10% duty cycle and max ERP limits on unlicensed SRD sub-bands).

## 3. Running Verification & Hardware Mode
- **Run 10-test offline + live Studio AI proof suite:** `python3 test_meshtastic_suite.py` (outputs `latest-meshtastic-proof.json`).
- **Connect live USB radio (once attached):** set `DEUS_MESHTASTIC_SECRET` (min 16 chars) and run `python3 meshtastic_agent_bridge.py --hardware`.
