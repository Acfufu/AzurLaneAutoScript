from unittest import TestCase
from unittest.mock import patch

from dev_tools import map_extractor
from dev_tools.slpp import slpp


def chapter(*ids, refresh=1):
    return {'id': 123, 'chapter_name': 'T2', 'name': 'test', 'profiles': '', 'boss_refresh': 6, 'enemy_refresh': {0: 1}, 'elite_refresh': {}, 'box_refresh': {}, 'ai_expedition_list': dict(enumerate(ids)), 'ai_refresh': {0: refresh}, 'grids': {i: [i // 9, i % 9, True, int(i == 0)] for i in range(54)}, 'land_based': {}, 'story_refresh_boss': '', 'is_limit_move': 1, 'is_ambush': 0, 'is_air_attack': 0, 'star_require_1': 1, 'star_require_2': 2, 'star_require_3': 3}

class TestSwipeGeometry(TestCase):

    def test_drag_depends_on_y_offset_only(self):
        theme = ['sea', 45, 20, -250, -50, 100, 100, 4, 4]
        baseline = map_extractor.tile_drag_pixels(theme)
        theme[3] -= 200
        assert map_extractor.tile_drag_pixels(theme) == baseline
        theme[4] -= 200
        x, y = map_extractor.tile_drag_pixels(theme)
        assert x > baseline[0]
        assert y > baseline[1]

    def test_distance_survives_invalid_legacy_projection(self):
        theme = ['sea', 75, 20, 0, 0, 100, 100, 4, 4]
        distance, = map_extractor.swipe_config(theme)
        assert distance.startswith('    MAP_SWIPE_DISTANCE = (')

    def test_effective_tile_drag(self):
        import math
        theme = ['sea', 45, 20, -250, -50, 100, 100, 4, 4]
        x, y = map_extractor.tile_drag_pixels(theme)
        assert round(abs(x - 131.64469), 4) == 0
        assert round(abs(y - 93.08686), 4) == 0
        theme[1] = 40
        theme[6] = 110
        x, y = map_extractor.tile_drag_pixels(theme)
        assert abs(y / x - 114 / 104 * math.cos(math.radians(40))) < 1e-06
        sx, sy = map_extractor.tile_drag_pixels(theme, (1920, 1080))
        assert abs(sx - 1.5 * x) < 1e-06
        assert abs(sy - 1.5 * y) < 1e-06

class TestStageUI(TestCase):

    def test_chapter_switch_layouts(self):
        for tabs, suffix in [(('part1', 'part2', 'sp', 'ex'), ''), (('normal', 'advanced', 'sp', 'ex'), ''), (('normal', 'material', 'sp', 'ex'), ''), (('normal', 'sp'), '_SP'), (('normal', 'sp', 'ex'), '_SPEX')]:
            with self.subTest(tabs=tabs):
                maps = {i: {'ui_type': 10, 'on_activity': 7, 'type': 8 if tab in ('sp', 'ex') else 4, 'map_name': 'levelscene_mapselect_' + tab} for i, tab in enumerate(tabs)}
                maps[10] = {**maps[0], 'type': 5}
                maps[11] = {**maps[0], 'on_activity': 8}
                with patch.object(map_extractor, 'EXPEDITION_DATA_BY_MAP', maps):
                    for index in (0, 10, tabs.index('sp')):
                        config = map_extractor.stage_ui_config({'id': 123}, maps[index])
                        switches = [k for k in config if k.startswith('MAP_CHAPTER_SWITCH_')]
                        assert switches == ['MAP_CHAPTER_SWITCH_20241219' + suffix]

    def test_skip_unrecognized_sidebar(self):
        for activity, ui_type, tabs in [(0, 10, ('normal', 'sp')), (7, 9, ('normal', 'sp')), (7, 10, ('sp', 'normal')), (7, 10, ('normal', 'sp', 'other'))]:
            maps = {i: {'ui_type': ui_type, 'on_activity': activity, 'type': 4, 'map_name': 'levelscene_mapselect_' + tab} for i, tab in enumerate(tabs)}
            assert map_extractor.chapter_switch_config(maps[0], maps) is None

    def test_group_selects_difficulty_for_both_members(self):
        groups = slpp.decode('{{101, 121}, {141}}')
        for ui_type in (9, 10, 13, 14, 15):
            data = {'ui_type': ui_type, 'chapterGroups': groups}
            for chapter_id in (101, 121, 141):
                with self.subTest(ui_type=ui_type, chapter_id=chapter_id):
                    config = map_extractor.stage_ui_config({'id': chapter_id}, data)
                    assert config['STAGE_ENTRANCE'] == ['half', '20240725']
                    assert config['MAP_HAS_MODE_SWITCH'] == (chapter_id != 141)

    def test_unknown_layout_or_missing_group(self):
        groups = slpp.decode('{{101, 121}}')
        for ui_type in (1, 99, None):
            data = {'ui_type': ui_type, 'chapterGroups': groups}
            assert map_extractor.stage_ui_config({'id': 101}, data) == {}
        for groups_v in (groups, {}, ''):
            data = {'ui_type': 10, 'chapterGroups': groups_v}
            assert 'MAP_HAS_MODE_SWITCH' not in map_extractor.stage_ui_config({'id': 141}, data)

    def test_inherited_config_overrides_difficulty(self):
        data = {**chapter(1, refresh=0), 'map': 900}
        maps = {900: {'ui_type': 10, 'chapterGroups': slpp.decode('{{111, 112}, {123}}')}}
        with patch.multiple(map_extractor, create=True, MAP_EVENT_LIST={}, EXPEDITION_DATA_BY_MAP=maps):
            source = '\n'.join(map_extractor.MapData(data, None).get_file_lines(False))
        assert 'class Config(ConfigBase):' in source
        assert "STAGE_ENTRANCE = ['half', '20240725']" in source
        assert 'MAP_HAS_MODE_SWITCH = False' in source

class TestStageLimit(TestCase):

    def test_generated_one_time_stage(self):
        for count, hide, progress, expected in [(1, 0, 100, True), (0, 1, 100, True), (0, 1, 50, False), (0, 0, 100, False), (2, 0, 100, False)]:
            with self.subTest(count=count, hide=hide, progress=progress):
                data = {**chapter(1, refresh=0), 'count': count, 'progress_boss': progress}
                settings = {data['id']: {'hide': hide}} if hide else {}
                with patch.multiple(map_extractor, create=True, MAP_EVENT_LIST={}, CHAPTER_SETTING=settings):
                    lines = map_extractor.MapData(data, None).get_file_lines(False)
                assert f'    MAP_IS_ONE_TIME_STAGE = {expected}' in lines
                assert not any('STAGE_INCREASE_AB' in line for line in lines)

class TestSirenConfig(TestCase):

    def generate(self, data, loop=None):
        expeditions = {2: {'type': 95, 'icon_type': 1, 'icon': 'zl1', 'ai_mov': 2}, 3: {'type': 98, 'icon_type': 2, 'icon': 'sairenhangmu_i', 'ai_mov': 3}, 5: {'type': 95, 'icon_type': 1, 'icon': 'zl1', 'ai_mov': 0}, 4: {'type': 95, 'icon_type': 2, 'icon': 'fengfan_lingti_boss02', 'ai_mov': 2}}
        with patch.multiple(map_extractor, create=True, MAP_EVENT_LIST={}, EXPECTATION_DATA=expeditions):
            stage = map_extractor.MapData(data, loop)
        source = '\n'.join(stage.get_file_lines(False))
        compile(source, 't2.py', 'exec')
        return source

    def test_swipe_uses_local_theme_even_for_inherited_config(self):
        data = chapter(2)
        data['theme'] = slpp.decode('{"sea",45,20,-296,-360,100,100,4,4,""}')
        source = self.generate(data)
        assert 'class Config(ConfigBase):' in source
        assert 'MAP_SWIPE_DISTANCE = (152.350, 107.727)' in source
        assert 'MAP_SWIPE_MULTIPLY = (1.250, 1.277)' in source
        assert 'MAP_SWIPE_MULTIPLY_MINITOUCH = (1.209, 1.235)' in source
        assert 'MAP_SWIPE_MULTIPLY_MAATOUCH = (1.174, 1.198)' in source
        data['theme'][4] = -147
        source = self.generate(data)
        assert 'MAP_SWIPE_DISTANCE = (137.492, 97.221)' in source
        assert 'MAP_SWIPE_MULTIPLY_MINITOUCH = (1.091, 1.114)' in source

    def test_missing_or_invalid_theme(self):
        data = chapter(2)
        assert 'MAP_SWIPE_DISTANCE = None' in self.generate(data)
        for theme in ({}, {1: 45}, ['sea', 45, 0, 0, 0, 100, 100, 4, 4]):
            data['theme'] = theme
            assert 'MAP_SWIPE_DISTANCE = None' in self.generate(data)

    def test_preinstalled_sirens_without_ai_refresh(self):
        data = chapter(1, refresh=0)
        for grid in data['grids'].values():
            grid[0] += 3
            grid[1] += 4
        events = {123: {'event_list': {0: 936}, 'event_list_loop': {0: 936}}}
        effect = slpp.decode('{"enemy", {{2084301, {4, 6}}, {101, {4, 7}}}}')
        template = {936: {'preinstall': 3, 'effect': {0: effect}}}
        expeditions = {2084301: {'type': 98, 'icon_type': 2, 'icon': 'kaiersheng_alter', 'ai_mov': 2}, 101: {'type': 1, 'icon_type': 1}}
        with patch.multiple(map_extractor, create=True, MAP_EVENT_LIST=events, MAP_EVENT_TEMPLATE=template, EXPECTATION_DATA=expeditions):
            stage = map_extractor.MapData(data, data)
        assert stage.spawn_data[0] == {'battle': 0, 'enemy': 2, 'siren': 1}
        assert stage.spawn_data_loop is None
        assert stage.map_data[2, 1] == 'MS'
        assert stage.map_data[3, 1] == 'ME'
        assert stage.MAP_HAS_SIREN
        assert not stage.MAP_HAS_MOVABLE_ENEMY
        source = '\n'.join(stage.get_file_lines(False))
        compile(source, 't2.py', 'exec')
        assert 'C2.is_siren = True  # kaiersheng_alter' in source
        assert "MAP_SIREN_TEMPLATE = ['KersaintAlter']" in source
        assert source.count('self.clear_siren()') == 2

    def test_preinstalled_siren_in_clear_mode_only(self):
        data = chapter(1, refresh=0)
        events = {123: {'event_list': {}, 'event_list_loop': {0: 936}}}
        template = {936: {'preinstall': 3, 'effect': {0: slpp.decode('{"enemy", {{3, {1, 2}}}}')}}}
        with patch.multiple(map_extractor, create=True, MAP_EVENT_LIST=events, MAP_EVENT_TEMPLATE=template, EXPECTATION_DATA={3: {'type': 98, 'icon': 'elite'}}):
            stage = map_extractor.MapData(data, data)
        assert stage.MAP_SIREN_TEMPLATE == ['elite']
        assert 'siren' not in stage.spawn_data[0]
        assert stage.spawn_data_loop[0]['siren'] == 1
        assert 'C2.is_siren = self.map_is_clear_mode  # elite' in '\n'.join(stage.get_file_lines(False))

    def test_marker_only(self):
        source = self.generate(chapter(2))
        assert 'MAP_SIREN_TEMPLATE = []' in source
        assert 'MAP_SIREN_HAS_BOSS_ICON_SMALL = True' in source
        assert 'MAP_HAS_SIREN = True' in source
        assert 'MOVABLE_ENEMY_TURN = (2,)' in source
        assert source.count('self.clear_siren()') == 2

    def test_stationary_siren(self):
        source = self.generate(chapter(5))
        assert 'MAP_HAS_SIREN = True' in source
        assert 'MAP_HAS_MOVABLE_ENEMY = False' in source
        assert 'MOVABLE_ENEMY_TURN = (0,)' not in source

    def test_spine_models(self):
        source = self.generate(chapter(3, 4))
        assert "MAP_SIREN_TEMPLATE = ['CV', 'TempestaGhostBoss02']" in source
        assert 'MAP_SIREN_HAS_BOSS_ICON_SMALL = False' in source

    def test_only_unmarked_type_95_needs_a_template(self):
        source = self.generate(chapter(2, 4))
        assert "MAP_SIREN_TEMPLATE = ['TempestaGhostBoss02']" in source
        assert 'MAP_SIREN_HAS_BOSS_ICON_SMALL = True' in source

    def test_mixed_clear_mode(self):
        source = self.generate(chapter(2), chapter(2, 3, 3))
        assert "MAP_SIREN_TEMPLATE = ['CV']" in source
        assert 'MAP_SIREN_HAS_BOSS_ICON_SMALL = True' in source
        assert 'MOVABLE_ENEMY_TURN = (2, 3)' in source

    def test_no_spawn_overrides_first_stage(self):
        source = self.generate(chapter(1), chapter(2, refresh=0))
        assert 'MAP_HAS_SIREN = False' in source
        assert 'MAP_SIREN_HAS_BOSS_ICON_SMALL = False' in source
        assert 'MAP_HAS_MOVABLE_ENEMY = False' in source
        assert 'self.clear_siren()' not in source
