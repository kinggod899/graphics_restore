"""读「自动简繁切换」或「降低游戏画质」留下的全局原始设置快照。

快照读取顺序：
1. plugin_data/auto_language_switch/snapshot.yml（自动简繁切换）
2. plugin_data/graphics_low/graphics_low_snapshot.yml（降低游戏画质）
3. config/graphics_low_snapshot.yml（旧版本降画质兼容路径）

若「自动简繁切换」与「降低游戏画质」的新版快照同时存在且均有效，
取文件修改时间较新的一份；都不存在时回落到兜底配置。
"""

from __future__ import annotations

from pathlib import Path

from one_dragon.base.config.yaml_operator import YamlOperator
from one_dragon.utils import os_utils

LANG_SWITCH_APP_ID: str = 'auto_language_switch'
LANG_SWITCH_FILE_NAME: str = 'snapshot.yml'

LOW_APP_ID: str = 'graphics_low'
FILE_NAME: str = 'graphics_low_snapshot.yml'
LEGACY_DIR: str = 'config'  # 旧版本存放快照的目录，相对一条龙工作目录


class LowSnapshotReader(YamlOperator):
    """只读地打开前置插件记录的快照文件。"""

    def __init__(
        self,
        low_data_dir: Path | None = None,
        lang_switch_data_dir: Path | None = None,
    ) -> None:
        self.source_label: str = ''
        selected_path, selected_label = self._pick_snapshot_path(
            low_data_dir=low_data_dir,
            lang_switch_data_dir=lang_switch_data_dir,
        )
        self.source_label = selected_label
        YamlOperator.__init__(self, str(selected_path))

    @staticmethod
    def _has_valid_content(path: Path) -> bool:
        if not path.is_file():
            return False
        op = YamlOperator(str(path))
        return bool(op.get('original_fps', '') or op.get('original_language', ''))

    @classmethod
    def _pick_snapshot_path(
        cls,
        low_data_dir: Path | None,
        lang_switch_data_dir: Path | None,
    ) -> tuple[Path, str]:
        candidates: list[tuple[str, Path]] = []

        if lang_switch_data_dir is not None:
            candidates.append(('自动简繁切换', Path(lang_switch_data_dir) / LANG_SWITCH_FILE_NAME))
        elif low_data_dir is not None:
            candidates.append(('自动简繁切换', Path(low_data_dir).parent / LANG_SWITCH_APP_ID / LANG_SWITCH_FILE_NAME))

        if low_data_dir is not None:
            candidates.append(('降低游戏画质', Path(low_data_dir) / FILE_NAME))

        legacy_path = Path(os_utils.get_path_under_work_dir(LEGACY_DIR, FILE_NAME))
        candidates.append(('降低游戏画质', legacy_path))

        valid_entries: list[tuple[float, str, Path]] = []
        for label, path in candidates:
            if cls._has_valid_content(path):
                valid_entries.append((path.stat().st_mtime, label, path))

        if valid_entries:
            valid_entries.sort(key=lambda item: item[0], reverse=True)
            _, best_label, best_path = valid_entries[0]
            return best_path, best_label

        default_path = (
            Path(low_data_dir) / FILE_NAME
            if low_data_dir is not None
            else legacy_path
        )
        return default_path, ''

    @property
    def original_fps(self) -> str:
        """原始帧率，空串表示没有记录。"""
        return self.get('original_fps', '')

    @property
    def original_render_scale(self) -> str:
        """原始渲染精度，空串表示没有记录。"""
        return self.get('original_render_scale', '')

    @property
    def original_antialias(self) -> str:
        """原始抗锯齿，空串表示没有记录。"""
        return self.get('original_antialias', '')

    @property
    def original_font(self) -> str:
        """原始字体选项，空串表示没有记录。"""
        return self.get('original_font', '')

    @property
    def original_language(self) -> str:
        """原始游戏语言，空串表示没有记录。"""
        return self.get('original_language', '')

    @property
    def snapshot_date(self) -> str:
        """记录日期，空串表示没有记录。"""
        return self.get('snapshot_date', '')

    @property
    def has_graphics_snapshot(self) -> bool:
        """是否存在画质原始记录（用于区分旧快照和纯语言快照）。"""
        return self.original_fps != ''

    @property
    def has_snapshot(self) -> bool:
        """是否有可用的原始设置记录（画质或语言任一非空）。"""
        return self.original_fps != '' or self.original_language != ''
