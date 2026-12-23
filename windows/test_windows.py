import ast
from pathlib import Path
import queue
import socket
import struct
import unittest
from unittest.mock import Mock, patch

from airpods_meta import AirPodsSession, BATTERY, CONTROL, SERVICE as APPLE_SERVICE, notification
from audio_win import AudioController, classify_profile, endpoint_matches_device
from devices_win import (
    DEVPROP_TYPE_BYTE,
    DEVPROP_TYPE_UINT32,
    extract_battery_from_devprop,
    format_bt_addr,
    is_headphone,
    match_instance_mac,
    parse_bt_addr,
    pick_driver,
)
from listening import BASIC_MODES
from oneplus_win import DiscoveredSession, HEADER, Link, PROFILES, SERVICE as HEYMELODY_SERVICE, Session, host_records

ROOT = Path(__file__).resolve().parent


class WindowsBudDeskTests(unittest.TestCase):
    def test_bluetooth_address_round_trip(self):
        addr = "AB:CD:EF:12:34:56"
        raw = parse_bt_addr(addr)
        self.assertEqual(format_bt_addr(raw), addr)
        self.assertEqual(parse_bt_addr("abcdef123456"), raw)
        with self.assertRaises(ValueError):
            parse_bt_addr("bad")

    def test_headphone_detection_and_driver_selection(self):
        self.assertTrue(is_headphone(0x240404, ()))
        self.assertTrue(is_headphone(0x240418, ()))
        self.assertTrue(is_headphone(0, ("0000110b-0000-1000-8000-00805f9b34fb",)))
        self.assertTrue(is_headphone(0, (), "OnePlus Nord Buds 3"))
        self.assertFalse(is_headphone(0x002580, (), "Logitech Mouse"))
        self.assertEqual(pick_driver((APPLE_SERVICE.upper(),)), "apple")
        self.assertEqual(pick_driver((HEYMELODY_SERVICE,)), "heymelody")
        self.assertIsNone(pick_driver(("0000110b-0000-1000-8000-00805f9b34fb",)))

    def test_cross_brand_audio_evidence_and_name_fallback(self):
        self.assertTrue(is_headphone(0, (), "XY-123", "11:22:33:44:55:66",
                                     [("Wireless audio", r"BTHENUM\DEV_112233445566")]))
        self.assertTrue(is_headphone(0, (), "XM5", "", [("Headphones (XM5)", "")]))
        self.assertFalse(is_headphone(0x2580, (), "Mouse", "", [("Headphones (XM5)", "")]))
        for name in ("OnePlus Nord Buds 3 Pro", "OPPO Enco X", "realme Buds Air 5"):
            self.assertEqual(pick_driver((), name), "heymelody")
        self.assertIsNone(pick_driver((), "OnePlus 12"))
        self.assertEqual(pick_driver((APPLE_SERVICE,), "Nord Buds"), "apple")

    def test_generic_device_without_vendor_service_uses_no_control_socket(self):
        session = DiscoveredSession("01:02:03:04:05:06", lambda *_: None)
        with patch("oneplus_win.control_channel", return_value=None) as lookup, patch("socket.socket") as connect:
            session.run()
            lookup.assert_called_once_with(session.address, None)
            connect.assert_not_called()

    def test_nord_pro_uses_device_reported_level_for_noise_control(self):
        session = Session("01:02:03:04:05:06", lambda *_: None)
        session.stopped.set()  # End after the first device refresh.
        link = Mock()
        replies = {0x0103: bytes.fromhex("00 14 44 06"), 0x010C: bytes.fromhex("00 01 01 10"),
                   0x0106: bytes.fromhex("00 01 01 50"), 0x010D: bytes.fromhex("00 02 06 00 11 00"), 0x0112: b"\0\0"}
        link.request.side_effect = lambda cmd, *args: replies[cmd]
        with patch("oneplus_win.control_channel", return_value=12), patch("socket.socket"), patch("oneplus_win.Link", return_value=link):
            session.run()
        self.assertTrue(session.state["ready"])
        self.assertEqual(session.state["mode"], "anc")
        self.assertEqual(session.decode_mode(bytes.fromhex("01 01 00 01")), "transparency")
        self.assertEqual(session.state["parts"], {"Left": 80})

    def test_devprop_battery_decoding(self):
        self.assertEqual(extract_battery_from_devprop(DEVPROP_TYPE_BYTE, bytes([78])), 78)
        self.assertEqual(extract_battery_from_devprop(DEVPROP_TYPE_BYTE, bytes([150])), None)
        self.assertEqual(
            extract_battery_from_devprop(DEVPROP_TYPE_UINT32, struct.pack("<I", 42)),
            42,
        )
        self.assertIsNone(extract_battery_from_devprop(DEVPROP_TYPE_UINT32, bytes([1])))

    def test_pnp_instance_mac_matching(self):
        targets = {"ABCDEF123456"}
        self.assertEqual(
            match_instance_mac(
                r"BTHENUM\{0000111e-0000-1000-8000-00805f9b34fb}_LOCALMFG&0002\7&1234&0&ABCDEF123456_C00000000",
                targets,
            ),
            "ABCDEF123456",
        )
        self.assertEqual(
            match_instance_mac(r"BTHLE\DEV_ABCDEF123456\7&1111&0&0001", targets),
            "ABCDEF123456",
        )
        self.assertIsNone(match_instance_mac(r"PCI\VEN_8086&DEV_ABCDEF123456", targets))

    def test_audio_endpoint_matching_and_profiles(self):
        self.assertEqual(
            classify_profile("Headphones (OnePlus Nord Buds 3)"),
            ("Stereo (Headphones)", False),
        )
        self.assertEqual(
            classify_profile("Headset (OnePlus Nord Buds 3 Hands-Free)"),
            ("Hands-Free (Headset)", True),
        )
        self.assertTrue(
            endpoint_matches_device(
                "Headphones (My Buds)",
                r"BTHENUM\DEV_ABCDEF123456",
                "Different Alias",
                "AB:CD:EF:12:34:56",
            )
        )
        self.assertTrue(
            endpoint_matches_device(
                "Headset (Nord Buds 3 Hands-Free)",
                "",
                "Nord Buds 3",
                "11:22:33:44:55:66",
            )
        )
        self.assertFalse(
            endpoint_matches_device(
                "Speakers (Realtek Audio)",
                "",
                "Nord Buds 3",
                "11:22:33:44:55:66",
            )
        )

    def test_airpods_metadata_and_windows_notice(self):
        payload = bytes.fromhex("03 04 01 00 02 01 02 01 47 01 01 08 01 00 04 01")
        self.assertEqual(notification(BATTERY + payload), {"parts": {"Left": 0, "Right": 71}})
        self.assertEqual(notification(CONTROL + bytes((2, 0, 0, 0))), {"mode": "anc"})

        updates = []
        session = AirPodsSession("12:34:56:78:9A:BC", lambda _s, st: updates.append(st))
        with patch("airpods_meta.os.name", "posix"):
            session.run()
        self.assertTrue(updates)
        self.assertFalse(updates[-1]["ready"])
        self.assertFalse(updates[-1]["failed"])
        self.assertIn("L2CAP", updates[-1]["note"])

    def test_heymelody_modes_and_hosts(self):
        session = Session("12:34:56:78:9A:BC", lambda *_: None)
        session.wire_modes = dict(zip(BASIC_MODES, PROFILES["065014"][0]))
        self.assertEqual(session.decode_mode(bytes((1, 1, 1))), "anc")
        self.assertEqual(session.decode_mode(bytes((1, 1, 4))), "transparency")
        self.assertEqual(session.decode_mode(bytes((1, 1, 2))), "off")

        name = b"Laptop"
        raw = bytes([1]) + bytes.fromhex("112233445566") + bytes([3 + len(name), 2, 1, len(name)]) + name
        records = host_records(raw)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].name, "Laptop")
        self.assertTrue(records[0].connected)
        self.assertTrue(records[0].local)

    def test_heymelody_link_request_and_push(self):
        client, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        pushes = []
        with client, peer:
            link = Link(client, pushes.append)
            # Send a push frame followed by the command reply before calling request().
            push_body = b"\x01\x02\x01\x50\x02\x46"
            push_frame = b"\x00\x00" + HEADER.pack(0x0204, 0, len(push_body)) + push_body
            reply_body = b"\x00\x01\x01\x01"
            reply_frame = b"\x00\x00" + HEADER.pack(0x810C, 1, len(reply_body)) + reply_body
            peer.sendall(bytes((0xAA, len(push_frame))) + push_frame)
            peer.sendall(bytes((0xAA, len(reply_frame))) + reply_frame)
            result = link.request(0x010C, b"\x01\x01")
            self.assertEqual(result, reply_body)
            self.assertEqual(pushes, [push_body])

    def test_heymelody_session_handles_missing_af_bluetooth(self):
        states = queue.Queue()
        session = Session("12:34:56:78:9A:BC", lambda _s, st: states.put(st))
        with patch.object(socket, "AF_BLUETOOTH", None, create=True), \
             patch("oneplus_win.hasattr", side_effect=lambda obj, name: False if name == "AF_BLUETOOTH" else hasattr(obj, name)):
            session.run()
        final = states.get(timeout=2)
        self.assertTrue(final["failed"])
        self.assertIn("RFCOMM", final["note"])

    def test_audio_snapshot_enumerates_once_per_refresh(self):
        dev = Mock()
        dev.id = "{0.0.0.00000000}.{1111}"
        dev.FriendlyName = "Headphones (Nord Buds 3)"
        dev.state.name = "Active"
        dev.properties = {"{78C34FC8-104A-4ACA-9EA4-524D52996E57} 256": r"BTHENUM\DEV_112233445566"}

        speakers = Mock()
        speakers.id = dev.id

        audio = AudioController()
        audio._available = True
        audio._utilities = Mock()
        audio._utilities.GetAllDevices.return_value = [dev]
        audio._utilities.GetSpeakers.return_value = speakers

        with audio.snapshot():
            self.assertEqual(audio.render_endpoints(), [(dev.FriendlyName, r"BTHENUM\DEV_112233445566")])
            self.assertEqual(audio.default_endpoint_id(), dev.id)
            self.assertEqual(len(audio.endpoints_for_device("Nord Buds 3", "11:22:33:44:55:66")), 1)
            self.assertEqual(len(audio.endpoints_for_device("Other Buds", "AA:BB:CC:DD:EE:FF")), 0)
            self.assertEqual(audio.default_endpoint_id(), dev.id)
            with audio.snapshot():
                audio.render_endpoints()

        self.assertEqual(audio._utilities.GetAllDevices.call_count, 1)
        self.assertEqual(audio._utilities.GetSpeakers.call_count, 1)

        # Outside snapshot(), calls re-query live state instead of returning stale data.
        audio.render_endpoints()
        audio.default_endpoint_id()
        self.assertEqual(audio._utilities.GetAllDevices.call_count, 2)
        self.assertEqual(audio._utilities.GetSpeakers.call_count, 2)

    def test_installer_uninstall_removes_shortcuts(self):
        script = (ROOT / "installer.nsi").read_text(encoding="utf-8")
        uninstall_section = script.split('Section "Uninstall"', 1)[1]
        cleanup = uninstall_section.split("cleanup_done:", 1)[1]
        for expected in (
            'Delete "$DESKTOP\\${APP_NAME}.lnk"',
            'Delete "$SMPROGRAMS\\${APP_NAME}\\${APP_NAME}.lnk"',
            'Delete "$SMPROGRAMS\\${APP_NAME}\\Uninstall ${APP_NAME}.lnk"',
            'RMDir "$SMPROGRAMS\\${APP_NAME}"',
            'DeleteRegKey HKCU "${REG_KEY}"',
        ):
            self.assertIn(expected, cleanup)

    def test_all_python_files_parse_cleanly(self):
        for py_file in sorted(ROOT.glob("*.py")):
            ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))


if __name__ == "__main__":
    unittest.main()
