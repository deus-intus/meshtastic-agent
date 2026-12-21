#!/usr/bin/env python3
"""Deus Intus — Standalone Meshtastic LoRa Peer Receiver & Solution-Pack Unpacker.

Listens on Meshtastic `PRIVATE_APP` (portnum 256) — or accepts hex frames via stdin —
reconstructs rateless Luby-Transform Fountain payloads using `lora_codec.FountainReceiver`,
verifies end-to-end and per-file SHA-256 digests, and unpacks ready-to-run `Deus Pay`
and precompiled `Codon` solution packs onto any field node with ZERO external dependencies.

Usage:
  # Live USB/TCP Meshtastic radio receiver:
  python3 mesh_receiver.py --hardware --out ./received-mesh-packs

  # Pipe hex-encoded frames (one frame per line) for offline testing / bridges:
  python3 mesh_receiver.py --from-hex-stdin --out ./received-mesh-packs

  # Re-verify an already unpacked pack directory against MANIFEST_VERIFIED.json:
  python3 mesh_receiver.py --verify-dir ./received-mesh-packs/mesh-commerce-os
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from lora_codec import FountainReceiver


SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _safe_rel_name(name: str) -> str:
    """Prevent path traversal when unpacking payloads received over public LoRa airwaves."""
    cleaned = name.strip().replace("\\", "/")
    if not cleaned or "/" in cleaned or cleaned in (".", "..") or not SAFE_FILENAME_RE.fullmatch(cleaned):
        raise ValueError(f"Unsafe filename in mesh bundle: {name!r}")
    return cleaned


class MeshBeamUnpacker:
    """Feeds LoRa Fountain frames, validates SHA-256 integrity, and unpacks bundles safely."""

    def __init__(self, out_dir: pathlib.Path | str) -> None:
        self.out_dir = pathlib.Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.receiver = FountainReceiver()
        self.completed: List[Dict[str, Any]] = []

    def feed_frame(self, frame: bytes) -> Optional[Dict[str, Any]]:
        """Feed one raw Meshtastic binary frame; returns unpack receipt once bit-exact decode completes."""
        decoded = self.receiver.feed(frame)
        if not decoded:
            return None
        receipt = self._materialize(decoded)
        self.completed.append(receipt)
        return receipt

    def _materialize(self, decoded: Dict[str, Any]) -> Dict[str, Any]:
        payload: bytes = decoded["payload"]
        sha256_hex: str = decoded["sha256"]
        msg_id: int = decoded["msg_id"]

        # Detect verified `deus.mesh.solution_pack.v1` JSON solution bundle
        bundle: Optional[Dict[str, Any]] = None
        if payload.startswith(b"{"):
            try:
                parsed = json.loads(payload.decode("utf-8"))
                if isinstance(parsed, dict) and parsed.get("schema") == "deus.mesh.solution_pack.v1":
                    bundle = parsed
            except (UnicodeDecodeError, json.JSONDecodeError):
                bundle = None

        if bundle is not None:
            pack_name = _safe_rel_name(str(bundle.get("pack") or f"pack-{msg_id}"))
            files_map = bundle.get("files") or {}
            expected_hashes = bundle.get("file_sha256") or {}
            if not isinstance(files_map, dict) or not files_map:
                raise ValueError("Empty or malformed files map in solution pack")

            # Verify EVERY file's SHA-256 in memory BEFORE writing anything to disk
            verified_entries: Dict[str, Tuple[bytes, str]] = {}
            for raw_fname, content in files_map.items():
                fname = _safe_rel_name(str(raw_fname))
                raw_bytes = str(content).encode("utf-8")
                actual_sha = hashlib.sha256(raw_bytes).hexdigest()
                exp_sha = str(expected_hashes.get(raw_fname) or expected_hashes.get(fname) or "")
                if not exp_sha or actual_sha != exp_sha:
                    raise ValueError(f"Per-file SHA-256 mismatch for {fname}: expected {exp_sha}, got {actual_sha}")
                verified_entries[fname] = (raw_bytes, actual_sha)

            target_dir = self.out_dir / pack_name
            target_dir.mkdir(parents=True, exist_ok=True)
            written_files: Dict[str, str] = {}
            for fname, (raw_bytes, actual_sha) in verified_entries.items():
                (target_dir / fname).write_bytes(raw_bytes)
                written_files[fname] = actual_sha

            receipt = {
                "kind": "solution_pack",
                "schema": bundle["schema"],
                "pack": pack_name,
                "title": bundle.get("title", ""),
                "msg_id": msg_id,
                "payload_sha256": sha256_hex,
                "frames_used": decoded["frames_used"],
                "k_blocks": decoded["k_blocks"],
                "file_count": len(written_files),
                "file_sha256": written_files,
                "output_dir": str(target_dir),
                "received_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "verified": True,
            }
            (target_dir / "MANIFEST_VERIFIED.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
            return receipt

        # Single-file artifact (standalone precompiled Codon `.py`, HTML OS, JSON, or raw bytes)
        ext = ".bin"
        name_hint = f"mesh-artifact-{msg_id}-{sha256_hex[:8]}"
        head = payload[:300]
        if b"CODON_META" in payload or b"def codon_" in head or b"#!/usr/bin/env python3" in head:
            ext = ".py"
            m = re.search(rb"def (codon_\d+_[a-z]{2}_[a-z0-9_]+)\(", payload)
            if m:
                name_hint = m.group(1).decode("ascii")
        elif b"<!DOCTYPE html" in head or b"<html" in head.lower():
            ext = ".html"
        elif head.lstrip().startswith((b"{", b"[")):
            ext = ".json"

        filename = _safe_rel_name(f"{name_hint}{ext}")
        out_path = self.out_dir / filename
        out_path.write_bytes(payload)
        receipt = {
            "kind": "single_artifact",
            "filename": filename,
            "output_path": str(out_path),
            "msg_id": msg_id,
            "bytes": len(payload),
            "payload_sha256": sha256_hex,
            "frames_used": decoded["frames_used"],
            "k_blocks": decoded["k_blocks"],
            "received_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "verified": True,
        }
        (self.out_dir / f"{filename}.verified.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        return receipt


def verify_unpacked_directory(pack_dir: pathlib.Path | str) -> Tuple[bool, str]:
    """Re-verify every file in an unpacked solution pack directory against MANIFEST_VERIFIED.json."""
    target = pathlib.Path(pack_dir)
    manifest_path = target / "MANIFEST_VERIFIED.json"
    if not manifest_path.exists():
        return False, f"Missing MANIFEST_VERIFIED.json in {target}"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    file_hashes = manifest.get("file_sha256") or {}
    if not file_hashes:
        return False, "Manifest contains no file hashes"
    for fname, expected_sha in file_hashes.items():
        fpath = target / _safe_rel_name(fname)
        if not fpath.exists():
            return False, f"Missing file: {fname}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            return False, f"SHA-256 tamper detected on {fname}: expected {expected_sha[:12]}, got {actual_sha[:12]}"
    return True, f"VERIFIED {len(file_hashes)} files in {target.name} (pack sha:{str(manifest.get('payload_sha256', ''))[:12]})"


def run_hardware_receiver(out_dir: pathlib.Path, serial_dev: Optional[str] = None, tcp_host: Optional[str] = None) -> None:
    """Listen on a live physical Meshtastic node (portnum 256 PRIVATE_APP) and auto-unpack packs."""
    from pubsub import pub  # type: ignore
    import meshtastic.serial_interface  # type: ignore
    import meshtastic.tcp_interface  # type: ignore

    unpacker = MeshBeamUnpacker(out_dir)
    iface = (
        meshtastic.tcp_interface.TCPInterface(hostname=tcp_host)
        if tcp_host
        else meshtastic.serial_interface.SerialInterface(devPath=serial_dev)
    )

    def on_receive(packet, interface):  # noqa: ARG001
        decoded = packet.get("decoded") or {}
        port = decoded.get("portnum")
        if port not in ("PRIVATE_APP", 256):
            return
        raw = decoded.get("payload")
        if not isinstance(raw, (bytes, bytearray)):
            return
        try:
            receipt = unpacker.feed_frame(bytes(raw))
            if receipt:
                print(json.dumps(receipt, sort_keys=True), flush=True)
        except Exception as exc:
            print(f"[MESH_RECEIVER_ERR] {exc}", file=sys.stderr, flush=True)

    pub.subscribe(on_receive, "meshtastic.receive")
    print(f"Deus Meshtastic Peer Receiver ACTIVE -> {out_dir} ({tcp_host or serial_dev or 'auto-usb'})", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        iface.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deus Intus Meshtastic Fountain Peer Receiver & Unpacker")
    parser.add_argument("--out", default="./received-mesh-packs", help="Output directory for verified packs/artifacts")
    parser.add_argument("--hardware", action="store_true", help="Listen on a physical Meshtastic radio (port 256)")
    parser.add_argument("--serial", default=None, help="Optional USB serial device path (auto-detected if omitted)")
    parser.add_argument("--tcp", default=None, help="Optional Meshtastic TCP host")
    parser.add_argument("--from-hex-stdin", action="store_true", help="Read hex-encoded LoRa frames from stdin")
    parser.add_argument("--verify-dir", default=None, help="Verify an unpacked pack directory against its manifest")
    args = parser.parse_args(argv)

    if args.verify_dir:
        ok, msg = verify_unpacked_directory(args.verify_dir)
        print(msg)
        return 0 if ok else 1

    if args.from_hex_stdin:
        unpacker = MeshBeamUnpacker(args.out)
        for line in sys.stdin:
            h = line.strip()
            if not h:
                continue
            receipt = unpacker.feed_frame(bytes.fromhex(h))
            if receipt:
                print(json.dumps(receipt, sort_keys=True), flush=True)
        return 0 if unpacker.completed else 1

    if args.hardware:
        run_hardware_receiver(pathlib.Path(args.out), serial_dev=args.serial, tcp_host=args.tcp)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
