#!/usr/bin/env python3
"""r1.1 · ARCHIVO DE LA RED sobre Raxxla (🔒 secreto, en preparación).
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
CONFIG = os.path.join(RAIZ, "raxxla_red_config.json")   # parámetros (Almirantazgo › 🌀 Raxxla › 🛰 Archivo de la red)
API = "https://api.anthropic.com/v1/messages"
MODELOS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
PRECIO = {"opus": (4.0, 20.0), "sonnet": (2.0, 10.0), "haiku": (0.10, 0.50)}   # $ por millón de tokens (entrada, salida)
PRECIO_BUSQUEDA = 0.01                                                     # $ por búsqueda web (10 $ cada 1.000)
DIAS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
MADRID = zoneinfo.ZoneInfo("Europe/Madrid")
DEF = {"activo": True, "dias": ["lun", "vie"], "hora": "10:00", "modelo": "opus", "max_fichas": 5,
       "max_busquedas": 10, "temas": "", "tope_mes": 8}
TIPOS = {"canon", "desarrolladores", "comunidad", "pista", "prensa"}

INSTRUCCIONES = """Eres el documentalista del escuadrón Caballeros de Sion (Elite Dangerous). Mantienes un archivo \
en español con lo que se publica en la red sobre Raxxla, la Rueda Oscura (The Dark Wheel), Soontill, el Omphalos Rift \
y pistas relacionadas.

Busca en la web NOVEDADES de los últimos {dias} días (hoy es {hoy}): mensajes nuevos en el hilo «The Quest To Find Raxxla» \
del foro de Frontier, Reddit (r/EliteDangerous), wikis, Galnet, notas de parche, directos de Frontier, prensa o vídeos. \
También vale algo más antiguo e importante que NO esté ya en el archivo.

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
 "actualiza": [{{"titular": "titular exacto de la ficha que ya existe", "fuentes": ["https://…"], "resumen": "solo lo nuevo"}}]}}"""


def lee_json(f, defecto):
    try:
        return json.load(open(f, encoding="utf-8"))
    except Exception:
        return defecto


def config():
    c = {**DEF, **{k: v for k, v in lee_json(CONFIG, {}).items() if not k.startswith("_")}}
    c["dias"] = [d for d in c.get("dias") or [] if d in DIAS]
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


def lee_archivo():
    try:
        return open(ARCHIVO, encoding="utf-8").read()
    except FileNotFoundError:
        return ""


def fichas_existentes(txt):
    """Titulares y enlaces de lo que ya hay, para no repetir."""
    cuerpo = "\n".join(l for l in txt.split("\n") if not l.lstrip().startswith("#"))
    tit, urls = [], set()
    for b in re.split(r"^---\s*$", cuerpo, flags=re.M):
        ls = [l for l in b.strip().split("\n") if l.strip()]
        if not ls:
            continue
        tit.append(ls[0].strip())
        for l in ls[1:]:
            m = re.match(r"\s*fuente\s*:\s*(\S+)", l, re.I)
            if m:
                urls.add(normaliza(m.group(1)))
    return tit, urls


def normaliza(u):
    return u.strip().rstrip("/").split("#")[0].replace("http://", "https://").lower()


def llama(cuerpo):
    clave = os.environ.get("ANTHROPIC_API_KEY", "")
    if not clave:
        raise SystemExit("Falta el secreto ANTHROPIC_API_KEY en GitHub")
    req = urllib.request.Request(API, method="POST", data=json.dumps(cuerpo).encode(),
                                 headers={"x-api-key": clave, "anthropic-version": "2023-06-01",
                                          "anthropic-beta": "server-side-fallback-2026-07-01",
                                          "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Error de la API {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")


def busca(existentes, dias, c):
    hoy = datetime.datetime.now(MADRID)
    yaesta = "\n".join(f"- {t}" for t in existentes[0]) or "(vacío)"
    enlaces = "\n".join(sorted(existentes[1])) or "(ninguno)"
    msgs = [{"role": "user", "content": f"FICHAS QUE YA ESTÁN EN EL ARCHIVO:\n{yaesta}\n\nENLACES YA USADOS:\n{enlaces}\n\n"
                                        "Busca novedades y devuélveme el JSON."}]
    temas = f"\n- Además, el almirante quiere que mires especialmente esto: {c['temas'].strip()}" if c["temas"].strip() else ""
    cuerpo = {"model": MODELOS[c["modelo"]], "max_tokens": 16000,
              "system": INSTRUCCIONES.format(dias=dias, hoy=hoy.strftime("%d/%m/%Y"), maxf=c["max_fichas"], temas=temas),
              "thinking": {"type": "adaptive"}, "output_config": {"effort": "medium"},
              "tools": [{"type": "web_search_20260318", "name": "web_search", "max_uses": c["max_busquedas"]},
                        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": max(3, c["max_busquedas"] // 2)}],
              "messages": msgs}
    if c["modelo"] != "haiku":   # Haiku no tiene alternativa automática si la IA se niega
        cuerpo["fallbacks"] = "default"
    tin = tout = busquedas = 0
    for _ in range(6):   # pause_turn: el servidor corta los turnos largos; se le devuelve lo hecho y sigue
        r = llama(cuerpo)
        u = r.get("usage") or {}
        tin += u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        tout += u.get("output_tokens", 0)
        busquedas += (u.get("server_tool_use") or {}).get("web_search_requests", 0)
        if r.get("stop_reason") == "refusal":
            raise SystemExit(f"La IA no quiso contestar: {r.get('stop_details')}")
        if r.get("stop_reason") != "pause_turn":
            break
        msgs.append({"role": "assistant", "content": r["content"]})
    a, b = PRECIO[c["modelo"]]
    gasto = {"modelo": c["modelo"], "tin": tin, "tout": tout, "busquedas": busquedas,
             "coste": round(tin / 1e6 * a + tout / 1e6 * b + busquedas * PRECIO_BUSQUEDA, 3)}
    print(f"  {c['modelo']}: {tin} tokens de entrada, {tout} de salida, {busquedas} búsquedas · {gasto['coste']} $")
    texto = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        print("La IA no devolvió el JSON:\n" + texto[-800:])
        return {}, {**gasto, "nota": "la IA no devolvió el JSON"}
    try:
        return json.loads(m.group(0)), gasto
    except json.JSONDecodeError as e:
        print(f"JSON roto ({e}):\n" + m.group(0)[:800])
        return {}, {**gasto, "nota": "la IA devolvió un JSON roto"}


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


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else "normal"
    c, est, ahora = config(), lee_json(ESTADO, {}), datetime.datetime.now(MADRID)
    if modo == "auto":
        si, motivo = toca(c, est, ahora)
        if not si:
            print("No se busca:", motivo)
            return
    dias = int(os.environ.get("RAXXLA_DIAS") or 5)   # dos veces por semana: mira los últimos 5 días (con solape)
    txt = lee_archivo()
    ex = fichas_existentes(txt)
    print(f"Archivo de la red: {len(ex[0])} fichas, {len(ex[1])} enlaces. Buscando novedades de {dias} días con {c['modelo']}…")
    if modo != "prueba":   # se apunta ya: si algo falla después, no se repite (ni se paga) cada 15 minutos
        apunta(est, ahora, {"modelo": c["modelo"], "coste": 0, "nota": "sin terminar (falló o se cortó)"}, 0, modo)
        est["ultimas"].pop(0)
    j, gasto = busca(ex, dias, c)
    _, bl = partes(txt)
    nuevas, cambios = [], []
    for f in j.get("fichas") or []:
        x = limpia(f, ex[1])
        if not x:
            continue
        i = busca_ficha(bl, x["titular"])   # la IA la dio por nueva, pero ya hay una con ese titular: se actualiza
        if i < 0:
            nuevas.append(x)
        elif all(k != i for k, _ in cambios):
            cambios.append((i, x))
    for f in j.get("actualiza") or []:
        x = limpia(f, set())   # una actualización puede traer un enlace que ya estaba (otro mensaje del mismo hilo)
        if x:
            i = busca_ficha(bl, x["titular"])
            if i < 0:
                print("  ? no encuentro la ficha a actualizar:", x["titular"])
            elif all(k != i for k, _ in cambios):
                cambios.append((i, x))
    nuevas, cambios = nuevas[:c["max_fichas"]], cambios[:c["max_fichas"]]
    for f in nuevas:
        print(f"  + [{f['tipo']}] {f['titular']}")
    for i, f in cambios:
        print(f"  ~ {titular(bl[i])}: {f['resumen'][:80]}")
    if modo == "prueba":
        print(json.dumps({"nuevas": nuevas, "actualiza": [f for _, f in cambios]}, ensure_ascii=False, indent=1)
              if nuevas or cambios else "Nada nuevo.")
        return
    apunta(est, ahora, {**gasto, "actualizadas": len(cambios)}, len(nuevas), modo)
    escribe(txt, nuevas, cambios)   # también sin novedades: así se quitan las marcas de la búsqueda anterior
    print(f"{len(nuevas)} fichas nuevas y {len(cambios)} actualizadas" if nuevas or cambios else "Nada nuevo esta vez.")


if __name__ == "__main__":
    main()
