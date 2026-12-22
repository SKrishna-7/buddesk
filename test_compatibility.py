import queue
import socket
import unittest
from unittest.mock import patch

from airpods import AirPodsSession, BATTERY, CONTROL, HELLO, SUBSCRIBE, notification
from devices import audio_sink_matches, is_headphone
from listening import BASIC_MODES
from oneplus import PROFILES, Session


class HeadphoneCompatibility(unittest.TestCase):
    def test_standard_device_discovery(self):
        for device_class, appearance in ((0x240404, 0), (0x240418, 0), (0, 0x0941)):
            self.assertTrue(is_headphone("", device_class, appearance, set()))
        self.assertFalse(is_headphone("input-mouse", 0x2580, 0x03c2, set()))

    def test_only_selected_bluetooth_sink_matches(self):
        address = "AB:CD:EF:12:34:56"
        for prefix in ("bluez_sink", "bluez_output"):
            self.assertTrue(audio_sink_matches(f"{prefix}.AB_CD_EF_12_34_56.a2dp_sink", address))
            self.assertFalse(audio_sink_matches(f"{prefix}.AB_CD_EF_12_34_57", address))
        self.assertFalse(audio_sink_matches("alsa_output.internal", address))

    def test_heymelody_mode_ids_are_model_specific(self):
        for product, expected in (("065014", "anc"), ("062412", "off")):
            session = Session("", lambda *_: None)
            session.wire_modes = dict(zip(BASIC_MODES, PROFILES[product][0]))
            self.assertEqual(session.decode_mode(bytes((1, 1, 1))), expected)

    def test_airpods_battery_filters_absent_components(self):
        payload = bytes.fromhex("03 04 01 00 02 01 02 01 47 01 01 08 01 00 04 01")
        self.assertEqual(notification(BATTERY + payload), {"parts": {"Left": 0, "Right": 71}})
        self.assertEqual(notification(BATTERY + payload[:-1]), {})
        self.assertEqual(notification(CONTROL + bytes((99, 0, 0, 0))), {})

    def test_airpods_session_confirms_from_device_reports(self):
        client, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        states = queue.Queue()
        session = AirPodsSession("12:34:56:78:9A:BC", lambda _, s: states.put(s))

        # Exercise the actual session and packet boundaries with a local accessory peer.
        class LocalChannel:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                client.close()

            def connect(self, destination):
                if destination != (session.address, 0x1001):
                    raise AssertionError(destination)

            def __getattr__(self, name):
                return getattr(client, name)

        with peer, patch("airpods.socket.socket", return_value=LocalChannel()):
            peer.settimeout(3)
            session.start()
            try:
                self.assertEqual(peer.recv(128), HELLO)
                self.assertEqual(peer.recv(128), SUBSCRIBE)
                peer.sendall(BATTERY + bytes.fromhex("01 04 01 46 02 01"))
                self.assertEqual(states.get(timeout=2)["modes"], ())
                peer.sendall(CONTROL + bytes((2, 0, 0, 0)))
                self.assertEqual(states.get(timeout=2)["mode"], "anc")
                session.commands.put(("mode", "transparency"))
                request = peer.recv(128)
                self.assertEqual(request, CONTROL + bytes((3, 0, 0, 0)))
                self.assertEqual(session.state["completed"], 0)
                peer.sendall(request)
                self.assertEqual(states.get(timeout=2)["mode"], "transparency")
                self.assertEqual(states.get(timeout=2)["completed"], 1)
            finally:
                session.stopped.set()
                session.join(3)


if __name__ == "__main__":
    unittest.main()
