#!/usr/bin/env python3
"""Deus Intus — Off-Grid Meshtastic Deus Pay, Composio PayPal & Precompiled Codon Router.

Wires existing, vault-verified sovereign engines into the Meshtastic LoRa Bridge:
  1. `02-Platform/deus-pay/` (Pure-Software, Non-Custodial 4-Rail Payment Engine,
     Win X Pricing Engine, Closed-Loop Deus Credits Ledger + SHA-256 Merkle Root)
  2. `08-Operations/codon-genome/modules/` (100 Canonical Zero-Dependency Python Codons
     + standalone resilience/commerce modules)
  3. Direct PayPal.me "Buy Me a Drink" shortlink (`DEUS_PAYPAL_ME_HANDLE`) + optional
     Composio PayPal S2S OAuth2 bridge (`PAYPAL_CREATE_INVOICE`, draft-only per R05)

Portable by design: when run standalone (e.g. GitHub clone without local estate dirs),
offline `DPAY|...|H:<tag>` voucher verification, `pay drink`, and Composio PayPal status
continue to work cleanly with zero external dependencies.

UK Regulatory & R05 Consequence Gate Controls:
  - 100% pure software & non-custodial: Deus Intus Ltd NEVER holds, touches, or moves
    funds. Radio commands ONLY generate invoices/vouchers/drafts, compute quotes, attach
    delivery proofs [C], and verify cryptographic receipts/Merkle roots.
  - Zero outbound fund execution over LoRa radio.
  - Closed-loop Deus Credits remain strictly non-transferable and non-cash-redeemable.
"""
from __future__ import annotations

import ast
import hashlib
import hmac
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from lora_codec import MAX_TEXT_MSG, encode_fountain_frames, pack_compact_text

ROOT = pathlib.Path(os.environ.get("DEUS_ROOT") or pathlib.Path(__file__).resolve().parents[2])
DEUS_PAY_DIR = ROOT / "02-Platform" / "deus-pay"
CODON_MODULES_DIR = ROOT / "08-Operations" / "codon-genome" / "modules"
CANONICAL_100_PATH = CODON_MODULES_DIR / "deus_canonical_100_codons.py"

DEUS_PAY_AVAILABLE = False
if DEUS_PAY_DIR.exists():
    if str(DEUS_PAY_DIR) not in sys.path:
        sys.path.insert(0, str(DEUS_PAY_DIR))
    try:
        from deus_credits import DeusCreditsLedger  # noqa: E402
        from deus_pay import DeusPayEngine, MerchantProfile, load_merchant_from_env  # noqa: E402
        from win_x import calculate_win_x_offer  # noqa: E402
        DEUS_PAY_AVAILABLE = True
    except ImportError:
        DeusCreditsLedger = None  # type: ignore[assignment]
        DeusPayEngine = None  # type: ignore[assignment]
        MerchantProfile = None  # type: ignore[assignment]
        load_merchant_from_env = None  # type: ignore[assignment]
        calculate_win_x_offer = None  # type: ignore[assignment]
else:
    DeusCreditsLedger = None  # type: ignore[assignment]
    DeusPayEngine = None  # type: ignore[assignment]
    MerchantProfile = None  # type: ignore[assignment]
    load_merchant_from_env = None  # type: ignore[assignment]
    calculate_win_x_offer = None  # type: ignore[assignment]


VOUCHER_SAFE_RE = re.compile(r"^DPAY\|[A-Za-z0-9._:|/\-]+$")
PAYPAL_HANDLE_RE = re.compile(r"^[A-Za-z0-9._-]{2,40}$")


def build_paypal_drink_link(handle: Optional[str] = None, amount_gbp: Optional[str] = None) -> Optional[str]:
    """Build a direct, zero-backend `https://paypal.me/<handle>` link if handle is configured."""
    raw = (handle if handle is not None else os.environ.get("DEUS_PAYPAL_ME_HANDLE", "")).strip()
    raw = re.sub(r"^https?://(www\.)?paypal\.me/", "", raw, flags=re.I).strip("/")
    if not raw or not PAYPAL_HANDLE_RE.fullmatch(raw):
        return None
    if amount_gbp:
        amt = Decimal(str(amount_gbp).lstrip("£")).quantize(Decimal("0.01"))
        if amt <= 0:
            raise ValueError("Amount must be > 0")
        return f"https://paypal.me/{raw}/{amt}GBP"
    return f"https://paypal.me/{raw}"


def _find_composio_bin() -> Optional[str]:
    found = shutil.which("composio")
    if found:
        return found
    candidate = pathlib.Path.home() / ".local" / "bin" / "composio"
    return str(candidate) if candidate.exists() else None


def check_composio_paypal_status(timeout_s: int = 10) -> Dict[str, Any]:
    """Read-only inspection of Composio PayPal connection health (never prints credentials)."""
    cbin = _find_composio_bin()
    if not cbin:
        return {"installed": False, "active": False, "active_count": 0, "failed_count": 0, "word_id": ""}
    try:
        proc = subprocess.run(
            [cbin, "connections", "list"],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        raw = proc.stdout or ""
        start, end = raw.find("{"), raw.rfind("}") + 1
        if start < 0 or end <= start:
            return {"installed": True, "active": False, "active_count": 0, "failed_count": 0, "word_id": ""}
        data = json.loads(raw[start:end])
        entries = data.get("paypal") or []
        active_entries = [e for e in entries if e.get("status") == "ACTIVE"]
        failed_entries = [e for e in entries if e.get("status") != "ACTIVE"]
        return {
            "installed": True,
            "active": bool(active_entries),
            "active_count": len(active_entries),
            "failed_count": len(failed_entries),
            "word_id": str(active_entries[0].get("word_id") or "") if active_entries else "",
        }
    except Exception:
        return {"installed": True, "active": False, "active_count": 0, "failed_count": 0, "word_id": ""}


def create_composio_paypal_draft_invoice(
    amount_gbp: Decimal,
    item_name: str,
    reference: str = "",
    timeout_s: int = 20,
) -> Dict[str, Any]:
    """Create a DRAFT-only PayPal invoice via Composio `PAYPAL_CREATE_INVOICE` (R05-safe: never auto-sends)."""
    status = check_composio_paypal_status()
    if not status["installed"]:
        return {"ok": False, "error": "COMPOSIO_NOT_INSTALLED"}
    if not status["active"]:
        return {
            "ok": False,
            "error": "PAYPAL_COMPOSIO_UNLINKED",
            "failed_count": status["failed_count"],
            "hint": "Run `composio link paypal` with S2S OAuth2 credentials",
        }
    cbin = _find_composio_bin()
    payload = {
        "detail": {
            "currency_code": "GBP",
            "note": f"Deus Intus Meshtastic Off-Grid Draft ({reference})" if reference else "Deus Intus Meshtastic Draft",
        },
        "items": [
            {
                "name": item_name[:80],
                "quantity": "1",
                "unit_amount": {"currency_code": "GBP", "value": f"{amount_gbp:.2f}"},
            }
        ],
    }
    if reference:
        payload["detail"]["invoice_number"] = reference[:25]
    proc = subprocess.run(
        [cbin, "execute", "PAYPAL_CREATE_INVOICE", "--input", json.dumps(payload)],
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        return {"ok": False, "error": "COMPOSIO_EXEC_FAILED", "detail": (proc.stderr or proc.stdout or "")[:120]}
    return {"ok": True, "status": "DRAFT_CREATED", "word_id": status["word_id"], "raw": (proc.stdout or "")[:160]}


def sign_mesh_voucher(secret: bytes, voucher_body: str) -> str:
    """Append a compact 8-hex-char HMAC-SHA256 seal to a DPAY voucher for offline verification."""
    tag = hmac.new(secret, voucher_body.encode("utf-8"), hashlib.sha256).hexdigest()[:8]
    return f"{voucher_body}|H:{tag}"


def verify_mesh_voucher(secret: bytes, signed_voucher: str) -> Tuple[bool, Dict[str, str]]:
    """Verify an offline DPAY Meshtastic voucher HMAC seal without internet."""
    raw = signed_voucher.strip()
    if "|H:" not in raw:
        return False, {"error": "MISSING_HMAC_TAG"}
    body, tag = raw.rsplit("|H:", 1)
    if not re.fullmatch(r"[0-9a-f]{8}", tag.lower()):
        return False, {"error": "MALFORMED_HMAC_TAG"}
    expected = hmac.new(secret, body.encode("utf-8"), hashlib.sha256).hexdigest()[:8]
    if not hmac.compare_digest(tag.lower(), expected):
        return False, {"error": "INVALID_HMAC_SEAL"}
    parts = body.split("|")
    if len(parts) < 4 or parts[0] != "DPAY":
        return False, {"error": "INVALID_VOUCHER_SCHEMA"}
    return True, {
        "reference": parts[1],
        "amount": parts[2],
        "network": parts[3],
        "wallet": parts[4] if len(parts) > 4 else "",
        "hmac": tag.lower(),
    }


class MeshPayRouter:
    """Off-grid non-custodial Deus Pay, Deus Credits & Composio PayPal handler over Meshtastic LoRa."""

    def __init__(
        self,
        hmac_secret: bytes,
        pay_db_path: Optional[pathlib.Path] = None,
        credits_db_path: Optional[pathlib.Path] = None,
        merchant: Optional[Any] = None,
        paypal_handle: Optional[str] = None,
    ) -> None:
        self.hmac_secret = hmac_secret
        self.paypal_handle = paypal_handle
        self.engine = None
        self.credits = None
        self.merchant = None
        if DEUS_PAY_AVAILABLE:
            runtime_dir = pathlib.Path(__file__).resolve().parent / ".runtime"
            self.pay_db_path = pathlib.Path(pay_db_path) if pay_db_path else runtime_dir / "mesh_deus_pay.sqlite3"
            self.credits_db_path = (
                pathlib.Path(credits_db_path) if credits_db_path else runtime_dir / "mesh_deus_credits.sqlite3"
            )
            self.merchant = merchant or load_merchant_from_env()
            self.engine = DeusPayEngine(self.pay_db_path, self.merchant)
            seal_key = hashlib.sha256(b"deus-credits:" + hmac_secret).hexdigest()
            self.credits = DeusCreditsLedger(self.credits_db_path, seal_secret=seal_key)

    def handle(self, sender_id: str, arg: str) -> str:
        """Process `@deus pay <subcmd> ...` and return a <=200B plain-text LoRa reply."""
        parts = arg.strip().split(None, 1)
        sub = parts[0].lower() if parts else "help"
        rest = parts[1].strip() if len(parts) > 1 else ""

        if sub == "drink":
            return self._cmd_drink(rest)
        if sub == "paypal":
            return self._cmd_paypal(rest)
        if sub == "verify":
            return self._cmd_verify(rest)

        if not DEUS_PAY_AVAILABLE or self.engine is None or self.credits is None:
            return "PAY: local deus-pay engine unavailable (standalone mode). Available: verify | drink | paypal"

        if sub == "quote":
            return self._cmd_quote(rest)
        if sub == "invoice":
            return self._cmd_invoice(sender_id, rest)
        if sub == "status":
            return self._cmd_status(rest)
        if sub == "proof":
            return self._cmd_proof(rest)
        if sub == "credits":
            return self._cmd_credits(rest or sender_id)
        if sub == "merkle":
            return self._cmd_merkle()
        return "PAY: quote | invoice | verify | status | proof | credits | merkle | drink | paypal"

    def _cmd_drink(self, rest: str) -> str:
        amt = rest.strip().split()[0] if rest.strip() else None
        try:
            url = build_paypal_drink_link(self.paypal_handle, amount_gbp=amt)
        except (InvalidOperation, ValueError):
            return f"ERR: invalid drink amount '{amt}'"
        if not url:
            return "DRINK: set DEUS_PAYPAL_ME_HANDLE=<yourhandle> to emit direct PayPal.me shortlink"
        return f"BUY ME A DRINK: {url} (Direct PayPal.me, zero backend)"

    def _cmd_paypal(self, rest: str) -> str:
        parts = rest.strip().split(None, 1)
        sub = parts[0].lower() if parts else "status"
        tail = parts[1].strip() if len(parts) > 1 else ""
        if sub == "status":
            st = check_composio_paypal_status()
            link = build_paypal_drink_link(self.paypal_handle) or "unset"
            c_state = f"ACTIVE({st['word_id']})" if st["active"] else f"UNLINKED({st['failed_count']} failed)"
            return f"PAYPAL Composio:{c_state} | PayPal.me:{link}"
        if sub == "draft":
            toks = tail.split(None, 1)
            if not toks:
                return "ERR: pay paypal draft <amount_gbp> <item>"
            try:
                amt = Decimal(toks[0].lstrip("£")).quantize(Decimal("0.01"))
                if amt <= 0:
                    return "ERR: amount must be > 0"
            except InvalidOperation:
                return f"ERR: invalid GBP amount '{toks[0]}'"
            item = toks[1].strip() if len(toks) > 1 else "Mesh Service"
            res = create_composio_paypal_draft_invoice(amt, item)
            if res.get("ok"):
                return f"PAYPAL DRAFT OK ({res['word_id']}) | £{amt} | {item[:50]}"
            fallback = build_paypal_drink_link(self.paypal_handle, amount_gbp=str(amt))
            fb_str = f" | Fallback:{fallback}" if fallback else ""
            return f"PAYPAL {res.get('error')}: run `composio link paypal`{fb_str}"
        return "PAYPAL: status | draft <gbp> <item> (or `pay drink [gbp]`)"

    def _cmd_quote(self, rest: str) -> str:
        tokens = rest.split()
        if not tokens:
            return "ERR: pay quote <amount_gbp> [discount|credits]"
        raw_amt = tokens[0].lstrip("£")
        try:
            amt = Decimal(raw_amt)
            if amt <= 0:
                return "ERR: amount must be > 0"
        except InvalidOperation:
            return f"ERR: invalid GBP amount '{tokens[0]}'"
        choice_tok = (tokens[1].lower() if len(tokens) > 1 else "credits")
        choice = "instant_discount" if choice_tok.startswith("disc") else "software_credits"
        offer = calculate_win_x_offer(headline_price_gbp=amt, choice=choice, using_deus_pay=True)
        tier_short = offer["tier_name"].split("—")[0].strip()
        if choice == "instant_discount":
            return (
                f"WINX {tier_short} | £{offer['headline_price_gbp']}->£{offer['payable_today_gbp']} "
                f"(-{offer['instant_discount_pct']}%) | Charity +£{offer['charity_pledge_gbp']} | £0 fee"
            )
        return (
            f"WINX {tier_short} | Pay £{offer['payable_today_gbp']} + {offer['deus_software_credits_earned']} "
            f"Credits ({offer['software_credit_pct']}%) | Charity +£{offer['charity_pledge_gbp']}"
        )

    def _cmd_invoice(self, sender_id: str, rest: str) -> str:
        tokens = rest.split(None, 1)
        if not tokens:
            return "ERR: pay invoice <amount_gbp> <item>"
        raw_amt = tokens[0].lstrip("£")
        desc = tokens[1].strip() if len(tokens) > 1 else "Off-Grid Mesh Service"
        try:
            amt = Decimal(raw_amt)
            if amt <= 0:
                return "ERR: amount must be > 0"
        except InvalidOperation:
            return f"ERR: invalid GBP amount '{tokens[0]}'"
        inv = self.engine.create_invoice(
            customer_name=f"MeshNode {sender_id}",
            customer_email=f"{sender_id.lstrip('!')}@mesh.local",
            description=desc[:80],
            net_gbp=amt,
            vat_category="standard" if self.merchant.vat_registered else "unregistered",
            reference_prefix="MSH",
        )
        raw_voucher = inv.rails["non_custodial_crypto"]["meshtastic_compact_voucher"]
        signed = sign_mesh_voucher(self.hmac_secret, raw_voucher)
        if len(signed.encode("utf-8")) <= MAX_TEXT_MSG:
            return signed
        return raw_voucher

    def _cmd_verify(self, rest: str) -> str:
        voucher = rest.strip()
        if not voucher:
            return "ERR: pay verify <DPAY|...|H:tag>"
        ok, info = verify_mesh_voucher(self.hmac_secret, voucher)
        if not ok:
            return f"VOUCHER INVALID ({info.get('error', 'BAD_SIG')})"
        rec = self.engine.get_invoice(info["reference"]) if self.engine else None
        state = rec["status"] if rec else "OFFLINE_VERIFIED"
        return f"VOUCHER OK [{info['hmac']}] | {info['reference']} | {info['amount']} | {info['network']} | DB:{state}"

    def _cmd_status(self, rest: str) -> str:
        ref = rest.strip().split()[0] if rest.strip() else ""
        if not ref:
            return "ERR: pay status <reference>"
        rec = self.engine.get_invoice(ref)
        if not rec:
            return f"PAY: unknown ref {ref}"
        chain_ok, _ = self.engine.verify_audit_chain()
        proof = rec.get("delivery_proof_hash") or "NONE"
        proof_short = proof[:12] if proof != "NONE" else "NONE"
        return (
            f"INV {rec['reference']} | £{rec['gross_gbp']} | {rec['status']} "
            f"| Proof:{proof_short} | Chain:{'OK' if chain_ok else 'TAMPER'}"
        )

    def _cmd_proof(self, rest: str) -> str:
        tokens = rest.split()
        if len(tokens) < 2:
            return "ERR: pay proof <reference> <proof_hash>"
        ref, proof_hash = tokens[0].strip(), tokens[1].strip()
        try:
            self.engine.attach_delivery_proof(ref, proof_hash)
        except (KeyError, ValueError) as exc:
            return f"ERR: {str(exc)[:140]}"
        return f"PROOF [C] ATTACHED | {ref} | {proof_hash[:18]} | Ready for 3-Way [I]==[S]==[C]"

    def _cmd_credits(self, account_id: str) -> str:
        acct = account_id.strip()
        bal = self.credits.get_balance(acct)
        merkle = self.credits.export_merkle_root()[:12]
        ok, _ = self.credits.verify_chain()
        return f"CREDITS {acct[:24]} | Bal:{bal} (Closed-Loop) | Merkle:{merkle} | Chain:{'OK' if ok else 'ERR'}"

    def _cmd_merkle(self) -> str:
        c_merkle = self.credits.export_merkle_root()
        c_ok, _ = self.credits.verify_chain()
        p_ok, _ = self.engine.verify_audit_chain()
        return f"MERKLE:{c_merkle[:32]}.. | Credits:{'OK' if c_ok else 'ERR'} | PayChain:{'OK' if p_ok else 'ERR'}"


ENGINE_DOMAINS: Dict[str, str] = {
    "cg": "Computational Genetics (#01-10)",
    "bi": "Business Intelligence (#11-20)",
    "kl": "Kernel Law & Governance (#21-30)",
    "bg": "Bio-Genomics (#31-40)",
    "mp": "Mesh & Physics/Fountain (#41-50)",
    "cs": "Compute & Silicon (#51-60)",
    "cr": "Creative & Media (#61-70)",
    "sd": "Software & Verification (#71-80)",
    "hk": "Harness & Orchestration (#81-90)",
    "de": "Deus Execution & Commerce (#91-100)",
}


PRECOMPILED_PACK_SPECS: Dict[str, Dict[str, Any]] = {
    "mesh-pay-starter": {
        "title": "Deus Pay Off-Grid Merchant Kit (4 Non-Custodial Rails + Win X + Closed-Loop Credits)",
        "files": [
            ("deus_pay.py", DEUS_PAY_DIR / "deus_pay.py"),
            ("win_x.py", DEUS_PAY_DIR / "win_x.py"),
            ("deus_credits.py", DEUS_PAY_DIR / "deus_credits.py"),
            ("qr_svg.py", DEUS_PAY_DIR / "qr_svg.py"),
        ],
    },
    "codons-100": {
        "title": "Deus Canonical 100-Codon Computational Periodic Table (Pure Python Stdlib)",
        "files": [
            ("deus_canonical_100_codons.py", CANONICAL_100_PATH),
        ],
    },
    "mesh-commerce-os": {
        "title": "Off-Grid Mesh Commerce Pack (Deus Pay + Win X + Commerce/Governance Codons)",
        "files": [
            ("deus_pay.py", DEUS_PAY_DIR / "deus_pay.py"),
            ("win_x.py", DEUS_PAY_DIR / "win_x.py"),
            ("qr_svg.py", DEUS_PAY_DIR / "qr_svg.py"),
        ],
        "codon_ids": [13, 25, 30, 42, 91, 92, 99],
    },
    "offgrid-resilience": {
        "title": "Off-Grid Mesh Resilience Pack (Fountain + Merkle + Byzantine Quorum + Shamir)",
        "files": [
            ("luby_fountain_code.py", CODON_MODULES_DIR / "luby_fountain_code.py"),
            ("merkle_root.py", CODON_MODULES_DIR / "merkle_root.py"),
            ("byzantine_quorum.py", CODON_MODULES_DIR / "byzantine_quorum.py"),
            ("shamir_shard.py", CODON_MODULES_DIR / "shamir_shard.py"),
            ("asset_receipt.py", CODON_MODULES_DIR / "asset_receipt.py"),
        ],
    },
}


class MeshCodonCatalog:
    """Indexes, extracts, packages, and beams precompiled Codons over Meshtastic Fountain LoRa."""

    def __init__(self, canonical_path: pathlib.Path = CANONICAL_100_PATH) -> None:
        self.canonical_path = canonical_path
        self._source_text = canonical_path.read_text(encoding="utf-8") if canonical_path.exists() else ""
        self._source_lines = self._source_text.splitlines(keepends=True)
        self.codons: List[Dict[str, Any]] = self._parse_canonical_codons()

    def _parse_canonical_codons(self) -> List[Dict[str, Any]]:
        if not self._source_text:
            return []
        tree = ast.parse(self._source_text)
        out: List[Dict[str, Any]] = []
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("codon_"):
                continue
            m = re.match(r"^codon_(\d+)_([a-z]{2})_(.+)$", node.name)
            if not m:
                continue
            num = int(m.group(1))
            domain = m.group(2)
            slug = m.group(3)
            doc = (ast.get_docstring(node) or "").splitlines()[0].strip()
            snippet = "".join(self._source_lines[node.lineno - 1 : node.end_lineno])
            out.append({
                "num": num,
                "domain": domain,
                "slug": slug,
                "func_name": node.name,
                "doc": doc,
                "source": snippet,
            })
        out.sort(key=lambda c: c["num"])
        return out

    def find_codon(self, query: str) -> Optional[Dict[str, Any]]:
        q = query.strip().lstrip("#").lower()
        if not q:
            return None
        if q.isdigit():
            num = int(q)
            for c in self.codons:
                if c["num"] == num:
                    return c
            return None
        for c in self.codons:
            if q == c["slug"] or q == c["func_name"]:
                return c
        for c in self.codons:
            if q in c["slug"] or q in c["doc"].lower():
                return c
        return None

    def extract_standalone_codon_py(self, codon_entry: Dict[str, Any]) -> bytes:
        """Build a tiny, standalone, zero-dependency Python module for a single precompiled Codon."""
        header = (
            f'"""Deus Intus Precompiled Off-Grid Codon #{codon_entry["num"]:02d} ({codon_entry["func_name"]}).\n'
            f'Beamed via Meshtastic Luby-Transform Fountain LoRa | Zero External Dependencies.\n'
            f'"""\n'
            "import ast, hashlib, hmac, json, math, os, re, sys, time\n"
            "from typing import Any, Dict, List, Optional, Tuple\n\n"
        )
        footer = (
            "\n\nCODON_META = "
            + json.dumps(
                {
                    "num": codon_entry["num"],
                    "domain": codon_entry["domain"],
                    "func_name": codon_entry["func_name"],
                    "doc": codon_entry["doc"],
                },
                sort_keys=True,
            )
            + "\n"
        )
        return (header + codon_entry["source"].rstrip() + footer).encode("utf-8")

    def build_solution_pack_bytes(self, pack_name: str) -> Tuple[bytes, Dict[str, Any]]:
        """Compile a verified, self-describing JSON bundle of precompiled files & codons."""
        spec = PRECOMPILED_PACK_SPECS.get(pack_name)
        if not spec:
            raise KeyError(f"Unknown pack '{pack_name}'")
        files_map: Dict[str, str] = {}
        manifest_hashes: Dict[str, str] = {}
        for rel_name, path in spec.get("files", []):
            if not path.exists():
                raise FileNotFoundError(f"Missing pack component: {path}")
            raw = path.read_text(encoding="utf-8")
            files_map[rel_name] = raw
            manifest_hashes[rel_name] = hashlib.sha256(raw.encode("utf-8")).hexdigest()

        codon_ids: List[int] = spec.get("codon_ids") or []
        if codon_ids:
            selected = [self.find_codon(str(cid)) for cid in codon_ids]
            blocks = [c["source"].rstrip() for c in selected if c]
            combined = (
                '"""Deus Intus Precompiled Solution Codons Subset (Pure Python Stdlib)."""\n'
                "import ast, hashlib, hmac, json, math, os, re, sys, time\n"
                "from typing import Any, Dict, List, Optional, Tuple\n\n"
                + "\n\n".join(blocks)
                + "\n"
            )
            files_map["precompiled_codons.py"] = combined
            manifest_hashes["precompiled_codons.py"] = hashlib.sha256(combined.encode("utf-8")).hexdigest()

        bundle = {
            "schema": "deus.mesh.solution_pack.v1",
            "pack": pack_name,
            "title": spec["title"],
            "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "file_sha256": manifest_hashes,
            "files": files_map,
        }
        payload = json.dumps(bundle, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return payload, {
            "pack": pack_name,
            "file_count": len(files_map),
            "files": sorted(files_map.keys()),
        }

    def handle(self, arg: str, next_msg_id: Any) -> Dict[str, Any]:
        """Process `@deus codon <list|info|beam|pack> ...` and return text + optional Fountain frames."""
        parts = arg.strip().split(None, 1)
        sub = parts[0].lower() if parts else "list"
        rest = parts[1].strip() if len(parts) > 1 else ""

        if sub == "list":
            dom = rest.lower().strip()
            if dom and dom in ENGINE_DOMAINS:
                matches = [f"#{c['num']:02d}:{c['slug']}" for c in self.codons if c["domain"] == dom]
                reply = f"CODON[{dom.upper()}]: " + " ".join(matches)
            else:
                packs = ",".join(PRECOMPILED_PACK_SPECS.keys())
                reply = f"CODONS({len(self.codons)}): cg,bi,kl,bg,mp,cs,cr,sd,hk,de | Packs:{packs}"
            return {"ok": True, "text_reply": pack_compact_text(reply), "binary_frames": []}

        if sub == "info":
            c = self.find_codon(rest)
            if not c:
                return {"ok": True, "text_reply": pack_compact_text(f"CODON: no match for '{rest}'"), "binary_frames": []}
            reply = f"CODON {c['doc']} | fn:{c['func_name']} | beam: codon beam {c['num']}"
            return {"ok": True, "text_reply": pack_compact_text(reply), "binary_frames": []}

        if sub == "beam":
            c = self.find_codon(rest)
            if not c:
                return {"ok": True, "text_reply": pack_compact_text(f"ERR: unknown codon '{rest}'"), "binary_frames": []}
            payload = self.extract_standalone_codon_py(c)
            pkg = encode_fountain_frames(payload, msg_id=next_msg_id(), overhead_ratio=2.0)
            summary = (
                f"BEAM CODON #{c['num']:02d}({c['slug']}): {pkg['raw_bytes']}B->{pkg['compressed_bytes']}B "
                f"({pkg['k_blocks']}k/{pkg['droplets_emitted']}f) sha:{pkg['sha256'][:10]}"
            )
            return {
                "ok": True,
                "text_reply": pack_compact_text(summary),
                "binary_frames": pkg["frames"],
                "beam_meta": {k: v for k, v in pkg.items() if k != "frames"},
                "codon_meta": {"num": c["num"], "func_name": c["func_name"]},
            }

        if sub == "pack":
            pack_key = rest.lower().strip()
            if pack_key not in PRECOMPILED_PACK_SPECS:
                valid = ",".join(PRECOMPILED_PACK_SPECS.keys())
                return {
                    "ok": True,
                    "text_reply": pack_compact_text(f"ERR: unknown pack '{pack_key}'. Valid: {valid}"),
                    "binary_frames": [],
                }
            try:
                payload, meta = self.build_solution_pack_bytes(pack_key)
            except FileNotFoundError as exc:
                return {"ok": True, "text_reply": pack_compact_text(f"ERR: {exc}"), "binary_frames": []}
            pkg = encode_fountain_frames(payload, msg_id=next_msg_id(), overhead_ratio=2.0)
            summary = (
                f"PACK {pack_key}({meta['file_count']}f): {pkg['raw_bytes']}B->{pkg['compressed_bytes']}B "
                f"({pkg['k_blocks']}k/{pkg['droplets_emitted']}f) sha:{pkg['sha256'][:10]}"
            )
            return {
                "ok": True,
                "text_reply": pack_compact_text(summary),
                "binary_frames": pkg["frames"],
                "beam_meta": {k: v for k, v in pkg.items() if k != "frames"},
                "pack_meta": meta,
            }

        return {
            "ok": True,
            "text_reply": pack_compact_text("CODON: list [domain] | info <id|q> | beam <id|q> | pack <name>"),
            "binary_frames": [],
        }
