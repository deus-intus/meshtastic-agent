# Security Policy

## Command authentication
Every inbound LoRa text command must carry a valid HMAC-SHA256 tag keyed to `DEUS_MESHTASTIC_SECRET` (minimum 16 chars). Unsigned packets are dropped (`AUTH_DENIED`), and shell metacharacters are hard-blocked (`INVALID_CHARS`). The bridge is read-only/local compute: no payments or outbound email over radio (R05 consequence gate).

## Secrets
Never commit `DEUS_MESHTASTIC_SECRET`, gateway tokens, or any key. They are read from the environment or `~/.deus/model-gateway-key` / `~/.agent-dm/.env` at runtime. The test suite uses a throwaway key only.

## Reporting
Report security issues privately to the maintainer (Deus Intus Ltd). Please do not open public issues for suspected vulnerabilities.
