"""Strata Monitor — app de escritorio empaquetable.

Modos:
  StrataMonitor            → configurador tkinter + gestión del servidor
  StrataMonitor --server   → servidor headless (lo usa el arranque automático)

El servidor (server.py) lee config.json de la carpeta del exe:
  { "llm_url": "http://127.0.0.1:8081", "port": 8082 }
"""
import os, sys, json, socket, subprocess, threading

IS_FROZEN = getattr(sys, "frozen", False)
APPDIR = os.path.dirname(os.path.abspath(sys.argv[0])) if IS_FROZEN \
    else os.path.dirname(os.path.abspath(__file__))
CFGPATH = os.path.join(APPDIR, "config.json")
RUNKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUNNAME = "StrataMonitor"


def read_cfg():
    try:
        with open(CFGPATH, encoding="utf-8") as f:
            c = json.load(f)
        return str(c.get("llm_url", "http://127.0.0.1:8081")), int(c.get("port", 8082))
    except Exception:
        return "http://127.0.0.1:8081", 8082


def write_cfg(llm_url, port):
    with open(CFGPATH, "w", encoding="utf-8") as f:
        json.dump({"llm_url": llm_url, "port": port}, f, indent=2)


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def set_autostart(enable):
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUNKEY, 0, winreg.KEY_SET_VALUE)
        if enable:
            exe = sys.executable if not IS_FROZEN else sys.executable
            arg = f'"{exe}"' + ("" if IS_FROZEN else f' "{os.path.abspath(__file__)}"')
            winreg.SetValueEx(k, RUNNAME, 0, winreg.REG_SZ, arg + " --server")
        else:
            try:
                winreg.DeleteValue(k, RUNNAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(k)
        return True
    except Exception:
        return False


def firewall(port):
    """Mejor esfuerzo: abre el puerto en el firewall (requiere elevación; si falla, avisar)."""
    try:
        subprocess.run(
            ["netsh", "advfirewall", "firewall", "add", "rule", "name=Strata Monitor",
             "dir=in", "action=allow", "protocol=TCP", f"localport={port}"],
            capture_output=True, timeout=10)
        return True
    except Exception:
        return False


class ServerProc:
    """Lanza/reinicia el servidor headless (exe --server o python monitor_app.py --server)."""
    def __init__(self):
        self.p = None

    def start(self):
        self.stop()
        if IS_FROZEN:
            cmd = [sys.executable, "--server"]
        else:
            cmd = [sys.executable, os.path.abspath(__file__), "--server"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        self.p = subprocess.Popen(cmd, creationflags=flags, cwd=APPDIR)

    def stop(self):
        if self.p and self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(timeout=5)
            except Exception:
                self.p.kill()
        self.p = None

    def alive(self):
        return self.p is not None and self.p.poll() is None


def run_headless():
    import http.server
    import server  # empaquetado por PyInstaller (o junto al script)
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", server.PORT), server.H)
    try:
        import pystray, webview  # noqa: F401
    except Exception:
        srv.serve_forever()          # sin libs de bandeja → headless clásico
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        run_tray_app()               # bloquea (hilo principal): bandeja + ventana oculta
    except Exception:
        threading.Event().wait()     # si la bandeja falla, mantener vivo el servidor


# ---------------- App de bandeja, proceso único (pystray + ventana Rust/pywebview) ----------------
def _asset(name):
    for base in (getattr(sys, "_MEIPASS", None), APPDIR):
        if base:
            p = os.path.join(base, name)
            if os.path.exists(p):
                return p
    return os.path.join(APPDIR, name)


def _tray_image():
    from PIL import Image, ImageDraw
    try:
        return Image.open(_asset("icon-192.png")).convert("RGBA").resize((32, 32))
    except Exception:
        img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse([2, 2, 30, 30], fill=(139, 124, 255, 255))
        return img


def _fetch_metrics():
    import urllib.request
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/metrics" % read_cfg()[1], timeout=2) as r:
            return json.load(r)
    except Exception:
        return {}


def _hide_from_taskbar(title):
    """One-shot: marca como WS_EX_TOOLWINDOW la ventana con ese título. Devuelve True si la encontró."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    hits = []

    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if b.value == title:
                hits.append(h)
        return True

    try:
        u.EnumWindows(proc(cb), 0)
    except Exception:
        return False
    for h in hits:
        s = u.GetWindowLongW(h, -20)
        if not (s & 0x80):
            u.SetWindowLongW(h, -20, (s | 0x80) & ~0x40000)
            u.SetWindowPos(h, 0, 0, 0, 0, 0, 0x27)
    return bool(hits)


def _taskbar_poller(title):
    """Reintenta _hide_from_taskbar hasta que la ventana exista (al arrancar)."""
    import time
    for _ in range(80):
        if _hide_from_taskbar(title):
            return
        time.sleep(0.25)


# ---------------- Métricas seleccionables de la bandeja ----------------
TRAYCFGPATH = os.path.join(APPDIR, "tray_view.json")
TRAYLANGPATH = os.path.join(APPDIR, "lang.json")
LANGS = [("es", "Español"), ("en", "English"), ("zh", "中文"),
         ("fr", "Français"), ("pt", "Português"), ("it", "Italiano")]

START_I18N = {
    "es": {"subtitle":"Panel del motor de inferencia local", "llm":"URL del LLM (Strata)", "port":"Puerto del monitor", "auto":"Iniciar con Windows", "start":"Guardar y arrancar", "stop":"Parar", "open":"Abrir panel", "mobile":"Conectar la APK del móvil", "copy":"Copiar URL", "qr":"Actualizar QR", "lang":"Idioma"},
    "en": {"subtitle":"Local inference engine panel", "llm":"LLM URL (Strata)", "port":"Monitor port", "auto":"Start with Windows", "start":"Save and start", "stop":"Stop", "open":"Open panel", "mobile":"Connect the mobile APK", "copy":"Copy URL", "qr":"Refresh QR", "lang":"Language"},
    "fr": {"subtitle":"Panneau du moteur d'inférence local", "llm":"URL du LLM (Strata)", "port":"Port du moniteur", "auto":"Démarrer avec Windows", "start":"Enregistrer et démarrer", "stop":"Arrêter", "open":"Ouvrir le panneau", "mobile":"Connecter l'APK mobile", "copy":"Copier l'URL", "qr":"Actualiser le QR", "lang":"Langue"},
    "pt": {"subtitle":"Painel do motor de inferência local", "llm":"URL do LLM (Strata)", "port":"Porta do monitor", "auto":"Iniciar com o Windows", "start":"Guardar e iniciar", "stop":"Parar", "open":"Abrir painel", "mobile":"Ligar a APK móvel", "copy":"Copiar URL", "qr":"Atualizar QR", "lang":"Idioma"},
    "it": {"subtitle":"Pannello del motore di inferenza locale", "llm":"URL LLM (Strata)", "port":"Porta del monitor", "auto":"Avvia con Windows", "start":"Salva e avvia", "stop":"Ferma", "open":"Apri pannello", "mobile":"Collega l'APK mobile", "copy":"Copia URL", "qr":"Aggiorna QR", "lang":"Lingua"},
    "zh": {"subtitle":"本地推理引擎面板", "llm":"LLM 地址（Strata）", "port":"监控端口", "auto":"随 Windows 启动", "start":"保存并启动", "stop":"停止", "open":"打开面板", "mobile":"连接移动 APK", "copy":"复制网址", "qr":"更新二维码", "lang":"语言"},
}


def read_lang():
    try:
        with open(TRAYLANGPATH, encoding="utf-8") as f:
            c = json.load(f).get("lang")
        return c if c in dict(LANGS) else "en"
    except Exception:
        # Primera ejecución: respetar el idioma del sistema si está disponible.
        # Si no forma parte de los idiomas soportados, usar inglés como idioma
        # internacional de reserva.
        try:
            import locale
            system = (locale.getlocale()[0] or "").split("_")[0].lower()
        except Exception:
            system = ""
        return system if system in dict(LANGS) else "en"


def write_lang(code):
    try:
        with open(TRAYLANGPATH, "w", encoding="utf-8") as f:
            json.dump({"lang": code}, f)
    except Exception:
        pass


TRAY_I18N = {
 "es": {"mostrar":"Mostrar","mostrar_monitor":"Mostrar monitor","siempre_encima":"Siempre encima","salir":"Salir","idioma":"Idioma","m_cpu_temp":"Temperatura CPU","m_gpu_temp":"Temperatura GPU","m_vram_free":"VRAM libre","m_ram_free":"RAM libre","m_llm_ram":"LLM en RAM","m_llm_vram":"LLM en VRAM","m_engine":"Estado motor","v_vram_free":"VRAM libre: ","v_ram_free":"RAM libre: ","motor_parado":"Motor: parado","motor_activo":"Motor: activo"},
 "en": {"mostrar":"Show","mostrar_monitor":"Show monitor","siempre_encima":"Always on top","salir":"Quit","idioma":"Language","m_cpu_temp":"CPU temperature","m_gpu_temp":"GPU temperature","m_vram_free":"Free VRAM","m_ram_free":"Free RAM","m_llm_ram":"LLM in RAM","m_llm_vram":"LLM in VRAM","m_engine":"Engine state","v_vram_free":"Free VRAM: ","v_ram_free":"Free RAM: ","motor_parado":"Engine: off","motor_activo":"Engine: on"},
 "zh": {"mostrar":"显示","mostrar_monitor":"显示监控","siempre_encima":"总是置顶","salir":"退出","idioma":"语言","m_cpu_temp":"CPU 温度","m_gpu_temp":"GPU 温度","m_vram_free":"可用显存","m_ram_free":"可用内存","m_llm_ram":"LLM 内存","m_llm_vram":"LLM 显存","m_engine":"引擎状态","v_vram_free":"可用显存：","v_ram_free":"可用内存：","motor_parado":"引擎：已停止","motor_activo":"引擎：运行中"},
 "fr": {"mostrar":"Afficher","mostrar_monitor":"Afficher le moniteur","siempre_encima":"Toujours au-dessus","salir":"Quitter","idioma":"Langue","m_cpu_temp":"Température CPU","m_gpu_temp":"Température GPU","m_vram_free":"VRAM libre","m_ram_free":"RAM libre","m_llm_ram":"LLM en RAM","m_llm_vram":"LLM en VRAM","m_engine":"État du moteur","v_vram_free":"VRAM libre : ","v_ram_free":"RAM libre : ","motor_parado":"Moteur : arrêté","motor_activo":"Moteur : actif"},
 "pt": {"mostrar":"Mostrar","mostrar_monitor":"Mostrar monitor","siempre_encima":"Sempre no topo","salir":"Sair","idioma":"Idioma","m_cpu_temp":"Temperatura CPU","m_gpu_temp":"Temperatura GPU","m_vram_free":"VRAM livre","m_ram_free":"RAM livre","m_llm_ram":"LLM na RAM","m_llm_vram":"LLM na VRAM","m_engine":"Estado do motor","v_vram_free":"VRAM livre: ","v_ram_free":"RAM livre: ","motor_parado":"Motor: parado","motor_activo":"Motor: ativo"},
 "it": {"mostrar":"Mostra","mostrar_monitor":"Mostra monitor","siempre_encima":"Sempre in alto","salir":"Esci","idioma":"Lingua","m_cpu_temp":"Temperatura CPU","m_gpu_temp":"Temperatura GPU","m_vram_free":"VRAM libera","m_ram_free":"RAM libera","m_llm_ram":"LLM in RAM","m_llm_vram":"LLM in VRAM","m_engine":"Stato del motore","v_vram_free":"VRAM libera: ","v_ram_free":"RAM libera: ","motor_parado":"Motore: spento","motor_activo":"Motore: attivo"},
}
TLANG = read_lang()


def tt(k, **v):
    s = (TRAY_I18N.get(TLANG) or TRAY_I18N["es"]).get(k)
    if s is None:
        s = TRAY_I18N["es"].get(k, k)
    for p, val in v.items():
        s = s.replace("{" + p + "}", str(val))
    return s


def read_tray_metrics():
    try:
        with open(TRAYCFGPATH, encoding="utf-8") as f:
            v = json.load(f)
        if isinstance(v, list):
            return v
    except Exception:
        pass
    return None


def write_tray_metrics(keys):
    try:
        with open(TRAYCFGPATH, "w", encoding="utf-8") as f:
            json.dump(list(keys), f)
    except Exception:
        pass


def _llm_ram_bytes():
    """RSS del proceso que escucha en el puerto del motor (RAM del LLM)."""
    import urllib.parse
    try:
        port = urllib.parse.urlparse(read_cfg()[0]).port
    except Exception:
        port = None
    if not port:
        port = 8081
    try:
        import psutil
        for c in psutil.net_connections(kind="inet"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port:
                try:
                    return psutil.Process(c.pid).memory_info().rss
                except Exception:
                    pass
    except Exception:
        pass
    return None


def _gib(b):
    return "%.1f GB" % (b / 1073741824)


def _m_cpu(m):
    t = m.get("cpu_temps") or []
    return "CPU: " + " / ".join("%g°" % x for x in t) if t else None


def _m_gpu_temp(m):
    v = (m.get("hardware") or {}).get("gpu_temp")
    return "GPU: %g°" % v if v is not None else None


def _m_vram_free(m):
    v = (m.get("engine") or {}).get("vram_free_mib")
    return tt("v_vram_free") + "%.1f GB" % (v / 1024) if v is not None else None


def _m_ram_free(m):
    hw = m.get("hardware") or {}
    if hw.get("ram_total") is not None and hw.get("ram_used") is not None:
        return tt("v_ram_free") + _gib(hw["ram_total"] - hw["ram_used"])
    return None


def _m_llm_ram(m):
    b = _llm_ram_bytes()
    return "LLM RAM: " + _gib(b) if b else None


def _m_llm_vram(m):
    v = (m.get("hardware") or {}).get("gpu_mem_used")
    if v is None:
        return None
    # El motor Strata da gpu_mem_used en bytes; el fallback _alt_metrics en MiB.
    gb = v / 1073741824 if v > 1e6 else v / 1024
    return "LLM VRAM: %.1f GB" % gb


def _m_engine(m):
    # Sin clave engine_down → /metrics reenviado del motor (activo); solo el
    # fallback _alt_metrics(down=True) la pone en True.
    if m.get("engine_down", False):
        return tt("motor_parado")
    model = (m.get("engine") or {}).get("model") or ""
    return tt("motor_activo") + (" · " + model if model else "")


METRICS = [
    ("cpu_temp", "Temperatura CPU", _m_cpu),
    ("gpu_temp", "Temperatura GPU", _m_gpu_temp),
    ("vram_free", "VRAM libre", _m_vram_free),
    ("ram_free", "RAM libre", _m_ram_free),
    ("llm_ram", "LLM en RAM", _m_llm_ram),
    ("llm_vram", "LLM en VRAM", _m_llm_vram),
    ("engine", "Estado motor", _m_engine),
]
DEFAULT_METRICS = ["cpu_temp", "engine"]


# ---------------- Ventana Rust (strata-monitor-rs.exe) ----------------
RS_EXE = "strata-monitor-rs.exe"
RS_TITLE = "Strata Monitor"

# constantes Win32 (mismo patrón que _hide_from_taskbar)
_SW_SHOW = 5
_HWND_TOPMOST, _HWND_NOTOPMOST = -1, -2
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOACTIVATE = 0x1, 0x2, 0x10


def _rs_exe_path():
    """Ruta de la exe Rust: la de junto al app; si falta, la copia desde _MEIPASS."""
    dst = os.path.join(APPDIR, RS_EXE)
    if os.path.exists(dst):
        return dst
    mp = getattr(sys, "_MEIPASS", None)
    if mp:
        src = os.path.join(mp, RS_EXE)
        if os.path.exists(src):
            try:
                import shutil
                shutil.copy2(src, dst)
                return dst
            except Exception:
                pass
    return None


def _win_pid_image(pid):
    """Ruta completa de la imagen del proceso (best effort; '' si no se puede)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(320)
        size = wintypes.DWORD(320)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        k.CloseHandle(h)


def _find_rust_hwnd(title=RS_TITLE, pid=None):
    """Hwnd de la ventana con ese título. Si se da pid, solo las suyas; si no,
    cualquier proceso excepto el actual (el tray)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    my_pid = os.getpid()
    hits = []

    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if b.value == title:
                wp = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(wp))
                if pid is not None:
                    if wp.value == pid:
                        hits.append(h)
                elif wp.value != my_pid:
                    hits.append(h)
        return True

    try:
        u.EnumWindows(callback(cb), 0)
    except Exception:
        return None
    return hits[0] if hits else None


def _rs_show(hwnd):
    """Muestra la ventana y la trae al frente (best effort).
    Si está minimizada usa SW_RESTORE (9): SW_SHOW (5) no la restaura."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    u.ShowWindow(hwnd, 9 if u.IsIconic(hwnd) else _SW_SHOW)
    try:
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _rs_set_ontop(hwnd, on):
    """Toggle WS_EX_TOPMOST vía SetWindowPos (HWND_TOPMOST / HWND_NOTOPMOST).
    argtypes obligatorios: sin ellos ctypes pasa el hwnd/insert-after como
    c_int de 32 bits y SetWindowPos falla silenciosamente en x64."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_uint]
    u.SetWindowPos(hwnd, _HWND_TOPMOST if on else _HWND_NOTOPMOST,
                   0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)


def _rs_windows(title=RS_TITLE):
    """Todas las ventanas con ese título que NO son de nuestro proceso: [(hwnd, pid)].
    Sin filtro de pid (hueco 2: permite adoptar una instancia lanzada a mano)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    my_pid = os.getpid()
    hits = []

    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if b.value == title:
                wp = wintypes.DWORD()
                u.GetWindowThreadProcessId(h, ctypes.byref(wp))
                if wp.value != my_pid:
                    hits.append((h, wp.value))
        return True

    try:
        u.EnumWindows(callback(cb), 0)
    except Exception:
        pass
    return hits


class RustProc:
    """Gestiona strata-monitor-rs.exe: lanza on-demand, rastrea, relanza si murió,
    mata al salir. Si el usuario lanzó la exe a mano (el Popen propio muere por el
    mutex), ADOPTA la ventana existente en vez de relanzar."""

    def __init__(self):
        self.p = None
        self.path = None
        self.ontop = False
        self.ext_pid = None     # pid de la instancia externa adoptada (no nuestra)
        self._cfg_mtime = None  # mtime de config.json en el último arranque

    def alive(self):
        return self.p is not None and self.p.poll() is None

    def ext_alive(self):
        """La instancia externa adoptada sigue viva."""
        if not self.ext_pid:
            return False
        try:
            import psutil
            return psutil.pid_exists(self.ext_pid)
        except Exception:
            return False

    def _cfg_path(self):
        return os.path.join(APPDIR, "config.json")

    def _note_cfg(self):
        try:
            self._cfg_mtime = os.path.getmtime(self._cfg_path())
        except Exception:
            self._cfg_mtime = None

    def _adopt(self):
        """Hueco 2: si hay una instancia ajena viva (ventana 'Strata Monitor' cuyo
        proceso es strata-monitor-rs.exe), adoptarla SIN relanzar. Devuelve True si
        adoptó. Se excluye el propio tray y cualquier otra ventana con el mismo título
        (p.ej. el configurador tkinter) comprobando imagen Y vida del proceso."""
        try:
            import psutil
        except Exception:
            psutil = None
        for h, pid in _rs_windows():
            if os.path.basename(_win_pid_image(pid)).lower() != RS_EXE.lower():
                continue
            if psutil is not None and not psutil.pid_exists(pid):
                continue  # ventana zombi de un proceso recién muerto
            self.ext_pid = pid
            self.p = None
            self._note_cfg()
            return True
        return False

    def start(self):
        """Lanza la exe si no está corriendo. False si no existe (→ fallback pywebview).
        Si el mutex la mata (ya hay una instancia del usuario), adopta esa instancia."""
        if self.alive():
            return True
        if self._adopt():
            return True
        self.path = _rs_exe_path()
        if not self.path:
            return False
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            self.p = subprocess.Popen([self.path], cwd=APPDIR, creationflags=flags)
        except Exception:
            self.p = None
            return False
        self._note_cfg()
        import time
        time.sleep(1.0)  # da tiempo al mutex de actuar (muerte rápida = instancia ajena)
        if self.p.poll() is not None:
            self.p = None
            self._adopt()
        return True

    def hwnd(self):
        # Si lanzamos nosotros el proceso, solo vale SU ventana (nunca la de
        # otro "Strata Monitor": app vieja con pywebview u otra instancia).
        # Con instancia adoptada, la ventana es la de ESE pid.
        # Sin proceso propio (tray recién arrancado), se adopta cualquier
        # ventana con el título excepto la del propio tray.
        if self.p is not None and self.alive():
            return _find_rust_hwnd(pid=self.p.pid)
        if self.ext_pid:
            return _find_rust_hwnd(pid=self.ext_pid)
        if self.p is not None:
            return None  # proceso propio muerto: la adopción la hacen show()/relaunch()
        return _find_rust_hwnd()

    def show(self):
        """'Mostrar monitor': muestra la ventana. Si el proceso propio murió por el
        mutex (instancia manual del usuario), adopta la ventana existente."""
        import time
        if not self.alive() and not self.start():
            return False
        for _ in range(20):          # espera hasta ~5 s a que exista la ventana
            h = self.hwnd()
            if h:
                _rs_show(h)
                if self.ontop:
                    _rs_set_ontop(h, True)
                return True
            time.sleep(0.25)
        return False

    def relaunch(self):
        """Watchdog: relanza la exe solo si LA LANZAMOS NOSOTROS y murió, y no hay
        ninguna instancia externa que adoptar."""
        if self.p is not None and not self.alive():
            self.p = None
            if not self._adopt():
                self.start()

    def check_cfg(self):
        """Hueco 4: la exe lee config.json solo al arrancar. Si el fichero cambia
        (configurador/edición externa) y la exe corre (propia o adoptada), relanzarla.
        Devuelve True si relanzó."""
        try:
            mt = os.path.getmtime(self._cfg_path())
        except Exception:
            return False
        if self._cfg_mtime is None:
            self._note_cfg()
            return False
        if mt == self._cfg_mtime:
            return False
        self._note_cfg()
        if not (self.alive() or self.ext_alive()):
            return False  # parada: el próximo arranque ya leerá la config nueva
        self.kill()
        self.ext_pid = None
        self.start()
        return True

    def kill(self):
        """'Salir': terminate + kill (WM_CLOSE de la exe solo OCULTA; hay que matar).
        Mata también la instancia externa adoptada, si la hay."""
        p, self.p = self.p, None
        if p and p.poll() is None:
            try:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except Exception:
                    p.kill()
            except Exception:
                pass
        if self.ext_pid:
            try:
                import psutil
                psutil.Process(self.ext_pid).terminate()
                try:
                    psutil.Process(self.ext_pid).wait(timeout=3)
                except Exception:
                    pass
            except Exception:
                pass
            self.ext_pid = None


def run_tray_app():
    """Bandeja: ventana Rust nativa si existe strata-monitor-rs.exe; fallback pywebview."""
    if _rs_exe_path():
        _run_tray_rust()
    else:
        _run_tray_pywebview()


def _run_tray_rust():
    """Bandeja con ventana nativa egui: gestiona el proceso Rust, sin pywebview."""
    import pystray
    title = RS_TITLE
    rp = RustProc()
    state = {"ontop": False}
    valid = {k for k, _, _ in METRICS}
    sel = [k for k in (read_tray_metrics() or DEFAULT_METRICS) if k in valid]
    last_vals = {}

    def show_win(*_):
        rp.show()

    def toggle_ontop(*_):
        state["ontop"] = not state["ontop"]
        rp.ontop = state["ontop"]
        h = rp.hwnd()
        if h:
            _rs_set_ontop(h, state["ontop"])

    def toggle_metric(key):
        def t(*_):
            if key in sel:
                sel.remove(key)
            else:
                sel.append(key)
            write_tray_metrics(sel)
        return t

    def do_quit(*_):
        rp.kill()
        try:
            icon.stop()
        except Exception:
            pass
        os._exit(0)

    def set_lang(c):
        def _f(*_):
            global TLANG
            TLANG = c
            write_lang(c)
            try:
                icon.menu = build_menu(dict(last_vals))
            except Exception:
                pass
            # la exe Rust lee lang.json de APPDIR ella misma (recarga en caliente)
        return _f

    def build_menu(vals):
        last_vals.clear()
        last_vals.update(vals)
        items = []
        for key, _l, _fn in METRICS:
            if key in sel and vals.get(key):
                items.append(pystray.MenuItem(vals[key], None))
        if items:
            items.append(pystray.Menu.SEPARATOR)
        # submenú "Mostrar": el Menu se pasa como action → pystray lo pinta anidado
        items.append(pystray.MenuItem(tt("mostrar"), pystray.Menu(*[
            pystray.MenuItem(tt("m_" + k), toggle_metric(k), checked=lambda i, k=k: k in sel)
            for k, _l, _ in METRICS])))
        items.append(pystray.MenuItem(tt("idioma"), pystray.Menu(*[
            pystray.MenuItem(nm, set_lang(c), checked=lambda i, c=c: TLANG == c)
            for c, nm in LANGS])))
        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(tt("mostrar_monitor"), show_win, default=True))
        items.append(pystray.MenuItem(tt("siempre_encima"), toggle_ontop,
                         checked=lambda i: state["ontop"]))
        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(tt("salir"), do_quit))
        return pystray.Menu(*items)

    icon = pystray.Icon(title, _tray_image(), title)
    icon.menu = build_menu({})
    icon.run_detached()

    def poll():
        import time
        global TLANG
        while True:
            time.sleep(5)
            try:
                TLANG = read_lang()
                rp.relaunch()            # relanza la exe Rust si murió
                rp.check_cfg()           # hueco 4: relanza si cambió config.json
                m = _fetch_metrics()
                vals = {}
                for key, _l, fn in METRICS:
                    if key in sel:
                        try:
                            vals[key] = fn(m)
                        except Exception:
                            vals[key] = None
                icon.menu = build_menu(vals)
                icon.tooltip = " · ".join(vals[k] for k in sel if vals.get(k)) or title
            except Exception:
                pass

    threading.Thread(target=poll, daemon=True).start()
    threading.Event().wait()             # sin pywebview: el hilo principal solo mantiene vivo


def _run_tray_pywebview():
    """Fallback: bandeja + ventana oculta pywebview (comportamiento histórico)."""
    import webview
    import pystray
    title = "Strata Monitor"
    win = webview.create_window(
        title, "http://127.0.0.1:%d" % read_cfg()[1],
        width=430, height=700, min_size=(360, 480), resizable=True,
        text_select=True, hidden=True)

    def _on_close():
        try:
            win.hide()          # minimizar a la bandeja en vez de cerrar
        except Exception:
            pass
        return False            # cancela el cierre (pywebview/WinForms)
    win.events.closing += _on_close

    state = {"ontop": False}
    valid = {k for k, _, _ in METRICS}
    sel = [k for k in (read_tray_metrics() or DEFAULT_METRICS) if k in valid]
    last_vals = {}

    def show_win(*_):
        try:
            win.show()
            win.focus()
        except Exception:
            pass
        _hide_from_taskbar(title)          # re-aplica tras mostrar (por si show() reseteó el estilo)
        def _rehide():
            import time
            time.sleep(0.2)
            _hide_from_taskbar(title)
        threading.Thread(target=_rehide, daemon=True).start()

    def toggle_ontop(*_):
        state["ontop"] = not state["ontop"]
        try:
            win.on_top = state["ontop"]
        except Exception:
            pass

    def toggle_metric(key):
        def t(*_):
            if key in sel:
                sel.remove(key)
            else:
                sel.append(key)
            write_tray_metrics(sel)
        return t

    def do_quit(*_):
        try:
            icon.stop()
        except Exception:
            pass
        os._exit(0)

    def set_lang(c):
        def _f(*_):
            global TLANG
            TLANG = c
            write_lang(c)
            try:
                icon.menu = build_menu(dict(last_vals))
            except Exception:
                pass
            try:
                win.evaluate_js("syncLang&&syncLang()")
            except Exception:
                pass
        return _f

    def build_menu(vals):
        last_vals.clear()
        last_vals.update(vals)
        items = []
        for key, _l, _fn in METRICS:
            if key in sel and vals.get(key):
                items.append(pystray.MenuItem(vals[key], None))
        if items:
            items.append(pystray.Menu.SEPARATOR)
        # submenú "Mostrar": el Menu se pasa como action → pystray lo pinta anidado
        items.append(pystray.MenuItem(tt("mostrar"), pystray.Menu(*[
            pystray.MenuItem(tt("m_" + k), toggle_metric(k), checked=lambda i, k=k: k in sel)
            for k, _l, _ in METRICS])))
        items.append(pystray.MenuItem(tt("idioma"), pystray.Menu(*[
            pystray.MenuItem(nm, set_lang(c), checked=lambda i, c=c: TLANG == c)
            for c, nm in LANGS])))
        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(tt("mostrar_monitor"), show_win, default=True))
        items.append(pystray.MenuItem(tt("siempre_encima"), toggle_ontop,
                         checked=lambda i: state["ontop"]))
        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(tt("salir"), do_quit))
        return pystray.Menu(*items)

    icon = pystray.Icon(title, _tray_image(), title)
    icon.menu = build_menu({})
    icon.run_detached()

    def poll():
        import time
        global TLANG
        while True:
            time.sleep(5)
            try:
                TLANG = read_lang()
                m = _fetch_metrics()
                vals = {}
                for key, _l, fn in METRICS:
                    if key in sel:
                        try:
                            vals[key] = fn(m)
                        except Exception:
                            vals[key] = None
                icon.menu = build_menu(vals)
                icon.tooltip = " · ".join(vals[k] for k in sel if vals.get(k)) or title
            except Exception:
                pass

    threading.Thread(target=poll, daemon=True).start()
    threading.Thread(target=_taskbar_poller, args=(title,), daemon=True).start()
    webview.start()


# ---------------- GUI ----------------
def run_gui():
    import tkinter as tk
    from tkinter import ttk

    llm, port = read_cfg()
    proc = ServerProc()

    root = tk.Tk()
    root.title("Strata Monitor")
    root.geometry("480x640")
    root.resizable(False, False)
    root.configure(bg="#0b0e17")

    fg, mut, acc = "#e8ecf8", "#8a93ad", "#8b7cff"
    f_t = ("Segoe UI", 13, "bold")
    f_n = ("Segoe UI", 10)
    f_s = ("Segoe UI", 9)
    start_lang = read_lang()
    sv = {k: tk.StringVar(value=v) for k, v in START_I18N[start_lang].items()}

    tk.Label(root, text="Strata Monitor", font=f_t, fg=acc, bg="#0b0e17").pack(pady=(16, 2))
    tk.Label(root, textvariable=sv["subtitle"], font=f_s, fg=mut,
             bg="#0b0e17").pack(pady=(0, 12))

    form = tk.Frame(root, bg="#0b0e17")
    form.pack(padx=24, fill="x")

    tk.Label(form, textvariable=sv["llm"], font=f_n, fg=fg, bg="#0b0e17").pack(anchor="w")
    e_url = tk.Entry(form, font=f_n, bg="#141827", fg=fg, insertbackground=fg,
                     relief="flat")
    e_url.insert(0, llm)
    e_url.pack(fill="x", pady=(2, 10), ipady=5)

    tk.Label(form, textvariable=sv["port"], font=f_n, fg=fg, bg="#0b0e17").pack(anchor="w")
    e_port = tk.Entry(form, font=f_n, bg="#141827", fg=fg, insertbackground=fg, relief="flat")
    e_port.insert(0, str(port))
    e_port.pack(fill="x", pady=(2, 10), ipady=5)

    auto = tk.BooleanVar(value=False)
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUNKEY, 0, winreg.KEY_READ)
        winreg.QueryValueEx(k, RUNNAME)
        auto.set(True)
    except Exception:
        pass
    tk.Checkbutton(form, textvariable=sv["auto"], variable=auto, font=f_n, fg=fg,
                   bg="#0b0e17", selectcolor="#141827", activebackground="#0b0e17",
                   activeforeground=fg).pack(anchor="w", pady=(0, 6))

    status = tk.Label(root, text="○ monitor parado", font=f_n, fg=mut, bg="#0b0e17")
    status.pack(pady=8)

    def refresh_status():
        if proc.alive():
            ip = lan_ip()
            status.config(text=f"● activo · en el móvil abre  http://{ip}:{port}", fg="#3ee6a0")
        else:
            status.config(text="○ monitor parado", fg=mut)
        root.after(2000, refresh_status)

    def start_monitor():
        url = e_url.get().strip().rstrip("/") or "http://127.0.0.1:8081"
        try:
            p = int(e_port.get().strip())
        except ValueError:
            status.config(text="✗ puerto no válido", fg="#ff6d8d")
            return
        write_cfg(url, p)
        set_autostart(auto.get())
        firewall(p)
        proc.start()
        refresh_qr()
        status.config(text="● arrancando…", fg="#ffc857")

    def stop_monitor():
        proc.stop()
        status.config(text="○ monitor parado", fg=mut)

    def open_panel():
        import webbrowser
        webbrowser.open(f"http://{lan_ip()}:{e_port.get().strip() or port}")

    btns = tk.Frame(root, bg="#0b0e17")
    btns.pack(pady=6)
    bstyle = dict(font=("Segoe UI", 10, "bold"), relief="flat", cursor="hand2",
                  bg="#1b2136", fg=fg, activebackground="#252c48", activeforeground=fg,
                  padx=14, pady=6)
    tk.Button(btns, textvariable=sv["start"], command=start_monitor, **bstyle).pack(side="left", padx=4)
    tk.Button(btns, textvariable=sv["stop"], command=stop_monitor, **bstyle).pack(side="left", padx=4)
    tk.Button(btns, textvariable=sv["open"], command=open_panel, **bstyle).pack(side="left", padx=4)

    def change_start_lang(_=None):
        code = lang_box.get().split(" ", 1)[0]
        if code not in START_I18N:
            return
        write_lang(code)
        for key, value in START_I18N[code].items():
            sv[key].set(value)

    lang_row = tk.Frame(form, bg="#0b0e17")
    lang_row.pack(fill="x", pady=(2, 8))
    tk.Label(lang_row, textvariable=sv["lang"], font=f_n, fg=fg, bg="#0b0e17").pack(side="left")
    lang_box = ttk.Combobox(lang_row, state="readonly", width=14,
                            values=[f"{c} {name}" for c, name in LANGS])
    lang_box.set(f"{start_lang} {dict(LANGS)[start_lang]}")
    lang_box.bind("<<ComboboxSelected>>", change_start_lang)
    lang_box.pack(side="right")

    # ---- apartado para conectar la APK del móvil ----
    import urllib.parse
    apk = tk.LabelFrame(root, text=" " + START_I18N[start_lang]["mobile"] + " ", bg="#0b0e17",
                        fg="#38e1ff", font=f_n)
    apk.pack(fill="x", padx=16, pady=(0, 6))
    url_lbl = tk.Label(apk, text="", bg="#0b0e17", fg=fg, font=("Consolas", 11, "bold"))
    url_lbl.pack(anchor="w", padx=10, pady=(6, 0))
    qr_lbl = tk.Label(apk, bg="#0b0e17")
    qr_lbl.pack(pady=6)
    hint = tk.Label(apk, text="Escanea el QR con la cámara del móvil: StrataMonitor\nconecta solo. También vale copiar la URL y escribirla en\nla app (engranaje ⚙).",
                    bg="#0b0e17", fg=mut, font=f_s, justify="left")
    hint.pack(anchor="w", padx=10)
    crow = tk.Frame(apk, bg="#0b0e17")
    crow.pack(pady=(0, 8))

    def refresh_qr(*_):
        u = "http://%s:%s" % (lan_ip(), e_port.get().strip() or port)
        url_lbl.config(text=u)
        try:
            import qrcode
            from PIL import Image, ImageTk
            img = qrcode.make("stratamonitor://setup?url=" + urllib.parse.quote(u, safe=""))
            qr_lbl.image = ImageTk.PhotoImage(img.resize((170, 170)))
            qr_lbl.config(image=qr_lbl.image, text="")
        except Exception:
            qr_lbl.config(image="", text="(instala qrcode+pillow para el QR)")

    def copy_url():
        root.clipboard_clear()
        root.clipboard_append(url_lbl.cget("text"))

    tk.Button(crow, textvariable=sv["copy"], command=copy_url, **bstyle).pack(side="left", padx=4)
    tk.Button(crow, textvariable=sv["qr"], command=refresh_qr, **bstyle).pack(side="left", padx=4)
    refresh_qr()

    tk.Label(root, text="El panel PWA se instala en el móvil desde Chrome (menú → Instalar app).",
             font=("Segoe UI", 8), fg=mut, bg="#0b0e17").pack(side="bottom", pady=8)

    refresh_status()
    root.protocol("WM_DELETE_WINDOW", lambda: (proc.stop(), root.destroy()))
    root.mainloop()


if __name__ == "__main__":
    if "--server" in sys.argv:
        run_headless()
    else:
        run_gui()
