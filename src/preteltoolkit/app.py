"""PretelToolkit: herramienta de técnico post-formateo para Windows."""
from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
import webbrowser
from tkinter import (
    BOTH,
    END,
    LEFT,
    RIGHT,
    VERTICAL,
    BooleanVar,
    Canvas,
    Frame,
    PhotoImage,
    StringVar,
    Text,
    Tk,
    Toplevel,
    messagebox,
    ttk,
)

from . import config, detection, downloads, installer, logs, runtime, theme, winutil
from .models import Preset, Program, SystemInfo


def _is_descendant(widget, ancestor) -> bool:
    current = widget
    while current is not None:
        if current is ancestor:
            return True
        current = getattr(current, "master", None)
    return False


class SetupPCApp:
    def __init__(self) -> None:
        logs.start_session_log()
        self.root = Tk()
        self.root.withdraw()  # sin parpadeo mientras se aplica el tema
        self.root.title(f"{runtime.APP_TITLE} v{runtime.APP_VERSION}")
        self.root.geometry("1040x780")
        self.root.minsize(920, 660)
        theme.apply_theme(self.root)
        self._set_window_icon()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._closing = False
        self._refreshing = False
        self._ui_queue: queue.Queue = queue.Queue()
        self._busy_widgets: list = []
        self._program_checkbuttons: list = []
        self._info_vars: dict[str, StringVar] = {}

        # La ventana aparece enseguida; la detección del equipo corre en segundo plano.
        self._splash = ttk.Label(
            self.root,
            text=">>> INICIANDO PRETELTOOLKIT\n[ DETECTANDO EL EQUIPO ]",
            font=(theme.MONO, 12, "bold"),
            justify="center",
            padding=40,
        )
        self._splash.pack(expand=True)
        self.root.deiconify()

        self.programs, self.presets, self.download_dir = config.load_config()
        self.system_info = SystemInfo()
        self.gpu_names: list[str] = []
        self.vars: dict[str, BooleanVar] = {}
        self.running = False
        self.cancel_event = threading.Event()
        self._use_winget = False
        self._init_result: dict = {}
        self._init_thread = threading.Thread(target=self._detect_in_background, daemon=True)
        self._init_thread.start()
        self.root.after(150, self._poll_init)
        self.root.after(50, self._poll_queue)

    # ------------------------------------------------------------------ #
    # Hilo -> interfaz (todo lo que toca Tk se ejecuta en el hilo principal)
    # ------------------------------------------------------------------ #

    def _post(self, callback) -> None:
        if not self._closing:
            self._ui_queue.put(callback)

    def _poll_queue(self) -> None:
        if self._closing:
            return
        try:
            while True:
                callback = self._ui_queue.get_nowait()
                try:
                    callback()
                except Exception as exc:  # la interfaz nunca debe caerse por un callback
                    logs.log_message(f"Error en la interfaz: {exc}")
        except queue.Empty:
            pass
        if not self._closing:
            self.root.after(50, self._poll_queue)

    def _on_close(self) -> None:
        if self.running:
            if not messagebox.askyesno(
                "Salir",
                "Hay una tarea en curso. ¿Seguro que quieres salir?\n"
                "Se cancelará en cuanto sea posible.",
            ):
                return
            self.cancel_event.set()
        self._closing = True
        try:
            self.root.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Arranque y detección inicial
    # ------------------------------------------------------------------ #

    def _detect_in_background(self) -> None:
        try:
            self._init_result["info"] = detection.detect_system_info()
        except Exception as exc:
            self._init_result["error"] = exc
        self._init_result["winget"] = installer.winget_available()

    def _poll_init(self) -> None:
        if self._closing:
            return
        if self._init_thread.is_alive():
            self.root.after(150, self._poll_init)
            return
        info = self._init_result.get("info")
        if info is None:
            info = detection.fallback_system_info()
        self.system_info = info
        self.gpu_names = info.gpus
        self.prefer_winget = BooleanVar(value=bool(self._init_result.get("winget")))
        self._splash.destroy()
        self._build_ui()
        self._log_startup()
        error = self._init_result.get("error")
        if error:
            self.append_log(f"AVISO: la detección del equipo falló: {error}")

    def _set_window_icon(self) -> None:
        icon_path = runtime.BASE_DIR / "assets" / "icon.ico"
        if icon_path.exists():
            try:
                self.root.iconbitmap(default=str(icon_path))
            except Exception:
                pass
        png_path = runtime.BASE_DIR / "assets" / "icon.png"
        if png_path.exists():
            try:
                self._icon_img = PhotoImage(file=str(png_path))
                self.root.iconphoto(True, self._icon_img)
            except Exception:
                return

    def _log_startup(self) -> None:
        info = self.system_info
        self.append_log(f"Iniciado {runtime.APP_TITLE} v{runtime.APP_VERSION}")
        self.append_log(f"Windows: {info.os_display} · {info.arch}")
        self.append_log(f"CPU: {info.cpu or '—'}")
        self.append_log(f"RAM: {info.ram_gb} GB" if info.ram_gb else "RAM: —")
        self.append_log(f"GPU: {detection.gpu_vendor_label(info.gpus)}")
        if info.gpus:
            for gpu in info.gpus:
                self.append_log(f"  · {gpu}")
        self.append_log(f"Disco: {info.disk_summary}")
        self.append_log(f"Internet: {'conectado' if info.internet else 'SIN CONEXIÓN'}")
        self.append_log(f"Admin: {'sí' if info.admin else 'no'}")
        self.append_log(f"winget: {'disponible' if installer.winget_available() else 'no disponible'}")
        session_log = logs.current_session_log()
        if session_log:
            self.append_log(f"Log: {session_log.name}")
        for warning in config.config_warnings():
            self.append_log(f"AVISO software.json: {warning}")

    # ------------------------------------------------------------------ #
    # Construcción de la interfaz
    # ------------------------------------------------------------------ #

    def _build_scrollable_list(self, parent: ttk.Frame) -> None:
        container = ttk.Frame(parent)
        container.pack(fill=BOTH, expand=True)

        canvas = Canvas(container, bg=theme.BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(container, orient=VERTICAL, command=canvas.yview)
        self.list_inner = ttk.Frame(canvas)
        self.list_inner.columnconfigure(0, weight=1)
        self._list_canvas = canvas

        self.list_inner.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        window = canvas.create_window((0, 0), window=self.list_inner, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=LEFT, fill=BOTH, expand=True)
        scrollbar.pack(side=RIGHT, fill="y")

        def _on_mousewheel(event):
            # Solo desplaza la lista si el cursor está sobre ella (no sobre el registro
            # ni sobre ventanas secundarias). Se enlaza en la ventana principal en vez
            # de bind_all: así no afecta a los Toplevel ni deja un enlace global.
            if _is_descendant(event.widget, canvas):
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
                return "break"
            return None

        self.root.bind("<MouseWheel>", _on_mousewheel, add="+")
        self._populate_program_list()

    def _populate_program_list(self, preserve_selection: bool = False) -> None:
        selected = (
            {pid for pid, var in self.vars.items() if var.get()} if preserve_selection else set()
        )
        for child in self.list_inner.winfo_children():
            child.destroy()
        self.vars = {}
        self._program_checkbuttons = []

        categories: dict[str, list[Program]] = {}
        for program in self.programs:
            categories.setdefault(program.category, []).append(program)

        row = 0
        for category in sorted(categories.keys()):
            ttk.Label(
                self.list_inner, text=f">>> {category.upper()}", style="Head.TLabel"
            ).grid(row=row, column=0, sticky="w", pady=(14, 3), padx=4)
            row += 1
            Frame(self.list_inner, bg=theme.LINE, height=1).grid(
                row=row, column=0, sticky="ew", padx=4
            )
            row += 1
            for program in categories[category]:
                var = BooleanVar(value=program.id in selected)
                self.vars[program.id] = var
                item = ttk.Frame(self.list_inner)
                item.grid(row=row, column=0, sticky="w", padx=(12, 0), pady=(4, 0))
                check = ttk.Checkbutton(item, text=program.name, variable=var)
                check.pack(side=LEFT)
                self._program_checkbuttons.append(check)

                tags: list[str] = []
                if program.winget_id:
                    tags.append("auto-update")
                if program.recommended:
                    tags.append("recomendado")
                if program.portable:
                    tags.append("portable")
                color = theme.DIM
                status = detection.gpu_status(program, self.gpu_names)
                if status == "ok":
                    tags.append("[GPU detectada]")
                    color = theme.FG
                elif status == "manual":
                    tags.append("[GPU detectada: descarga manual]")
                    color = theme.FG
                elif status == "legacy":
                    tags.append("[GPU antigua: sin soporte, descarga manual]")
                    color = theme.RED
                elif status == "other":
                    tags.append("[otra GPU]")
                if tags:
                    ttk.Label(
                        item,
                        text="  " + " · ".join(tags).upper(),
                        foreground=color,
                        font=(theme.MONO, 8),
                    ).pack(side=LEFT)
                row += 1
                if program.description:
                    ttk.Label(
                        self.list_inner,
                        text=f"      {program.description}",
                        foreground=theme.DIM,
                        font=(theme.MONO, 8),
                        wraplength=860,
                    ).grid(row=row, column=0, sticky="w", padx=(28, 8))
                    row += 1

        if self.running:
            for check in self._program_checkbuttons:
                check.config(state="disabled")

    def _build_ui(self) -> None:
        pad = 14

        # --- cabecera: título macro + metadatos, y regla roja gruesa ---
        header = Frame(self.root, bg=theme.BG)
        header.pack(fill="x", padx=pad, pady=(12, 0))
        ttk.Label(header, text="PRETELTOOLKIT", style="Title.TLabel").pack(side=LEFT)
        ttk.Label(
            header,
            text=f"REV {runtime.APP_VERSION}  ®\nHERRAMIENTA DE TÉCNICO POST-FORMATEO",
            style="Meta.TLabel",
            justify=RIGHT,
        ).pack(side=RIGHT, anchor="s")
        Frame(self.root, bg=theme.RED, height=3).pack(fill="x", padx=pad, pady=(6, 8))

        # --- PC detectado: tabla clave/valor + indicadores de estado ---
        detect = ttk.LabelFrame(self.root, text="[ PC DETECTADO ]", padding=(10, 8))
        detect.pack(fill=BOTH, padx=pad, pady=(0, 8))
        detect.columnconfigure(1, weight=1)

        for key in ("windows", "cpu", "ram", "gpu", "disk"):
            self._info_vars[key] = StringVar(value="")
        rows = [
            ("WINDOWS", "windows"),
            ("CPU", "cpu"),
            ("RAM", "ram"),
            ("GPU", "gpu"),
            ("DISCO", "disk"),
        ]
        for i, (label, key) in enumerate(rows):
            ttk.Label(detect, text=label, style="Meta.TLabel").grid(
                row=i, column=0, sticky="w", padx=(0, 18)
            )
            ttk.Label(detect, textvariable=self._info_vars[key]).grid(
                row=i, column=1, sticky="w"
            )
        self._net_label = ttk.Label(detect, text="", style="Ok.TLabel")
        self._net_label.grid(row=0, column=2, sticky="e")
        self._admin_label = ttk.Label(detect, text="", style="Head.TLabel")
        self._admin_label.grid(row=1, column=2, sticky="e")
        self._update_info_panel()

        # --- barra de herramientas ---
        toolbar = ttk.Frame(self.root, padding=(pad, 0))
        toolbar.pack(fill=BOTH, pady=(0, 8))
        for text, command in (
            ("SELECCIONAR TODO", self.select_all),
            ("QUITAR TODO", self.select_none),
            ("DETECTAR DE NUEVO", self.refresh_system),
            ("EDITAR LISTA", self.open_config_info),
        ):
            button = ttk.Button(toolbar, text=text, command=command)
            button.pack(side=LEFT, padx=(0, 6))
            if text == "DETECTAR DE NUEVO":
                self._refresh_btn = button
            self._busy_widgets.append(button)
        if not winutil.is_admin():
            admin_btn = ttk.Button(
                toolbar, text="EJECUTAR COMO ADMIN", command=self.request_admin
            )
            admin_btn.pack(side=RIGHT)
            self._busy_widgets.append(admin_btn)

        if self.presets:
            preset_bar = ttk.LabelFrame(self.root, text="[ PERFILES DE INSTALACIÓN ]", padding=(10, 6))
            preset_bar.pack(fill=BOTH, padx=pad, pady=(0, 8))
            for preset in self.presets:
                button = ttk.Button(
                    preset_bar,
                    text=preset.name.upper(),
                    command=lambda p=preset: self.apply_preset(p),
                )
                button.pack(side=LEFT, padx=(0, 6))
                self._busy_widgets.append(button)

        opts = ttk.Frame(self.root, padding=(pad, 0, pad, 6))
        opts.pack(fill=BOTH)
        winget_check = ttk.Checkbutton(
            opts,
            text="USAR WINGET SI ESTÁ DISPONIBLE (SIEMPRE LA ÚLTIMA VERSIÓN)",
            variable=self.prefer_winget,
        )
        winget_check.pack(side=LEFT)
        self._busy_widgets.append(winget_check)

        # --- cuerpo: lista de programas / registro ---
        body = ttk.Panedwindow(self.root, orient="vertical")
        body.pack(fill=BOTH, expand=True, padx=pad, pady=(0, 10))

        list_frame = ttk.LabelFrame(body, text="[ PROGRAMAS Y DRIVERS ]", padding=6)
        body.add(list_frame, weight=3)
        self._build_scrollable_list(list_frame)

        log_frame = ttk.LabelFrame(body, text="[ PROGRESO Y REGISTRO ]", padding=8)
        body.add(log_frame, weight=2)

        self.progress = ttk.Progressbar(log_frame, mode="determinate", maximum=100)
        self.progress.pack(fill=BOTH, pady=(0, 6))
        self.status_label = ttk.Label(log_frame, text="LISTO.", style="Meta.TLabel")
        self.status_label.pack(anchor="w", pady=(0, 4))

        text_container = Frame(log_frame, bg=theme.BG)
        text_container.pack(fill=BOTH, expand=True)
        log_scroll = ttk.Scrollbar(text_container, orient=VERTICAL)
        log_scroll.pack(side=RIGHT, fill="y")
        self.log_text = Text(
            text_container,
            height=10,
            wrap="word",
            yscrollcommand=log_scroll.set,
            font=(theme.MONO, 9),
            bg=theme.BG,
            fg=theme.FG,
            insertbackground=theme.FG,
            selectbackground=theme.RED,
            selectforeground="#FFFFFF",
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.LINE,
            highlightcolor=theme.LINE,
            padx=8,
            pady=6,
        )
        self.log_text.pack(side=LEFT, fill=BOTH, expand=True)
        log_scroll.config(command=self.log_text.yview)
        self.log_text.tag_configure("err", foreground=theme.RED)
        self.log_text.tag_configure("head", font=(theme.MONO, 9, "bold"))
        self.log_text.tag_configure("ok", font=(theme.MONO, 9, "bold"))

        def _scroll_log(event):
            self.log_text.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return "break"

        self.log_text.bind("<MouseWheel>", _scroll_log)

        # --- acciones ---
        actions = ttk.Frame(self.root, padding=(pad, 0, pad, 12))
        actions.pack(fill=BOTH, side="bottom", before=body)

        self.pro_btn = ttk.Button(
            actions, text="INSTALACIÓN PROFESIONAL", style="Primary.TButton",
            command=self.start_professional,
        )
        self.pro_btn.pack(side=LEFT, padx=(0, 8))

        self.download_only_btn = ttk.Button(
            actions, text="SOLO DESCARGAR", command=lambda: self.start_work(install=False)
        )
        self.download_only_btn.pack(side=LEFT, padx=(0, 8))

        self.install_btn = ttk.Button(
            actions,
            text="DESCARGAR E INSTALAR",
            command=lambda: self.start_work(install=True),
        )
        self.install_btn.pack(side=LEFT, padx=(0, 8))

        self.cancel_btn = ttk.Button(
            actions, text="CANCELAR", command=self.cancel_work, state="disabled"
        )
        self.cancel_btn.pack(side=LEFT)

        ttk.Button(actions, text="ABRIR LOGS", command=self.open_logs).pack(side=RIGHT)
        ttk.Button(actions, text="ABRIR DOWNLOADS", command=self.open_downloads).pack(
            side=RIGHT, padx=(0, 8)
        )
        ttk.Button(actions, text="SALIR", command=self._on_close).pack(
            side=RIGHT, padx=(0, 8)
        )

    def _update_info_panel(self) -> None:
        info = self.system_info
        self._info_vars["windows"].set(f"{info.os_display}  ·  {info.arch}")
        self._info_vars["cpu"].set(info.cpu or "—")
        self._info_vars["ram"].set(f"{info.ram_gb} GB" if info.ram_gb else "—")
        self._info_vars["gpu"].set(detection.gpu_vendor_label(info.gpus))
        self._info_vars["disk"].set(info.disk_summary or "—")
        self._net_label.config(
            text="■ ONLINE" if info.internet else "■ SIN CONEXIÓN",
            style="Ok.TLabel" if info.internet else "Err.TLabel",
        )
        self._admin_label.config(
            text="■ ADMIN" if info.admin else "□ SIN ADMIN",
            style="Head.TLabel" if info.admin else "Meta.TLabel",
        )

    # ------------------------------------------------------------------ #
    # Registro y estado
    # ------------------------------------------------------------------ #

    def append_log(self, message: str) -> None:
        if "[ERROR]" in message or "falló" in message:
            tag = "err"
        elif message.startswith(("---", "===")):
            tag = "head"
        elif message.startswith("[OK]"):
            tag = "ok"
        else:
            tag = ""
        self.log_text.insert(END, message + "\n", (tag,) if tag else ())
        self.log_text.see(END)
        logs.log_message(message)

    def set_status(self, message: str) -> None:
        self.status_label.config(text=message)

    def set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for widget in self._busy_widgets + self._program_checkbuttons:
            try:
                widget.config(state=state)
            except Exception:
                pass
        self.download_only_btn.config(state=state)
        self.install_btn.config(state=state)
        self.pro_btn.config(state=state)
        self.cancel_btn.config(state="normal" if busy else "disabled")
        if hasattr(self, "_refresh_btn"):
            self._refresh_btn.config(
                state="disabled" if (busy or self._refreshing) else "normal"
            )
        self.running = busy
        if not busy:
            self.cancel_event.clear()

    def cancel_work(self) -> None:
        if self.running:
            self.cancel_event.set()
            self.append_log("Cancelando tras el paso actual...")

    def selected_programs(self) -> list[Program]:
        return [p for p in self.programs if self.vars[p.id].get()]

    def apply_preset(self, preset: Preset) -> None:
        if self.running:
            return
        self.select_none()
        program_map = {p.id: p for p in self.programs}
        applied = 0

        for pid in preset.program_ids:
            program = program_map.get(pid)
            if not program:
                self.append_log(f"AVISO: '{pid}' del perfil '{preset.name}' no existe.")
                continue
            if preset.smart_gpu and program.gpu_filter:
                continue
            self.vars[pid].set(True)
            applied += 1

        if preset.smart_gpu:
            for program in self.programs:
                if not program.gpu_filter:
                    continue
                status = detection.gpu_status(program, self.gpu_names)
                if status == "ok":
                    self.vars[program.id].set(True)
                    applied += 1
                elif status == "manual":
                    self.append_log(
                        f"AVISO: '{program.name}' requiere descarga manual: descárgalo desde "
                        f"{program.url} y guarda el archivo como '{program.filename}' en "
                        f"{self.download_dir}. No se marca automáticamente."
                    )
                elif status == "legacy":
                    self.append_log(
                        f"AVISO: tu GPU es demasiado antigua para el driver '{program.name}'. "
                        "No se marca: descarga el driver adecuado a mano desde la web del fabricante."
                    )
            self.append_log(
                f"Perfil '{preset.name}': {applied} elementos "
                f"(GPU: {detection.gpu_vendor_label(self.gpu_names)})."
            )
            return

        self.append_log(f"Perfil '{preset.name}': {applied} elementos marcados.")

    def select_all(self) -> None:
        if self.running:
            return
        for var in self.vars.values():
            var.set(True)

    def select_none(self) -> None:
        if self.running:
            return
        for var in self.vars.values():
            var.set(False)

    # ------------------------------------------------------------------ #
    # Acciones
    # ------------------------------------------------------------------ #

    def refresh_system(self) -> None:
        if self.running or self._refreshing:
            return
        self._refreshing = True
        self._refresh_btn.config(state="disabled")
        installer.winget_available.cache_clear()
        self.append_log("--- Reescaneo del sistema ---")
        result: dict = {}

        def work() -> None:
            try:
                result["info"] = detection.detect_system_info()
            except Exception as exc:
                result["error"] = exc
            result["winget"] = installer.winget_available()
            self._post(lambda: self._finish_refresh(result))

        threading.Thread(target=work, daemon=True).start()

    def _finish_refresh(self, result: dict) -> None:
        self._refreshing = False
        if self._closing:
            return
        info = result.get("info")
        if info is None:
            info = detection.fallback_system_info()
        self.system_info = info
        self.gpu_names = info.gpus
        self._update_info_panel()
        self._populate_program_list(preserve_selection=True)
        self._log_startup()
        error = result.get("error")
        if error:
            self.append_log(f"AVISO: la detección del equipo falló: {error}")
        self._refresh_btn.config(state="disabled" if self.running else "normal")
        messagebox.showinfo(
            "Sistema",
            f"{self.system_info.os_display}\n"
            f"{self.system_info.cpu}\nRAM {self.system_info.ram_gb} GB\n"
            f"GPU: {detection.gpu_vendor_label(self.gpu_names)}\n"
            f"Disco: {self.system_info.disk_summary}\n"
            f"Internet: {'sí' if self.system_info.internet else 'no'}",
        )

    def request_admin(self) -> None:
        if self.running:
            return
        if messagebox.askyesno(
            "Administrador",
            "Se reiniciará PretelToolkit como administrador.\n¿Continuar?",
        ):
            if winutil.relaunch_as_admin():
                self._on_close()
            else:
                messagebox.showwarning(
                    "Administrador",
                    "No se concedieron permisos de administrador.\n"
                    "PretelToolkit sigue abierto sin administrador.",
                )

    def open_downloads(self) -> None:
        os.startfile(self.download_dir)

    def open_logs(self) -> None:
        os.startfile(runtime.LOGS_DIR)

    def open_config_info(self) -> None:
        if self.running:
            return
        info = Toplevel(self.root)
        info.configure(bg=theme.BG)
        info.title("Editar lista")
        info.geometry("640x220")
        ttk.Label(info, text="EDITA PROGRAMAS Y PERFILES EN:", style="Meta.TLabel", padding=12).pack(anchor="w")
        ttk.Label(info, text=str(runtime.CONFIG_PATH), font=(theme.MONO, 10)).pack(
            anchor="w", padx=12
        )
        ttk.Button(
            info,
            text="ABRIR CARPETA CONFIG",
            command=lambda: os.startfile(runtime.CONFIG_PATH.parent),
        ).pack(padx=12, pady=8, anchor="w")

    def start_professional(self) -> None:
        if self.running:
            return

        if not self.selected_programs():
            preset = config.default_professional_preset(self.presets)
            if preset is None:
                self.select_none()
                for program in self.programs:
                    if program.recommended and detection.gpu_status(program, self.gpu_names) in ("any", "ok"):
                        self.vars[program.id].set(True)
            else:
                self.apply_preset(preset)

        checks: list[str] = []
        if not (self.system_info.internet or winutil.check_internet()):
            messagebox.showerror(
                "Sin Internet",
                "No hay conexión a Internet. La instalación profesional necesita red.",
            )
            return
        checks.append("Internet OK")

        if not winutil.is_admin():
            if not messagebox.askyesno(
                "Admin recomendado",
                "Para instalación profesional conviene ser administrador.\n¿Continuar igualmente?",
            ):
                return
        else:
            checks.append("Admin OK")

        selected = self.selected_programs()
        if not selected:
            messagebox.showwarning("Vacío", "No hay programas seleccionados.")
            return

        msg = (
            "INSTALACIÓN PROFESIONAL\n\n· "
            f"{self.system_info.os_display}\n· "
            f"{self.system_info.arch}\n· GPU: "
            f"{detection.gpu_vendor_label(self.gpu_names)}\n· Programas: "
            f"{len(selected)}\n· Luego abrirá Windows Update\n· Creará informe en logs\\\n\n¿Continuar?"
        )
        if not messagebox.askyesno("Instalación profesional", msg):
            return

        self.append_log("=== INSTALACIÓN PROFESIONAL ===")
        for check in checks:
            self.append_log(f"Check: {check}")

        self.cancel_event.clear()
        self._use_winget = bool(self.prefer_winget.get())
        self.set_busy(True)
        threading.Thread(
            target=self._worker, args=(selected, True, True), daemon=True
        ).start()

    def start_work(self, install: bool) -> None:
        if self.running:
            return
        selected = self.selected_programs()
        if not selected:
            messagebox.showwarning("Selección vacía", "Marca al menos un programa o driver.")
            return

        if install and any(p.requires_admin for p in selected) and not winutil.is_admin():
            if not messagebox.askyesno(
                "Permisos",
                "Algunos elementos requieren administrador.\n¿Continuar?",
            ):
                return

        self.cancel_event.clear()
        self._use_winget = bool(self.prefer_winget.get())
        self.set_busy(True)
        threading.Thread(
            target=self._worker, args=(selected, install, False), daemon=True
        ).start()

    # ------------------------------------------------------------------ #
    # Proceso en segundo plano
    # ------------------------------------------------------------------ #

    def _process_one(self, program: Program, install: bool) -> None:
        destination = self.download_dir / program.filename

        def block_legacy_gpu() -> None:
            if program.unsupported_url:
                webbrowser.open(program.unsupported_url)
            raise RuntimeError(
                "Tu GPU es demasiado antigua para el driver que incluye PretelToolkit. "
                "Descarga el driver adecuado a mano desde la web del fabricante "
                "(se ha abierto en el navegador)."
            )

        if detection.gpu_status(program, self.gpu_names) == "legacy":
            block_legacy_gpu()

        if install and self._use_winget and program.winget_id and program.sidecar_files:
            self._post(
                lambda p=program: self.append_log(
                    f"{p.name}: se usa el instalador directo para aplicar el archivo "
                    "de licencia (winget no lo copiaría)."
                )
            )

        if (
            install
            and self._use_winget
            and program.winget_id
            and not program.portable
            and not program.sidecar_files
            and installer.winget_available()
        ):
            self._post(lambda p=program: self.set_status(f"winget: {p.name}"))
            code: int | None
            try:
                code = installer.install_via_winget(program.winget_id, program.winget_source)
            except subprocess.TimeoutExpired:
                code = None
                self._post(
                    lambda p=program: self.append_log(
                        f"winget agotó el tiempo de espera para {p.name}, intento descarga directa..."
                    )
                )
            if code == 0:
                logs.record_result(program.name, True, "instalado vía winget (última versión)")
                self._post(lambda p=program: self.append_log(f"[OK] {p.name} — winget"))
                return
            if code is not None:
                hint = installer.describe_exit_code(code)
                suffix = f": {hint}" if hint else ""
                self._post(
                    lambda p=program, c=code, s=suffix: self.append_log(
                        f"winget falló ({c}{s}), intento descarga directa..."
                    )
                )

        if program.url_type == "manual_download":
            state = downloads.manual_download_state(destination)
            if state == "invalid":
                raise RuntimeError(
                    f"El archivo '{destination.name}' de {self.download_dir} no parece un "
                    "instalador válido. Bórralo y descarga de nuevo el instalador."
                )
            if state == "missing":
                webbrowser.open(program.url)
                raise RuntimeError(
                    "Descarga manual necesaria: se ha abierto la web del fabricante. "
                    f"Guarda el instalador como '{program.filename}' en {self.download_dir} "
                    "y vuelve a pulsar el botón."
                )
            downloads.verify_download(
                destination,
                program.sha256,
                require_signature=program.requires_admin,
                expected_signer=program.signer,
            )
            self._post(
                lambda n=destination.name: self.append_log(f"Instalador manual encontrado: {n}")
            )
        else:
            url = downloads.resolve_download_url(program, self.gpu_names)
            if (
                program.url_type == "nvidia_lookup"
                and url == program.url
                and detection.gpu_is_legacy(program, self.gpu_names)
            ):
                # NVIDIA no respondió y el driver de respaldo no sirve para esta GPU.
                block_legacy_gpu()

            def progress_cb(percent: int, done: int, total_size: int) -> None:
                p = program
                if percent >= 0:
                    self._post(lambda v=percent: self.progress.config(value=v))
                    if total_size:
                        mb_done = done / 1048576
                        mb_total = total_size / 1048576
                        self._post(
                            lambda pc=percent, md=mb_done, mt=mb_total: self.set_status(
                                f"Descargando {p.name}: {pc}% ({md:.1f}/{mt:.1f} MB)"
                            )
                        )

            if downloads.cached_download_is_usable(destination, url):
                self._post(lambda n=destination.name: self.append_log(f"Ya descargado: {n}"))
                try:
                    downloads.verify_download(
                        destination,
                        program.sha256,
                        require_signature=program.requires_admin,
                        expected_signer=program.signer,
                    )
                except RuntimeError as exc:
                    self._post(
                        lambda e=exc: self.append_log(
                            f"AVISO: la copia en caché no pasó la verificación ({e}); "
                            "se descarga de nuevo."
                        )
                    )
                    downloads._remove_quietly(destination)
                    downloads._cache_forget(destination)
                    downloads.download_file(
                        url,
                        destination,
                        progress_cb,
                        self.cancel_event,
                        user_agent=program.user_agent,
                        referer=program.referer,
                        sha256=program.sha256,
                        require_signature=program.requires_admin,
                        expected_signer=program.signer,
                    )
                    self._post(lambda n=destination.name: self.append_log(f"Descargado: {n}"))
            else:
                if destination.exists():
                    self._post(
                        lambda n=destination.name: self.append_log(
                            f"{n}: descarga anterior incompleta, de otra URL o "
                            "antigua; se descarga de nuevo."
                        )
                    )
                downloads.download_file(
                    url,
                    destination,
                    progress_cb,
                    self.cancel_event,
                    user_agent=program.user_agent,
                    referer=program.referer,
                    sha256=program.sha256,
                    require_signature=program.requires_admin,
                    expected_signer=program.signer,
                )
                self._post(lambda n=destination.name: self.append_log(f"Descargado: {n}"))

        if program.sidecar_files:
            for note in installer.prepare_sidecar_files(program, destination.parent):
                self._post(lambda m=note: self.append_log(m))

        if self.cancel_event.is_set():
            raise RuntimeError("Cancelado")

        if not install:
            logs.record_result(program.name, True, "descargado")
            return

        if program.portable:
            tools_dir = self.download_dir / "herramientas"
            tools_dir.mkdir(exist_ok=True)
            target = tools_dir / program.filename
            if destination.resolve() != target.resolve():
                shutil.copy2(destination, target)
            logs.record_result(program.name, True, f"portable → herramientas/{target.name}")
            self._post(
                lambda p=program: self.append_log(
                    f"[OK] {p.name} — portable (copia en downloads\\herramientas)"
                )
            )
            return

        self._post(lambda p=program: self.set_status(f"Instalando: {p.name}"))
        code = installer.run_installer(destination, program.install_args, program.requires_admin)
        if code in runtime.INSTALL_OK_CODES:
            detail = runtime.INSTALL_OK_CODES[code]
            logs.record_result(program.name, True, detail)
            self._post(
                lambda p=program, d=detail: self.append_log(f"[OK] {p.name} — {d}")
            )
            return
        hint = installer.describe_exit_code(code)
        detail = f"código {code}" + (f" ({hint})" if hint else "")
        logs.record_result(program.name, False, detail)
        self._post(
            lambda p=program, d=detail: self.append_log(f"[ERROR] {p.name} — {d}")
        )

    def _worker(self, selected: list[Program], install: bool, professional: bool) -> None:
        logs.reset_session_results()
        total = len(selected)

        for index, program in enumerate(selected, start=1):
            if self.cancel_event.is_set():
                self._post(lambda: self.append_log("Proceso cancelado."))
                break
            self._post(
                lambda p=program, i=index: self.set_status(f"[{i}/{total}] {p.name}")
            )
            self._post(lambda p=program: self.append_log(f"--- {p.name} ---"))
            try:
                self._process_one(program, install)
            except Exception as exc:
                logs.record_result(program.name, False, str(exc))
                self._post(
                    lambda p=program, e=exc: self.append_log(f"[ERROR] {p.name}: {e}")
                )
            self._post(lambda: self.progress.config(value=0))

        if professional and not self.cancel_event.is_set():
            self._post(lambda: self.set_status("Windows Update..."))
            self._post(lambda: self.append_log("--- Windows Update ---"))
            wu_msg = installer.trigger_windows_update()
            self._post(lambda m=wu_msg: self.append_log(m))

        report = logs.write_final_report()
        results = logs.get_results()
        ok_n = sum(1 for r in results if r.ok)
        fail_n = sum(1 for r in results if not r.ok)
        summary = f"Finalizado: {ok_n} OK, {fail_n} errores. Informe: {report.name}"
        reboot = any("reiniciar" in r.detail or "reinicio" in r.detail for r in results)

        self._post(lambda: self.append_log(""))
        self._post(lambda: self.append_log("=== RESUMEN ==="))
        for r in results:
            mark = "[OK]" if r.ok else "[ERROR]"
            self._post(
                lambda m=mark, n=r.name, d=r.detail: self.append_log(
                    f"{m} {n}" + (f" — {d}" if d else "")
                )
            )
        if reboot:
            self._post(
                lambda: self.append_log(
                    "AVISO: hay instalaciones que necesitan reiniciar Windows para terminar."
                )
            )
        self._post(lambda s=summary: self.append_log(s))
        self._post(lambda s=summary: self.set_status(s))
        self._post(lambda: self.set_busy(False))
        self._post(
            lambda s=summary: messagebox.showinfo(
                "Finalizado", f"{s}\n\nCarpeta logs:\n{runtime.LOGS_DIR}"
            )
        )

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    logs.ensure_dirs()
    winutil.enable_dpi_awareness()
    try:
        app = SetupPCApp()
        app.run()
    except Exception as exc:
        try:
            messagebox.showerror("Error", str(exc))
        except Exception:
            pass
