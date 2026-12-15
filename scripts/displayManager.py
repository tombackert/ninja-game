from typing import Any

import pygame

from scripts import web_runtime
from scripts.config import SCALER
from scripts.logger import get_logger

log = get_logger("display")


class DisplayManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self):
        display_info = pygame.display.Info()
        self.BASE_W = 640
        self.BASE_H = 360
        print(display_info.current_w, display_info.current_h)
        scale_x = display_info.current_w / self.BASE_W
        scale_y = display_info.current_h / self.BASE_H
        scale = min(scale_x, scale_y)
        scale *= SCALER
        if scale < 1:
            scale = 1

        self.WIN_W = int(self.BASE_W * scale)
        self.WIN_H = int(self.BASE_H * scale)

        self.WIN_W = min(self.WIN_W, display_info.current_w)
        self.WIN_H = min(self.WIN_H, display_info.current_h)
        self.scale = self.WIN_W / self.BASE_W


WINDOW_SIZE = (1280, 720)
_vsync_active = False


def vsync_enabled() -> bool:
    """Whether the active window was opened with VSync enabled."""
    return _vsync_active


def apply_window_mode(fullscreen: bool) -> Any:
    """Open (or switch) the game window: 1280x720, or fullscreen.

    Both modes keep the 1280x720 surface and let SDL present it on the GPU
    with VSync (pygame.SCALED, vsync=1; letterboxed in fullscreen). VSync
    prevents mid-screen tearing on SDL's Metal/GPU swapchain, avoids macOS's
    SRCALPHA window surface (alpha 0, where menu scrims/shades overwrite the
    backdrop), and keeps the surface and every cached buffer working across
    mode switches.
    """
    global _vsync_active
    caps = web_runtime.capabilities()
    if caps.gpu_renderer:
        from scripts import gpu_renderer

        gpu_screen = gpu_renderer.init(
            WINDOW_SIZE,
            "Ninja Game",
            fullscreen=fullscreen and caps.can_toggle_fullscreen,
            vsync=not caps.async_frame_pacing,
        )
        if gpu_screen is not None:
            _vsync_active = gpu_renderer.vsync_enabled()
            return gpu_screen
    if not caps.supports_scaled_display:
        _vsync_active = False
        return pygame.display.set_mode(WINDOW_SIZE)
    # SDL keeps the last error message even when nothing failed (the mouse
    # leaves "Unknown touch device id -1, cannot reset"), and set_mode can
    # report that stale message as its own failure. Start from a clean slate.
    pygame.set_error("")
    if fullscreen:
        for vsync in (1, 0):
            try:
                surf = pygame.display.set_mode(WINDOW_SIZE, pygame.SCALED | pygame.FULLSCREEN, vsync=vsync)
                _vsync_active = bool(vsync)
                return surf
            except pygame.error as e:
                if vsync:
                    log.warn("Fullscreen with VSync failed; retrying without VSync", e)
                else:
                    log.warn("Fullscreen failed; staying in the window", e)
    for vsync in (1, 0):
        try:
            surf = pygame.display.set_mode(WINDOW_SIZE, pygame.SCALED, vsync=vsync)
            _vsync_active = bool(vsync)
            return surf
        except pygame.error as e:
            if vsync:
                log.warn("Scaled window with VSync failed; retrying without VSync", e)
            else:
                log.warn("Scaled window failed; falling back to plain window", e)
    _vsync_active = False
    return pygame.display.set_mode(WINDOW_SIZE)
