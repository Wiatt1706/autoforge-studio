import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from app.desktop_client import DesktopClient


class DesktopClientTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.exe = Path(temp.name, "runfold-runo.exe")
        self.exe.touch()
        self.client = DesktopClient(25541, self.exe)
        self.health = {"engine": "Runfold", "port": 25541, "runo_protocol": 1}
        env = patch.dict(os.environ, RUNFOLD_RUNO_LOCAL="0", AUTOFORGE_PORT="18765")
        browser = patch("app.desktop_client.webbrowser.open")
        spawn = patch("app.desktop_client.subprocess.Popen")
        for mock in (env, browser, spawn):
            self.addCleanup(mock.stop)
        env.start()
        self.browse = browser.start()
        self.spawn = spawn.start()

    def test_rejects_wrong_service_port_and_profile(self):
        for change in ({"engine": "Other"}, {"port": 18765}, {"runo_local": True}):
            self.client.open({**self.health, **change})
        self.client.open({})
        self.spawn.assert_not_called()
        self.browse.assert_not_called()

    def test_studio_and_older_server_use_workbench(self):
        self.client.open(self.health, studio=True)
        self.browse.assert_called_once_with("http://127.0.0.1:25541/")
        self.browse.reset_mock()
        self.client.open({**self.health, "runo_protocol": 0})
        self.browse.assert_called_once_with("http://127.0.0.1:25541/")
        self.spawn.assert_not_called()

    def test_runs_once_with_correct_port_and_stops_only_its_own_window(self):
        process = self.spawn.return_value
        process.wait.side_effect = subprocess.TimeoutExpired(str(self.exe), 22)
        process.poll.return_value = None
        self.client.open(self.health)
        self.client.open(self.health)
        self.spawn.assert_called_once()
        self.assertEqual(self.spawn.call_args.args[0], [str(self.exe)])
        self.assertEqual(self.spawn.call_args.kwargs["env"]["AUTOFORGE_PORT"], "25541")
        self.assertEqual(os.environ["AUTOFORGE_PORT"], "18765")
        with patch("app.desktop_client._request_close") as close:
            self.client.close()
            close.assert_called_once_with(process.pid)
        self.client.open(self.health)
        self.spawn.assert_called_once()
        self.browse.assert_not_called()

    def test_normal_close_or_already_running_never_opens_browser(self):
        self.spawn.return_value.wait.side_effect = [0, 6]
        self.client.open(self.health)
        self.client.open(self.health)
        self.assertEqual(self.spawn.call_count, 2)
        self.browse.assert_not_called()

    def test_startup_failure_and_missing_shell_use_browser_assistant(self):
        self.spawn.return_value.wait.return_value = 3
        self.spawn.return_value.returncode = 3
        self.client.open(self.health)
        self.spawn.side_effect = OSError("WebView unavailable")
        self.client.open(self.health)
        self.exe.unlink()
        self.client.open(self.health)
        self.assertEqual(self.spawn.call_count, 2)
        self.assertEqual([args[0][0] for args in self.browse.call_args_list],
                         ["http://127.0.0.1:25541/?runo=1"] * 3)

    @unittest.skipUnless(sys.platform == "win32", "Windows tray")
    def test_second_launch_uses_the_existing_tray_and_respects_silent_boot(self):
        with patch.dict(os.environ, AUTOFORGE_DATA_DIR=str(self.exe.parent)):
            import desktop_entry as entry
        with patch.object(entry, "user32") as api, patch.object(entry.httpx, "Client") as http:
            api.FindWindowW.return_value = 123
            for args, cmd in (([], entry.ID_OPEN_RUNO), (["--studio"], entry.ID_OPEN_STUDIO),
                              (["--no-browser"], None), (["--no-browser", "--studio"], None)):
                with self.subTest(argv=args), patch.object(sys, "argv", ["Runfold", *args]):
                    api.PostMessageW.reset_mock()
                    entry.main()
                    if cmd is None:
                        api.PostMessageW.assert_not_called()
                    else:
                        api.PostMessageW.assert_called_once_with(123, entry.WM_COMMAND, cmd, 0)
            http.assert_not_called()
            self.spawn.assert_not_called()
            self.browse.assert_not_called()
