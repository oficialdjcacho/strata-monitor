"""Monitor ligero: sirve el panel PWA y reenvía /metrics del LLM.

Configuración en config.json (junto al exe/script):
  { "llm_url": "http://127.0.0.1:8081", "port": 8082 }
"""
import http.server, urllib.request, os, sys, json, threading, time, re, subprocess

# en Windows, subprocess.run de apps de consola (typeperf/nvidia-smi) sin esta
# bandera parpadea una ventana conhost por llamada: CREATE_NO_WINDOW.
_NO_WIN = 0x08000000 if os.name == "nt" else 0
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):          # PyInstaller onefile: recursos en _MEIPASS
    HERE = sys._MEIPASS

def _cfg():
    p = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "config.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

CFG = _cfg()
PORT = int(CFG.get("port", 8082))
ENGINE = str(CFG.get("llm_url", "http://127.0.0.1:8081")).rstrip("/")

_LANGS = ("es", "en", "zh", "fr", "pt", "it")
def _lang_file():
    return os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "lang.json")
def _lang_get():
    try:
        with open(_lang_file(), encoding="utf-8") as f:
            d = json.load(f)
        if d.get("lang") in _LANGS:
            return {"lang": d["lang"]}
    except Exception:
        pass
    return {"lang": "es"}
def _lang_set(code):
    if code in _LANGS:
        try:
            with open(_lang_file(), "w", encoding="utf-8") as f:
                json.dump({"lang": code}, f)
            return True
        except Exception:
            pass
    return False

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
    "/i18n.js": ("i18n.js", "application/javascript; charset=utf-8"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
}

# --- CPU por nucleo (thread de muestreo) ---
# El total (_util) usa la misma métrica que el Administrador de tareas.
# Se conserva typeperf para mantener esa paridad, pero se cachea durante
# 10 segundos: ya no se lanza un proceso externo en cada muestra.
_cores = []
_util = [None]
_util_at = [0.0]
_tp_factor = [None]

def _cpu_util_total():
    now = time.time()
    if _util[0] is not None and now - _util_at[0] < 10:
        return _util[0]
    # Los nombres de los contadores de rendimiento están localizados.
    # Probar inglés primero permite que funcione en la mayoría de equipos;
    # el segundo intento mantiene compatibilidad con Windows en español.
    paths = (
        "\\Processor Information(_Total)\\% Processor Utility",
        "\\Información del procesador(_Total)\\% de utilidad del procesador",
    )
    for path in paths:
        try:
            r = subprocess.run(
                ["typeperf", path, "-sc", "1", "-si", "1"],
                capture_output=True, timeout=8, creationflags=_NO_WIN)
            txt = r.stdout.decode("utf-8", "replace")
            vals = re.findall(r'"(-?\d+\.?\d*)"\s*$', txt, re.M)
            if vals:
                _util[0] = max(0.0, min(100.0, float(vals[-1])))
                _util_at[0] = now
                break
        except Exception:
            continue
    return _util[0]

try:
    import psutil
    def _sample():
        global _cores
        while True:
            try:
                # psutil proporciona las barras por hilo sin procesos hijos.
                per = psutil.cpu_percent(interval=1.0, percpu=True)
                _cores = [max(0.0, min(100.0, v)) for v in per]
                util = _cpu_util_total()
                mean = (sum(_cores) / len(_cores)) if _cores else 0
                if util is not None and mean > 0.05:
                    raw = min(4.0, max(1.0, util / mean))
                    _tp_factor[0] = (raw if _tp_factor[0] is None
                                     else 0.85 * _tp_factor[0] + 0.15 * raw)
                    _cores = [min(100.0, v * _tp_factor[0]) for v in _cores]
            except Exception:
                pass
            time.sleep(3)
    threading.Thread(target=_sample, daemon=True).start()
except ImportError:
    pass

# --- top procesos (VRAM via nvidia-smi, RAM via psutil), cache 5 s ---
_PROCS = {"t": 0.0, "d": None}

def _procs():
    import time
    now = time.time()
    if _PROCS["d"] and now - _PROCS["t"] < 5:
        return _PROCS["d"]
    out = {"vram": [], "ram": []}
    try:
        import psutil
        allp = []
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                allp.append((p.info["pid"], p.info["name"] or "?", p.info["memory_info"].rss))
            except Exception:
                pass
        names = {a: b for a, b, _ in allp}
        allp.sort(key=lambda t: -t[2])
        out["ram"] = [{"pid": a, "name": b, "mib": round(c / 1048576, 1)} for a, b, c in allp[:5]]
        try:
            import subprocess
            r = subprocess.run(
                ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=6, creationflags=_NO_WIN)
            rows = []
            for line in r.stdout.splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 2 and parts[0].isdigit():
                    mib = None
                    try:
                        mib = round(float(parts[1]), 1)
                    except ValueError:
                        pass   # WDDM: nvidia-smi no expone VRAM por proceso
                    rows.append({"pid": int(parts[0]),
                                 "name": names.get(int(parts[0]), "pid " + parts[0]),
                                 "mib": mib})
            rows.sort(key=lambda d: -(d["mib"] if d["mib"] is not None else -1))
            out["vram"] = rows[:5]
        except Exception as e:
            out["vram_error"] = str(e)[:120]
    except Exception as e:
        out["error"] = str(e)[:120]
    _PROCS.update(t=now, d=out)
    return out


# --- adaptador de motores: strata (passthrough) | ollama | openai-compatible ---
_KIND = {"k": None, "t": 0.0}
_MODEL = {"v": "", "t": 0.0}
_T0 = time.time()
_COLS = {k: deque(maxlen=60) for k in ("gpu_util", "gpu_mem_used", "gpu_temp", "gpu_power",
                                       "gpu_pcie_rx_mb", "cpu", "ram_used", "disk_read_mb",
                                       "tok_s", "prefill_tok_s_mean")}

def _smi():
    """Métricas GPU vía nvidia-smi (MiB, W, C). {} si no hay NVIDIA."""
    import subprocess
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,power.draw,memory.used,memory.total",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
            creationflags=_NO_WIN)
        u, t, p, mu, mt = [x.strip() for x in r.stdout.splitlines()[0].split(",")]
        return {"gpu_util": float(u), "gpu_temp": float(t), "gpu_power": float(p),
                "gpu_mem_used": float(mu), "gpu_mem_total": float(mt)}
    except Exception:
        return {}

# --- temperaturas CPU por nodo ---
# Primaria: StrataSensorHost (motor embebido, 127.0.0.1:8086, corre elevado vía
# tarea programada; sin dependencias externas). Fallback: LibreHardwareMonitor
# web server (:8085), por si el motor embebido no está levantado.
_LHM = {"t": 0.0, "v": None}
LHM_URL = str(CFG.get("lhm_url", "http://127.0.0.1:8085")).rstrip("/")
EMBEDDED_URL = str(CFG.get("embedded_url", "http://127.0.0.1:8086")).rstrip("/")

def _embedded_temps():
    """[°C por socket NUMA] desde el motor embebido StrataSensorHost (:8086)."""
    try:
        with urllib.request.urlopen(EMBEDDED_URL + "/temps", timeout=1.5) as r:
            d = json.loads(r.read())
        t = d.get("cpu_temps")
        return t if t else None
    except Exception:
        return None

def _lhm_temps():
    """[°C por socket NUMA] desde /data.json de LHM (fallback). Nodo CPU = hardware
    con ImageURL images_icon/cpu.png; temp = máx de sensores Type=Temperature,
    fuera 'Distance to TjMax'; prioridad 'Core Max' > 'CPU Core #N' > resto."""
    try:
        with urllib.request.urlopen(LHM_URL + "/data.json", timeout=1.5) as r:
            d = json.loads(r.read())
        out = []
        def walk(n):
            for c in d.get("Children", []) if n is None else (n.get("Children") or []):
                if str(c.get("ImageURL", "")).endswith("cpu.png"):
                    pairs = []
                    def s(n2):
                        if str(n2.get("Type", "")) == "Temperature":
                            m = re.search(r"-?\d+(?:[.,]\d+)?", str(n2.get("Value", "")))
                            if m:
                                pairs.append((str(n2.get("Text", "")), float(m.group(0).replace(",", "."))))
                        for c2 in n2.get("Children") or []:
                            s(c2)
                    s(c)
                    real = [(n, v) for n, v in pairs if "tjmax" not in n.lower()]
                    coremax = [v for n, v in real if n.strip().lower() == "core max"]
                    cores = [v for n, v in real if n.strip().lower().startswith("cpu core #")]
                    pick = coremax or cores or [v for _, v in real]
                    if pick:
                        out.append(round(max(pick), 1))
                else:
                    walk(c)
        walk(None)
        return out or None
    except Exception:
        return None

def _cpu_temps():
    now = time.time()
    if _LHM["v"] is not None and now - _LHM["t"] < 5:
        return _LHM["v"]
    out = _embedded_temps()          # motor embebido primero (sin deps externas)
    if not out:
        out = _lhm_temps()           # fallback: LHM externo
    _LHM.update(t=now, v=out)
    return _LHM["v"]

def _kind():
    """auto-detección: /metrics con history=strata; /api/ps=ollama; /v1/models=openai."""
    forced = str(CFG.get("engine_kind", "auto")).lower()
    if forced in ("strata", "ollama", "openai"):
        return forced
    now = time.time()
    if _KIND["k"] and now - _KIND["t"] < 30:
        return _KIND["k"]
    k = None
    try:
        with urllib.request.urlopen(ENGINE + "/metrics", timeout=3) as r:
            if b'"history"' in r.read():
                k = "strata"
    except Exception:
        pass
    if k is None:
        for path, kind in (("/api/ps", "ollama"), ("/v1/models", "openai")):
            try:
                with urllib.request.urlopen(ENGINE + path, timeout=3) as r:
                    r.read(200)
                k = kind
                break
            except Exception:
                pass
    _KIND.update(k=k, t=now)
    return k

def _model():
    now = time.time()
    if _MODEL["v"] and now - _MODEL["t"] < 30:
        return _MODEL["v"]
    v = ""
    for path, key in (("/api/ps", "name"), ("/api/tags", "name"), ("/v1/models", "id")):
        try:
            with urllib.request.urlopen(ENGINE + path, timeout=3) as r:
                d = json.loads(r.read())
            ms = d.get("models") or d.get("data") or []
            if ms:
                v = ms[0].get(key, "")
                break
        except Exception:
            pass
    _MODEL.update(v=v, t=now)
    return v

def _prom_rates():
    """tok/s de generación y prefill desde el /metrics Prometheus del motor.
    Devuelve (gen_tok_s, prompt_tok_s) o (None, None) si no hay endpoint."""
    try:
        with urllib.request.urlopen(ENGINE + "/metrics", timeout=3) as r:
            text = r.read().decode("utf-8", "replace")
    except Exception:
        _PROM["ok"] = False
        return None, None
    cur = {}
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        name, _, rest = line.partition(" ")
        if not rest:
            continue
        try:
            v = float(rest.strip().rsplit(" ", 1)[-1])
        except ValueError:
            continue
        cur[name] = cur.get(name, 0.0) + v
    now = time.time()
    prev, pt = _PROM["prev"], _PROM["t"]
    _PROM["prev"], _PROM["t"], _PROM["ok"] = cur, now, True
    if not prev:
        return None, None
    dt = max(0.001, now - pt)

    def d(pred):
        return sum(cur[k] - prev[k] for k in cur if k in prev and pred(k))

    gen = d(lambda k: ("eval" in k or "generat" in k or "predicted" in k)
            and "prompt" not in k and k.endswith(("_total", "_n", "_count")))
    prompt = d(lambda k: "prompt" in k and ("token" in k or k.endswith("_n"))
               and "duration" not in k and "seconds" not in k)
    return gen / dt, prompt / dt


_RATE = {"gen": 0.0, "prompt": 0.0, "t": 0.0}
_PROM = {"prev": {}, "t": 0.0, "ok": False}


def _sample_alt():
    """Bucle de muestreo local (cpu/ram/gpu) para motores sin /metrics propio."""
    while True:
        try:
            if _kind() != "strata":   # ollama/openai/motor-caído: muestreo local
                import psutil
                vm = psutil.virtual_memory()
                g = _smi()
                cpu_avg = (sum(_cores) / len(_cores)) if _cores else psutil.cpu_percent(percpu=False)
                pts = {"gpu_util": g.get("gpu_util"), "gpu_mem_used": g.get("gpu_mem_used"),
                       "gpu_temp": g.get("gpu_temp"), "gpu_power": g.get("gpu_power"),
                       "gpu_pcie_rx_mb": 0.0, "cpu": cpu_avg, "ram_used": vm.used,
                       "disk_read_mb": 0.0, "tok_s": 0.0, "prefill_tok_s_mean": 0.0}
                g_rate, p_rate = _prom_rates()
                if g_rate is not None:
                    _RATE.update(gen=g_rate, prompt=p_rate, t=time.time())
                    pts["tok_s"] = g_rate
                    pts["prefill_tok_s_mean"] = p_rate
                for key, val in pts.items():
                    _COLS[key].append(val if val is not None else 0.0)
                _model()
        except Exception:
            pass
        time.sleep(2)
threading.Thread(target=_sample_alt, daemon=True).start()

def _alt_metrics(down=False):
    """Esquema Strata-normalizado para ollama/openai/motor-caído: history
    columnar 60 pts. down=True → engine_down:true (el front marca 'apagado')."""
    import psutil
    vm = psutil.virtual_memory()
    g = _smi()
    hist = {k: list(v) for k, v in _COLS.items()}
    if not hist["tok_s"]:
        hist = {k: [0.0] * 60 for k in _COLS}
    vt, vu = g.get("gpu_mem_total"), g.get("gpu_mem_used")
    hot = time.time() - _RATE["t"] < 4
    state = "idle"
    if hot and _RATE["gen"] > 0.05:
        state = "decoding"
    elif hot and _RATE["prompt"] > 0.05:
        state = "reading"
    d = {"history": hist,
         "hardware": {"gpu_power_limit": 0.0, "gpu_pcie_gen": 0, "gpu_pcie_rx_mb": 0.0,
                      "cpu": (sum(_cores) / len(_cores)) if _cores else 0.0,
                      "ram_used": vm.used, "ram_total": vm.total,
                      "gpu_mem_total": vt * 1048576 if vt is not None else None},
         "engine": {"model": _model() or ("" if down else "engine"), "expert_slots": 0,
                    "vram_free_mib": round(vt - vu) if vt is not None and vu is not None else None},
         "live": {"state": state, "phase": "",
                  "tok_s": _RATE["gen"] if hot else None,
                  "prefill_tok_s_mean": _RATE["prompt"] if hot else None},
         "requests": [],
         "totals": {"requests": 0, "since": int(_T0)},
         "cores": _cores, "cpu_util": _util[0]}
    for k in ("gpu_util", "gpu_temp", "gpu_power", "gpu_mem_used"):
        if g.get(k) is not None:
            d["hardware"][k] = g[k]
    d["cpu_temps"] = _cpu_temps()
    if down:
        d["engine_down"] = True
    return d


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, PUT, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/metrics"):
            if _kind() in ("ollama", "openai"):
                body = json.dumps(_alt_metrics()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)
                return
            try:
                with urllib.request.urlopen(ENGINE + "/metrics", timeout=5) as r:
                    body = r.read()
                try:
                    d = json.loads(body)
                    if _cores:
                        d["cores"] = _cores
                    if _util[0] is not None:
                        d["cpu_util"] = _util[0]
                    ct = _cpu_temps()
                    if ct is not None:
                        d["cpu_temps"] = ct
                    body = json.dumps(d).encode()
                except Exception:
                    pass
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")   # PWA apuntando a otro servidor
                self.end_headers()
                self.wfile.write(body)
            except Exception:
                # motor caído: hardware LOCAL en vez de 502 — las tarjetas
                # VRAM/RAM/GPU/CPU siguen vivas sin modelo cargado
                body = json.dumps(_alt_metrics(down=True)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)
            return
        path = self.path.split("?")[0]
        if path == "/procs":
            body = json.dumps(_procs()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/lang":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(_lang_get()).encode())
            return
        if path in STATIC:
            fname, ctype = STATIC[path]
            try:
                with open(os.path.join(HERE, fname), "rb") as f:
                    body = f.read()
            except OSError:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_PUT(self):
        if self.path.split("?")[0] == "/api/lang":
            try:
                n = int(self.headers.get("Content-Length", 0))
                code = json.loads(self.rfile.read(n).decode("utf-8")).get("lang")
            except Exception:
                code = None
            ok = _lang_set(code)
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"lang": code, "ok": ok}).encode())
            return
        self.send_response(404)
        self.end_headers()

if __name__ == "__main__":
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H)
    print(f"monitor en http://0.0.0.0:{PORT} · engine {ENGINE}", flush=True)
    srv.serve_forever()
