# Setup — Deus Meshtastic LoRa Sovereign Agent Bridge

## Hardware
A Meshtastic-compatible node with a Semtech **SX1262** radio, EU **868 MHz** band for the UK.
Reference unit: **Heltec WiFi LoRa 32 V3** (ESP32-S3 + SX1262) — e.g. the Meshnology N35 cased device.

> **Attach the antenna before powering the board. Never transmit without an antenna attached — it can damage the SX1262.**

## 1. Flash Meshtastic firmware
The node must run Meshtastic, not the vendor demo firmware (a "WiFi Scan / LoRa Error" screen = demo firmware).
1. Connect the node to the Mac Studio over USB-C.
2. Open <https://flasher.meshtastic.org> in Chrome or Edge.
3. Device: **Heltec V3** -> flash the latest stable firmware.
4. Set **Region = EU_868** (UK: enforces the Ofcom IR 2030 10% duty cycle + ERP limits).

## 2. Install
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # required only for live radio (--hardware)
```

## 3. Configure (environment)
```bash
export DEUS_MESHTASTIC_SECRET="<shared key, minimum 16 chars>"   # HMAC command auth - never commit
export DEUS_GATEWAY_URL="http://127.0.0.1:<port>"                # optional; OpenAI-compatible local model gateway
export DEUS_PAYPAL_ME_HANDLE="<your-paypal-me-handle>"           # optional; enables `@deus pay drink [gbp]`
# The gateway token is read at runtime from ~/.deus/model-gateway-key or ~/.agent-dm/.env
# Optional Composio PayPal S2S draft invoicing: run `composio link paypal`
```

## 4. Run
```bash
# Portable standalone CI tests (zero estate files required)
python3 test_ci_portable.py

# Full offline + live Studio AI + Deus Pay + 100-Codon proof suite
python3 test_meshtastic_suite.py

# Live radio bridge (auto-detects the USB serial node)
python3 meshtastic_agent_bridge.py --hardware

# Standalone peer receiver & verified solution-pack unpacker (port 256)
python3 mesh_receiver.py --hardware --out ./received-mesh-packs
```

## 5. Radio commands
HMAC-signed, form `#<8-hex-tag> @deus <cmd>`:
`status` | `search <q>` | `ask <q>` | `spawn <sic> <task>` | `apex <code|hb>` | `pay <quote|invoice|verify|status|proof|credits|merkle|drink|paypal>` | `codon <list|info|beam|pack>` | `beam <name>`

## Compliance & safety model
UK operation uses the Meshtastic `EU_868` preset. The bridge is **read-only / local compute**: shell metacharacters are blocked, and there are **no payments or outbound email over radio** (R05 consequence gate).

---
> **Note on tests.** `test_meshtastic_suite.py` is the full **host** empirical proof: it reads local artifacts and calls an OpenAI-compatible local model gateway. CI runs `test_ci_portable.py` — the self-contained subset (fountain codec round-trip under 25% simulated loss, MTU compliance, replay-resistant HMAC auth, standalone fallback).
