import unittest
from unittest.mock import Mock
from airpods_meta import AirPodsSession, CONTROL, HELLO, SUBSCRIBE
from aap_device import AapDevice


class DirectDriverTests(unittest.TestCase):
    def test_hardware_confirmation(self):
        device = Mock()
        session = AirPodsSession("11:22:33:44:55:66", lambda *_: None)
        session.stopped.wait = lambda _: False
        transparent = CONTROL + bytes((3, 0, 0, 0))
        cancelling = CONTROL + bytes((2, 0, 0, 0))
        session.commands.put(("mode", "anc"))
        reports = iter((transparent, cancelling))

        def receive():
            try:
                return next(reports)
            except StopIteration:
                session.stopped.set()
                return b""

        device.receive.side_effect = receive
        session.direct_session(device)
        device.connect.assert_called_once_with(session.address)
        payloads = [call.args[0] for call in device.send.call_args_list]
        self.assertEqual(payloads[0], HELLO)
        self.assertEqual(payloads[-2:], [SUBSCRIBE, cancelling])
        self.assertEqual(session.state["mode"], "anc")
        self.assertEqual(session.state["completed"], 1)

    def test_connect_targets_selected_address_and_psm(self):
        device = AapDevice()
        device.ioctl = Mock(side_effect=[bytes(32), bytes.fromhex("0100000000000000")])
        device.connect("11:22:33:44:55:66")
        device.ioctl.assert_called_with(0x80002000, bytes.fromhex("66554433221100000110"), 8)
        self.assertTrue(device.connected)

    def test_active_channel_is_preserved(self):
        device = AapDevice()
        device.ioctl = Mock(return_value=bytes([2, 0, 0, 0]))
        with self.assertRaises(OSError):
            device.connect("11:22:33:44:55:66")
        self.assertEqual(device.ioctl.call_count, 1)
