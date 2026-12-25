# Test doubles attach fake attributes to real classes, which is the point of a
# double but not something a type checker can verify.
# pyright: reportAttributeAccessIssue=false
from types import SimpleNamespace

import pytest

from module.device.app_control import AppControl
from module.device.method.adb import Adb
from module.device.method.uiautomator_2 import Uiautomator2
from module.device.method.utils import app_current_from_dumpsys
from module.exception import RequestHumanTakeover

GAME = "com.bilibili.blhx.huawei"
HWID = "com.huawei.hwid"
LAUNCHER = "com.google.android.apps.nexuslauncher"

# Real Android 16 `dumpsys window windows` has no mCurrentFocus line at all.
WINDOW_WINDOWS_A16 = """WINDOW MANAGER WINDOWS (dumpsys window windows)
  mTopFocusedDisplayId=0
  mLastOrientationSource=WindowedMagnification:0:31@231108894
"""

WINDOW_DISPLAYS_FMT = """WINDOW MANAGER DISPLAY CONTENTS (dumpsys window displays)
  Display: mDisplayId=0 (organized)
  mCurrentFocus=Window{{d8debd7 u0 {pkg}/{act}}}
  mFocusedApp=ActivityRecord{{102921192 u0 {pkg}/{act} t416}}
"""

ACTIVITY_TOP_LAUNCHER = f"""ACTIVITY MANAGER ACTIVITIES (dumpsys activity top)
  ACTIVITY {LAUNCHER}/.NexusLauncherActivity 8f21c1a pid=1234
    Local Activity ...
"""


def make_shell(replies):
    calls = []

    def adb_shell(cmd, **kw):
        key = tuple(cmd)
        calls.append(key)
        return replies.get(key, "")

    adb_shell.calls = calls
    return adb_shell


@pytest.fixture(autouse=True)
def no_retry_sleep(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)


@pytest.mark.parametrize("method", ["adb", "u2", "app_control_maatouch", "app_control_adb"])
def test_app_current_android16_hwid_foreground_not_launcher(method):
    """2026-12-25: window windows lacks mCurrentFocus on Android 16; must read
    window displays instead of falling through to activity top (nexuslauncher)."""
    shell = make_shell({
        ("dumpsys", "window", "windows"): WINDOW_WINDOWS_A16,
        ("dumpsys", "window", "displays"): WINDOW_DISPLAYS_FMT.format(
            pkg=HWID, act="com.huawei.hms.game.ui.HMSKitStandardC2NETransparentActivity1"
        ),
        ("dumpsys", "activity", "activities"): (
            f"    topResumedActivity=ActivityRecord{{102921192 u0 {HWID}/.MainActivity t416}}\n"
        ),
        ("dumpsys", "activity", "top"): ACTIVITY_TOP_LAUNCHER,
    })

    if method == "adb":
        obj = Adb.__new__(Adb)
        obj.adb_shell = shell
        pkg = obj.app_current_adb()
    elif method == "u2":
        obj = Uiautomator2.__new__(Uiautomator2)
        obj.adb_shell = shell
        pkg = obj.app_current_uiautomator2()
    else:
        obj = AppControl.__new__(AppControl)
        obj.adb_shell = shell
        obj.is_wsa = False
        obj.config = SimpleNamespace(
            Emulator_ControlMethod="MaaTouch" if method == "app_control_maatouch" else "ADB"
        )
        pkg = obj.app_current()

    assert pkg == HWID
    assert ("dumpsys", "activity", "top") not in shell.calls


@pytest.mark.parametrize("method_name", ["app_current_adb", "app_current_uiautomator2"])
def test_app_current_game_foreground(method_name):
    shell = make_shell({
        ("dumpsys", "window", "windows"): WINDOW_WINDOWS_A16,
        ("dumpsys", "window", "displays"): WINDOW_DISPLAYS_FMT.format(
            pkg=GAME, act="com.manjuu.azurlane.MainActivity"
        ),
    })
    cls = Adb if method_name == "app_current_adb" else Uiautomator2
    obj = cls.__new__(cls)
    obj.adb_shell = shell
    assert getattr(obj, method_name)() == GAME


def test_app_current_window_windows_legacy_focus_still_works():
    shell = make_shell({
        ("dumpsys", "window", "displays"): "",
        ("dumpsys", "window", "windows"): (
            "  mCurrentFocus=Window{41b37570 u0 com.incall.apps.launcher/com.incall.apps.launcher.Launcher}\n"
        ),
    })
    assert app_current_from_dumpsys(shell) == "com.incall.apps.launcher"


@pytest.mark.parametrize("line_tpl", [
    "    topResumedActivity=ActivityRecord{{{hash} u0 {pkg}/.MainActivity t416}}",
    "    mResumedActivity: ActivityRecord{{{hash} u0 {pkg}/.MainActivity t14}}",
    "  ResumedActivity: ActivityRecord{{{hash} u0 {pkg}/.MainActivity t416}}",
])
def test_app_current_resumed_activity_fallback(line_tpl):
    shell = make_shell({
        ("dumpsys", "window", "displays"): WINDOW_WINDOWS_A16,
        ("dumpsys", "window", "windows"): WINDOW_WINDOWS_A16,
        ("dumpsys", "activity", "activities"): line_tpl.format(hash="422dee38", pkg=GAME) + "\n",
        ("dumpsys", "activity", "top"): ACTIVITY_TOP_LAUNCHER,
    })
    assert app_current_from_dumpsys(shell) == GAME
    assert ("dumpsys", "activity", "top") not in shell.calls


def test_app_current_focused_app_activity_record_format():
    shell = make_shell({
        ("dumpsys", "window", "displays"): (
            "  mFocusedApp=ActivityRecord{422df168 u0 com.example/.UI.play.PlayActivity t14}\n"
        ),
    })
    assert app_current_from_dumpsys(shell) == "com.example"


def test_app_current_last_resort_activity_top_and_failure():
    shell = make_shell({("dumpsys", "activity", "top"): ACTIVITY_TOP_LAUNCHER})
    assert app_current_from_dumpsys(shell) == LAUNCHER

    empty_shell = make_shell({})
    with pytest.raises(OSError, match="Couldn't get focused app"):
        app_current_from_dumpsys(empty_shell)

    obj = Adb.__new__(Adb)
    obj.adb_shell = empty_shell
    with pytest.raises(RequestHumanTakeover):
        obj.app_current_adb()
