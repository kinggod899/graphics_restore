"""恢复游戏画质与语言应用。

执行链路：双语传送录像店 → 回到大世界 → 点左上「菜单」开暂停菜单 → 点底部「设置」
→ 确认停在「画面」页签 → 读「自动简繁切换」或「降低游戏画质」留下的快照 → 逐项改回去
→ 切到「其他」页签 → 改字体选项 → 切到「语言」页签 → 恢复游戏语言 → 连点两次返回回到大世界。

兼容简体中文与繁體中文界面。
快照读不到时（没装前置插件 / 从没跑过）用配置里的兜底档位；
打开「只用兜底档位」后不再读快照，一律按兜底配置恢复。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.operation.application import application_const
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from zzz_od.application.zzz_application import ZApplication
from zzz_od.operation.back_to_normal_world import BackToNormalWorld

from . import const
from . import screen as graphics_restore_screen  # 别名避开函数内表示截图的 screen 变量
from .config import GraphicsRestoreConfig
from .graphics_restore_snapshot import LANG_SWITCH_APP_ID, LOW_APP_ID, LowSnapshotReader
from .screen import GraphicsRow
from .transport import BilingualTransportToVideoStore

if TYPE_CHECKING:
    from numpy import ndarray

    from one_dragon.base.geometry.point import Point
    from one_dragon.base.geometry.rectangle import Rect
    from zzz_od.context.zzz_context import ZContext


class GraphicsRestoreApp(ZApplication):
    """把帧率、渲染精度、抗锯齿、字体与游戏语言恢复成前置插件操作前的设置。"""

    def __init__(self, ctx: ZContext) -> None:
        ZApplication.__init__(
            self,
            ctx=ctx,
            app_id=const.APP_ID,
            op_name=const.APP_NAME,
        )
        self.config: GraphicsRestoreConfig = self.ctx.run_context.get_config(
            app_id=const.APP_ID,
            instance_idx=self.ctx.current_instance_idx,
            group_id=application_const.DEFAULT_GROUP_ID,
        )
        # 目标档位在节点里才解析，构造时不碰其它插件的配置
        self.targets: dict[str, str] = {}

    # ─── 通用小工具 ────────────────────────────────────────

    def _click_point(self, point: Point, wait: float) -> None:
        """点一个固定坐标并等界面响应。"""
        self.ctx.controller.click(point, press_time=0.1, pc_alt=True)
        time.sleep(wait)

    def _find_keyword_center(
        self,
        screen: ndarray,
        rect: Rect,
        keywords: tuple[str, ...],
        percent: float = 0.8,
    ) -> Point | None:
        """在指定区域内 OCR 匹配任一简繁关键字，命中返回中心点。"""
        matches = self.ctx.ocr_service.get_ocr_result_list(
            screen, rect=rect, crop_first=True,
        )
        for keyword in keywords:
            for match in matches:
                cleaned = match.data.replace(' ', '').strip()
                if keyword in cleaned or str_utils.find_by_lcs(keyword, cleaned, percent=percent):
                    return match.center
        return None

    def _click_keywords(
        self,
        screen: ndarray,
        rect: Rect,
        keywords: tuple[str, ...],
        percent: float = 0.8,
    ) -> bool:
        """在指定区域内 OCR 找到关键字就点它，找不到返回 False。"""
        center = self._find_keyword_center(screen, rect, keywords, percent=percent)
        if center is None:
            return False
        self.ctx.controller.click(center, press_time=0.1, pc_alt=True)
        return True

    def _has_any_keyword(
        self,
        screen: ndarray,
        rect: Rect,
        keywords: tuple[str, ...],
        percent: float = 0.8,
    ) -> bool:
        return self._find_keyword_center(screen, rect, keywords, percent=percent) is not None

    def _is_in_settings(self, screen: ndarray) -> bool:
        """判断当前画面是否已经在设置界面。"""
        return (
            self._has_any_keyword(screen, graphics_restore_screen.TAB_COLUMN, graphics_restore_screen.RENDER_TAB_KEYWORDS, percent=0.8)
            and (
                self._has_any_keyword(screen, graphics_restore_screen.TAB_COLUMN, graphics_restore_screen.LANGUAGE_TAB_KEYWORDS, percent=0.8)
                or self._has_any_keyword(screen, graphics_restore_screen.TAB_COLUMN, graphics_restore_screen.OTHER_TAB_KEYWORDS, percent=0.8)
            )
        )

    def _find_row_center_y(self, screen: ndarray, row: GraphicsRow) -> int:
        """动态从左侧标签列识别行中心 y，未命中时回退预设坐标。"""
        if row.label_keywords:
            center = self._find_keyword_center(
                screen,
                graphics_restore_screen.LABEL_COLUMN,
                row.label_keywords,
                percent=0.75,
            )
            if center is not None:
                return int(center.y)
        return row.row_cy

    def _read_row_value(self, screen: ndarray, row: GraphicsRow, row_cy: int | None = None) -> str:
        """读一行下拉框的当前值并归一化成规范值，读不到或认不出返回空串。"""
        matches = self.ctx.ocr_service.get_ocr_result_list(
            screen, rect=row.value_rect(row_cy), crop_first=True,
        )
        text = ''.join(match.data for match in sorted(matches, key=lambda item: (item.y, item.x)))
        return row.match_ocr_text(text)

    def _switch_to_tab(
        self,
        tab_name: str,
        tab_keywords: tuple[str, ...],
        tab_point: Point,
        panel_keywords: tuple[str, ...],
        panel_percent: float = 0.8,
    ) -> OperationRoundResult:
        """切到目标设置页签，先用 OCR 点页签文字，再用固定坐标兜底。"""
        screen = self.screenshot()
        if self._has_any_keyword(screen, graphics_restore_screen.LABEL_COLUMN, panel_keywords, percent=panel_percent):
            return self.round_success(f'已在{tab_name}')

        clicked = self._click_keywords(screen, graphics_restore_screen.TAB_COLUMN, tab_keywords, percent=0.8)
        if clicked:
            time.sleep(graphics_restore_screen.MENU_WAIT)
        else:
            self._click_point(tab_point, graphics_restore_screen.MENU_WAIT)

        screen = self.screenshot()
        if self._has_any_keyword(screen, graphics_restore_screen.LABEL_COLUMN, panel_keywords, percent=panel_percent):
            return self.round_success(f'已切到{tab_name}')
        return self.round_retry(f'没切到{tab_name}', wait=1)

    def _apply_row(self, row: GraphicsRow, target: str) -> OperationRoundResult:
        """把一行下拉框改成目标值（兼容简繁展示与归一化比对）。"""
        if target == '':
            return self.round_success(status=f'{row.label} 没有目标值，跳过')
        normalized_target = row.normalize(target)
        if not normalized_target or row.option_index(normalized_target) < 0:
            return self.round_fail(status=f'{row.label} 目标值 {target} 不在可选项里')

        screen = self.screenshot()
        row_cy = self._find_row_center_y(screen, row)
        current = self._read_row_value(screen, row, row_cy)
        if current == normalized_target:
            return self.round_success(status=f'{row.label} 已经是 {normalized_target}')

        self._click_point(row.value_point(row_cy), graphics_restore_screen.DROPDOWN_OPEN_WAIT)
        option_point = row.dropdown_point(normalized_target, row_cy)
        if option_point is None:
            return self.round_fail(status=f'{row.label} 找不到选项 {normalized_target}')
        self._click_point(option_point, graphics_restore_screen.DROPDOWN_PICK_WAIT)
        self._click_point(graphics_restore_screen.BLANK_POINT, graphics_restore_screen.DROPDOWN_CLOSE_WAIT)

        screen = self.screenshot()
        row_cy_after = self._find_row_center_y(screen, row)
        after = self._read_row_value(screen, row, row_cy_after)
        if after == normalized_target:
            return self.round_success(status=f'{row.label} {current} -> {normalized_target}')
        if after == '':
            log.warning(f'{row.label} 改完后读不到当前值，按已改成 {normalized_target} 处理')
            return self.round_success(status=f'{row.label} -> {normalized_target}')
        return self.round_retry(status=f'{row.label} 改动未生效，当前 {after}')

    def _resolve_targets(self) -> None:
        """决定恢复目标：默认读前置插件留下的快照，缺项用兜底配置补。"""
        if self.config.use_fallback_only:
            log.info('已开启「只用兜底档位」，不读前置插件的记录')
            self.targets = {
                'fps': self.config.fallback_fps,
                'render_scale': self.config.fallback_render_scale,
                'antialias': self.config.fallback_antialias,
                'font': self.config.fallback_font,
                'language': self.config.fallback_language,
            }
            return

        try:
            snapshot = LowSnapshotReader(
                low_data_dir=self.ctx.get_plugin_data_dir(LOW_APP_ID),
                lang_switch_data_dir=self.ctx.get_plugin_data_dir(LANG_SWITCH_APP_ID),
            )
        except Exception:
            log.warning('读不到前置插件快照，改用兜底档位与兜底语言', exc_info=True)
            snapshot = None

        has_graphics = snapshot.has_graphics_snapshot if snapshot else False
        self.targets = {
            'fps': (snapshot.original_fps if snapshot else '') or self.config.fallback_fps,
            'render_scale': (
                (snapshot.original_render_scale if snapshot else '')
                or self.config.fallback_render_scale
            ),
            'antialias': (
                (snapshot.original_antialias if snapshot else '')
                or self.config.fallback_antialias
            ),
            'font': self._resolve_optional_snapshot_field(
                snapshot_val=snapshot.original_font if snapshot else '',
                has_graphics_snapshot=has_graphics,
                fallback_val=self.config.fallback_font,
                field_label='字体',
            ),
            'language': self._resolve_optional_snapshot_field(
                snapshot_val=snapshot.original_language if snapshot else '',
                has_graphics_snapshot=has_graphics,
                fallback_val=self.config.fallback_language,
                field_label='语言',
            ),
        }

    @staticmethod
    def _resolve_optional_snapshot_field(
        snapshot_val: str,
        has_graphics_snapshot: bool,
        fallback_val: str,
        field_label: str,
    ) -> str:
        """字体与语言共用的目标解析：快照已有画质记录但该项为空时不动它，否则按快照或兜底值。"""
        if snapshot_val != '':
            return snapshot_val
        if has_graphics_snapshot:
            log.warning(f'快照里没有原始{field_label}（旧记录或未开启该项），本次不恢复{field_label}')
            return ''
        return fallback_val

    # ─── 节点 ─────────────────────────────────────────────

    @operation_node(name='传送录像店', is_start_node=True, screenshot_before_round=False)
    def teleport_to_video_store(self) -> OperationRoundResult:
        """兼容简繁双语传送回录像店房间，避免在勘域中修改语言触发返回登录弹窗。"""
        op = BilingualTransportToVideoStore(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='传送录像店')
    @operation_node(name='回到大世界', screenshot_before_round=False)
    def back_to_world(self) -> OperationRoundResult:
        op = BackToNormalWorld(self.ctx, ensure_normal_world=False)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='回到大世界')
    @operation_node(name='打开暂停菜单', screenshot_before_round=False, node_max_retry_times=5)
    def open_pause_menu(self) -> OperationRoundResult:
        screen = self.screenshot()
        if self._find_keyword_center(
            screen, graphics_restore_screen.PAUSE_BOTTOM_BAR, graphics_restore_screen.PAUSE_MENU_KEYWORDS,
        ) is not None:
            return self.round_success('已在暂停菜单')

        current_screen = self.check_and_update_current_screen(
            screen,
            [graphics_restore_screen.WORLD_SCREEN_NAME, graphics_restore_screen.INVESTIGATION_WORLD_SCREEN_NAME],
        )
        if current_screen == graphics_restore_screen.INVESTIGATION_WORLD_SCREEN_NAME:
            screen_name = graphics_restore_screen.INVESTIGATION_WORLD_SCREEN_NAME
            area_name = graphics_restore_screen.INVESTIGATION_MENU_BUTTON_AREA
        else:
            screen_name = graphics_restore_screen.WORLD_SCREEN_NAME
            area_name = graphics_restore_screen.WORLD_MENU_BUTTON_AREA

        return self.round_by_find_and_click_area(
            screen=screen,
            screen_name=screen_name,
            area_name=area_name,
            success_wait=graphics_restore_screen.MENU_WAIT,
            retry_wait=1,
        )

    @node_from(from_name='打开暂停菜单')
    @operation_node(name='点击设置', screenshot_before_round=False, node_max_retry_times=5)
    def click_settings(self) -> OperationRoundResult:
        screen = self.screenshot()
        if self._is_in_settings(screen):
            return self.round_success('已在设置界面')
        if self._click_keywords(
            screen,
            graphics_restore_screen.PAUSE_BOTTOM_BAR,
            graphics_restore_screen.PAUSE_MENU_KEYWORDS,
        ):
            time.sleep(graphics_restore_screen.MENU_WAIT)
            return self.round_success('已点设置')
        return self.round_retry('暂停菜单里没找到设置', wait=1)

    @node_from(from_name='点击设置')
    @operation_node(name='确认画面页', screenshot_before_round=False, node_max_retry_times=5)
    def ensure_render_tab(self) -> OperationRoundResult:
        return self._switch_to_tab(
            tab_name='画面页',
            tab_keywords=graphics_restore_screen.RENDER_TAB_KEYWORDS,
            tab_point=graphics_restore_screen.RENDER_TAB_POINT,
            panel_keywords=graphics_restore_screen.RENDER_PANEL_KEYWORDS,
            panel_percent=0.8,
        )

    @node_from(from_name='确认画面页')
    @operation_node(name='确定目标档位', screenshot_before_round=False)
    def resolve_targets(self) -> OperationRoundResult:
        self._resolve_targets()
        return self.round_success(f'目标档位 {self.targets}')

    @node_from(from_name='确定目标档位')
    @operation_node(name='恢复帧率', screenshot_before_round=False, node_max_retry_times=3)
    def restore_fps(self) -> OperationRoundResult:
        return self._apply_row(graphics_restore_screen.FPS_ROW, self.targets.get('fps', ''))

    @node_from(from_name='恢复帧率')
    @operation_node(name='恢复渲染精度', screenshot_before_round=False, node_max_retry_times=3)
    def restore_render_scale(self) -> OperationRoundResult:
        return self._apply_row(graphics_restore_screen.RENDER_SCALE_ROW, self.targets.get('render_scale', ''))

    @node_from(from_name='恢复渲染精度')
    @operation_node(name='恢复抗锯齿', screenshot_before_round=False, node_max_retry_times=3)
    def restore_antialias(self) -> OperationRoundResult:
        return self._apply_row(graphics_restore_screen.ANTIALIAS_ROW, self.targets.get('antialias', ''))

    @node_from(from_name='恢复抗锯齿')
    @operation_node(name='切到其他页签', screenshot_before_round=False, node_max_retry_times=5)
    def switch_to_other_tab(self) -> OperationRoundResult:
        """字体在「其他」页。没有目标字体时整段跳过，不白切一次页签。"""
        if self.targets.get('font', '') == '':
            return self.round_success('没有目标字体，跳过')
        return self._switch_to_tab(
            tab_name='其他页',
            tab_keywords=graphics_restore_screen.OTHER_TAB_KEYWORDS,
            tab_point=graphics_restore_screen.OTHER_TAB_POINT,
            panel_keywords=graphics_restore_screen.OTHER_PANEL_KEYWORDS,
            panel_percent=0.8,
        )

    @node_from(from_name='切到其他页签')
    @operation_node(name='恢复字体', screenshot_before_round=False, node_max_retry_times=3)
    def restore_font(self) -> OperationRoundResult:
        return self._apply_row(
            graphics_restore_screen.FONT_ROW, self.targets.get('font', ''),
        )

    @node_from(from_name='恢复字体')
    @operation_node(name='切到语言页签', screenshot_before_round=False, node_max_retry_times=5)
    def switch_to_language_tab(self) -> OperationRoundResult:
        """语言在「语言」页。没有目标语言时整段跳过，不白切一次页签。"""
        if self.targets.get('language', '') == '':
            return self.round_success('没有目标语言，跳过')
        return self._switch_to_tab(
            tab_name='语言页',
            tab_keywords=graphics_restore_screen.LANGUAGE_TAB_KEYWORDS,
            tab_point=graphics_restore_screen.LANGUAGE_TAB_POINT,
            panel_keywords=graphics_restore_screen.LANGUAGE_PANEL_KEYWORDS,
            panel_percent=1.0,
        )

    @node_from(from_name='切到语言页签')
    @operation_node(name='恢复语言', screenshot_before_round=False, node_max_retry_times=3)
    def restore_language(self) -> OperationRoundResult:
        return self._apply_row(
            graphics_restore_screen.LANGUAGE_ROW, self.targets.get('language', ''),
        )

    @node_from(from_name='恢复语言')
    @operation_node(name='返回大世界', screenshot_before_round=False)
    def back_out(self) -> OperationRoundResult:
        self._click_point(graphics_restore_screen.BACK_POINT, graphics_restore_screen.BACK_WAIT)
        self._click_point(graphics_restore_screen.BACK_POINT, graphics_restore_screen.BACK_WAIT)
        op = BackToNormalWorld(self.ctx, ensure_normal_world=False)
        return self.round_by_op_result(op.execute())


def __debug() -> None:
    from zzz_od.context.zzz_context import ZContext

    ctx = ZContext()
    ctx.init()
    ctx.run_context.run_application(
        app_id=const.APP_ID,
        instance_idx=ctx.current_instance_idx,
        group_id=application_const.DEFAULT_GROUP_ID,
    )


if __name__ == '__main__':
    __debug()
