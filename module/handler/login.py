
import re
from typing import Any

from module.base.timer import Timer
from module.core.color import color_mask
from module.exception import GameStuckError
from module.flow.engine import FlowTimeoutError
from module.flow.guards import server_eq
from module.handler.assets import *  # noqa: F403  (data-bundle star import)
from module.logger import logger
from module.map.assets import *  # noqa: F403  (data-bundle star import)
from module.ui.assets import *  # noqa: F403  (data-bundle star import)
from module.ui.page import page_main
from module.ui.ui import UI
from module.ui_white.assets import RERUN_SELECT_CHECK

# ---------------------------------------------------------------------------
# APP_LOGIN flow data + helpers (design §3.4-A; replaces the `while 1 + if..continue`
# loop transcribed from login.py:31-94). Custom helpers are 1-3 line wrappers
# over the original handler methods via ctx.owner.
# ---------------------------------------------------------------------------


def _orientation_check(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    """Original L33-36: watch device rotation every 5s during login."""
    timer: Timer = ctx.owner._flow_orientation_timer
    if timer.reached():
        ctx.owner.device.get_orientation()
        timer.reset()
    return False  # never handled: always falls through


def _click_with_record(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    """Original L54-59: ANDROID_NO_RESPOND -> record + verify + click."""
    button = (args or {}).get("button")
    ctx.owner.device.click_record_add(button)
    ctx.owner.device.click_record_check()
    ctx.owner.device.click(button, control_check=False)
    return True


def _cn_agreement_present(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    """Original L102-118 detection: blue confirm button on the right half."""
    return (
        ctx.owner.image_color_button(
            area=(640, 360, 1280, 720), color=(78, 189, 234), threshold=10, encourage=25,
            name="AGREEMENT_CONFIRM",
        )
        is not None
    )


def _handle_cn_user_agreement(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    return ctx.owner.handle_cn_user_agreement()


def _popup_confirm(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    return ctx.owner.handle_popup_confirm(name=(args or {}).get("name", ""))


def _urgent_commission(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    return ctx.owner.handle_urgent_commission()


def _buy_skin_give_gift_popup(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    return ctx.owner.handle_buy_skin_give_gift_popup()


def _login_main_popups(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    # upstream 2026-12: GET_SHIP toggle removed — always handled
    return ctx.owner.ui_page_main_popups()


# HMS GameServiceKit notice dialog (forensics 2026-12-11, docs/forensics-2026-12-11-hms-notice.md):
# server-pushed image notice rendered by com.huawei.hwid over the login page. ALAS has no
# template for it (LOGIN_CHECK similarity 0.2571) and the login flow timed out 240s -> worker
# exit(1). Blocked at DNS layer (AdGuard, jgw-drcn.jos.dbankcloud.cn); this rule is the cheap
# fallback for when that block is gone or Huawei renames the domain. BACK key: the dialog
# activity (JosNoticeDialogActivity) has no onBackPressed override, so BACK finishes it
# without writing the "hide today" shield.
_HMS_NOTICE_XPATH = '//*[@package="com.huawei.hwid" and contains(@resource-id, "com.huawei.hms.game:id/notice_")]'
_HMS_BACK_INTERVAL = 5
_HMS_FOREGROUND_PACKAGE = "com.huawei.hwid"
# 2026-12-20 forensics: HMS GameCenter promo dialog (HMSKitStandardC2NETransparentActivity1,
# "碧蓝航线小工具上线" full-screen image over the launcher) — invisible to the accessibility
# tree (u2 dumpWindowHierarchy only lists systemui + launcher), BACK is ignored, and only the
# X button (top-right, portrait) closes it. While it holds the foreground app_current() reads
# com.huawei.hwid, every screenshot matches nothing, stuck check raises GameNotRunningError,
# and app_restart cannot help because the dialog re-covers each relaunch -> takeover loop.
# Coordinates are fractions of the current logical input resolution (`input tap` follows
# the display rotation, not `wm size` which stays 720x1280 in landscape). Verified on
# 720x1280 portrait (checkbox=(90,1010), X=(624,245)) and 1280x720 landscape
# (checkbox=(958,564), X=(1063,135), 2026-12-25).
_HMS_CLOSE_PORTRAIT = (0.867, 0.191)
_HMS_HIDE_TODAY_PORTRAIT = (0.125, 0.790)
_HMS_CLOSE_LANDSCAPE = (0.831, 0.188)
_HMS_HIDE_TODAY_LANDSCAPE = (0.749, 0.782)
_HMS_TAKEOVER_INTERVAL = 5
_HMS_TAKEOVER_MAX_ATTEMPTS = 2

# Bottom-left version/resource download bar (RGB 94,155,255 on rows y=700..702 starting
# at x=0). Verified against historical error screenshots and live captures: non-download
# screens have a zero-length leading run of this colour from the left edge.
_DOWNLOAD_BAR_ROWS = (699, 704)
_DOWNLOAD_BAR_COLOR = (94, 155, 255)
_DOWNLOAD_MIN_WIDTH = 80


def _hms_screen_size(ctx: Any) -> tuple[int, int]:
    """Current logical input size for `input tap` (landscape 1280x720, portrait 720x1280)."""
    out = ctx.owner.device.adb_shell(["dumpsys", "display"]) or ""
    m = re.search(r"deviceWidth=(\d+),\s*deviceHeight=(\d+)", out)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m = re.search(r"\bcur=(\d+)x(\d+)", out)
    if m:
        return (int(m.group(1)), int(m.group(2)))

    out = ctx.owner.device.adb_shell(["wm", "size"]) or ""
    m = re.search(r"(\d+)x(\d+)", out)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w < h and getattr(ctx.owner.device, "orientation", 0) in (1, 3):
            return (h, w)
        return (w, h)
    return (720, 1280)


def _hms_tap_fraction(ctx: Any, fraction: tuple[float, float], size: tuple[int, int]) -> None:
    w, h = size
    x, y = fraction
    ctx.owner.device.adb_shell(["input", "tap", str(int(w * x)), str(int(h * y))])


def _download_progress(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    """True while the bottom-left resource download bar is on screen.

    Downloading 0.5-1 GB at 1-4 MB/s legitimately takes >180s without a click, which
    otherwise trips both the 180s device stuck guard (GameStuckError -> Restart ->
    re-download loop, 2026-12-25 10:38-10:45) and the 120s flow timeout. Only checked
    from a `check` rule so `reset_timeout` is gated on an actual match.
    """
    image = getattr(ctx.owner.device, "image", None)
    if image is None or getattr(image, "ndim", 0) != 3:
        return False
    h, w = image.shape[:2]
    if h < 704 or w < _DOWNLOAD_MIN_WIDTH:
        return False

    top, bottom = _DOWNLOAD_BAR_ROWS
    strip = image[top:bottom, 0:min(w, 1280)]
    mask = color_mask(strip, color=_DOWNLOAD_BAR_COLOR, threshold=30)
    columns = (mask > 0).any(axis=0).tolist()
    leading = 0
    for active in columns:
        if not active:
            break
        leading += 1
    if leading < _DOWNLOAD_MIN_WIDTH:
        return False

    ctx.owner.device.stuck_record_clear()
    return True


def _hms_foreground_takeover(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    """Handle com.huawei.hwid holding the foreground during login.

    Two known carriers: the 2026-12-11 notice dialog (JosNoticeDialogActivity, handled by
    _hms_notice_back through the hierarchy) and the 2026-12-20 GameCenter promo dialog
    (invisible to the hierarchy, X-only). Both read as com.huawei.hwid via app_current().
    Click "hide today" + X; if the foreground still hasn't returned after
    _HMS_TAKEOVER_MAX_ATTEMPTS, raise GameNotRunningError so the outer app_restart() starts
    the game again — with "hide today" ticked the promo should stay away for the day.
    """
    owner = ctx.owner
    timer: Timer = owner._flow_hms_takeover_timer
    if not timer.reached():
        return False
    timer.reset()
    if owner.device.app_current() != _HMS_FOREGROUND_PACKAGE:
        return False
    owner._flow_hms_takeover_count += 1
    logger.attr("HMS takeover", owner._flow_hms_takeover_count)
    size = _hms_screen_size(ctx)
    if size[0] > size[1]:
        hide_today, close = _HMS_HIDE_TODAY_LANDSCAPE, _HMS_CLOSE_LANDSCAPE
    else:
        hide_today, close = _HMS_HIDE_TODAY_PORTRAIT, _HMS_CLOSE_PORTRAIT
    _hms_tap_fraction(ctx, hide_today, size)
    owner.device.sleep(0.5)
    _hms_tap_fraction(ctx, close, size)
    owner.device.stuck_record_clear()
    owner.device.sleep(2)
    if owner.device.app_current() != _HMS_FOREGROUND_PACKAGE:
        logger.info("HMS foreground dialog dismissed, game foreground restored")
        owner._flow_hms_takeover_count = 0
        return True
    if owner._flow_hms_takeover_count >= _HMS_TAKEOVER_MAX_ATTEMPTS:
        logger.warning("HMS dialog still holding foreground after taps, restarting game")
        owner._flow_hms_takeover_count = 0
        owner.device.app_stop()
        owner.device.app_start()
        # app_start only launches the package; wait until it actually holds the
        # foreground (or 30s) so the flow resumes against the game, not the dialog.
        for _ in range(30):
            owner.device.sleep(1)
            if owner.device.app_current() == owner.device.package:
                break
        else:
            logger.warning("Game did not return to foreground in 30s after restart")
        owner.device.stuck_record_clear()
        return True
    return True


def _hms_notice_back(ctx: Any, args: dict[str, Any] | None = None, **kw: Any) -> bool:
    """Detect an HMS notice dialog on screen and dismiss it with the BACK key.

    Detection goes through the UI hierarchy (dialog content is a server image; the
    carrying window package + notice_* resource ids are the stable identity). The
    owner timer throttles both the hierarchy dump and the BACK retry cadence — it
    resets on every dump, not only on hits, or a popup-free login would re-dump
    every frame once the interval elapsed.
    """
    owner = ctx.owner
    timer: Timer = owner._flow_hms_notice_timer
    if not timer.reached():
        return False
    timer.reset()
    owner.device.dump_hierarchy()
    if not owner.device.xpath_to_button(_HMS_NOTICE_XPATH).exist:
        return False
    logger.info("HMS notice dialog detected, dispatching BACK key")
    owner.device.adb_shell(["input", "keyevent", "4"])
    owner.device.stuck_record_clear()
    owner.device.sleep(1)
    return True


def make_app_login(get_ship: bool = True) -> dict[str, Any]:  # get_ship kept for test compat, unused
    """APP_LOGIN: transcribed from the original `_handle_app_login` loop (L31-94)."""
    return {
        "name": "app_login",
        "entry": "login",
        "states": {
            "login": {
                "exit": {  # original L41-46: is_in_main + confirm_timer
                    "check": {"page": page_main},
                    "confirm": {"seconds": 1.5, "count": 4},
                    "on_success": {"exit": True},
                },
                "rules": [
                    # L33-36: orientation every 5s (never handles, falls through)
                    {"name": "orientation", "action": {"call_if": _orientation_check}},
                    # HMS foreground takeover (2026-12-20 incident): promo dialog invisible to
                    # the accessibility tree, so it must be caught by foreground package before
                    # any template/hierarchy rule gets a chance.
                    {"name": "hms_takeover", "action": {"call_if": _hms_foreground_takeover}},
                    # HMS notice dialog (2026-12-11 incident): BACK-key fallback for the
                    # DNS-level block. Sits before click_login because the dialog covers it.
                    {"name": "hms_notice", "action": {"call_if": _hms_notice_back}},
                    # Resource download bar: keep flow timeout and stuck timers alive
                    # while bytes are still downloading (no clicks to reset them).
                    {"name": "download_progress",
                     "check": {"custom": _download_progress},
                     "action": {"reset_timeout": True}},
                    # L49-53: match template color, click, do not short-circuit
                    {"name": "click_login",
                     "check": {"template": LOGIN_CHECK, "offset": (30, 30), "interval": 5},
                     "action": {"click": LOGIN_CHECK}, "stop": False},
                    # L54-59: ANDROID_NO_RESPOND -> record + click
                    {"name": "no_respond",
                     "check": {"button": ANDROID_NO_RESPOND, "offset": (30, 30), "interval": 5},
                     "action": {"call": _click_with_record, "args": {"button": ANDROID_NO_RESPOND}}},
                    {"name": "announce",
                     "check": {"button": LOGIN_ANNOUNCE, "offset": (30, 30), "interval": 5},
                     "action": {"click": LOGIN_ANNOUNCE}},
                    {"name": "announce2",
                     "check": {"button": LOGIN_ANNOUNCE_2, "offset": (30, 30), "interval": 5},
                     "action": {"click": LOGIN_ANNOUNCE_2}},
                    # L64-66: event list -> back arrow
                    {"name": "event_list",
                     "check": {"button": EVENT_LIST_CHECK, "offset": (30, 30), "interval": 5},
                     "action": {"click_and": [BACK_ARROW]}},
                    # c6846f8ac: rerun event select -> back arrow (same intent)
                    {"name": "rerun_select",
                     "check": {"button": RERUN_SELECT_CHECK, "offset": (30, 30), "interval": 5},
                     "action": {"click_and": [BACK_ARROW]}},
                    # L67-71: maintenance/update popups
                    {"name": "maintenance",
                     "check": {"button": MAINTENANCE_ANNOUNCE, "offset": (30, 30), "interval": 5},
                     "action": {"click": MAINTENANCE_ANNOUNCE}},
                    {"name": "game_update",
                     "check": {"button": LOGIN_GAME_UPDATE, "offset": (30, 30), "interval": 5},
                     "action": {"click": LOGIN_GAME_UPDATE}},
                    # L72-74: cn user agreement (wrapper keeps original method & timer)
                    {"name": "cn_agreement", "guard": server_eq("cn"),
                     "check": {"custom": _cn_agreement_present},
                     "action": {"call": _handle_cn_user_agreement}},
                    # L76-81: player-return popups
                    {"name": "return_sign",
                     "check": {"button": LOGIN_RETURN_SIGN, "offset": (30, 30), "interval": 5},
                     "action": {"click": LOGIN_RETURN_SIGN}},
                    {"name": "return_info",
                     "check": {"button": LOGIN_RETURN_INFO, "offset": (30, 30), "interval": 5},
                     "action": {"click": LOGIN_RETURN_INFO}},
                    {"name": "avatar_expired",
                     "check": {"button": AVATAR_EXPIRED, "offset": (30, 30), "interval": 5},
                     "action": {"click": AVATAR_EXPIRED}},
                    # L83-86: generic confirm popup + urgent commission (hot-fix guard inside)
                    # call_if = original `if self.handle_popup_confirm(...): continue` semantics
                    {"name": "popup_confirm", "action": {"call_if": _popup_confirm, "args": {"name": "LOGIN"}}},
                    {"name": "urgent_commission", "action": {"call_if": _urgent_commission}},
                    # 2026.12.24 New BUY_SKIN_GIVE_GIFT popup on login (upstream d5b140fb7)
                    {"name": "buy_skin_give_gift_popup", "action": {"call_if": _buy_skin_give_gift_popup}},
                    # L88-89: page_main popups -> handled means login done, exit True
                    {"name": "main_popups",
                     "action": {"call_if": _login_main_popups},
                     "then": {"exit": True}},
                    # L91-92: last-resort GOTO_MAIN
                    {"name": "goto_main",
                     "check": {"button": GOTO_MAIN, "offset": (30, 30), "interval": 5},
                     "action": {"click": GOTO_MAIN}},
                ],
                # original while-1 had no timeout; engine guard default (safe ceiling)
                "on_timeout": {"seconds": 120, "mode": "raise"},
            },
        },
    }


class LoginHandler(UI):
    _flow_orientation_timer = Timer(5)
    _flow_hms_notice_timer = Timer(_HMS_BACK_INTERVAL)
    _flow_hms_takeover_timer = Timer(_HMS_TAKEOVER_INTERVAL)
    _flow_hms_takeover_count = 0

    def _handle_app_login(self):
        """
        Pages:
            in: Any page
            out: page_main

        Raises:
            GameStuckError:
            GameTooManyClickError:
            GameNotRunningError:
        """
        logger.hr("App login")

        self.device.stuck_record_clear()
        self.device.click_record_clear()
        _flow_orientation_timer_reset(self)

        from module.flow.runtime import run_flow

        return bool(
            run_flow(make_app_login(), owner=self)
        )

    def handle_buy_skin_give_gift_popup(self):
        """Tick "Don't remind me again" or confirm if already checked."""
        offset = (5, 5)
        if not self.appear(BUY_SKIN_GIVE_GIFT_CONFIRM, offset=offset, similarity=0.9):
            return False
        if self.appear(BUY_SKIN_GIVE_GIFT_CHECKED, offset=offset):
            self.device.click(BUY_SKIN_GIVE_GIFT_CONFIRM)
            return True
        return self.appear_then_click(BUY_SKIN_GIVE_GIFT_UNCHECKED, offset=offset)

    _user_agreement_timer = Timer(1, count=2)

    def handle_cn_user_agreement(self):
        if not self._user_agreement_timer.reached():
            return False

        right = self.image_color_button(
            area=(640, 360, 1280, 720),
            color=(78, 189, 234),
            threshold=10,
            encourage=25,
            name="AGREEMENT_CONFIRM",
        )
        if right is None:
            return False
        # 2026.04.17 No scroll anymore, just bare swipe before clicking confirm
        # if having blue button at right half of screen, but missing in left, it's a confirm button
        # if having both, it's a blue button at middle confirming login
        left = self.image_color_button(
            area=(0, 360, 640, 720), color=(78, 189, 234), threshold=10, encourage=25, name="AGREEMENT_CONFIRM"
        )
        if left is None:
            # User agreement
            # just somewhere at the middle
            box = (350, 230, 920, 430)
            self.device.swipe_vector((0, -150), box, name="AGREEMENT_SCROLL")
            self.device.swipe_vector((0, -150), box, name="AGREEMENT_SCROLL")
            self.device.click(right)
            self._user_agreement_timer.reset()
            return True
        else:
            # User login
            self.device.click(right)
            self._user_agreement_timer.reset()
            return True

    def handle_app_login(self):
        """
        Returns:
            bool: If login success

        Raises:
            GameStuckError:
            GameTooManyClickError:
            GameNotRunningError:
        """
        logger.info("handle_app_login")
        self.device.screenshot_interval_set(1.0)
        try:
            self._handle_app_login()
        except FlowTimeoutError as e:
            # FlowTimeoutError is a RuntimeError: uncaught it lands in Scheduler's
            # generic `except Exception` and exit(1)s the worker (2026-12-19 09:32).
            # Convert to GameStuckError so the scheduler restarts the game instead.
            raise GameStuckError(str(e)) from e
        finally:
            self.device.screenshot_interval_set()

    def app_stop(self):
        logger.hr("App stop")
        self.device.app_stop()

    def app_start(self):
        logger.hr("App start")
        self.device.app_start()
        self.handle_app_login()

    def app_restart(self):
        logger.hr("App restart")
        self.device.app_stop()
        self.device.app_start()
        self.handle_app_login()
        self.config.task_delay(server_update=True)


def _flow_orientation_timer_reset(owner: LoginHandler) -> None:
    """Start the flow's orientation timer fresh per login attempt."""
    owner._flow_orientation_timer.reset()
    owner._flow_hms_notice_timer.reset()
    owner._flow_hms_takeover_timer.reset()
    owner._flow_hms_takeover_count = 0
