#!/usr/bin/env python3
"""Self-contained CI tests (no estate files, no live gateway).

Exercises the portable core:
  1. Fountain LoRa codec round-trip under 25% simulated packet loss & out-of-order hops
  2. Strict Meshtastic 233B binary / 200B text MTU compliance
  3. HMAC command signing & verification
  4. Offline Deus Pay DPAY voucher HMAC signing, verification, and tamper rejection
  5. Direct PayPal.me "Buy Me a Drink" shortlink builder
  6. Peer Receiver (`mesh_receiver.py`) verified solution-pack unpacking + tamper detection
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import random
import tempfile
import unittest

from lora_codec import (
    FountainReceiver,
    MAX_BINARY_FRAME,
    MAX_TEXT_MSG,
    encode_fountain_frames,
    pack_compact_text,
)
from mesh_pay_codons import (
    build_paypal_drink_link,
    sign_mesh_voucher,
    verify_mesh_voucher,
)
from mesh_receiver import MeshBeamUnpacker, verify_unpacked_directory
from meshtastic_agent_bridge import DeusMeshtasticAgent, sign_command, verify_signed_command


class TestPortableCore(unittest.TestCase):
    def test_fountain_bit_exact_under_loss(self) -> None:
        payload = os.urandom(6000)  # worst case: incompressible
        enc = encode_fountain_frames(payload, msg_id=7, overhead_ratio=2.0)
        self.assertTrue(
            all(len(f) <= MAX_BINARY_FRAME for f in enc["frames"]),
            "a frame exceeded the 233-byte Meshtastic MTU",
        )
        rng = random.Random(11)
        air = []
        for f in enc["frames"]:
            if rng.random() < 0.25:      # 25% random packet loss
                continue
            air.append(f)
            if rng.random() < 0.08:      # 8% duplication
                air.append(f)
        rng.shuffle(air)                 # out-of-order multi-hop
        rx = FountainReceiver()
        out = None
        for pkt in air:
            r = rx.feed(pkt)
            if r:
                out = r
                break
        self.assertIsNotNone(out, "fountain decode failed under 25% loss")
        self.assertTrue(out.get("verified"))
        self.assertEqual(out["payload"], payload)
        self.assertEqual(out["sha256"], hashlib.sha256(payload).hexdigest())

    def test_text_mtu(self) -> None:
        self.assertLessEqual(len(pack_compact_text("x" * 500)), MAX_TEXT_MSG)

    def test_hmac_sign_and_verify(self) -> None:
        secret = b"ci-test-key-sixteen-plus-bytes"
        signed = sign_command(secret, "!node1", "@deus status")
        ok, body = verify_signed_command(secret, "!node1", signed)
        self.assertTrue(ok)
        self.assertEqual(body, "@deus status")
        bad, _ = verify_signed_command(secret, "!node1", "#deadbeef @deus status")
        self.assertFalse(bad)

    def test_offline_mesh_voucher_and_paypal_drink_link(self) -> None:
        secret = b"ci-test-key-sixteen-plus-bytes"
        raw = "DPAY|MSH-261216-ABC123|250.00GBP|base|0xDe050000..001720"
        signed = sign_mesh_voucher(secret, raw)
        self.assertLessEqual(len(signed.encode("utf-8")), MAX_TEXT_MSG)
        ok, info = verify_mesh_voucher(secret, signed)
        self.assertTrue(ok)
        self.assertEqual(info["reference"], "MSH-261216-ABC123")

        tampered = signed.replace("250.00GBP", "1.00GBP")
        ok_bad, _ = verify_mesh_voucher(secret, tampered)
        self.assertFalse(ok_bad)

        self.assertEqual(build_paypal_drink_link("deusintus", "5"), "https://paypal.me/deusintus/5.00GBP")
        self.assertIsNone(build_paypal_drink_link("bad handle;rm -rf /"))

        # Verify standalone agent handles voucher verify & drink commands cleanly and blocks pipe injection
        agent = DeusMeshtasticAgent(hmac_secret=secret, paypal_handle="deusintus")
        v_pkt = sign_command(secret, "!node1", f"@deus pay verify {signed}").encode("utf-8")
        v_res = agent.handle_text_packet("!node1", v_pkt)
        self.assertTrue(v_res["ok"])
        self.assertIn("VOUCHER OK", v_res["text_reply"].decode("utf-8"))

        d_pkt = sign_command(secret, "!node1", "@deus pay drink 5").encode("utf-8")
        d_res = agent.handle_text_packet("!node1", d_pkt)
        self.assertTrue(d_res["ok"])
        self.assertIn("https://paypal.me/deusintus/5.00GBP", d_res["text_reply"].decode("utf-8"))

        inj_pkt = sign_command(secret, "!node1", "@deus pay drink 5|id").encode("utf-8")
        inj_res = agent.handle_text_packet("!node1", inj_pkt)
        self.assertFalse(inj_res["ok"])
        self.assertEqual(inj_res["error"], "INVALID_CHARS")

    def test_peer_receiver_solution_pack_unpack_and_tamper_detection(self) -> None:
        code = "def hello():\n    return 'sovereign'\n"
        bundle = {
            "schema": "deus.mesh.solution_pack.v1",
            "pack": "ci-demo-pack",
            "title": "CI Portable Demo Pack",
            "file_sha256": {"demo.py": hashlib.sha256(code.encode("utf-8")).hexdigest()},
            "files": {"demo.py": code},
        }
        payload = json.dumps(bundle, sort_keys=True).encode("utf-8")
        enc = encode_fountain_frames(payload, msg_id=99, overhead_ratio=2.0)

        rng = random.Random(33)
        frames = [f for f in enc["frames"] if rng.random() >= 0.25]
        rng.shuffle(frames)

        with tempfile.TemporaryDirectory() as tmp:
            unpacker = MeshBeamUnpacker(tmp)
            receipt = None
            for pkt in frames:
                receipt = unpacker.feed_frame(pkt)
                if receipt:
                    break
            self.assertIsNotNone(receipt)
            self.assertEqual(receipt["kind"], "solution_pack")
            pack_dir = pathlib.Path(receipt["output_dir"])
            self.assertEqual((pack_dir / "demo.py").read_text(encoding="utf-8"), code)
            ok, _ = verify_unpacked_directory(pack_dir)
            self.assertTrue(ok)
            (pack_dir / "demo.py").write_text("# tampered", encoding="utf-8")
            ok_bad, _ = verify_unpacked_directory(pack_dir)
            self.assertFalse(ok_bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
