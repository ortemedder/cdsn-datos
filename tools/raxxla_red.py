#!/usr/bin/env python3
"""r1.9 · ARCHIVO DE LA RED sobre Raxxla (🔒 secreto, en preparación).
r1.9: cada parte de la sonda guarda la hora en que sale («t»): la web avisa en la cabecera durante 48 horas.
r1.8: el parte de la sonda lleva el enlace a la web original de cada pista («abiertas_url», «cerradas_url») y de cada
      noticia («enlaces», por titular). Solo se guardan enlaces a páginas que la IA abrió o que están en el archivo.
r1.7: PARTE SEMANAL DE LA SONDA (público, raxxla_parte.json): en cada búsqueda la IA escribe también un parte corto
      para los visitantes (señal principal, pistas abiertas y cerradas, nivel de señal y una frase del Padrino).
      Sin costes, modelo ni descartes. Las fuentes barridas y las fichas nuevas/actualizadas las pone el programa.
      Se ve en la web solo con el interruptor «parte_sonda» de ajustes.json.
r1.6: la IA tiene que ABRIR siempre el hilo del foro, Reddit, Galnet y las noticias de Frontier antes de concluir,
      y resumir lo nuevo del hilo del foro como actualización de su ficha. Esfuerzo alto. La ventana de días sale
      de los días configurados (una vez por semana = 8 días).
r1.5: guarda el detalle de cada búsqueda en raxxla_red_detalle.json (consultas que hizo la IA, páginas que leyó,
      fichas que propuso y qué se hizo con cada una, con el motivo si se descartó); se ve en el Almirantazgo.
      Modo «recuperar»: vuelve a bajar el resultado de un lote ya hecho (RAXXLA_LOTE_ID) solo para ver su detalle.
r1.4: por lote (Message Batches, −50 % en tokens): se envía y se recoge sola en las comprobaciones siguientes
      (cada 15 min); suele tardar menos de 1 h. «lote» en la configuración; a petición se puede elegir.
r1.3: búsqueda a petición desde el Almirantazgo (workflow_dispatch) con el modelo que se elija en ese momento
      (RAXXLA_MODELO) y temas solo para esa vez (RAXXLA_TEMAS).
r1.2: si lo que encuentra amplía una ficha que ya existe, la ACTUALIZA (y la sube arriba) en vez de crear otra.
      Marcas «nuevo: fecha» y «actualizado: fecha» en lo que cambió en la última búsqueda; se quitan en la siguiente.
r1.1: dos veces por semana, con parámetros en raxxla_red_config.json (se cambian en el Almirantazgo):
      días, hora, modelo, máximo de fichas y de búsquedas, temas y tope de gasto al mes.
      Cada búsqueda se apunta en raxxla_red_estado.json con su coste real (tokens y búsquedas).

Los días que toca pregunta a Claude, con búsqueda web, qué hay de nuevo en la red sobre Raxxla
(foros de Frontier, wikis, Reddit, prensa, Galnet) y añade las fichas nuevas ARRIBA de raxxla_red.txt.
Nunca toca las fichas que ya hay; descarta las que repiten un enlace que ya está en el archivo.

Uso:  python3 tools/raxxla_red.py auto     (lo lanza el workflow: solo busca si toca según la configuración)
      python3 tools/raxxla_red.py normal   (busca ya, a mano)
      python3 tools/raxxla_red.py prueba   (busca y enseña las fichas, sin escribir)
Necesita el secreto ANTHROPIC_API_KEY (el mismo que usa el parte de la IA).
"""
import datetime, json, os, re, sys, urllib.error, urllib.request, zoneinfo

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVO = os.path.join(RAIZ, "raxxla_red.txt")
ESTADO = os.path.join(RAIZ, "raxxla_red_estado.json")   # búsquedas hechas y lo que costó cada una
CONFIG = os.path.join(RAIZ, "raxxla_red_config.json")
DETALLE = os.path.join(RAIZ, "raxxla_red_detalle.json")   # lo que contestó la IA en cada búsqueda (las 20 últimas)
PARTE = os.path.join(RAIZ, "raxxla_parte.json")   # r1.7: partes semanales para la web (públicos, sin costes)
VISTO = {"consultas": [], "lecturas": [], "texto": "", "dias": 8, "t": 0}   # se va llenando con cada respuesta de la API   # parámetros (Almirantazgo › 🌀 Raxxla › 🛰 Archivo de la red)
API = "https://api.anthropic.com/v1/messages"
MODELOS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
PRECIO = {"opus": (4.0, 20.0), "sonnet": (2.0, 10.0), "haiku": (0.10, 0.50)}   # $ por millón de tokens (entrada, salida)
PRECIO_BUSQUEDA = 0.01                                                     # $ por búsqueda web (10 $ cada 1.000)
DIAS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
PAGINAS_FIJAS = [   # r1.6: la IA las abre siempre (web_fetch solo abre direcciones que estén en la conversación)
    "https://forums.frontier.co.uk/threads/the-quest-to-find-raxxla.168253/latest",
    "https://old.reddit.com/r/EliteDangerous/search?q=raxxla&restrict_sr=on&sort=new&t=month",
    "https://www.reddit.com/r/EliteDangerous/search/?q=raxxla&sort=new",
    "https://community.elitedangerous.com/galnet",
    "https://www.elitedangerous.com/news",
]
MADRID = zoneinfo.ZoneInfo("Europe/Madrid")
DEF = {"activo": True, "dias": ["lun", "vie"], "hora": "10:00", "modelo": "opus", "max_fichas": 5,
       "max_busquedas": 10, "temas": "", "tope_mes": 8, "lote": True}
TIPOS = {"canon", "desarrolladores", "comunidad", "pista", "prensa"}

INSTRUCCIONES = """Eres el documentalista del escuadrón Caballeros de Sion (Elite Dangerous). Mantienes un archivo \
en español con lo que se publica en la red sobre Raxxla, la Rueda Oscura (The Dark Wheel), Soontill, el Omphalos Rift \
y pistas relacionadas.

Busca en la web NOVEDADES de los últimos {dias} días (hoy es {hoy}): mensajes nuevos en el hilo «The Quest To Find Raxxla» \
del foro de Frontier, Reddit (r/EliteDangerous), wikis, Galnet, notas de parche, directos de Frontier, prensa o vídeos. \
También vale algo más antiguo e importante que NO esté ya en el archivo.

Cómo trabajar (OBLIGATORIO, no te quedes en los resultados del buscador):
1. ABRE con web_fetch, una a una, las páginas fijas que te paso en el mensaje (el hilo del foro, Reddit, Galnet, noticias \
de Frontier). Si alguna no se puede abrir, prueba otra dirección del mismo sitio (por ejemplo la página anterior del hilo, \
o old.reddit.com) y sigue con las demás.
2. Después busca con web_search lo que hayas visto mencionar y ABRE los resultados que parezcan nuevos antes de decidir.
3. El hilo del foro casi siempre tiene mensajes nuevos: resume las teorías, sistemas, pistas o discusiones de esos días \
(quién, qué propone, si alguien lo ha comprobado) y mándalo en «actualiza» con el titular de la ficha del foro{foro}. \
Solo si de verdad no hay mensajes en esa ventana, no lo actualices.
4. Antes del JSON, escribe en pocas líneas qué páginas abriste y qué viste en cada una (aunque no haya nada nuevo).
5. Escribe también el PARTE SEMANAL DE LA SONDA, que se publica en la web del escuadrón para todos los pilotos. \
Tono de transmisión de una sonda de investigación: serio, con algo de misterio, pero sin exagerar ni inventar. \
NADA técnico de esta tarea (ni costes, ni modelos, ni «fichas descartadas», ni «JSON»). Español de España.
   - «senal»: la señal principal de la semana, 2 a 4 frases (lo más interesante que se ha visto, aunque sea poco; \
si no hubo nada, dilo con elegancia: «silencio en todas las frecuencias…»).
   - «abiertas»: 0 a 3 pistas o teorías que siguen vivas o que alguien está investigando (una línea cada una).
   - «cerradas»: 0 a 3 pistas que se han descartado o comprobado esta semana (una línea cada una).
   - Cada pista, abierta o cerrada, lleva en «url» la página donde la has leído. Si es del foro, el enlace al mensaje \
concreto (…/post-NÚMERO) cuando lo veas en la página; si no, el de la página del hilo. No inventes enlaces: si no lo tienes, deja «url» vacía.
   - «nivel»: de 1 (silencio) a 5 (señal fortísima: un hallazgo o una declaración de Frontier) según lo movida que esté la semana.
   - «frase»: una frase corta y con carácter de MK1 EL PADRINO, el explorador veterano del escuadrón que lleva la \
bitácora de Raxxla (sobrio, irónico, nunca se rinde). Sin comillas.

Reglas:
- Nada inventado: cada ficha sale de una página que has leído, y lleva su enlace.
- No repitas lo que ya está en el archivo (te paso sus titulares y enlaces). Si encuentras algo NUEVO sobre un tema que ya \
tiene ficha (otro mensaje en el mismo hilo, una respuesta de Frontier, un avance), NO crees otra ficha: ponlo en «actualiza» \
con el titular EXACTO de la ficha que ya existe y, en «resumen», solo lo nuevo.
- Distingue bien: «canon» (lo que dice el juego o Galnet), «desarrolladores» (lo que ha dicho gente de Frontier), \
«comunidad» (teorías y búsquedas de jugadores), «pista» (un hallazgo concreto en el juego), «prensa».
- Resumen en español de España, claro y corto (3 a 8 líneas), con fechas cuando las haya. Di si algo es especulación.
- Si no hay nada nuevo que merezca la pena, devuelve una lista vacía. Es lo normal muchas semanas.
- Como mucho {maxf} fichas.{temas}

Al terminar, tu ÚLTIMO mensaje debe ser SOLO un JSON así, sin nada más:
{{"fichas": [{{"titular": "…", "tipo": "comunidad", "fuentes": ["https://…"], "resumen": "…"}}],
 "actualiza": [{{"titular": "titular exacto de la ficha que ya existe", "fuentes": ["https://…"], "resumen": "solo lo nuevo"}}],
 "parte": {{"senal": "…", "abiertas": [{{"texto": "…", "url": "https://…"}}], "cerradas": [{{"texto": "…", "url": "https://…"}}], "nivel": 2, "frase": "…"}}}}"""


def lee_json(f, defecto):
    try:
        return json.load(open(f, encoding="utf-8"))
    except Exception:
        return defecto


def config():
    c = {**DEF, **{k: v for k, v in lee_json(CONFIG, {}).items() if not k.startswith("_")}}
    c["dias"] = [d for d in c.get("dias") or [] if d in DIAS]
    if os.environ.get("RAXXLA_MODELO") in MODELOS:   # búsqueda a petición con otro modelo, solo esa vez
        c["modelo"] = os.environ["RAXXLA_MODELO"]
    if os.environ.get("RAXXLA_LOTE") in ("si", "no"):   # a petición: por lote o al momento, solo esa vez
        c["lote"] = os.environ["RAXXLA_LOTE"] == "si"
    c["lote"] = bool(c.get("lote", True))
    if (os.environ.get("RAXXLA_TEMAS") or "").strip():
        c["temas"] = os.environ["RAXXLA_TEMAS"].strip()[:300]
    c["modelo"] = c["modelo"] if c["modelo"] in MODELOS else "opus"
    c["max_fichas"] = max(1, min(10, int(c.get("max_fichas") or 5)))
    c["max_busquedas"] = max(3, min(25, int(c.get("max_busquedas") or 10)))
    c["tope_mes"] = max(0.0, float(c.get("tope_mes") or 0))
    return c


def gastado_mes(est, ahora):
    return round(sum(x.get("coste", 0) for x in est.get("ultimas", []) if str(x.get("fecha", "")).startswith(ahora.strftime("%Y-%m"))), 3)


def toca(c, est, ahora):
    """Modo auto: ¿hay que buscar ahora? Devuelve (sí/no, motivo)."""
    if not c["activo"]:
        return False, "apagada en la configuración"
    if DIAS[ahora.weekday()] not in c["dias"]:
        return False, "hoy no toca"
    h, m = (int(x) for x in (str(c["hora"]) + ":0").split(":")[:2])
    if (ahora.hour, ahora.minute) < (h, m):
        return False, f"toca hoy a partir de las {h:02d}:{m:02d}"
    if est.get("fecha") == ahora.date().isoformat():
        return False, "hoy ya se buscó"
    g = gastado_mes(est, ahora)
    if c["tope_mes"] and g >= c["tope_mes"]:
        return False, f"tope del mes alcanzado ({g} $ de {c['tope_mes']} $)"
    return True, "toca"


def ventana(c):
    """Días hacia atrás que mira: el hueco más largo entre dos días de búsqueda, más uno de solape (1/semana = 8)."""
    d = sorted(DIAS.index(x) for x in c["dias"])
    if not d:
        return 8
    huecos = [(d[(i + 1) % len(d)] - d[i]) % 7 or 7 for i in range(len(d))]
    return max(huecos) + 1


def lee_archivo():
    try:
        return open(ARCHIVO, encoding="utf-8").read()
    except FileNotFoundError:
        return ""


def fichas_existentes(txt):
    """Titulares y enlaces de lo que ya hay, para no repetir."""
    cuerpo = "\n".join(l for l in txt.split("\n") if not l.lstrip().startswith("#"))
    tit, urls, foro = [], set(), ""
    for b in re.split(r"^---\s*$", cuerpo, flags=re.M):
        ls = [l for l in b.strip().split("\n") if l.strip()]
        if not ls:
            continue
        tit.append(ls[0].strip())
        for l in ls[1:]:
            m = re.match(r"\s*fuente\s*:\s*(\S+)", l, re.I)
            if m:
                urls.add(normaliza(m.group(1)))
                if "the-quest-to-find-raxxla" in m.group(1) and not foro:
                    foro = ls[0].strip()
    return tit, urls, foro


def normaliza(u):
    return u.strip().rstrip("/").split("#")[0].replace("http://", "https://").lower()


def api(metodo, url, cuerpo=None, beta=None, crudo=False):
    clave = os.environ.get("ANTHROPIC_API_KEY", "")
    if not clave:
        raise SystemExit("Falta el secreto ANTHROPIC_API_KEY en GitHub")
    h = {"x-api-key": clave, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    if beta:
        h["anthropic-beta"] = beta
    req = urllib.request.Request(url, method=metodo, headers=h, data=json.dumps(cuerpo).encode() if cuerpo is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            t = r.read().decode("utf-8")
            return t if crudo else json.loads(t)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Error de la API {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")


def peticion(existentes, dias, c, lote=False):
    hoy = datetime.datetime.now(MADRID)
    yaesta = "\n".join(f"- {t}" for t in existentes[0]) or "(vacío)"
    enlaces = "\n".join(sorted(existentes[1])) or "(ninguno)"
    fijas = "\n".join(f"- {u}" for u in PAGINAS_FIJAS)
    msgs = [{"role": "user", "content": f"PÁGINAS QUE TIENES QUE ABRIR SIEMPRE:\n{fijas}\n\n"
                                        f"FICHAS QUE YA ESTÁN EN EL ARCHIVO:\n{yaesta}\n\nENLACES YA USADOS:\n{enlaces}\n\n"
                                        "Ábrelas, busca novedades y devuélveme el JSON."}]
    foro = next((t for t in existentes[0] if "foro" in t.lower()), "") if len(existentes) < 3 else existentes[2]
    foro = f" («{foro.split(' · ', 1)[-1]}»)" if foro else " (si no existe, crea una ficha nueva para el hilo)"
    temas = f"\n- Además, el almirante quiere que mires especialmente esto: {c['temas'].strip()}" if c["temas"].strip() else ""
    cuerpo = {"model": MODELOS[c["modelo"]], "max_tokens": 16000,
              "system": INSTRUCCIONES.format(dias=dias, hoy=hoy.strftime("%d/%m/%Y"), maxf=c["max_fichas"], temas=temas, foro=foro),
              "thinking": {"type": "adaptive"}, "output_config": {"effort": "high"},
              "tools": [{"type": "web_search_20260318", "name": "web_search", "max_uses": c["max_busquedas"]},
                        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": len(PAGINAS_FIJAS) + max(3, c["max_busquedas"] // 2)}],
              "messages": msgs}
    if c["modelo"] != "haiku" and not lote:   # Haiku no tiene alternativa automática; los lotes no admiten «fallbacks»
        cuerpo["fallbacks"] = "default"
    return cuerpo


def suma(uso, r, lote=False):
    u = r.get("usage") or {}
    k = "tin_lote" if lote else "tin"
    uso[k] = uso.get(k, 0) + u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    k = "tout_lote" if lote else "tout"
    uso[k] = uso.get(k, 0) + u.get("output_tokens", 0)
    uso["busquedas"] = uso.get("busquedas", 0) + (u.get("server_tool_use") or {}).get("web_search_requests", 0)
    for x in r.get("content") or []:   # para el detalle: qué buscó y qué leyó
        if x.get("type") == "server_tool_use":
            q = (x.get("input") or {}).get("query") or (x.get("input") or {}).get("url")
            if q:
                VISTO["consultas" if x.get("name") == "web_search" else "lecturas"].append(str(q)[:200])


def sigue(cuerpo, r, uso):
    """pause_turn: el servidor corta los turnos largos; se le devuelve lo hecho y sigue (al momento, precio normal)."""
    for _ in range(6):
        if r.get("stop_reason") == "refusal":
            raise SystemExit(f"La IA no quiso contestar: {r.get('stop_details')}")
        if r.get("stop_reason") != "pause_turn":
            return r
        cuerpo["messages"].append({"role": "assistant", "content": r["content"]})
        r = api("POST", API, cuerpo, beta="server-side-fallback-2026-07-01")
        suma(uso, r)
    return r


def interpreta(r, uso, modelo):
    """Coste (los tokens del lote van al 50 %; las búsquedas web, al mismo precio) y el JSON de la respuesta."""
    a, b = PRECIO[modelo]
    tin, tout, til, tol = uso.get("tin", 0), uso.get("tout", 0), uso.get("tin_lote", 0), uso.get("tout_lote", 0)
    gasto = {"modelo": modelo, "tin": tin + til, "tout": tout + tol, "busquedas": uso.get("busquedas", 0),
             "coste": round((tin + til / 2) / 1e6 * a + (tout + tol / 2) / 1e6 * b + uso.get("busquedas", 0) * PRECIO_BUSQUEDA, 3)}
    if til:
        gasto["lote"] = True
    if VISTO.get("lote_id"):
        gasto["lote_id"] = VISTO["lote_id"]
    print(f"  {modelo}{' (lote)' if til else ''}: {gasto['tin']} tokens de entrada, {gasto['tout']} de salida, "
          f"{gasto['busquedas']} búsquedas · {gasto['coste']} $")
    texto = "".join(x.get("text", "") for x in r.get("content", []) if x.get("type") == "text")
    VISTO["texto"] = texto[:texto.rfind('{"fichas"')].strip()[-4000:] if '{"fichas"' in texto else texto[-4000:]   # su informe, sin el JSON
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        print("La IA no devolvió el JSON:\n" + texto[-800:])
        return {}, {**gasto, "nota": "la IA no devolvió el JSON"}
    try:
        return json.loads(m.group(0)), gasto
    except json.JSONDecodeError as e:
        print(f"JSON roto ({e}):\n" + m.group(0)[:800])
        return {}, {**gasto, "nota": "la IA devolvió un JSON roto"}


def busca(existentes, dias, c):
    """Búsqueda inmediata (precio normal)."""
    cuerpo, uso = peticion(existentes, dias, c), {}
    r = api("POST", API, cuerpo, beta="server-side-fallback-2026-07-01")
    suma(uso, r)
    return interpreta(sigue(cuerpo, r, uso), uso, c["modelo"])


def envia_lote(existentes, dias, c):
    """Búsqueda por lote (Message Batches): 50 % más barata en tokens; suele tardar menos de 1 h (máx. 24 h)."""
    cuerpo = peticion(existentes, dias, c, lote=True)
    r = api("POST", API + "/batches", {"requests": [{"custom_id": "raxxla", "params": cuerpo}]})
    return r["id"]


def recoge_lote(lote, existentes, dias):
    """None si aún no ha terminado; si no, (json, gasto)."""
    b = api("GET", f"{API}/batches/{lote['id']}")
    if b.get("processing_status") != "ended":
        return None
    c = {**DEF, **lote.get("c", {})}
    filas = [json.loads(l) for l in api("GET", b["results_url"], crudo=True).splitlines() if l.strip()]
    res = next((f.get("result") or {} for f in filas if f.get("custom_id") == "raxxla"), {})
    if res.get("type") != "succeeded":
        return {}, {"modelo": c["modelo"], "coste": 0, "lote": True, "nota": f"el lote terminó sin respuesta ({res.get('type', '?')})"}
    r, uso = res["message"], {}
    for k, v in MODELOS.items():   # el modelo de verdad del lote (en «recuperar» no se sabe de antemano)
        if str(r.get("model", "")).startswith(v):
            c["modelo"] = k
    suma(uso, r, lote=True)
    VISTO["lote_id"] = lote["id"]
    if r.get("stop_reason") == "pause_turn":   # se termina al momento: rehace la petición y le añade lo que ya hizo el lote
        r = sigue(peticion(existentes, dias, c, lote=True), r, uso)
    return interpreta(r, uso, c["modelo"])


def motivo(f, urls):
    """Por qué se descarta una ficha propuesta («» si vale)."""
    if not str(f.get("titular", "")).strip():
        return "sin titular"
    if not str(f.get("resumen", "")).strip():
        return "sin resumen"
    fu = [u for u in (f.get("fuentes") or []) if isinstance(u, str) and re.match(r"https?://", u.strip())]
    if not fu:
        return "sin enlace a la fuente"
    if all(normaliza(u) in urls for u in fu):
        return "repetida: todos sus enlaces ya están en el archivo"
    return ""


def limpia(f, urls):
    tit = re.sub(r"\s+", " ", str(f.get("titular", ""))).strip()[:140]
    fu = [u.strip() for u in (f.get("fuentes") or []) if isinstance(u, str) and re.match(r"https?://", u.strip())]
    res = str(f.get("resumen", "")).strip()
    tipo = str(f.get("tipo", "comunidad")).strip().lower()
    if not tit or not fu or not res:
        return None
    if all(normaliza(u) in urls for u in fu):   # todas sus fuentes ya están en el archivo: repetida
        return None
    res = "\n".join(l for l in res.split("\n") if l.strip() != "---" and not l.lstrip().startswith("#"))
    return {"titular": tit, "tipo": tipo if tipo in TIPOS else "comunidad", "fuentes": fu[:3], "resumen": res}


MARCA = re.compile(r"^\s*(nuevo|actualizado)\s*:", re.I)


def partes(txt):
    """Cabecera (comentarios del principio) y fichas, cada una como texto."""
    ls = txt.split("\n")
    i = 0
    while i < len(ls) and (ls[i].lstrip().startswith("#") or not ls[i].strip()):
        i += 1
    cab, resto = "\n".join(ls[:i]).rstrip("\n"), "\n".join(ls[i:]).strip("\n")
    return cab, [b.strip("\n") for b in re.split(r"^---\s*$", resto, flags=re.M) if b.strip()] if resto else []


def titular(b):
    for l in b.split("\n"):
        if l.strip() and not l.lstrip().startswith("#") and not re.match(r"^\s*\[off\]\s*$", l, re.I):
            t = l.strip()
            return re.sub(r"\s+", " ", t.split(" · ", 1)[1] if " · " in t else t).strip()
    return ""


def clave(t):
    return re.sub(r"[^\w]+", " ", t.lower()).strip()


def busca_ficha(bloques, tit):
    k = clave(tit)
    if not k:
        return -1
    for i, b in enumerate(bloques):
        if clave(titular(b)) == k:
            return i
    for i, b in enumerate(bloques):   # por si la IA recorta o cambia un poco el titular
        kb = clave(titular(b))
        if kb and (k in kb or kb in k) and min(len(k), len(kb)) >= 12:
            return i
    return -1


def actualiza_ficha(b, f, hoy):
    ls = [l for l in b.split("\n") if not MARCA.match(l)]
    t = next(i for i, l in enumerate(ls) if l.strip() and not l.lstrip().startswith("#") and not re.match(r"^\s*\[off\]\s*$", l, re.I))
    ya = {normaliza(m.group(1)) for l in ls for m in [re.match(r"\s*fuente\s*:\s*(\S+)", l, re.I)] if m}
    nuevas = [f"fuente: {u}" for u in f["fuentes"] if normaliza(u) not in ya]
    ult = max([i for i, l in enumerate(ls) if re.match(r"\s*(tipo|fuente)\s*:", l, re.I)] + [t])
    ls = ls[:t + 1] + [f"actualizado: {hoy}"] + ls[t + 1:ult + 1] + nuevas + ls[ult + 1:]
    return "\n".join(ls).rstrip() + f"\n**Novedad del {hoy}:** {f['resumen']}"


def escribe(txt, nuevas, cambios):
    """Quita las marcas de la búsqueda anterior, actualiza las fichas que toca (y las sube) y añade las nuevas arriba."""
    hoy = datetime.datetime.now(MADRID).strftime("%d/%m/%Y")
    cab, bl = partes(txt)
    bl = ["\n".join(l for l in b.split("\n") if not MARCA.match(l)) for b in bl]
    arriba = []
    for i, f in cambios:
        arriba.append(actualiza_ficha(bl[i], f, hoy))
        bl[i] = None
    bl = [b for b in bl if b is not None]
    nue = [f"{hoy} · {f['titular']}\nnuevo: {hoy}\ntipo: {f['tipo']}\n" + "".join(f"fuente: {u}\n" for u in f["fuentes"]) + f["resumen"]
           for f in nuevas]
    open(ARCHIVO, "w", encoding="utf-8").write((cab + "\n\n" if cab else "") + "\n---\n".join(nue + arriba + bl) + "\n")


def apunta(est, ahora, gasto, n, modo):
    est["t"], est["fecha"] = int(ahora.timestamp()), ahora.date().isoformat()
    est.pop("nota", None)
    est["ultimas"] = ([{"fecha": est["fecha"], "hora": ahora.strftime("%H:%M"), "modo": modo, "fichas": n, **gasto}]
                      + est.get("ultimas", []))[:40]
    est["gastado_mes"] = gastado_mes(est, ahora)
    json.dump(est, open(ESTADO, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def procesa(txt, ex, j, gasto, est, ahora, modo):
    c = config()
    _, bl = partes(txt)
    nuevas, cambios, prop = [], [], []
    def anota(f, como, destino, por=""):
        prop.append({"como": como, "titular": str(f.get("titular", ""))[:160], "tipo": str(f.get("tipo", "")),
                     "fuentes": [str(u)[:300] for u in (f.get("fuentes") or [])][:5], "resumen": str(f.get("resumen", ""))[:1500],
                     "destino": destino, **({"motivo": por} if por else {})})
    for f in j.get("fichas") or []:
        x = limpia(f, ex[1])
        if not x:
            anota(f, "nueva", "descartada", motivo(f, ex[1]))
            continue
        i = busca_ficha(bl, x["titular"])   # la IA la dio por nueva, pero ya hay una con ese titular: se actualiza
        if i < 0:
            nuevas.append(x)
            anota(f, "nueva", "nueva")
        elif all(k != i for k, _ in cambios):
            cambios.append((i, x))
            anota(f, "nueva", "actualiza «" + titular(bl[i]) + "»", "ya había una ficha con ese titular")
        else:
            anota(f, "nueva", "descartada", "repetida en la misma respuesta")
    for f in j.get("actualiza") or []:
        x = limpia(f, set())   # una actualización puede traer un enlace que ya estaba (otro mensaje del mismo hilo)
        if not x:
            anota(f, "actualiza", "descartada", motivo(f, set()))
            continue
        i = busca_ficha(bl, x["titular"])
        if i < 0:
            print("  ? no encuentro la ficha a actualizar:", x["titular"])
            anota(f, "actualiza", "descartada", "no hay ninguna ficha con ese titular")
        elif all(k != i for k, _ in cambios):
            cambios.append((i, x))
            anota(f, "actualiza", "actualiza «" + titular(bl[i]) + "»")
        else:
            anota(f, "actualiza", "descartada", "esa ficha ya se actualizaba con otra propuesta")
    for p_ in prop:   # las que pasan del máximo
        if p_["destino"] == "nueva" and sum(1 for q in prop[:prop.index(p_) + 1] if q["destino"] == "nueva") > c["max_fichas"]:
            p_["destino"], p_["motivo"] = "descartada", f"pasa del máximo de {c['max_fichas']} fichas"
    nuevas, cambios = nuevas[:c["max_fichas"]], cambios[:c["max_fichas"]]
    detalle(ahora, gasto, prop, modo)
    for f in nuevas:
        print(f"  + [{f['tipo']}] {f['titular']}")
    for i, f in cambios:
        print(f"  ~ {titular(bl[i])}: {f['resumen'][:80]}")
    if modo in ("prueba", "recuperar"):
        print(json.dumps({"nuevas": nuevas, "actualiza": [f for _, f in cambios]}, ensure_ascii=False, indent=1)
              if nuevas or cambios else "Nada nuevo.")
        return
    apunta(est, ahora, {**gasto, "actualizadas": len(cambios)}, len(nuevas), modo)
    escribe(txt, nuevas, cambios)   # también sin novedades: así se quitan las marcas de la búsqueda anterior
    parte(j.get("parte"), ahora, [(f["titular"], f["fuentes"]) for f in nuevas], [(titular(bl[i]), f["fuentes"]) for i, f in cambios], ex[1])
    print(f"{len(nuevas)} fichas nuevas y {len(cambios)} actualizadas" if nuevas or cambios else "Nada nuevo esta vez.")


def detalle(ahora, gasto, prop, modo):
    """Apunta lo que contestó la IA (se ve en el Almirantazgo con «ver» en la tabla de búsquedas)."""
    if modo == "prueba":
        return
    d = lee_json(DETALLE, {"busquedas": []})
    d["busquedas"] = ([{"fecha": ahora.date().isoformat(), "hora": ahora.strftime("%H:%M"), "modo": modo,
                        "modelo": gasto.get("modelo"), "coste": gasto.get("coste"), "lote_id": gasto.get("lote_id", ""),
                        **({"nota": gasto["nota"]} if gasto.get("nota") else {}),
                        "consultas": VISTO["consultas"][:40], "lecturas": VISTO["lecturas"][:40],
                        "propuestas": prop, "texto": VISTO["texto"]}]
                      + d.get("busquedas", []))[:20]
    json.dump(d, open(DETALLE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


FRECUENCIAS = [   # r1.7: nombre bonito de cada sitio para «frecuencias barridas» (en el orden en que se enseñan)
    ("forums.frontier.co.uk", "Foro de Frontier"), ("reddit.com", "Reddit"), ("community.elitedangerous.com", "Galnet"),
    ("elitedangerous.com", "Noticias de Frontier"), ("fandom.com", "Wiki de Elite"), ("youtube.com", "YouTube"),
    ("twitch.tv", "Twitch"), ("steamdb.info", "Notas de parche"), ("store.steampowered.com", "Steam"),
    ("inara.cz", "Inara"), ("edsm.net", "EDSM"), ("canonn.science", "Canonn"), ("x.com", "X"), ("twitter.com", "X"),
]


def frecuencias(urls):
    vistas = []
    for u in urls:
        dom = re.sub(r"^https?://(www\.|old\.)?", "", str(u)).split("/")[0].lower()
        nom = next((n for d, n in FRECUENCIAS if dom == d or dom.endswith("." + d)), None) or re.sub(r"^www\.", "", dom)
        if nom and nom not in vistas:
            vistas.append(nom)
    orden = [n for _, n in FRECUENCIAS]
    return sorted(vistas, key=lambda n: orden.index(n) if n in orden else 99)[:8]


def sitio(u):
    """La página de un enlace, para comparar: en el foro vale cualquier mensaje o página del mismo hilo."""
    u = normaliza(u)
    m = re.match(r"https://forums\.frontier\.co\.uk/threads/(?:[^/]*\.)?\d+", u)
    return m.group(0) if m else u


def parte(p, ahora, nuevas, actualizadas, archivo=()):
    """r1.7: guarda el parte semanal de la sonda (lo que se enseña en la web). Sin costes ni nada técnico.
    nuevas y actualizadas: [(titular, [fuentes])]. archivo: enlaces que ya estaban en el archivo."""
    if not isinstance(p, dict) or not str(p.get("senal", "")).strip():
        print("  (sin parte de la sonda esta vez)")
        return
    leidas = {sitio(str(u)) for u in [*VISTO["lecturas"], *archivo, *(u for _, fu in nuevas + actualizadas for u in fu)]}

    def pistas(xs):
        """[(texto, enlace)]: r1.8, cada pista es {"texto","url"}; se admite también el texto a secas."""
        L = []
        for x in xs if isinstance(xs, list) else []:
            t, u = (x.get("texto"), x.get("url")) if isinstance(x, dict) else (x, "")
            t, u = str(t or "").strip()[:300], str(u or "").strip()
            if t:
                L.append((t, u if re.match(r"https?://\S+$", u) and sitio(u) in leidas else ""))
        return L[:3]

    ab, ce = pistas(p.get("abiertas")), pistas(p.get("cerradas"))
    try:
        nivel = max(1, min(5, int(p.get("nivel") or 1)))
    except (TypeError, ValueError):
        nivel = 1
    d = lee_json(PARTE, {"partes": []})
    hasta = datetime.datetime.fromtimestamp(VISTO["t"], MADRID).date() if VISTO["t"] else ahora.date()
    n = max([x.get("n", 0) for x in d.get("partes", [])] + [0]) + 1
    d["partes"] = ([{"n": n, "fecha": ahora.date().isoformat(), "t": int(ahora.timestamp()), "desde": (hasta - datetime.timedelta(days=VISTO["dias"])).isoformat(),
                     "hasta": hasta.isoformat(), "senal": str(p["senal"]).strip()[:900], "abiertas": [t for t, _ in ab],
                     "cerradas": [t for t, _ in ce], "abiertas_url": [u for _, u in ab], "cerradas_url": [u for _, u in ce], "nivel": nivel, "frase": str(p.get("frase", "")).strip().strip('"«»')[:240],
                     "frecuencias": frecuencias(VISTO["lecturas"]), "nuevas": [t for t, _ in nuevas[:6]],
                     "actualizadas": [t for t, _ in actualizadas[:6]],
                     "enlaces": {t: fu[0] for t, fu in nuevas[:6] + actualizadas[:6] if fu}}] + d.get("partes", []))[:52]
    json.dump(d, open(PARTE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"  📡 parte de la sonda n.º {n} (nivel {nivel})")


def guarda(est):
    json.dump(est, open(ESTADO, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else "normal"
    c, est, ahora = config(), lee_json(ESTADO, {}), datetime.datetime.now(MADRID)
    dias = int(os.environ.get("RAXXLA_DIAS") or ventana(c))
    VISTO["dias"], VISTO["t"] = dias, int(ahora.timestamp())
    txt = lee_archivo()
    ex = fichas_existentes(txt)
    if modo == "recuperar":   # solo para ver el detalle de un lote ya hecho: no toca las fichas ni el gasto
        bid = (os.environ.get("RAXXLA_LOTE_ID") or "").strip() or next((x.get("lote_id") for x in est.get("ultimas", []) if x.get("lote_id")), "")
        if not bid:
            raise SystemExit("Falta el id del lote (RAXXLA_LOTE_ID)")
        r = recoge_lote({"id": bid, "c": {"modelo": c["modelo"]}}, ex, dias)
        if r is None:
            raise SystemExit("Ese lote aún no ha terminado")
        procesa(txt, ex, r[0], {**r[1], "lote_id": bid, "nota": "recuperado para ver el detalle (no se tocaron las fichas)"}, est, ahora, "recuperar")
        return
    lote = est.get("lote")
    if lote:   # hay una búsqueda por lote en marcha: se mira si ya ha terminado (cada vez que arranca el workflow)
        if modo == "prueba":
            raise SystemExit("Hay una búsqueda por lote en marcha; espera a que termine.")
        r = recoge_lote(lote, ex, lote.get("dias", dias))
        if r is None:
            horas = (ahora.timestamp() - lote.get("t", 0)) / 3600
            print(f"Lote {lote['id']} en marcha desde hace {horas:.1f} h.")
            if horas > 26:   # los lotes caducan a las 24 h
                est.pop("lote")
                apunta(est, ahora, {"modelo": lote.get("c", {}).get("modelo", "?"), "coste": 0, "lote": True,
                                    "nota": "el lote caducó sin respuesta"}, 0, lote.get("modo", "auto"))
            return
        est.pop("lote")
        VISTO["dias"], VISTO["t"] = lote.get("dias", dias), lote.get("t", 0)   # el parte cubre hasta el día en que se envió
        print(f"Lote {lote['id']} terminado.")
        return procesa(txt, ex, r[0], r[1], est, ahora, lote.get("modo", "auto"))
    if modo == "auto":
        si, motivo = toca(c, est, ahora)
        if not si:
            print("No se busca:", motivo)
            return
    por_lote = c["lote"] and modo != "prueba"
    print(f"Archivo de la red: {len(ex[0])} fichas, {len(ex[1])} enlaces. Buscando novedades de {dias} días con "
          f"{c['modelo']}{' por lote (−50 %)' if por_lote else ' al momento'}…")
    if por_lote:
        bid = envia_lote(ex, dias, c)
        est["t"], est["fecha"] = int(ahora.timestamp()), ahora.date().isoformat()   # para que no se vuelva a enviar hoy
        est["lote"] = {"id": bid, "t": int(ahora.timestamp()), "modo": modo, "dias": dias,
                       "c": {k: c[k] for k in ("modelo", "temas", "max_fichas", "max_busquedas")}}
        guarda(est)
        print(f"Lote enviado ({bid}). Se recoge solo en las próximas comprobaciones (cada 15 min).")
        return
    if modo != "prueba":   # se apunta ya: si algo falla después, no se repite (ni se paga) cada 15 minutos
        apunta(est, ahora, {"modelo": c["modelo"], "coste": 0, "nota": "sin terminar (falló o se cortó)"}, 0, modo)
        est["ultimas"].pop(0)
    j, gasto = busca(ex, dias, c)
    procesa(txt, ex, j, gasto, est, ahora, modo)


if __name__ == "__main__":
    main()
