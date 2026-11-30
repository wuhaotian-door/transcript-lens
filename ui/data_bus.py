"""统一的数据变更总线 —— 导入/编辑提交后单次通知各页面按需刷新。"""

from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import QObject, Signal

__all__ = ["DataBus"]


class DataBus(QObject):
    """主窗内唯一的数据变更与忙碌状态广播器。"""

    data_changed = Signal(object, int)
    busy_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._revision = 0
        self._busy = False

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def busy(self) -> bool:
        return self._busy

    def publish(self, kinds: Iterable[str]) -> int:
        """递增修订号并只发射一次 ``data_changed``。"""
        self._revision += 1
        self.data_changed.emit(frozenset(str(k) for k in kinds), self._revision)
        return self._revision

    def set_busy(self, flag: bool) -> None:
        """仅在忙碌状态变化时发射 ``busy_changed``。"""
        state = bool(flag)
        if state == self._busy:
            return
        self._busy = state
        self.busy_changed.emit(state)
