"""Global hotkey management for the application."""

from __future__ import annotations

import importlib
import logging
import platform
import threading
import time
from typing import Callable


logger = logging.getLogger(__name__)


class HotkeyManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._registrations = {}
        self._callbacks: dict[str, Callable[[], None]] = {}
        self._backend = "terminal"
        self._keyboard = None
        self._pynput_keyboard = None
        self._pynput_listener = None
        self._pynput_hotkeys: dict[str, Callable[[], None]] = {}
        self._load_backend()

    def _load_backend(self) -> None:
        system = platform.system()
        if system == "Windows":
            try:
                self._keyboard = importlib.import_module("keyboard")
                self._backend = "keyboard"
                logger.info("已启用 keyboard 全局热键后端")
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("加载 keyboard 失败，启用终端回车切换模式: %s", exc)
                self._backend = "terminal"
                return

        if system == "Darwin":
            try:
                self._pynput_keyboard = importlib.import_module("pynput.keyboard")
                self._backend = "pynput"
                logger.info("已启用 pynput 全局热键后端（macOS）")
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("加载 pynput 失败，启用终端回车切换模式: %s", exc)
                self._backend = "terminal"
                return

        if system != "Windows":
            logger.warning("当前平台未配置全局热键后端，启用终端回车切换模式")
            return

    def register(self, combo: str, callback: Callable[[], None]) -> None:
        with self._lock:
            self._callbacks[combo] = callback

            if self._backend == "terminal":
                logger.info("已登记热键 %s（终端模式下按 Enter 触发）", combo)
                return

            if self._backend == "keyboard":
                if combo in self._registrations:
                    logger.warning("热键 %s 已注册，覆盖旧的回调", combo)
                    self._keyboard.remove_hotkey(self._registrations[combo])

                try:
                    hotkey_id = self._keyboard.add_hotkey(combo, callback)
                except Exception as exc:  # noqa: BLE001
                    logger.error("注册热键 %s 失败: %s", combo, exc)
                    raise

                self._registrations[combo] = hotkey_id
                logger.info("已注册热键 %s", combo)
                return

            if self._backend == "pynput":
                normalized_combo = self._normalize_pynput_combo(combo)
                if normalized_combo in self._pynput_hotkeys:
                    logger.warning("热键 %s 已注册，覆盖旧的回调", combo)
                self._pynput_hotkeys[normalized_combo] = callback
                logger.info("已注册全局热键 %s (pynput=%s)", combo, normalized_combo)
                return

    def _normalize_pynput_combo(self, combo: str) -> str:
        parts = [token.strip().lower() for token in combo.split("+") if token.strip()]
        if not parts:
            raise ValueError("空热键组合")

        key_aliases = {
            "ctrl": "<ctrl>",
            "control": "<ctrl>",
            "alt": "<alt>",
            "option": "<alt>",
            "shift": "<shift>",
            "cmd": "<cmd>",
            "command": "<cmd>",
            "win": "<cmd>",
            "windows": "<cmd>",
            "super": "<cmd>",
            "enter": "<enter>",
            "return": "<enter>",
            "space": "<space>",
            "esc": "<esc>",
            "escape": "<esc>",
            "tab": "<tab>",
            "backspace": "<backspace>",
            "delete": "<delete>",
            "home": "<home>",
            "end": "<end>",
            "page_up": "<page_up>",
            "page_down": "<page_down>",
            "up": "<up>",
            "down": "<down>",
            "left": "<left>",
            "right": "<right>",
        }

        normalized: list[str] = []
        for token in parts:
            if token in key_aliases:
                normalized.append(key_aliases[token])
                continue

            if token.startswith("f") and token[1:].isdigit():
                normalized.append(f"<{token}>")
                continue

            if len(token) == 1:
                normalized.append(token)
                continue

            normalized.append(f"<{token}>")

        return "+".join(normalized)

    def _start_pynput_listener(self) -> None:
        if self._pynput_listener is not None:
            return

        if not self._pynput_hotkeys:
            logger.warning("没有已注册的 pynput 热键，回退到终端输入模式")
            self._backend = "terminal"
            return

        try:
            hotkeys = self._pynput_keyboard.GlobalHotKeys(self._pynput_hotkeys)
            hotkeys.start()
            self._pynput_listener = hotkeys
            logger.info("pynput 全局热键监听已启动")
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "启动 pynput 全局热键失败，回退终端输入模式: %s。"
                " 请在 macOS 系统设置中为终端授予“辅助功能”权限后重试。",
                exc,
            )
            self._backend = "terminal"

    def wait(self) -> None:
        if self._backend == "keyboard":
            self._keyboard.wait()
            return

        if self._backend == "pynput":
            self._start_pynput_listener()
            if self._backend == "pynput" and self._pynput_listener is not None:
                self._pynput_listener.join()
                self._pynput_listener = None
            return

        if not self._callbacks:
            logger.warning("没有可用的热键回调，保持运行并等待 Ctrl+C 退出")
            while True:
                time.sleep(3600)

        first_combo = next(iter(self._callbacks.keys()))
        logger.info("终端模式：按 Enter 触发 %s，输入 q 并回车退出", first_combo)
        while True:
            try:
                command = input().strip().lower()
            except EOFError:
                logger.warning("stdin 不可用，无法接收回车事件，请按 Ctrl+C 退出")
                while True:
                    time.sleep(3600)

            if command in {"q", "quit", "exit"}:
                logger.info("收到退出指令")
                return

            for callback in list(self._callbacks.values()):
                try:
                    callback()
                except Exception as exc:  # noqa: BLE001
                    logger.error("执行热键回调失败: %s", exc, exc_info=True)

    def unregister_all(self) -> None:
        with self._lock:
            if self._backend == "keyboard" and self._keyboard is not None:
                for combo, hotkey_id in list(self._registrations.items()):
                    self._keyboard.remove_hotkey(hotkey_id)
                    logger.info("已移除热键 %s", combo)
            if self._backend == "pynput" and self._pynput_listener is not None:
                self._pynput_listener.stop()
                self._pynput_listener = None
                logger.info("已停止 pynput 全局热键监听")
            self._registrations.clear()
            self._pynput_hotkeys.clear()
            self._callbacks.clear()

    def cleanup(self) -> None:
        self.unregister_all()
        # 彻底停止 keyboard 库的所有钩子和监听线程
        if self._backend == "keyboard" and self._keyboard is not None:
            try:
                self._keyboard.unhook_all()
                logger.info("已停止 keyboard 监听线程")
            except Exception as exc:
                logger.warning("停止 keyboard 监听线程失败: %s", exc)
