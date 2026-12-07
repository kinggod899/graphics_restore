"""恢复画质插件的设置页。

这里放「兜底档位」「兜底语言」和「只用兜底档位」开关：正常情况下恢复成
「自动简繁切换」或「降低游戏画质」记下的原始设置，只有记录缺失时才用兜底值。
开关打开后一律按兜底值恢复，不再读前置插件的记录。
页面下方会显示当前读到的快照来源、原始设置和这次实际会用哪套值，方便对照。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QVBoxLayout, QWidget
from qfluentwidgets import CaptionLabel, FluentIcon

from one_dragon.base.config.config_item import ConfigItem
from one_dragon.utils.log_utils import log
from one_dragon_qt.services.app_setting.app_setting_provider import GroupIdMixin
from one_dragon_qt.utils.config_utils import get_prop_adapter
from one_dragon_qt.widgets.setting_card.combo_box_setting_card import (
    ComboBoxSettingCard,
)
from one_dragon_qt.widgets.setting_card.switch_setting_card import SwitchSettingCard
from one_dragon_qt.widgets.vertical_scroll_interface import VerticalScrollInterface

from . import const
from .config import GraphicsRestoreConfig
from .graphics_restore_snapshot import LANG_SWITCH_APP_ID, LOW_APP_ID, LowSnapshotReader

if TYPE_CHECKING:
    from one_dragon.base.operation.one_dragon_context import OneDragonContext


# 下拉选项必须和游戏内文字一一对应
LANGUAGE_OPTIONS: list[ConfigItem] = [
    ConfigItem('不切换（仅按原始记录）', ''),
    ConfigItem('简体中文', '简体中文'),
    ConfigItem('繁體中文', '繁體中文'),
]
FPS_OPTIONS: list[ConfigItem] = [
    ConfigItem('30 帧', '30'),
    ConfigItem('60 帧', '60'),
    ConfigItem('无限制', '无限制'),
]
RENDER_SCALE_OPTIONS: list[ConfigItem] = [
    ConfigItem('0.8', '0.8'),
    ConfigItem('1.0', '1.0'),
    ConfigItem('1.2', '1.2'),
]
ANTIALIAS_OPTIONS: list[ConfigItem] = [
    ConfigItem('关闭', '关闭'),
    ConfigItem('TAA', 'TAA'),
    ConfigItem('SMAA', 'SMAA'),
]
FONT_OPTIONS: list[ConfigItem] = [
    ConfigItem('推荐方案', '推荐方案'),
    ConfigItem('全局粗体', '全局粗体'),
    ConfigItem('全局细体', '全局细体'),
]


class GraphicsRestoreSettingInterface(VerticalScrollInterface, GroupIdMixin):
    """恢复画质与语言的独立设置页。"""

    def __init__(self, ctx: OneDragonContext, parent: QWidget | None = None) -> None:
        super().__init__(
            content_widget=None,
            object_name='graphics_restore_setting_interface',
            nav_text_cn='恢复游戏画质',
            parent=parent,
        )
        self.ctx: OneDragonContext = ctx
        self.config: GraphicsRestoreConfig | None = None
        self.fallback_only_opt: SwitchSettingCard | None = None
        self.language_opt: ComboBoxSettingCard | None = None
        self.fps_opt: ComboBoxSettingCard | None = None
        self.render_scale_opt: ComboBoxSettingCard | None = None
        self.antialias_opt: ComboBoxSettingCard | None = None
        self.font_opt: ComboBoxSettingCard | None = None
        self.snapshot_label: CaptionLabel | None = None

    def get_content_widget(self) -> QWidget:
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        intro = CaptionLabel(
            '正常情况下恢复成「自动简繁切换」或「降低游戏画质」第一次运行时记下的设置，'
            '只有那份记录缺失时才用下面这些兜底值（支持简体中文与繁體中文界面）。',
            widget,
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.fallback_only_opt = SwitchSettingCard(
            icon=FluentIcon.SYNC,
            title='只用兜底档位',
            content='打开后不读前置插件记录了什么，每次都按下面设定恢复',
        )
        self.fallback_only_opt.value_changed.connect(self._on_option_changed)
        layout.addWidget(self.fallback_only_opt)

        self.language_opt = ComboBoxSettingCard(
            icon=FluentIcon.LANGUAGE,
            title='兜底游戏语言',
            content='没有原始语言记录（或开启只用兜底档位）时恢复成的语言；不切换则保持现状',
            options_list=LANGUAGE_OPTIONS,
        )
        self.language_opt.value_changed.connect(self._on_option_changed)
        layout.addWidget(self.language_opt)

        self.fps_opt = ComboBoxSettingCard(
            icon=FluentIcon.SPEED_HIGH,
            title='兜底帧率',
            content='没有原始记录时恢复成这一档',
            options_list=FPS_OPTIONS,
        )
        self.fps_opt.value_changed.connect(self._on_option_changed)
        layout.addWidget(self.fps_opt)

        self.render_scale_opt = ComboBoxSettingCard(
            icon=FluentIcon.ZOOM,
            title='兜底渲染精度',
            content='没有原始记录时恢复成这一档',
            options_list=RENDER_SCALE_OPTIONS,
        )
        self.render_scale_opt.value_changed.connect(self._on_option_changed)
        layout.addWidget(self.render_scale_opt)

        self.antialias_opt = ComboBoxSettingCard(
            icon=FluentIcon.BRUSH,
            title='兜底抗锯齿',
            content='没有原始记录时恢复成这一档',
            options_list=ANTIALIAS_OPTIONS,
        )
        self.antialias_opt.value_changed.connect(self._on_option_changed)
        layout.addWidget(self.antialias_opt)

        self.font_opt = ComboBoxSettingCard(
            icon=FluentIcon.FONT,
            title='兜底字体',
            content='没有原始记录时恢复成这一档',
            options_list=FONT_OPTIONS,
        )
        self.font_opt.value_changed.connect(self._on_option_changed)
        layout.addWidget(self.font_opt)

        self.snapshot_label = CaptionLabel('正在读取原始档位记录…', widget)
        self.snapshot_label.setWordWrap(True)
        layout.addWidget(self.snapshot_label)

        layout.addStretch(1)
        return widget

    def on_interface_shown(self) -> None:
        super().on_interface_shown()

        self.config = self.ctx.run_context.get_config(
            app_id=const.APP_ID,
            instance_idx=self.ctx.current_instance_idx,
            group_id=self.group_id,
        )
        self.fallback_only_opt.init_with_adapter(
            get_prop_adapter(self.config, 'use_fallback_only')
        )
        self.language_opt.init_with_adapter(
            get_prop_adapter(self.config, 'fallback_language')
        )
        self.fps_opt.init_with_adapter(get_prop_adapter(self.config, 'fallback_fps'))
        self.render_scale_opt.init_with_adapter(
            get_prop_adapter(self.config, 'fallback_render_scale')
        )
        self.antialias_opt.init_with_adapter(
            get_prop_adapter(self.config, 'fallback_antialias')
        )
        self.font_opt.init_with_adapter(get_prop_adapter(self.config, 'fallback_font'))
        self._update_snapshot_display()

    def _on_option_changed(self, *_: object) -> None:
        """选项变化时刷新下方说明，让人立刻看到这次会用哪套值。"""
        self._update_snapshot_display()

    def _update_snapshot_display(self) -> None:
        """显示前置插件记下的原始设置，以及这次实际会用哪套值。"""
        if self.snapshot_label is None or self.config is None:
            return

        if self.config.use_fallback_only:
            self.snapshot_label.setText(
                f'已开启「只用兜底档位」：这次会恢复成帧率 {self.config.fallback_fps} / '
                f'渲染精度 {self.config.fallback_render_scale} / '
                f'抗锯齿 {self.config.fallback_antialias} / '
                f'字体 {self.config.fallback_font} / '
                f'语言 {self.config.fallback_language or "不切换"}，不读前置插件的记录'
            )
            return

        try:
            snapshot = LowSnapshotReader(
                low_data_dir=self.ctx.get_plugin_data_dir(LOW_APP_ID),
                lang_switch_data_dir=self.ctx.get_plugin_data_dir(LANG_SWITCH_APP_ID),
            )
        except Exception:
            log.warning('读不到前置插件的快照', exc_info=True)
            self.snapshot_label.setText('没有找到前置插件快照，会直接使用上面的兜底档位与兜底语言')
            return

        if not snapshot.has_snapshot:
            self.snapshot_label.setText('尚未记录原始设置，会直接使用上面的兜底档位与兜底语言')
            return

        source_text = snapshot.source_label or '前置插件'
        self.snapshot_label.setText(
            f'当前原始设置（来自「{source_text}」）：帧率 {snapshot.original_fps or "未记录"} / 渲染精度 '
            f'{snapshot.original_render_scale or "未记录"} / 抗锯齿 {snapshot.original_antialias or "未记录"} / '
            f'字体 {snapshot.original_font or "未记录（不恢复字体）"} / '
            f'语言 {snapshot.original_language or "未记录（不恢复语言）"}'
            f'（{snapshot.snapshot_date} 记录，可在「{source_text}」的设置页里清空）'
        )
