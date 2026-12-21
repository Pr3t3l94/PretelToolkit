"""Pruebas offline de PretelToolkit (sin Internet ni hardware real).

Uso:
    python -m unittest discover -s src/tests -p "test_offline.py" -v

Cubren validación de software.json, lógica de GPU, caché y verificación de
descargas, flujo de descarga manual, winget, códigos de salida, logs y NVIDIA
con respuestas simuladas. No tocan los archivos del proyecto: trabajan en una
carpeta temporal.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from preteltoolkit import (  # noqa: E402
    app as app_module,
    config,
    detection,
    downloads,
    installer,
    logs,
    models,
    nvidia,
    runtime,
    winutil,
)

CONFIG = HERE.parent.parent / "config" / "software.json"


class TempRuntimeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pt_offline_")
        self.tmp = Path(self._tmp.name)
        self._old_runtime = (runtime.BASE_DIR, runtime.CONFIG_PATH, runtime.LOGS_DIR)
        runtime.BASE_DIR = self.tmp
        runtime.CONFIG_PATH = self.tmp / "config" / "software.json"
        runtime.LOGS_DIR = self.tmp / "logs"
        (self.tmp / "downloads").mkdir()
        runtime.LOGS_DIR.mkdir()
        logs._session_log = None
        logs.reset_session_results()

    def tearDown(self) -> None:
        logs.reset_session_results()
        logs._session_log = None
        runtime.BASE_DIR, runtime.CONFIG_PATH, runtime.LOGS_DIR = self._old_runtime
        self._tmp.cleanup()


class ConfigCatalogTests(TempRuntimeTest):
    def test_catalogo_real_carga_sin_avisos(self) -> None:
        programs, presets, download_dir = config.load_config(CONFIG)
        self.assertEqual(len(programs), 41)
        self.assertEqual(len(presets), 6)
        self.assertEqual(config.config_warnings(), [])
        self.assertEqual(download_dir, (self.tmp / "downloads").resolve())
        ids = [p.id for p in programs]
        filenames = [p.filename.lower() for p in programs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(filenames), len(set(filenames)))
        self.assertTrue(all(p.url.startswith("https://") for p in programs))
        self.assertTrue(all(p.url_type in runtime.ALLOWED_URL_TYPES for p in programs))

    def test_catalogo_cambios_v320(self) -> None:
        programs, presets, _ = config.load_config(CONFIG)
        byid = {p.id: p for p in programs}
        self.assertEqual(byid["anydesk"].winget_id, "AnyDesk.AnyDesk")
        self.assertEqual(
            byid["anydesk"].install_args,
            ["--install", "C:\\Program Files (x86)\\AnyDesk", "--silent"],
        )
        self.assertEqual(byid["whatsapp"].winget_source, "msstore")
        self.assertEqual(byid["gpuz"].winget_id, "TechPowerUp.GPU-Z")
        self.assertIsNone(byid["filezilla"].winget_id)
        self.assertIsNone(byid["malwarebytes"].url_type)
        self.assertEqual(byid["winrar"].sidecar_files, ["assets/rarreg.key"])
        oficina = next(p for p in presets if p.key == "pc_oficina")
        self.assertNotIn("sumatra_pdf", oficina.program_ids)
        self.assertNotIn("winrar", oficina.program_ids)
        self.assertIn("adobe_reader", oficina.program_ids)

    def test_perfil_profesional_prefiere_oficina(self) -> None:
        _, presets, _ = config.load_config(CONFIG)
        default = config.default_professional_preset(presets)
        self.assertIsNotNone(default)
        self.assertEqual(default.key, "pc_oficina")

    def test_perfil_profesional_orden_y_respaldo(self) -> None:
        basic = models.Preset("pc_basico", "PC Básico", "", [], smart_gpu=True)
        office = models.Preset("pc_oficina", "PC Oficina", "", [], smart_gpu=True)
        self.assertEqual(
            config.default_professional_preset([basic, office]).key, "pc_oficina"
        )
        self.assertEqual(config.default_professional_preset([basic]).key, "pc_basico")
        self.assertIsNone(config.default_professional_preset([]))


class ConfigValidationTests(TempRuntimeTest):
    def _write(self, name: str, data) -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_json_roto_mensaje_claro(self) -> None:
        bad = self.tmp / "bad.json"
        bad.write_text('{"programs": [ {"id": "a",, ] }', encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            config.load_config(bad)
        self.assertIn("línea", str(ctx.exception))

    def test_entrada_incompleta_ignorada(self) -> None:
        path = self._write(
            "inc.json",
            {
                "version": 6,
                "programs": [
                    {"id": "x", "name": "X"},
                    {"id": "ok", "name": "Ok", "url": "https://example.com/a.exe", "filename": "a.exe"},
                ],
            },
        )
        programs, _, _ = config.load_config(path)
        self.assertEqual([p.id for p in programs], ["ok"])
        self.assertEqual(len(config.config_warnings()), 1)

    def test_duplicados_y_validaciones(self) -> None:
        path = self._write(
            "val.json",
            {
                "version": 6,
                "download_folder": "../fuera",
                "programs": [
                    {"id": "a", "name": "A", "url": "https://example.com/a.exe", "filename": "a.exe"},
                    {"id": "a", "name": "Duplicado", "url": "https://example.com/b.exe", "filename": "b.exe"},
                    {"id": "b", "name": "Mismo archivo", "url": "https://example.com/c.exe", "filename": "a.exe"},
                    {"id": "c", "name": "Ruta mala", "url": "https://example.com/d.exe", "filename": "../d.exe"},
                    {"id": "d", "name": "HTTP", "url": "http://example.com/e.exe", "filename": "e.exe"},
                    {
                        "id": "e",
                        "name": "Opciones malas",
                        "url": "https://example.com/f.exe",
                        "filename": "f.exe",
                        "install_args": "/S",
                        "sha256": "no-es-un-hash",
                        "unsupported_gpu_regex": "[",
                        "url_type": "raro",
                        "requires_admin": "sí",
                        "gpu_filter": "nvidia",
                    },
                ],
                "presets": {
                    "p1": {"name": "P1", "programs": ["a", "no_existe"]},
                    "p2": "no es un objeto",
                },
            },
        )
        programs, presets, download_dir = config.load_config(path)
        self.assertEqual([p.id for p in programs], ["a", "e"])
        self.assertEqual(download_dir, (self.tmp / "downloads").resolve())
        self.assertEqual(programs[1].install_args, [])
        self.assertIsNone(programs[1].sha256)
        self.assertIsNone(programs[1].unsupported_gpu_regex)
        self.assertIsNone(programs[1].url_type)
        self.assertFalse(programs[1].requires_admin)
        self.assertIsNone(programs[1].gpu_filter)
        self.assertEqual(len(presets), 1)
        self.assertEqual(presets[0].program_ids, ["a"])
        warnings = "\n".join(config.config_warnings())
        self.assertIn("download_folder", warnings)
        self.assertIn("repetido", warnings)
        self.assertIn("nombre de archivo", warnings)
        self.assertIn("filename", warnings)
        self.assertIn("https://", warnings)
        self.assertIn("install_args", warnings)
        self.assertIn("sha256", warnings)
        self.assertIn("unsupported_gpu_regex", warnings)
        self.assertIn("url_type", warnings)
        self.assertIn("no existe en el catálogo", warnings)

    def test_download_folder_absoluto_rechazado(self) -> None:
        path = self._write(
            "abs.json",
            {"version": 6, "download_folder": str(self.tmp.parent), "programs": []},
        )
        _, _, download_dir = config.load_config(path)
        self.assertEqual(download_dir, (self.tmp / "downloads").resolve())
        self.assertTrue(any("download_folder" in w for w in config.config_warnings()))

    def test_version_no_reconocida_avisa(self) -> None:
        path = self._write("ver.json", {"version": 99, "programs": []})
        config.load_config(path)
        self.assertTrue(any("versión" in w for w in config.config_warnings()))

    def test_sidecar_files_validacion(self) -> None:
        path = self._write(
            "side.json",
            {
                "version": 6,
                "programs": [
                    {
                        "id": "a",
                        "name": "A",
                        "url": "https://example.com/a.exe",
                        "filename": "a.exe",
                        "sidecar_files": ["assets/a.key", "../b.key", "C:\\c.key"],
                    },
                    {
                        "id": "b",
                        "name": "B",
                        "url": "https://example.com/b.exe",
                        "filename": "b.exe",
                        "sidecar_files": "no-es-lista",
                    },
                ],
            },
        )
        programs, _, _ = config.load_config(path)
        self.assertEqual(programs[0].sidecar_files, ["assets/a.key"])
        self.assertIsNone(programs[1].sidecar_files)
        warnings = "\n".join(config.config_warnings())
        self.assertIn("ruta auxiliar", warnings)
        self.assertIn("sidecar_files", warnings)


class GpuLogicTests(TempRuntimeTest):
    @classmethod
    def setUpClass(cls) -> None:
        old_base = runtime.BASE_DIR
        cls._programs, _, _ = config.load_config(CONFIG)
        runtime.BASE_DIR = old_base
        cls.byid = {p.id: p for p in cls._programs}

    def test_regex_gpu_antigua(self) -> None:
        nv = self.byid["nvidia_app"]
        legacy = [
            "NVIDIA GeForce GT 730",
            "NVIDIA GeForce GTX 650 Ti",
            "NVIDIA GeForce GTX 780",
            "NVIDIA GeForce GT 240",
        ]
        modern = [
            "NVIDIA GeForce GTX 750 Ti",
            "NVIDIA GeForce GTX 970",
            "NVIDIA GeForce GTX 1060 6GB",
            "NVIDIA GeForce GT 1030",
            "NVIDIA GeForce RTX 3060",
        ]
        for name in legacy:
            self.assertTrue(detection.gpu_is_legacy(nv, [name]), name)
        for name in modern:
            self.assertFalse(detection.gpu_is_legacy(nv, [name]), name)
            self.assertEqual(detection.gpu_status(nv, [name]), "ok")
        self.assertEqual(detection.gpu_status(nv, ["Intel(R) UHD Graphics"]), "other")
        self.assertFalse(
            detection.gpu_is_legacy(
                nv, ["NVIDIA GeForce GT 730", "NVIDIA GeForce RTX 3060"]
            )
        )
        self.assertEqual(detection.gpu_status(nv, ["NVIDIA GeForce GT 730"]), "ok")
        fixed = models.Program(
            id="fixed", name="Fixed", category="", description="",
            url="https://example.com/x.exe", filename="x.exe", install_args=[],
            gpu_filter=["nvidia"], unsupported_gpu_regex=nv.unsupported_gpu_regex,
        )
        self.assertEqual(detection.gpu_status(fixed, ["NVIDIA GeForce GT 730"]), "legacy")

    def test_amd_descarga_manual_no_se_automarca(self) -> None:
        amd = self.byid["amd_adrenalin"]
        self.assertEqual(detection.gpu_status(amd, ["AMD Radeon RX 6600"]), "manual")
        self.assertEqual(detection.gpu_status(amd, ["NVIDIA GeForce GTX 970"]), "other")
        intel = self.byid["intel_dsa"]
        self.assertEqual(detection.gpu_status(intel, ["Intel(R) UHD Graphics"]), "ok")

    def test_etiqueta_gpu_por_pci(self) -> None:
        label = detection._gpu_label(
            "Microsoft Basic Display Adapter", r"PCI\VEN_10DE&DEV_1C03&SUBSYS_..."
        )
        self.assertIn("NVIDIA", label)
        self.assertTrue(detection.gpu_matches_filter(["NVIDIA"], [label]))
        label = detection._gpu_label("Microsoft Basic Display Adapter", r"PCI\VEN_1002&DEV_67DF")
        self.assertTrue(detection.gpu_matches_filter(["amd", "radeon"], [label]))
        self.assertEqual(
            detection._gpu_label("NVIDIA GeForce GTX 970", r"PCI\VEN_10DE"),
            "NVIDIA GeForce GTX 970",
        )
        self.assertEqual(
            detection._gpu_label("Microsoft Hyper-V Video", r"VMBUS\{x}"),
            "Microsoft Hyper-V Video",
        )

    def test_resumen_discos(self) -> None:
        self.assertEqual(
            detection._disk_summary_from([{"media": "SSD", "bus": "SATA"}]), "SSD"
        )
        self.assertEqual(
            detection._disk_summary_from([{"media": "Unspecified", "bus": "NVMe"}]), "SSD"
        )
        self.assertEqual(
            detection._disk_summary_from([{"media": "HDD", "bus": "SATA"}]), "HDD"
        )
        self.assertEqual(
            detection._disk_summary_from(
                [{"media": "SSD", "bus": "SATA"}, {"media": "HDD", "bus": "SATA"}]
            ),
            "SSD · HDD",
        )


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        if self.path == "/good.exe":
            body = b"MZ" + b"\x90" * 5000
        elif self.path == "/page.exe":
            body = b"<!doctype html><html>" + b"x" * 5000
        elif self.path == "/short.exe":
            self.send_response(200)
            self.send_header("Content-Length", "9000")
            self.end_headers()
            self.wfile.write(b"MZ" + b"\x00" * 100)
            return
        elif self.path == "/slow.exe":
            self.send_response(200)
            self.send_header("Content-Length", str(3 * 262144 + 2))
            self.end_headers()
            for _ in range(3):
                self.wfile.write(b"MZ" + b"\x00" * (262144 - 2))
                self.wfile.flush()
                time.sleep(0.4)
            self.wfile.write(b"ab")
            return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class DownloadTests(TempRuntimeTest):
    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self) -> None:
        super().setUp()
        self.dl = self.tmp / "downloads"
        self.ev = threading.Event()
        self.noop = lambda *args: None

    def test_descarga_buena_y_cache_con_sha256(self) -> None:
        dest = self.dl / "good.exe"
        downloads.download_file(self.base + "/good.exe", dest, self.noop, self.ev)
        self.assertTrue(dest.exists())
        self.assertFalse((self.dl / "good.exe.part").exists())
        index = downloads._load_cache_index(self.dl)
        self.assertIn("sha256", index["good.exe"])
        self.assertEqual(index["good.exe"]["sha256"], hashlib.sha256(dest.read_bytes()).hexdigest())
        self.assertTrue(downloads.cached_download_is_usable(dest, self.base + "/good.exe"))
        self.assertFalse(downloads.cached_download_is_usable(dest, self.base + "/otra.exe"))

    def test_cache_rechaza_truncado_manipulado_viejo_y_sin_indice(self) -> None:
        dest = self.dl / "good.exe"
        downloads.download_file(self.base + "/good.exe", dest, self.noop, self.ev)
        original = dest.read_bytes()

        dest.write_bytes(original[:3000])
        self.assertFalse(downloads.cached_download_is_usable(dest, self.base + "/good.exe"))

        # Mismo tamaño, un byte cambiado: el SHA-256 del índice lo detecta.
        tampered = bytearray(original)
        tampered[-1] ^= 0xFF
        dest.write_bytes(bytes(tampered))
        self.assertFalse(downloads.cached_download_is_usable(dest, self.base + "/good.exe"))

        dest.write_bytes(original)
        old = time.time() - 20 * 86400
        os.utime(dest, (old, old))
        self.assertFalse(downloads.cached_download_is_usable(dest, self.base + "/good.exe"))

        legacy = self.dl / "legacy.exe"
        legacy.write_bytes(b"MZ" + b"\x00" * 5000)
        self.assertFalse(downloads.cached_download_is_usable(legacy, self.base + "/good.exe"))

    def test_pagina_html_y_descarga_cortada_sin_restos(self) -> None:
        page = self.dl / "page.exe"
        with self.assertRaises(RuntimeError) as ctx:
            downloads.download_file(self.base + "/page.exe", page, self.noop, self.ev)
        self.assertIn("parece una página web", str(ctx.exception))
        self.assertFalse(page.exists())
        self.assertFalse((self.dl / "page.exe.part").exists())

        short = self.dl / "short.exe"
        with self.assertRaises(Exception):
            downloads.download_file(self.base + "/short.exe", short, self.noop, self.ev)
        self.assertFalse(short.exists())
        self.assertFalse((self.dl / "short.exe.part").exists())

    def test_cancelacion_sin_restos(self) -> None:
        slow = self.dl / "slow.exe"
        ev = threading.Event()
        threading.Timer(0.6, ev.set).start()
        with self.assertRaises(RuntimeError) as ctx:
            downloads.download_file(self.base + "/slow.exe", slow, self.noop, ev)
        self.assertIn("cancelada", str(ctx.exception))
        self.assertFalse(slow.exists())
        self.assertFalse((self.dl / "slow.exe.part").exists())

    def test_estado_descarga_manual(self) -> None:
        dest = self.dl / "manual.exe"
        self.assertEqual(downloads.manual_download_state(dest), "missing")
        dest.write_text("<html>no es un instalador</html>", encoding="utf-8")
        self.assertEqual(downloads.manual_download_state(dest), "invalid")
        dest.write_bytes(b"MZ" + b"\x00" * 3000)
        self.assertEqual(downloads.manual_download_state(dest), "ready")

    def test_verify_download_politica_de_firma(self) -> None:
        def make(name: str, content: bytes = b"MZ" + b"\x00" * 3000) -> Path:
            path = self.dl / name
            path.write_bytes(content)
            return path

        path = make("ok.exe")
        with mock.patch.object(downloads, "_authenticode_status", return_value=("Valid", "CN=Editor Bueno")):
            self.assertEqual(
                downloads.verify_download(path, expected_signer="Editor Bueno"), "Valid"
            )
        path = make("firmante.exe")
        with mock.patch.object(downloads, "_authenticode_status", return_value=("Valid", "CN=Otro")):
            with self.assertRaises(RuntimeError):
                downloads.verify_download(path, expected_signer="Editor Bueno")
        self.assertFalse(path.exists())

        for status in ("HashMismatch", "NotTrusted"):
            path = make(f"{status}.exe")
            with mock.patch.object(downloads, "_authenticode_status", return_value=(status, "")):
                with self.assertRaises(RuntimeError):
                    downloads.verify_download(path)
            self.assertFalse(path.exists(), status)

        path = make("unsigned.exe")
        with mock.patch.object(downloads, "_authenticode_status", return_value=("NotSigned", "")):
            downloads.verify_download(path)
            self.assertTrue(path.exists())
            with self.assertRaises(RuntimeError):
                downloads.verify_download(path, require_signature=True)
            self.assertFalse(path.exists())

        # Un SHA-256 fijado en software.json permite instalar un archivo sin firma.
        path = make("pinned.exe", b"MZ" + b"\x01" * 3000)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with mock.patch.object(downloads, "_authenticode_status", return_value=("NotSigned", "")):
            downloads.verify_download(path, digest, require_signature=True)
        self.assertTrue(path.exists())

        path = make("badhash.exe")
        with self.assertRaises(RuntimeError):
            downloads.verify_download(path, "0" * 64)
        self.assertFalse(path.exists())

    def test_descarga_con_sha_incorrecto_no_queda_en_cache(self) -> None:
        dest = self.dl / "bad.exe"
        with mock.patch.object(downloads, "_authenticode_status", return_value=("Valid", "CN=X")):
            with self.assertRaises(RuntimeError):
                downloads.download_file(
                    self.base + "/good.exe", dest, self.noop, self.ev, sha256="0" * 64
                )
        self.assertFalse(dest.exists())
        self.assertNotIn("bad.exe", downloads._load_cache_index(self.dl))

    def test_descarga_elevada_sin_firma_rechazada(self) -> None:
        dest = self.dl / "elevated.exe"
        with mock.patch.object(downloads, "_authenticode_status", return_value=("NotSigned", "")):
            with self.assertRaises(RuntimeError):
                downloads.download_file(
                    self.base + "/good.exe", dest, self.noop, self.ev, require_signature=True
                )
        self.assertFalse(dest.exists())
        self.assertNotIn("elevated.exe", downloads._load_cache_index(self.dl))


class InstallerTests(TempRuntimeTest):
    def test_comando_msi_y_exe(self) -> None:
        exe = self.tmp / "app.exe"
        msi = self.tmp / "app.msi"
        self.assertEqual(
            installer.build_install_command(exe, ["/S"]), [str(exe), "/S"]
        )
        self.assertEqual(
            installer.build_install_command(msi, ["/quiet"]),
            ["msiexec", "/i", str(msi), "/quiet"],
        )

    def test_codigos_y_ayudas(self) -> None:
        for code in (0, 1638, 1641, 3010):
            self.assertIn(code, runtime.INSTALL_OK_CODES)
        self.assertNotIn(1603, runtime.INSTALL_OK_CODES)
        self.assertIn("error fatal", installer.describe_exit_code(1603))
        self.assertIn("no se encontró el paquete", installer.describe_exit_code(0x8A150014))
        self.assertIn("AnyDesk", installer.describe_exit_code(11341829))
        self.assertEqual(installer.describe_exit_code(999999), "")
        self.assertEqual(installer.describe_exit_code(None), "")

    def test_winget_resultados_y_timeout(self) -> None:
        completed = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.object(installer.subprocess, "run", return_value=completed) as run:
            self.assertEqual(installer.install_via_winget("X.Y", "msstore"), 0)
            cmd = run.call_args.args[0]
            self.assertIn("--source", cmd)
            self.assertIn("msstore", cmd)

        completed = subprocess.CompletedProcess(args=[], returncode=0x8A15002B)
        with mock.patch.object(installer.subprocess, "run", return_value=completed):
            self.assertEqual(installer.install_via_winget("X.Y"), 0)

        completed = subprocess.CompletedProcess(args=[], returncode=0x8A150014)
        with mock.patch.object(installer.subprocess, "run", return_value=completed):
            self.assertEqual(installer.install_via_winget("X.Y"), 0x8A150014)

        with mock.patch.object(
            installer.subprocess, "run", side_effect=subprocess.TimeoutExpired("winget", 5)
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                installer.install_via_winget("X.Y")

    def test_winget_available_cache(self) -> None:
        installer.winget_available.cache_clear()
        fake = subprocess.CompletedProcess(args=[], returncode=0)
        with mock.patch.object(winutil, "_run_hidden", return_value=fake):
            self.assertTrue(installer.winget_available())
            self.assertTrue(installer.winget_available())
            self.assertGreaterEqual(installer.winget_available.cache_info().hits, 1)
        installer.winget_available.cache_clear()

    def test_prepare_sidecar_files(self) -> None:
        assets = self.tmp / "assets"
        assets.mkdir()
        (assets / "rarreg.key").write_text("licencia", encoding="utf-8")
        target = self.tmp / "downloads"
        program = models.Program(
            id="winrar", name="WinRAR", category="", description="",
            url="https://example.com/winrar.exe", filename="winrar.exe",
            install_args=["/S"], sidecar_files=["assets/rarreg.key"],
        )
        notes = installer.prepare_sidecar_files(program, target)
        self.assertTrue((target / "rarreg.key").exists())
        self.assertTrue(any("preparado" in note for note in notes), notes)

        # Si ya está en destino pero falta el original, se reutiliza el de downloads.
        (assets / "rarreg.key").unlink()
        notes = installer.prepare_sidecar_files(program, target)
        self.assertTrue(any("ya presente" in note for note in notes), notes)

        program.sidecar_files = ["assets/no_existe.key"]
        notes = installer.prepare_sidecar_files(program, target)
        self.assertTrue(any("no se encontró" in note for note in notes), notes)

        program.sidecar_files = ["../fuera.key"]
        notes = installer.prepare_sidecar_files(program, target)
        self.assertTrue(any("fuera de la carpeta" in note for note in notes), notes)


class _DummyProgress:
    def config(self, **kwargs) -> None:
        pass


class ManualDownloadFlowTests(TempRuntimeTest):
    def _make_app(self):
        obj = object.__new__(app_module.SetupPCApp)
        obj.download_dir = self.tmp / "downloads"
        obj.gpu_names = []
        obj._use_winget = True
        obj.cancel_event = threading.Event()
        obj.progress = _DummyProgress()
        obj.messages: list[str] = []
        obj.statuses: list[str] = []
        obj._post = lambda cb: cb()
        obj.append_log = lambda message: obj.messages.append(message)
        obj.set_status = lambda message: obj.statuses.append(message)
        return obj

    def _manual_program(self, requires_admin: bool = False) -> models.Program:
        return models.Program(
            id="manual", name="Manual", category="", description="",
            url="https://example.com/download", filename="manual.exe", install_args=["/S"],
            url_type="manual_download", requires_admin=requires_admin,
        )

    def test_manual_abre_web_y_explica_donde_guardar(self) -> None:
        app = self._make_app()
        with mock.patch.object(app_module.webbrowser, "open") as browser:
            with self.assertRaises(RuntimeError) as ctx:
                app._process_one(self._manual_program(), install=True)
        browser.assert_called_once_with("https://example.com/download")
        self.assertIn("manual.exe", str(ctx.exception))
        self.assertIn(str(app.download_dir), str(ctx.exception))

    def test_manual_archivo_invalido_avisa(self) -> None:
        app = self._make_app()
        (app.download_dir / "manual.exe").write_text("<html></html>", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            app._process_one(self._manual_program(), install=False)
        self.assertIn("no parece un instalador válido", str(ctx.exception))

    def test_manual_archivo_existente_se_reutiliza(self) -> None:
        app = self._make_app()
        (app.download_dir / "manual.exe").write_bytes(b"MZ" + b"\x00" * 3000)
        with mock.patch.object(downloads, "_authenticode_status", return_value=("NotSigned", "")):
            with mock.patch.object(app_module.webbrowser, "open") as browser:
                app._process_one(self._manual_program(), install=False)
                browser.assert_not_called()
        results = logs.get_results()
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].detail, "descargado")

    def test_manual_archivo_existente_se_instala(self) -> None:
        app = self._make_app()
        (app.download_dir / "manual.exe").write_bytes(b"MZ" + b"\x00" * 3000)
        with mock.patch.object(downloads, "_authenticode_status", return_value=("NotSigned", "")):
            with mock.patch.object(installer, "run_installer", return_value=0) as run:
                app._process_one(self._manual_program(), install=True)
        run.assert_called_once()
        results = logs.get_results()
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].detail, "instalado")

    def test_winget_timeout_cae_a_descarga_directa(self) -> None:
        app = self._make_app()
        program = self._manual_program()
        program.winget_id = "X.Y"
        with mock.patch.object(installer, "winget_available", return_value=True), \
                mock.patch.object(
                    installer, "install_via_winget",
                    side_effect=subprocess.TimeoutExpired("winget", 5),
                ), \
                mock.patch.object(app_module.webbrowser, "open") as browser:
            with self.assertRaises(RuntimeError):
                app._process_one(program, install=True)
        browser.assert_called_once()
        joined = "\n".join(app.messages)
        self.assertIn("tiempo de espera", joined)
        self.assertIn("descarga directa", joined)

    def test_winget_ok_no_descarga(self) -> None:
        app = self._make_app()
        program = self._manual_program()
        program.winget_id = "X.Y"
        with mock.patch.object(installer, "winget_available", return_value=True), \
                mock.patch.object(installer, "install_via_winget", return_value=0) as via:
            app._process_one(program, install=True)
        via.assert_called_once_with("X.Y", None)
        results = logs.get_results()
        self.assertTrue(results[0].ok)
        self.assertIn("winget", results[0].detail)

    def test_winget_fallo_cae_a_descarga_manual(self) -> None:
        app = self._make_app()
        program = self._manual_program()
        program.winget_id = "X.Y"
        with mock.patch.object(installer, "winget_available", return_value=True), \
                mock.patch.object(installer, "install_via_winget", return_value=0x8A150014), \
                mock.patch.object(app_module.webbrowser, "open") as browser:
            with self.assertRaises(RuntimeError):
                app._process_one(program, install=True)
        browser.assert_called_once()
        joined = "\n".join(app.messages)
        self.assertIn("no se encontró el paquete", joined)

    def test_winget_se_omite_si_hay_archivo_de_licencia(self) -> None:
        app = self._make_app()
        program = self._manual_program()
        program.winget_id = "X.Y"
        program.sidecar_files = ["assets/rarreg.key"]
        (self.tmp / "assets").mkdir()
        (self.tmp / "assets" / "rarreg.key").write_text("licencia", encoding="utf-8")
        (app.download_dir / "manual.exe").write_bytes(b"MZ" + b"\x00" * 3000)
        with mock.patch.object(downloads, "_authenticode_status", return_value=("NotSigned", "")), \
                mock.patch.object(installer, "winget_available", return_value=True), \
                mock.patch.object(installer, "install_via_winget") as via, \
                mock.patch.object(installer, "run_installer", return_value=0):
            app._process_one(program, install=True)
        via.assert_not_called()
        self.assertTrue((app.download_dir / "rarreg.key").exists())
        self.assertTrue(any("licencia" in message for message in app.messages))
        self.assertTrue(logs.get_results()[0].ok)


class NvidiaOfflineTests(unittest.TestCase):
    def test_sin_candidatos(self) -> None:
        with self.assertRaises(RuntimeError):
            nvidia.resolve_nvidia_driver(["NVIDIA (sin driver: Microsoft Basic Display Adapter)"])
        with self.assertRaises(RuntimeError):
            nvidia.resolve_nvidia_driver(["Intel(R) UHD Graphics"])

    def test_consulta_simulada(self) -> None:
        series_xml = b"<Lookup><LookupValue><Name>GeForce 900 Series</Name><Value>101</Value></LookupValue></Lookup>"
        product_xml = b"<Lookup><LookupValue><Name>GeForce GTX 970</Name><Value>555</Value></LookupValue></Lookup>"
        driver_json = json.dumps(
            {"IDS": [{"downloadInfo": {"DownloadURL": "https://example.com/d.exe", "Version": "582.78"}}]}
        ).encode()

        def fake_fetch(url: str, timeout: int = 25) -> bytes:
            if "TypeID=2" in url:
                return series_xml
            if "TypeID=3" in url and "ParentID=101" in url:
                return product_xml
            if "AjaxDriverService" in url:
                self.assertIn("psid=101", url)
                self.assertIn("pfid=555", url)
                return driver_json
            raise AssertionError(url)

        with mock.patch.object(winutil, "_fetch_bytes", side_effect=fake_fetch):
            url, version = nvidia.resolve_nvidia_driver(["NVIDIA GeForce GTX 970"])
        self.assertEqual((url, version), ("https://example.com/d.exe", "582.78"))

    def test_respaldo_si_nvidia_falla(self) -> None:
        program = models.Program(
            id="nv", name="NVIDIA", category="", description="",
            url="https://example.com/fallback.exe", filename="nv.exe", install_args=[],
            url_type="nvidia_lookup",
        )
        with mock.patch.object(nvidia, "resolve_nvidia_driver", side_effect=RuntimeError("sin red")):
            self.assertEqual(
                downloads.resolve_download_url(program, ["NVIDIA GeForce GTX 970"]),
                program.url,
            )


class LogsTests(TempRuntimeTest):
    def test_sesion_informe_y_retencion(self) -> None:
        session = logs.start_session_log()
        self.assertTrue(session.exists())
        self.assertIn(runtime.APP_VERSION, session.read_text(encoding="utf-8"))
        logs.record_result("Uno", True, "ok")
        logs.record_result("Dos", False, "fallo")
        report = logs.write_final_report()
        text = report.read_text(encoding="utf-8")
        self.assertIn("Correctos: 1", text)
        self.assertIn("Errores: 1", text)
        self.assertIn("Uno", text)

        old_log = runtime.LOGS_DIR / "PretelToolkit_2020-01-01_000000.log"
        old_report = runtime.LOGS_DIR / "Informe_2020-01-01_000000.txt"
        old_setup = runtime.LOGS_DIR / "setup.log"
        recent = runtime.LOGS_DIR / "PretelToolkit_2999-01-01_000000.log"
        for path in (old_log, old_report, old_setup, recent):
            path.write_text("x", encoding="utf-8")
        old_time = time.time() - 200 * 86400
        for path in (old_log, old_report, old_setup):
            os.utime(path, (old_time, old_time))
        removed = logs.prune_old_logs()
        self.assertEqual(removed, 2)
        self.assertFalse(old_log.exists())
        self.assertFalse(old_report.exists())
        self.assertTrue(old_setup.exists())
        self.assertTrue(recent.exists())

    def test_setup_log_fecha_y_rotacion(self) -> None:
        logs.start_session_log()
        logs.log_message("prueba")
        setup = runtime.LOGS_DIR / "setup.log"
        content = setup.read_text(encoding="utf-8")
        self.assertTrue(content.startswith("[20"))
        self.assertIn("prueba", content)
        setup.write_text("x" * 1_000_100, encoding="utf-8")
        logs.log_message("tras rotar")
        self.assertTrue((runtime.LOGS_DIR / "setup.old.log").exists())
        self.assertIn("tras rotar", setup.read_text(encoding="utf-8"))

    def test_resultados_concurrentes(self) -> None:
        logs.start_session_log()

        def work(index: int) -> None:
            logs.record_result(f"P{index}", index % 2 == 0)

        threads = [threading.Thread(target=work, args=(i,)) for i in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(logs.get_results()), 20)


class MiscTests(TempRuntimeTest):
    def test_relaunch_anotacion(self) -> None:
        self.assertIn(winutil.relaunch_as_admin.__annotations__.get("return"), ("bool", bool))

    def test_is_descendant(self) -> None:
        class Node:
            def __init__(self, master=None):
                self.master = master

        root = Node()
        child = Node(root)
        grandchild = Node(child)
        other = Node(root)
        self.assertTrue(app_module._is_descendant(grandchild, root))
        self.assertFalse(app_module._is_descendant(other, child))
        self.assertFalse(app_module._is_descendant(root, child))

    def test_dpi_awareness_no_falla(self) -> None:
        winutil.enable_dpi_awareness()


if __name__ == "__main__":
    unittest.main(verbosity=2)
