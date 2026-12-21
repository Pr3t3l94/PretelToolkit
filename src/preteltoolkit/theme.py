"""Aspecto de PretelToolkit: 'telemetría táctica' (modo oscuro, un único acento rojo,
monoespaciada, esquinas rectas y líneas de 1 px)."""
from __future__ import annotations

import ctypes

from tkinter import Tk, ttk

BG = "#0A0A0A"      # CRT apagado
PANEL = "#121212"
FG = "#EAEAEA"      # fósforo blanco
DIM = "#8A8A8A"
LINE = "#3A3A3A"
RED = "#E61919"     # único acento
GREEN = "#4AF626"   # solo para el indicador ONLINE
MONO = "Consolas"
HEAVY = "Arial Black"


def apply_theme(root: Tk) -> None:
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        ".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor=LINE,
        lightcolor=BG, darkcolor=BG, troughcolor=PANEL, focuscolor=BG, font=(MONO, 9),
    )
    style.configure("TLabelframe", background=BG, bordercolor=LINE, relief="solid", borderwidth=1)
    style.configure("TLabelframe.Label", background=BG, foreground=FG, font=(MONO, 9, "bold"))
    style.configure("Title.TLabel", font=(HEAVY, 26), foreground=FG)
    style.configure("Meta.TLabel", font=(MONO, 8), foreground=DIM)
    style.configure("Head.TLabel", font=(MONO, 10, "bold"), foreground=FG)
    style.configure("Ok.TLabel", font=(MONO, 9, "bold"), foreground=GREEN)
    style.configure("Err.TLabel", font=(MONO, 9, "bold"), foreground=RED)

    style.configure(
        "TButton", background=PANEL, foreground=FG, bordercolor=FG, lightcolor=PANEL,
        darkcolor=PANEL, borderwidth=1, relief="flat", focuscolor=PANEL, padding=(12, 6),
        font=(MONO, 9, "bold"),
    )
    style.map(
        "TButton",
        background=[("disabled", BG), ("pressed", RED), ("active", FG)],
        foreground=[("disabled", "#555555"), ("active", BG)],
        bordercolor=[("disabled", "#2A2A2A")],
        lightcolor=[("active", FG)], darkcolor=[("active", FG)],
    )
    style.configure(
        "Primary.TButton", background=RED, foreground="#FFFFFF", bordercolor=RED,
        lightcolor=RED, darkcolor=RED,
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", "#3A1010"), ("pressed", "#FFFFFF"), ("active", FG)],
        foreground=[("disabled", "#777777"), ("active", RED), ("pressed", RED)],
        bordercolor=[("disabled", "#3A1010")],
        lightcolor=[("active", FG)], darkcolor=[("active", FG)],
    )

    style.configure(
        "TCheckbutton", background=BG, foreground=FG, font=(MONO, 10),
        indicatorbackground=PANEL, indicatorforeground="#FFFFFF",
        upperbordercolor=FG, lowerbordercolor=FG,
    )
    style.map(
        "TCheckbutton",
        background=[("active", BG)], foreground=[("active", FG)],
        indicatorbackground=[("selected", RED), ("pressed", FG)],
    )
    style.configure(
        "Horizontal.TProgressbar", troughcolor=PANEL, background=RED, bordercolor=LINE,
        lightcolor=RED, darkcolor=RED, thickness=8,
    )
    style.configure(
        "Vertical.TScrollbar", background="#2A2A2A", troughcolor=PANEL, bordercolor=BG,
        arrowcolor=FG, lightcolor="#2A2A2A", darkcolor="#2A2A2A", relief="flat",
    )
    style.map("Vertical.TScrollbar", background=[("active", FG)])

    # Barra de título oscura (Windows 10 20H1+); si no existe, se ignora.
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
    except Exception:
        pass
