import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from BLE_plus_serial import AsyncScannerApp


class BleNotificationTests(unittest.TestCase):
    def test_non_hf_messages_are_logged_once(self):
        for message in ("HW:123", "UNKNOWN:123"):
            with self.subTest(message=message):
                app = SimpleNamespace(
                    is_running=True,
                    log_to_ui=Mock(),
                    HWID_lbl=Mock(),
                )
                with patch("BLE_plus_serial.logging.info") as log:
                    AsyncScannerApp.on_ble_notification(app, None, bytearray(message, "utf-8"))
                app.log_to_ui.assert_called_once_with(f"[RX_BLE]: {message}")
                log.assert_called_once_with(f"[RX-BLE]:non-HF data: {message}")

    def test_hf_updates_without_logging(self):
        app = SimpleNamespace(
            is_running=True, log_to_ui=Mock(), HF_lbl=Mock(), delta_lbl=Mock(), SFVal=5.0
        )
        with patch("BLE_plus_serial.logging.info") as log:
            AsyncScannerApp.on_ble_notification(app, None, bytearray(b"HF:2.5"))
        app.HF_lbl.config.assert_called_once_with(text="HF:2.5")
        app.delta_lbl.config.assert_called_once_with(text="Delta:2.50")
        app.log_to_ui.assert_not_called()
        log.assert_not_called()
