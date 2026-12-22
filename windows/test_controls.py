import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from airpods_meta import bridge_state
import galaxy
import soundcore
from bud_tools import Journal, gestures
from oneplus_win import Session


class DeviceControls(unittest.TestCase):
    def test_alerts_rearm_and_survive_restarts(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Journal()
            journal.root = Path(directory)
            device = SimpleNamespace(address="A", connected=True, charge=19)
            self.assertTrue(journal.record(device, {}))
            journal = Journal()
            journal.root = Path(directory)
            self.assertFalse(journal.record(device, {}))
            device.charge = 28
            journal.record(device, {})
            device.charge = 20
            self.assertTrue(journal.record(device, {}))
            self.assertEqual(len(journal.rows), 3)
            journal.select("B")
            self.assertEqual(journal.rows, [])

    def test_galaxy_stream_and_invalid_checksum(self):
        status = bytes([2, 0, 70, 61, 0, 0, 0x12, 43, 1, 2, 0, 0, 1])
        packet = galaxy.frame(0x61, status)
        buf = bytearray(packet[:8])
        self.assertFalse(list(galaxy.packets(buf)))
        corrupt = bytearray(packet)
        corrupt[6] ^= 1
        buf.extend(packet[8:] + corrupt)
        self.assertEqual(list(galaxy.packets(buf)), [(0x61, status)])
        fields = galaxy.decode(0x61, status)
        self.assertEqual(fields["parts"], {"Left": 70, "Right": 61, "Case": 43})
        self.assertEqual(fields["mode"], "anc")
        self.assertEqual(fields["eq"], 2)

    def test_soundcore_requires_matching_model(self):
        packet = bytearray(131)
        self.assertFalse(soundcore.decode(packet))
        packet[16:20] = b"3936"
        packet[2:4] = bytes((3, 5))
        packet[124] = 8
        packet[117] = 1
        state = soundcore.decode(packet)
        self.assertEqual(state["parts"], {"Left": 60, "Right": 100, "Case": 80})
        self.assertEqual(state["mode"], "transparency")

    def test_hey_gesture_preserves_other_entries(self):
        original = bytes.fromhex("00 02 01 01 02 01 02 01 02 06")
        changed = bytes.fromhex("00 02 01 01 02 06 02 01 02 06")
        session = Session("", lambda *_: None)
        session.switch_ids = {}
        session.update(**gestures(original))
        link = Mock()
        link.request.side_effect = [original, b"\0", changed]
        session.apply(link, "tap_1_2", 6)
        link.request.assert_any_call(0x0401, changed[1:])
        self.assertEqual(session.state["tap_1_2"], 6)
        self.assertEqual(session.state["completed"], 1)

    def test_bridge_matches_only_the_selected_live_device(self):
        event = dict(event="state", connected=True, dev_name="Studio Pods", anc=2,
                     battery={"left": 0, "right": 101}, allow_off=True)
        self.assertFalse(bridge_state(event, "Other Pods")["ready"])
        self.assertFalse(bridge_state(dict(event, link_stale=True), "Studio Pods")["ready"])
        self.assertEqual(bridge_state(event, "Studio Pods")["parts"], {"Left": 0})
        self.assertEqual(bridge_state(event, "Studio Pods")["mode"], "anc")

    def test_fit_result_is_reported_per_ear_and_test_stops(self):
        session = Session("", lambda *_: None)
        session.update(fit=False)
        link = Mock()
        link.request.return_value = bytes([0])
        link.packet.side_effect = lambda _: session.push(bytes([4, 1, 1, 2, 6]))
        session.apply(link, "fit", True)
        self.assertIn("Left · good seal", session.state["fit_result"])
        self.assertIn("Right · poor seal", session.state["fit_result"])
        link.request.assert_called_with(0x0405, bytes([0]))

    def test_eq_requires_readback(self):
        session = Session("", lambda *_: None)
        link = Mock()
        link.request.side_effect = [bytes.fromhex("00 00 04"), b"\0\3", b"\0", b"\0\3"]
        session.discover(link, "064414")
        session.apply(link, "eq", 4)
        self.assertEqual(session.state["eq"], 3)
        self.assertIn("confirm", session.state["note"])
