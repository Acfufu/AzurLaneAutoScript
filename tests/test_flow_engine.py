"""FlowEngine tests: mechanics + scripted dry-runs of the P1 samples.

The engine is verified against a scripted fake owner/device (no game
screenshots), following the design's separation: the engine is pure
logic, real recognition stays in the unchanged CV2/ModuleBase code
(design §3.6).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from module.flow.engine import FlowEngine, FlowSpecError, FlowTimeoutError
from module.flow.model import FlowCtx, validate_flow


class FakeTimer:
    def __init__(self, *a, **k):
        pass

    def reached(self):
        return False

    def reset(self):
        return self


class AlwaysTimer:
    def reached(self):
        return True

    def reset(self):
        return self


class FakeDevice:
    def __init__(self):
        self.calls: list[tuple] = []
        self.tick = 0
        self.image = None

    def screenshot(self):
        self.tick += 1
        self.calls.append(("screenshot",))

    def click(self, button, control_check=True):
        self.calls.append(("click", getattr(button, "name", button), control_check))

    def sleep(self, v):
        self.calls.append(("sleep", v))

    def click_record_add(self, button):
        self.calls.append(("record_add", getattr(button, "name", button)))

    def click_record_check(self):
        self.calls.append(("record_check",))

    def get_orientation(self):
        self.calls.append(("get_orientation",))

    # --- stubs overridable per-test (declared so monkey-patching them in
    # tests stays pyright-clean: assigning to a *declared* attribute is fine) ---
    package = "com.bilibili.blhx.huawei"

    def dump_hierarchy(self):
        self.calls.append(("dump_hierarchy",))
        return "hierarchy"

    def xpath_to_button(self, xpath):
        return SimpleNamespace(exist=False, name=str(xpath))

    def adb_shell(self, cmd, **k):
        self.calls.append(("adb_shell", tuple(cmd)))
        return "Physical size: 720x1280"

    def stuck_record_clear(self):
        self.calls.append(("stuck_record_clear",))

    def app_current(self):
        return self.package

    def app_stop(self):
        self.calls.append(("app_stop",))

    def app_start(self):
        self.calls.append(("app_start",))


class ScriptedOwner:
    """Scripts per-tick appearance: plan[i] = {"present": {names...}}."""

    def __init__(self, device: FakeDevice, plan: list[dict]):
        self.device = device
        self.plan = plan
        self.config = SimpleNamespace(SERVER="cn")
        self._flow_orientation_timer = FakeTimer()
        self._flow_hms_notice_timer = FakeTimer()
        self._flow_hms_takeover_timer = FakeTimer()
        self._flow_hms_takeover_count = 0

    def _state(self) -> dict:
        # skip_first flows evaluate before the first screenshot (tick 0): treat as tick 1
        tick = max(self.device.tick, 1)
        return self.plan[min(tick - 1, len(self.plan) - 1)]

    def appear(self, button, offset=0, interval=0, similarity=0.85, threshold=10):
        return getattr(button, "name", str(button)) in self._state().get("present", ())

    def match_template_color(self, button, offset=(20, 20), interval=0, similarity=0.85, threshold=30):
        return getattr(button, "name", str(button)) in self._state().get("present", ())

    def ui_page_appear(self, page, offset=(30, 30)):
        present = self._state().get("present", ())
        return getattr(page, "name", str(page)) in present or (
            hasattr(page, "check_button") and getattr(page.check_button, "name", None) in present
        )

    def image_crop(self, *a, **k):
        return None

    def image_color_button(self, *a, **k):
        return None

    def interval_reset(self, *a, **k):
        self.device.calls.append(("interval_reset",))

    # --- login-specific method stubs (scripted) ---
    def handle_popup_confirm(self, name=""):
        return "POPUP_CONFIRM" in self._state().get("present", ())

    def handle_urgent_commission(self):
        return False

    def handle_buy_skin_give_gift_popup(self):
        return False

    def ui_page_main_popups(self, get_ship=True):
        return False

    def handle_cn_user_agreement(self):
        return False


# ---------------------------------------------------------------------------
# engine mechanics
# ---------------------------------------------------------------------------


def _flow(states, groups=None, entry="entry"):
    return {"name": "t", "entry": entry, "groups": groups or [], "states": states}


def _always(ctx: FlowCtx, args=None):
    return True


def _never(ctx: FlowCtx, args=None):
    return False


# ---------------------------------------------------------------------------
# data validation: a typo must fail at run(), not mid-loop on a device
# ---------------------------------------------------------------------------


def test_validate_rejects_unknown_check_key():
    flow = _flow({"entry": {"exit": {"check": {"buton": "X"}, "on_success": {"exit": True}}, "rules": []}})
    assert any("unknown check key" in e for e in validate_flow(flow))


def test_validate_rejects_unknown_action_key():
    flow = _flow({"entry": {"rules": [{"check": {"always": True}, "action": {"clik": "X"}}]}})
    assert any("unknown action key" in e for e in validate_flow(flow))


def test_validate_rejects_unknown_state_and_rule_keys():
    flow = _flow({"entry": {"rulz": [], "rules": [{"nome": "a", "check": {"always": True}}]}})
    errors = validate_flow(flow)
    assert any("unknown state key" in e for e in errors)
    assert any("unknown rule key" in e for e in errors)


def test_validate_rejects_unknown_group_rule_keys():
    flow = _flow({"entry": {"rules": []}}, groups=[{"check": {"always": True}, "action": {"slep": 1}}])
    assert any("unknown action key" in e for e in validate_flow(flow))


def test_run_rejects_invalid_flow_before_touching_the_device():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}])
    flow = _flow({"entry": {"rules": [{"check": {"buton": "X"}, "action": {"click": "X"}}]}})
    with pytest.raises(FlowSpecError):
        FlowEngine(owner=owner, device=device).run(flow)
    assert device.calls == []  # nothing was screenshotted or clicked


# ---------------------------------------------------------------------------
# defaults belong to the owner, not to the engine
# ---------------------------------------------------------------------------


def test_check_passes_through_only_the_specified_kwargs():
    """A colour check must not inject a threshold of its own.

    The engine used to hardcode `threshold=221`, which silently diverged
    from `image_color_count` when upstream changed the threshold from a
    similarity floor to a tolerance: every colour check matched almost
    anything, with nothing raised anywhere.
    """
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}])
    seen: list[dict] = []

    def image_color_count(button, **kwargs):
        seen.append(kwargs)
        return True

    owner.image_color_count = image_color_count  # type: ignore[method-assign]  (recording double)
    flow = _flow({
        "entry": {
            "exit": {"check": {"color": {"button": "B", "color": (1, 2, 3)}}, "on_success": {"exit": True}},
            "rules": [],
        },
    })
    FlowEngine(owner=owner, device=device).run(flow)
    assert seen
    assert seen[0] == {"color": (1, 2, 3)}  # count/threshold come from the owner


def test_check_passes_explicit_kwargs_through():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}])
    seen: list[dict] = []
    owner.image_color_count = lambda button, **kw: (seen.append(kw), True)[1]  # type: ignore[method-assign]
    flow = _flow({
        "entry": {
            "exit": {
                "check": {"color": {"button": "B", "color": (1, 2, 3), "threshold": 7, "count": 12}},
                "on_success": {"exit": True},
            },
            "rules": [],
        },
    })
    FlowEngine(owner=owner, device=device).run(flow)
    assert seen[0] == {"color": (1, 2, 3), "threshold": 7, "count": 12}


def test_appear_receives_only_specified_options():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ("B",)}])
    seen: list[dict] = []
    owner.appear = lambda button, **kw: (seen.append(kw), True)[1]  # type: ignore[method-assign]
    flow = _flow({
        "entry": {
            "exit": {"check": {"button": "B", "interval": 5}, "on_success": {"exit": True}},
            "rules": [],
        },
    })
    FlowEngine(owner=owner, device=device).run(flow)
    assert seen[0] == {"interval": 5}


def test_priority_and_stop_false():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 30)
    seen = []

    def act_a(ctx, args=None):
        seen.append("A")
        return True

    def act_b(ctx, args=None):
        seen.append("B")
        return True

    flow = _flow({
        "entry": {
            "exit": {"check": {"custom": lambda ctx, args: ctx.device.tick > 20}, "on_success": {"exit": "done"}},
            "rules": [
                {"check": {"custom": _always}, "action": {"call": act_a}, "stop": False},
                {"check": {"custom": _always}, "action": {"call": act_b}},
            ],
        },
    })
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result == "done"
    # stop=False: both rules evaluated on the same tick
    assert seen[0] == "A"
    assert seen[1] == "B"


def test_exit_confirm_counts_ticks():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 20)
    flow = _flow({
        "entry": {
            "exit": {"check": {"custom": _always}, "on_success": {"exit": True}},
            "rules": [],
        },
    })
    # no confirm -> first match exits
    assert FlowEngine(owner=owner, device=device).run(flow) is True


def test_attempts_limit_exits_false():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 30)
    calls = []

    def click_helper(ctx, args=None):
        calls.append("click")
        return False  # never active -> attempt until exceeded

    flow = _flow({
        "entry": {
            "exit": {"check": {"custom": _never}, "on_success": {"exit": True}},
            "rules": [
                {"action": {"call_if": click_helper}, "attempts": {"limit": 3, "on_exceed": {"exit": False}}},
            ],
        },
    })
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is False
    assert len(calls) == 3


def test_call_if_handled_then_exit():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 10)

    def handled_first(ctx, args=None):
        return True

    flow = _flow({
        "entry": {"rules": [{"action": {"call_if": handled_first}, "then": {"exit": 42}}]},
    })
    assert FlowEngine(owner=owner, device=device).run(flow) == 42


def test_call_if_unhandled_does_not_stop():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 10)
    seen = []

    def popup(ctx, args=None):
        return False

    def other(ctx, args=None):
        seen.append("other")
        return True

    flow = _flow({
        "entry": {
            "exit": {"check": {"custom": _always}, "on_success": {"exit": "x"}},
            "rules": [
                {"action": {"call_if": popup}},
                {"check": {"always": True}, "action": {"call": other}},
            ],
        },
    })
    FlowEngine(owner=owner, device=device).run(flow)
    assert seen == ["other"]


def test_groups_run_before_state_rules():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 10)
    seen = []

    def group_popup(ctx, args=None):
        seen.append("group")
        return True

    flow = _flow({
        "entry": {
            "exit": {"check": {"custom": lambda ctx, args: ctx.device.tick > 5}, "on_success": {"exit": "x"}},
            "rules": [{"check": {"always": True}, "action": {"call": lambda ctx, args: seen.append("state")}}],
        },
    }, groups=[{"action": {"call_if": group_popup}}])
    FlowEngine(owner=owner, device=device).run(flow)
    assert "group" in seen
    assert "state" not in seen


def test_goto_switch_state():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 10)
    flow = _flow({
        "a": {
            "rules": [
                {"check": {"custom": _always}, "then": {"goto": "b"}},
            ],
        },
        "b": {"exit": {"check": {"custom": _always}, "on_success": {"exit": 7}}},
    }, entry="a")
    assert FlowEngine(owner=owner, device=device).run(flow) == 7


def test_validate_flow_rejects_bad_goto():
    flow = _flow({
        "a": {"rules": [{"check": {"custom": _always}, "then": {"goto": "missing"}}]},
    })
    with pytest.raises(ValueError, match="not in states"):
        FlowEngine(owner=object(), device=FakeDevice()).run(flow)


def test_timeout_raise():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 200)
    flow = _flow({
        "entry": {"rules": [], "on_timeout": {"seconds": 0.05, "count": 2, "mode": "raise"}},
    })
    with pytest.raises(FlowTimeoutError):
        FlowEngine(owner=owner, device=device).run(flow)


def test_skip_if_skips_frame():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 10)
    checks = []

    def skip_check(ctx, args=None):
        checks.append(device.tick)
        return device.tick <= 2  # skip only the first two frames

    flow = _flow({
        "entry": {
            "skip_if": {"custom": skip_check},
            "exit": {"check": {"custom": lambda ctx, args: device.tick > 3}, "on_success": {"exit": "x"}},
            "rules": [],
        },
    })
    FlowEngine(owner=owner, device=device).run(flow)
    # skipped at tick 1-2; exit check matches at 4 (immediate) + confirm needs one more access
    assert checks == [1, 2, 3, 4, 5]


def test_run_group_single_shot_semantics():
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ("GAME_TIPS",)}] * 5)
    seen = []

    def popup(ctx, args=None):
        seen.append("popup")
        return False

    group = [
        {"action": {"call_if": popup}},
        {"check": {"button": "GAME_TIPS", "interval": 2}, "action": {"click": "GAME_TIPS"}},
    ]
    # one pass, no screenshot; first handled rule wins
    result = FlowEngine(owner=owner, device=device).run_group(group)
    assert result is True
    assert seen == ["popup"]
    assert device.tick == 0  # run_group never screenshots


# ---------------------------------------------------------------------------
# samples: app_login + auto_search_setting_ensure
# ---------------------------------------------------------------------------


def test_app_login_flow_valid_and_dry_run():
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)
    assert validate_flow(flow) == []

    device = FakeDevice()
    # tick1-2: LOGIN_CHECK present; tick3+: page_main present -> exit confirm (1.5s timer)
    plan = [{"present": ("LOGIN_CHECK",)}, {"present": ("LOGIN_CHECK",)}, {"present": ("page_main",)}] + [
        {"present": ("page_main",)} for _ in range(20)
    ]
    owner = ScriptedOwner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    clicks = [c for c in device.calls if c[0] == "click"]
    assert any("LOGIN_CHECK" in c for c in clicks)


def test_app_login_timeout_raises_without_main():
    from module.handler.login import make_app_login

    flow = make_app_login()
    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}] * 300)
    flow["states"]["login"]["on_timeout"] = {"seconds": 0.05, "count": 2, "mode": "raise"}
    with pytest.raises(FlowTimeoutError):
        FlowEngine(owner=owner, device=device).run(flow)


def test_app_login_hms_notice_rule_dispatches_back_key():
    """HMS notice dialog on screen -> BACK key dispatched (repeatedly until gone)."""
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)

    class NoticeDevice(FakeDevice):
        def dump_hierarchy(self):
            self.calls.append(("dump_hierarchy",))
            return "hierarchy"

        def xpath_to_button(self, xpath):
            return SimpleNamespace(exist=True, name="hms_notice")

    device = NoticeDevice()

    class AlwaysTimer:
        def reached(self):
            return True

        def reset(self):
            return self

    class Owner(ScriptedOwner):
        def __init__(self, device, plan):
            super().__init__(device, plan)
            self.hms_noticed = True
            self._flow_hms_notice_timer = AlwaysTimer()

    owner = Owner(device, [{"present": ()}] * 40)
    flow["states"]["login"]["on_timeout"] = {"seconds": 0.05, "count": 2, "mode": "raise"}
    # the stubbed dialog never disappears, so the flow ends in timeout and the
    # assertions cover what happened along the way
    with pytest.raises(FlowTimeoutError):
        FlowEngine(owner=owner, device=device).run(flow)
    backs = [c for c in device.calls if c[0] == "adb_shell" and "4" in c[1]]
    dumps = [c for c in device.calls if c[0] == "dump_hierarchy"]
    assert backs, "BACK key never dispatched"
    assert dumps, "hierarchy never dumped"


def test_app_login_hms_rule_silent_when_absent():
    """No HMS notice (the DNS-block steady state) -> no adb_shell calls, login proceeds."""
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)
    device = FakeDevice()

    class Owner(ScriptedOwner):
        def __init__(self, device, plan):
            super().__init__(device, plan)
            self.hms_noticed = False
            # real Timer semantics via FakeTimer from ScriptedOwner: reached()=False,
            # so the rule dumps nothing and never acts — also assert no dump spam
            self.dump_count = 0

        def dump_hierarchy(self):
            self.dump_count += 1
            return "hierarchy"

        def xpath_to_button(self, xpath):
            return SimpleNamespace(exist=self.hms_noticed, name="hms_notice")

    # tick1-2: LOGIN_CHECK present; then page_main -> exit
    plan = [{"present": ("LOGIN_CHECK",)}, {"present": ("LOGIN_CHECK",)}, {"present": ("page_main",)}] + [
        {"present": ("page_main",)} for _ in range(20)
    ]
    owner = Owner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    assert not [c for c in device.calls if c[0] == "adb_shell"], "BACK sent without HMS dialog"
    assert owner.dump_count == 0, "hierarchy dumped although FakeTimer never reached"


def test_app_login_hms_takeover_idle_when_game_foreground():
    """Game holds the foreground -> takeover rule never taps."""
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)
    device = FakeDevice()

    class Owner(ScriptedOwner):
        def __init__(self, device, plan):
            super().__init__(device, plan)
            self._flow_hms_takeover_timer = AlwaysTimer()

    plan = [{"present": ("LOGIN_CHECK",)}, {"present": ("page_main",)}] + [
        {"present": ("page_main",)} for _ in range(20)
    ]
    owner = Owner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    assert not [c for c in device.calls if c[0] == "adb_shell" and c[1][:2] == ("input", "tap")], \
        "tapped without hwid foreground"
    assert not [c for c in device.calls if c[0] == "app_stop"], "restarted without hwid foreground"


class _HmsDismissDevice(FakeDevice):
    """hwid holds the foreground until the first tap lands; configurable display size."""

    def __init__(self, display_dump="", wm_size="Physical size: 720x1280", orientation=0):
        super().__init__()
        self.hwid = True
        self.display_dump = display_dump
        self.wm_size = wm_size
        self.orientation = orientation

    def app_current(self):
        return "com.huawei.hwid" if self.hwid else "com.bilibili.blhx.huawei"

    def adb_shell(self, cmd, **k):
        self.calls.append(("adb_shell", tuple(cmd)))
        if tuple(cmd) == ("dumpsys", "display"):
            return self.display_dump
        if tuple(cmd)[:2] == ("input", "tap"):
            self.hwid = False
        return self.wm_size


def _run_hms_dismiss(device):
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)

    class Owner(ScriptedOwner):
        def __init__(self, device, plan):
            super().__init__(device, plan)
            self._flow_hms_takeover_timer = AlwaysTimer()

    plan = [{"present": ()}] * 30 + [{"present": ("page_main",)}] * 20
    owner = Owner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    taps = [c[1] for c in device.calls if c[0] == "adb_shell" and c[1][:2] == ("input", "tap")]
    return result, taps, device.calls


def test_app_login_hms_takeover_taps_close_and_dismisses():
    """Portrait hwid promo dialog -> hide-today + X taps in portrait coordinates."""
    device = _HmsDismissDevice()
    result, taps, calls = _run_hms_dismiss(device)
    assert result is True
    assert taps == [("input", "tap", "90", "1011"), ("input", "tap", "624", "244")]
    assert not [c for c in calls if c[0] == "app_stop"], "restart although dialog dismissed"


def test_app_login_hms_takeover_landscape_coordinates():
    """2026-12-25: wm size stays 720x1280 in landscape; taps must use logical 1280x720.

    Verified on device: checkbox centre (958, 564), X centre (1063, 135).
    """
    display_dump = (
        "  mViewports=[DisplayViewport{type=INTERNAL, valid=true, displayId=0, "
        "orientation=1, deviceWidth=1280, deviceHeight=720}]"
    )
    device = _HmsDismissDevice(display_dump=display_dump)
    result, taps, calls = _run_hms_dismiss(device)
    assert result is True
    assert taps == [("input", "tap", "958", "563"), ("input", "tap", "1063", "135")]
    # a short settle between checkbox and X so the checkbox registers first
    tap_idx = [i for i, c in enumerate(calls) if c[0] == "adb_shell" and c[1][:2] == ("input", "tap")]
    assert ("sleep", 0.5) in calls[tap_idx[0] + 1 : tap_idx[1]]
    assert not [c for c in calls if c[0] == "app_stop"]


def test_app_login_hms_takeover_landscape_from_orientation_fallback():
    """Without DisplayViewport lines, wm size + device.orientation still yields landscape."""
    device = _HmsDismissDevice(display_dump="", wm_size="Physical size: 720x1280", orientation=1)
    result, taps, _ = _run_hms_dismiss(device)
    assert result is True
    assert taps == [("input", "tap", "958", "563"), ("input", "tap", "1063", "135")]


def test_app_login_hms_takeover_restarts_after_repeated_failures():
    """Taps don't restore the game -> after max attempts the game is restarted."""
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)

    class StuckDevice(FakeDevice):
        # every check reads hwid: taps never dismiss the dialog
        def app_current(self):
            return "com.huawei.hwid"

    device = StuckDevice()

    class Owner(ScriptedOwner):
        def __init__(self, device, plan):
            super().__init__(device, plan)
            self._flow_hms_takeover_timer = AlwaysTimer()

    owner = Owner(device, [{"present": ()}] * 30)
    flow["states"]["login"]["on_timeout"] = {"seconds": 0.05, "count": 2, "mode": "raise"}
    with pytest.raises(FlowTimeoutError):
        FlowEngine(owner=owner, device=device).run(flow)
    assert [c for c in device.calls if c[0] == "app_stop"], "restart never dispatched"


def test_popups_group_valid_and_structure():
    from module.ui.ui import popups_main

    group = popups_main()
    assert group
    assert isinstance(group, list)
    # the group is a list of rule dicts with either check or call_if
    for rule in group:
        assert ("check" in rule) ^ ("call_if" in rule.get("action", {}))


def test_auto_search_setting_ensure_exits_false_after_attempts():
    from module.handler.auto_search import make_auto_search_setting_ensure

    device = FakeDevice()

    class Owner(ScriptedOwner):
        def _auto_search_active_settings(self):
            return []

        def _auto_search_set_click(self, setting):
            return False

    owner = Owner(device, [{"present": ()}])
    result = FlowEngine(owner=owner, device=device).run(make_auto_search_setting_ensure("fleet1_mob_fleet2_boss"))
    assert result is False


def test_auto_search_setting_ensure_exits_true_when_active():
    from module.handler.auto_search import dic_setting_name_to_index, make_auto_search_setting_ensure

    setting = "fleet1_mob_fleet2_boss"
    target = dic_setting_name_to_index[setting]
    device = FakeDevice()

    class Owner(ScriptedOwner):
        def _auto_search_active_settings(self):
            return [target]  # already correct -> exit True first tick

        def _auto_search_set_click(self, setting):
            return True

    owner = Owner(device, [{"present": ()}])
    result = FlowEngine(owner=owner, device=device).run(make_auto_search_setting_ensure(setting))
    assert result is True
    sleeps = [c for c in device.calls if c[0] == "sleep"]
    assert sleeps == []


# ---------------------------------------------------------------------------
# B1 samples: ambush + enemy_searching
# ---------------------------------------------------------------------------


class AmbushOwner(ScriptedOwner):
    def combat_appear(self):
        return self._state().get("combat_appear", False)

    def handle_combat_low_emotion(self):
        return False

    def handle_retirement(self):
        return False

    def _handle_air_raid(self):
        pass


def test_ambush_attack_flow_valid_and_dry_run():
    from module.handler.ambush import _ambush_attack_flow

    flow = _ambush_attack_flow()
    assert validate_flow(flow) == []
    device = FakeDevice()
    plan = [{"present": ("MAP_AMBUSH_ATTACK",)}, {"present": ("MAP_AMBUSH_ATTACK",)},
            {"present": (), "combat_appear": True}]
    owner = AmbushOwner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is None  # original returns None (break on combat_appear)
    clicks = [c for c in device.calls if c[0] == "click"]
    assert any("MAP_AMBUSH_ATTACK" in c for c in clicks)


def test_air_raid_flow_valid():
    from module.handler.ambush import _air_raid_flow

    assert validate_flow(_air_raid_flow()) == []


class EnemyOwner(ScriptedOwner):
    def is_event_animation(self):
        return False

    def is_in_map(self):
        return True

    def handle_in_stage(self):
        return False

    def enemy_searching_appear(self):
        return "ENEMY_SEARCH" in self._state().get("present", ())

    def enemy_searching_color_initial(self):
        return None

    def handle_auto_search_exit(self, drop=None):
        return False

    def handle_vote_popup(self):
        return False

    def handle_story_skip(self):
        return False

    def handle_guild_popup_cancel(self):
        return False

    def handle_urgent_commission(self, drop=None):
        return False

    def handle_enemy_flashing(self):
        self.device.sleep(1.2)


def test_enemy_searching_flow_valid_and_dry_run():
    from module.handler.enemy_searching import _enemy_searching_flow

    flow = _enemy_searching_flow()
    assert validate_flow(flow) == []
    device = FakeDevice()
    # t1: nothing; t2: searching appears (waiting -> confirm); t3+: gone -> exit
    plan = [{"present": ()}, {"present": ("ENEMY_SEARCH",)}] + [{"present": ()} for _ in range(6)]
    owner = EnemyOwner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True


def test_info_handler_wait_flows_valid():
    from module.handler.info_handler import (
        _ensure_no_info_bar_flow,
        _ensure_no_story_flow,
        _info_bar_count_g,
        _simple_wait_flow,
        _wait_until_manjuu_disappear_flow,
    )

    flows = [
        _simple_wait_flow("t", {"not": {"custom": _info_bar_count_g}}),
        _ensure_no_info_bar_flow(0.6),
        _ensure_no_story_flow(),
        _wait_until_manjuu_disappear_flow(),
    ]
    for flow in flows:
        assert validate_flow(flow) == []


# ---------------------------------------------------------------------------
# B2b: ui drives (Switch/Setting/Navbar/Scroll)
# ---------------------------------------------------------------------------


class _Btn:
    def __init__(self, name):
        self.name = name


class DriveOwner(ScriptedOwner):
    def image_color_count(self, button, color=None, threshold=221, count=50):
        return getattr(button, "name", str(button)) in self._state().get("present", ())

    def swipe(self, p1, p2, name=None, distance_check=True):
        self.device.calls.append(("swipe", name))


def test_switch_set_flow_dry_run():
    from module.ui.switch import Switch

    on, off = _Btn("SW_ON"), _Btn("SW_OFF")
    sw = Switch("test")
    sw.add_state("on", on)
    sw.add_state("off", off)

    device = FakeDevice()
    plan = [{"present": ("SW_ON",)}, {"present": ("SW_OFF",)}]
    owner = DriveOwner(device, plan)
    assert sw.set("off", main=owner) is True  # clicked to toggle, then reached 'off'
    clicks = [c for c in device.calls if c[0] == "click"]
    assert any("SW_ON" in c for c in clicks)


def test_switch_set_no_click_when_already_at_target():
    # 2026-11-01 island dock incident (GameTooManyClickError): when the switch
    # is already at the target state, the exit guard passes on tick 1 but its
    # confirm timer needs one more frame; in that same tick the click rule used
    # to fire because set_click_timer.clear() makes reached() a fast first try,
    # toggling the switch AWAY from the target. Upstream set() returned
    # immediately without clicking in this case.
    from module.ui.switch import Switch

    on, off = _Btn("SW_ON4"), _Btn("SW_OFF4")
    sw = Switch("test4")
    sw.add_state("on", on)
    sw.add_state("off", off)
    device = FakeDevice()
    owner = DriveOwner(device, [{"present": ("SW_OFF4",)}])
    assert sw.set("off", main=owner) is False  # nothing clicked -> changed=False
    assert not [c for c in device.calls if c[0] == "click"]


def test_switch_wait_flow_dry_run():
    from module.ui.switch import Switch

    on = _Btn("SW_ON2")
    sw = Switch("test2")
    sw.add_state("on", on)
    device = FakeDevice()
    plan = [{"present": ()}, {"present": ("SW_ON2",)}]
    owner = DriveOwner(device, plan)
    assert sw.wait(main=owner) is True


def test_setting_flow_dry_run():
    from module.ui.setting import Setting

    a, b = _Btn("OPT_A"), _Btn("OPT_B")
    s = Setting("test")
    s.add_setting("sort", [a, b], ["a", "b"], "a")
    s.reset_first = False
    device = FakeDevice()
    owner = DriveOwner(device, [{"present": ("OPT_A",)}, {"present": ("OPT_B",)}])
    s.main = owner  # type: ignore[assignment]  (recording double stands in for ModuleBase)
    # target "b": tick1 active is a -> click b; tick2 active b -> True
    # (original Setting.set itself returned None; _set_execute is the bool source)
    assert s._set_execute(sort="b") is True
    clicks = [c for c in device.calls if c[0] == "click"]
    assert any("OPT_B" in c for c in clicks)


def test_drive_flows_valid():
    from module.ui.navbar import Navbar, _nav_set_flow
    from module.ui.scroll import Scroll, _scroll_set_flow
    from module.ui.setting import Setting, _setting_flow
    from module.ui.switch import Switch, _sw_set_flow, _sw_wait_flow

    sw = Switch("t")
    sw.add_state("on", _Btn("N1"))
    assert validate_flow(_sw_set_flow(sw, "on")) == []
    assert validate_flow(_sw_wait_flow(sw)) == []

    s = Setting("t")
    s.add_setting("sort", [_Btn("N2")], ["a"], "a")
    assert validate_flow(_setting_flow(s, {"sort": "a"})) == []

    grids = type("G", (), {"buttons": [_Btn("N3")], "_name": "g"})
    nav = Navbar(grids)
    assert validate_flow(_nav_set_flow(nav, 1, None)) == []

    scroll = Scroll((0, 0, 10, 10), (255, 255, 255))
    assert validate_flow(_scroll_set_flow(scroll, 0.5, (-0.05, 0.05), True)) == []


# ---------------------------------------------------------------------------
# Task-level execution (run_task: steps / if / sub-flow / stop)
# ---------------------------------------------------------------------------


def test_run_task_sequence_and_if():
    calls = []
    flags = {"a": True, "b": False}

    def _fa(ctx, args=None, **kw):
        calls.append("a")

    def _fb(ctx, args=None, **kw):
        calls.append("b")

    def _cond_a(ctx, args=None, **kw):
        return flags["a"]

    def _cond_b(ctx, args=None, **kw):
        return flags["b"]

    task = {
        "name": "seq",
        "steps": [
            {"if": {"check": _cond_a, "then": [{"call": _fa}]}},
            {"if": {"check": _cond_b, "then": [{"call": _fb}], "else": [{"call": _fb}]}},
            {"call": _fb},
        ],
    }
    owner = DriveOwner(FakeDevice(), [])
    result = FlowEngine(owner=owner, device=owner.device).run_task(task)
    assert result is None
    assert calls == ["a", "b", "b"]


def test_run_task_stop_value():
    def _cond(ctx, args=None, **kw):
        return True

    task = {
        "name": "stop",
        "steps": [
            {"if": {"check": _cond, "then": [{"stop": 42}]}},
            {"call": lambda ctx, args=None, **kw: None},
        ],
    }
    owner = DriveOwner(FakeDevice(), [])
    result = FlowEngine(owner=owner, device=owner.device).run_task(task)
    assert result == 42


def test_run_task_subflow_runs_on_same_device():
    engine = FlowEngine()
    device = FakeDevice()
    owner = DriveOwner(device, [{"present": ()}])
    seen = []

    def _call(ctx, args=None, **kw):
        seen.append("inner")

    def _check(ctx, args=None, **kw):
        # must run on the same engine/device the task bound
        seen.append(("tick", device.tick))
        return True

    task = {
        "name": "with_flow",
        "steps": [
            {"flow": {
                "name": "inner", "entry": "s",
                "states": {"s": {
                    "exit": {"check": {"custom": _check}, "on_success": {"exit": None}},
                    "rules": [{"name": "r", "check": {"custom": _check}, "action": {"call": _call}}],
                }},
            }},
        ],
    }
    result = engine.run_task(task, owner=owner)
    assert result is None
    assert "inner" in seen


def test_run_task_validation():
    from module.flow.model import validate_task

    assert validate_task({"name": "x", "steps": [{"call": lambda c, a=None, **k: None}]}) == []
    assert "steps" in " ".join(validate_task({"name": "x"}))
    assert validate_task({"name": "x", "steps": [{"unknown": 1}]})
    # if branch with un-callable check
    assert validate_task({"name": "x", "steps": [{"if": {"check": True, "then": []}}]})
    # stop cannot be combined
    assert validate_task({"name": "x", "steps": [{"stop": 1, "call": lambda c, a=None, **k: None}]})


def test_run_task_owner_injection_ctx():
    owner = DriveOwner(FakeDevice(), [])
    captured = {}

    def _call(ctx, args=None, **kw):
        captured["owner"] = ctx.owner

    task = {"name": "ctx", "steps": [{"call": _call}]}
    FlowEngine().run_task(task, owner=owner)
    assert captured["owner"] is owner


# ---------------------------------------------------------------------------
# Session runtime (module.flow.runtime): one engine per process
# ---------------------------------------------------------------------------


def test_runtime_singleton_and_binding():
    from module.flow.runtime import get_runtime, run_flow, set_runtime

    set_runtime(None)
    engine_a = get_runtime()
    engine_b = get_runtime()
    assert engine_a is engine_b

    device = FakeDevice()
    owner = DriveOwner(device, [{"present": ()}])
    run_flow(
        {
            "name": "lazy", "entry": "s",
            "states": {"s": {"exit": {"check": {"custom": lambda c, a=None, **k: True},
                                        "on_success": {"exit": None}},
                              "rules": []}},
        },
        owner=owner,
    )
    assert engine_a.device is device


def test_runtime_task_freebies_wiring(monkeypatch):
    """The pilot: Freebies registry entry resolves to a task flow and the
    app shell binds ONE engine (device/config) as the session runtime."""
    from module.alas import AzurLaneAutoScript
    from module.tasks.registry import TASK_BY_COMMAND, TASK_REGISTRY

    entry = TASK_REGISTRY["Freebies"]
    assert entry.task_flow == "make_freebies_task"
    assert TASK_BY_COMMAND["freebies"] == "Freebies"

    import module.freebies.freebies as fw

    task = getattr(fw, entry.task_flow)()
    assert task["name"] == "freebies"
    assert all(isinstance(s, dict) for s in task["steps"])
    calls = [s["call"] for s in task["steps"] if "call" in s]
    assert any(getattr(c, "__name__", "") == "_freebies_mail" for c in calls)

    # shell.flow_engine: lazily created on first access, bound to the shell's
    # device/config, and registered as the process-wide runtime.
    fake_device = FakeDevice()
    fake_config = type("C", (), {})()
    monkeypatch.setattr(AzurLaneAutoScript, "device", property(lambda self: fake_device))
    monkeypatch.setattr(AzurLaneAutoScript, "config", property(lambda self: fake_config))

    bot = AzurLaneAutoScript("registry_probe")
    engine = bot.flow_engine
    assert engine.device is fake_device
    assert engine.config is fake_config
    from module.flow.runtime import get_runtime

    assert get_runtime() is engine


def test_resolve_task_task_flow_path(monkeypatch):
    """`_resolve_task` routes a task_flow entry through the session engine
    instead of calling the legacy run() method; the task instance is owner."""
    import module.freebies.freebies as fw
    from module.alas import AzurLaneAutoScript

    fake_device = FakeDevice()
    fake_config = type("C", (), {"Emulator_ServerName": "probe"})()
    monkeypatch.setattr(AzurLaneAutoScript, "device", property(lambda self: fake_device))
    monkeypatch.setattr(AzurLaneAutoScript, "config", property(lambda self: fake_config))
    # avoid real Freebies.__init__ side effects
    monkeypatch.setattr(fw.Freebies, "__init__", lambda self, config=None, device=None: None)

    calls = []

    def _fake_run_task(task, *, owner=None, params=None):
        calls.append((task["name"], owner))
        return None

    bot = AzurLaneAutoScript("resolve_probe")
    monkeypatch.setattr(bot.flow_engine, "run_task", _fake_run_task)

    fn = bot._resolve_task("freebies")
    assert fn() is None
    assert calls
    assert calls[0][0] == "freebies"
    assert isinstance(calls[0][1], fw.Freebies)


# ---------------------------------------------------------------------------
# Regression 2026-10-24: on_handled.extend_timeout fired on every rule
# evaluation instead of only on actual handling. With popup groups in the
# loop, every frame reset the state timeout, so timeout-only exits (e.g.
# _no_enemy_searching_flow) became unreachable — the Event task hung until
# the device stuck guard raised GameStuckError, 8 times in a row.
#
# These tests run the real engine + real Timer over a scripted clock
# (0.3s per screenshot, the production interval), so timeout windows are
# deterministic without real waiting.
# ---------------------------------------------------------------------------

import module.base.timer as _base_timer
import module.flow.engine as _flow_engine


class FakeClock:
    def __init__(self):
        self.now = 1000.0  # away from 0: Timer treats _start <= 0 as "not started"


class ClockDevice(FakeDevice):
    """FakeDevice advancing the clock 0.3s per screenshot; a tick cap turns an
    unreachable timeout exit into a loud failure instead of a hung test."""

    def __init__(self, clock, max_ticks=300):
        super().__init__()
        self.clock = clock
        self.max_ticks = max_ticks

    def screenshot(self):
        if self.tick >= self.max_ticks:
            raise AssertionError(
                f"flow exceeded {self.max_ticks} ticks — a timeout-only exit never fired "
                f"(extend_timeout applied on bare evaluation?)"
            )
        super().screenshot()
        self.clock.now += 0.3


class EnemyMapOwner(EnemyOwner):
    """EnemyOwner with per-tick in-map scripting for settle/timeout paths."""

    def __init__(self, device, plan, in_map_plan):
        super().__init__(device, plan)
        self.in_map_plan = in_map_plan
        self.first_in_map_tick = None

    def is_in_map(self):
        tick = max(self.device.tick, 1)
        value = self.in_map_plan[min(tick - 1, len(self.in_map_plan) - 1)]
        if value and self.first_in_map_tick is None:
            self.first_in_map_tick = self.device.tick
        return value


class VoteOnceOwner(EnemyMapOwner):
    """Handles the vote popup exactly once (first in-map frame)."""

    def __init__(self, device, plan, in_map_plan):
        super().__init__(device, plan, in_map_plan)
        self.handled_tick = None

    def handle_vote_popup(self):
        if self.handled_tick is None and self.device.tick >= 2:
            self.handled_tick = self.device.tick
            return True
        return False


def test_no_enemy_searching_flow_exits_on_timeout(monkeypatch):
    """The gate: with popups never handled, the settle wait must still exit
    via on_timeout. Under the regression this looped forever."""
    from module.handler.enemy_searching import _no_enemy_searching_flow

    flow = _no_enemy_searching_flow()
    assert validate_flow(flow) == []
    clock = FakeClock()
    monkeypatch.setattr(_base_timer, "time", lambda: clock.now)
    device = ClockDevice(clock)
    owner = EnemyMapOwner(device, [{"present": ()}], [True] * 100)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    # Timer(1, count=2) -> ~1.2s of settled frames at 0.3s/frame; bounded, not never
    assert device.tick <= 12


def test_no_enemy_searching_flow_popup_extend_on_handled(monkeypatch):
    """A handled popup restarts the settle window; afterwards the flow still
    exits on timeout (extend must not outlive the handling)."""
    from module.handler.enemy_searching import _no_enemy_searching_flow

    flow = _no_enemy_searching_flow()
    assert validate_flow(flow) == []
    clock = FakeClock()
    monkeypatch.setattr(_base_timer, "time", lambda: clock.now)
    device = ClockDevice(clock)
    owner = VoteOnceOwner(device, [{"present": ()}], [True] * 100)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    assert owner.handled_tick is not None
    assert 1 <= device.tick - owner.handled_tick <= 12


def test_enemy_searching_flow_holds_timeout_while_not_in_map(monkeypatch):
    """The 5s countdown only accumulates in map: 6s of loading must not burn
    the window (original `else: timeout.reset()` branch)."""
    from module.handler.enemy_searching import _enemy_searching_flow

    flow = _enemy_searching_flow()
    assert validate_flow(flow) == []
    clock = FakeClock()
    monkeypatch.setattr(_base_timer, "time", lambda: clock.now)
    device = ClockDevice(clock)
    # 20 out-of-map frames (6s of loading) > the 5s window, then settled in map
    owner = EnemyMapOwner(device, [{"present": ()}], [False] * 20 + [True] * 100)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    assert owner.first_in_map_tick is not None
    assert device.tick > owner.first_in_map_tick


def test_after_rule_extend_gated_on_handled(monkeypatch):
    """White-box: _after_rule extends the state timeout only when handled."""
    clock = FakeClock()
    monkeypatch.setattr(_base_timer, "time", lambda: clock.now)
    engine = FlowEngine()
    state = _flow_engine._RunState(name="s")
    state.timeout = _flow_engine._timer(5).start()
    rule = {
        "name": "popup",
        "action": {"call_if": lambda ctx, args: False},
        "on_handled": {"extend_timeout": 1},
    }
    ctx = FlowCtx(device=None, config=None, owner=None)

    bare_start = state.timeout._start
    engine._after_rule(state, rule, rule["action"], ctx, handled=False)
    assert state.timeout._start == bare_start  # bare evaluation: untouched

    clock.now += 1.0
    engine._after_rule(state, rule, rule["action"], ctx, handled=True)
    assert state.timeout._start == clock.now  # handled: restarted
    assert state.timeout.limit == 1


def test_reset_confirm_starvation_regression():
    """A call_if rule evaluated every frame must not starve the exit confirm
    timer when its handler finds nothing to do (2026-11-14 supply-pack buy
    hang: the buy_confirm rule reset _sp_confirm unconditionally, so the
    state could never exit and the task died on the 60s stuck guard)."""
    from module.base.timer import Timer

    device = FakeDevice()
    owner = ScriptedOwner(device, [{"present": ()}])
    confirm = Timer(0.05, count=3).start()
    owner._sp_confirm = confirm  # type: ignore[assignment] (double attaches a real confirm timer)

    def sp_end(ctx, args=None, **kw):
        return confirm.reached()

    def never_handles(ctx, args=None, **kw):
        return False

    flow = _flow({
        "entry": {
            "exit": {"check": {"custom": sp_end}, "on_success": {"exit": True}},
            "rules": [
                {"name": "stub", "action": {"call_if": never_handles},
                 "reset_confirm": "_sp_confirm"},
            ],
            # Backstop: if the timer starves again, the state leaves via the
            # timeout with a sentinel value instead of hanging the suite.
            "on_timeout": {"seconds": 5, "mode": "exit", "value": "timeout"},
        },
    })
    assert FlowEngine(owner=owner, device=device).run(flow) is True


# ---------------------------------------------------------------------------
# Regression 2026-12-25: resource download bar at login was killed by both the
# 180s device stuck guard (GameStuckError -> Restart -> re-download, 3 strikes ->
# worker exit(1)) and the 120s login flow timeout (FlowTimeoutError -> exit(1)).
# ---------------------------------------------------------------------------


def _download_image(bar_width=500, scattered=False):
    import numpy as np

    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    if bar_width:
        img[700:703, 0:bar_width] = (94, 155, 255)
    if scattered:
        # blue-ish pixels away from the left edge / non-contiguous segments
        img[700, 200:215] = (94, 155, 255)
        img[701, 400:415] = (94, 155, 255)
    return img


class _DownloadClockDevice(ClockDevice):
    def __init__(self, clock, image_fn, step=5.0, max_ticks=200):
        super().__init__(clock, max_ticks=max_ticks)
        self.image_fn = image_fn
        self.step = step
        self.image = None

    def screenshot(self):
        super().screenshot()
        self.clock.now += self.step - 0.3
        self.image = self.image_fn(self.tick)


def test_app_login_download_bar_keeps_timeouts_alive(monkeypatch):
    """A 300s download (> 120s flow timeout) must not time out or trip stuck guard;
    once the bar disappears the normal timeout fires again."""
    from module.handler.login import make_app_login

    clock = FakeClock()
    monkeypatch.setattr(_base_timer, "time", lambda: clock.now)
    # bar visible for ticks 1..60 (300s simulated at 5s/tick), gone afterwards
    device = _DownloadClockDevice(clock, lambda tick: _download_image(500 if tick <= 60 else 0), step=5.0)
    owner = ScriptedOwner(device, [{"present": ()}])
    flow = make_app_login(get_ship=False)
    assert validate_flow(flow) == []
    flow["states"]["login"]["on_timeout"] = {"seconds": 120, "count": 10, "mode": "raise"}

    with pytest.raises(FlowTimeoutError):
        FlowEngine(owner=owner, device=device).run(flow)

    clears_during_download = sum(1 for c in device.calls if c[0] == "stuck_record_clear")
    # ticks 1..60 each cleared the stuck timer; after tick 60 no more clears
    assert device.tick > 60, "flow timed out while download bar was still on screen"
    assert clears_during_download == 60, f"expected 60 stuck_record_clear calls, got {clears_during_download}"


def test_app_login_scattered_blue_does_not_reset_timeout(monkeypatch):
    """Non-contiguous blue pixels (< 80px leading run) must NOT keep resetting timeouts."""
    from module.handler.login import make_app_login

    clock = FakeClock()
    monkeypatch.setattr(_base_timer, "time", lambda: clock.now)
    device = _DownloadClockDevice(clock, lambda tick: _download_image(0, scattered=True), step=5.0)
    owner = ScriptedOwner(device, [{"present": ()}])
    flow = make_app_login(get_ship=False)
    flow["states"]["login"]["on_timeout"] = {"seconds": 120, "count": 10, "mode": "raise"}

    with pytest.raises(FlowTimeoutError):
        FlowEngine(owner=owner, device=device).run(flow)

    assert device.tick < 40, f"timeout starved by non-download frame (ticks={device.tick})"
    assert not [c for c in device.calls if c[0] == "stuck_record_clear"]


def test_handle_app_login_converts_flow_timeout_to_game_stuck(monkeypatch):
    """LoginHandler.handle_app_login turns FlowTimeoutError into GameStuckError so
    Scheduler._run restarts the game instead of hitting generic exit(1)."""
    import module.flow.runtime as flow_runtime
    from module.exception import GameStuckError
    from module.handler.login import LoginHandler

    def boom(flow, owner=None, **kw):
        raise FlowTimeoutError("flow timeout at state login")

    from typing import Any, cast

    monkeypatch.setattr(flow_runtime, "run_flow", boom)
    intervals = []
    handler = cast(Any, LoginHandler.__new__(LoginHandler))
    handler.device = SimpleNamespace(
        screenshot_interval_set=lambda *a: intervals.append(a),
        stuck_record_clear=lambda: None,
        click_record_clear=lambda: None,
    )

    with pytest.raises(GameStuckError):
        handler.handle_app_login()

    assert intervals[0] == (1.0,)
    assert intervals[-1] == (), f"screenshot interval not restored: {intervals}"


def test_app_login_buy_skin_give_gift_popup_rule():
    """Upstream d5b140fb7 BUY_SKIN_GIVE_GIFT popup rule wired into make_app_login:
    ticks once via call_if, returns True -> flow continues and exits on page_main."""
    from module.handler.login import make_app_login

    flow = make_app_login(get_ship=False)
    assert validate_flow(flow) == []
    rule_names = [r.get("name") for r in flow["states"]["login"]["rules"]]
    assert "buy_skin_give_gift_popup" in rule_names
    assert rule_names.index("buy_skin_give_gift_popup") < rule_names.index("main_popups")

    device = FakeDevice()
    state = {"dismissed": False, "calls": 0}

    class Owner(ScriptedOwner):
        def handle_buy_skin_give_gift_popup(self):
            state["calls"] += 1
            if not state["dismissed"]:
                state["dismissed"] = True
                return True
            return False

        def ui_page_appear(self, page, offset=(30, 30)):
            # page_main is occluded by the popup until the handler dismisses it
            return state["dismissed"] and super().ui_page_appear(page, offset=offset)

    plan = [{"present": ()}] * 3 + [{"present": ("page_main",)}] * 20
    owner = Owner(device, plan)
    result = FlowEngine(owner=owner, device=device).run(flow)
    assert result is True
    assert state["dismissed"]
    assert state["calls"] >= 2
