#!/usr/bin/env python3
"""Self-contained CI tests (no estate files, no live gateway).

Exercises the portable core: the Fountain LoRa codec round-trip under simulated
packet loss, Meshtastic MTU compliance, and HMAC command signing/verification.
The full empirical proof (test_meshtastic_suite.py) runs on the Studio against
live estate artifacts and the local model gateway (:8010).
"""
from __future__ import annotations
import hashlib
import os
import random
import unittest

from lora_codec import (
    encode_fountain_frames,
    FountainReceiver,
    pack_compact_text,
    MAX_BINARY_FRAME,
    MAX_TEXT_MSG,
)
from meshtastic_agent_bridge import sign_command, verify_signed_command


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
