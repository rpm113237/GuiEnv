import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from BLE_plus_serial import AsyncScannerApp


class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_cancels_tasks_before_destroying_widgets(self):
        app = SimpleNamespace(
            is_running=True,
            stop_motor=Mock(),
            withdraw=Mock(),
            destroy=Mock(),
            ble_connection_handshake_start=None,
            ser_writer=None,
        )
        app.on_nus_disconnect = lambda client: AsyncScannerApp.on_nus_disconnect(app, client)
        app.close_app = lambda: AsyncScannerApp.close_app(app)

        async def pending():
            await asyncio.Event().wait()

        app.auto_task = asyncio.create_task(pending())
        app.serial_read_task = asyncio.create_task(pending())
        app.serial_supervisor_loop = pending
        app.ble_supervisor_loop = pending

        async def disconnect():
            app.destroy.assert_not_called()
            app.on_nus_disconnect(app.ble_client)

        app.ble_client = SimpleNamespace(is_connected=True, disconnect=disconnect)

        async def gui():
            app.close_app()

        app.gui_updater_loop = gui
        await AsyncScannerApp.main_lifecycle(app)

        self.assertTrue(app.auto_task.cancelled())
        self.assertTrue(app.serial_read_task.cancelled())
        app.withdraw.assert_called_once()
        app.destroy.assert_called_once()
        app.stop_motor.assert_called()

    async def test_disconnect_timeout_is_reported_and_window_destroyed(self):
        app = SimpleNamespace(
            is_running=True,
            stop_motor=Mock(),
            destroy=Mock(),
            auto_task=None,
            serial_read_task=None,
            ser_writer=None,
            ble_client=SimpleNamespace(
                is_connected=True, disconnect=AsyncMock(side_effect=TimeoutError())
            ),
            gui_updater_loop=AsyncMock(),
            serial_supervisor_loop=AsyncMock(),
            ble_supervisor_loop=AsyncMock(),
        )
        with self.assertLogs(level="WARNING") as logs:
            await AsyncScannerApp.main_lifecycle(app)
        self.assertTrue(any("disconnect" in message.lower() for message in logs.output))
        app.destroy.assert_called_once()
