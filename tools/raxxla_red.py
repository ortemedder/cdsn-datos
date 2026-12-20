#!/usr/bin/env python3
"""r1.0 · ARCHIVO DE LA RED sobre Raxxla (🔒 secreto, en preparación).

Una vez por semana pregunta a Claude, con búsqueda web, qué hay de nuevo en la red sobre Raxxla
(foros de Frontier, wikis, Reddit, prensa, Galnet) y añade las fichas nuevas ARRIBA de raxxla_red.txt.
Nunca toca las fichas que ya hay; descarta las que repiten un enlace que ya está en el archivo.

Uso:  python3 tools/raxxla_red.py          (normal)
      python3 tools/raxxla_red.py prueba   (busca y enseña las fichas, sin escribir)
Necesita el secreto ANTHROPIC_API_KEY (el mismo que usa el parte de la IA).
"""
import datetime, json, os, re, sys, urllib.error, urllib.request, zoneinfo

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVO = os.path.join(RAIZ, "raxxla_red.txt")
ESTADO = os.path.join(RAIZ, "raxxla_red_estado.json")   # cuándo fue la última búsqueda (el workflow mira esto)
API = "https://api.anthropic.com/v1/messages"
MODELO = "claude-opus-5-5"
MAX_FICHAS = 5
TIPOS = {"canon", "desarrolladores", "comunidad", "pista", "prensa"}

INSTRUCCIONES = """Eres el documentalista del escuadrón Caballeros de Sion (Elite Dangerous). Mantienes un archivo \
en español con lo que se publica en la red sobre Raxxla, la Rueda Oscura (The Dark Wheel), Soontill, el Omphalos Rift \
y pistas relacionadas.

Busca en la web NOVEDADES de los últimos {dias} días (hoy es {hoy}): mensajes nuevos en el hilo «The Quest To Find Raxxla» \
del foro de Frontier, Reddit (r/EliteDangerous), wikis, Galnet, notas de parche, directos de Frontier, prensa o vídeos. \
También vale algo más antiguo e importante que NO esté ya en el archivo.

Reglas:
- Nada inventado: cada ficha sale de una página que has leído, y lleva su enlace.
- No repitas lo que ya está en el archivo (te paso sus titulares y enlaces).
- Distingue bien: «canon» (lo que dice el juego o Galnet), «desarrolladores» (lo que ha dicho gente de Frontier), \
«comunidad» (teorías y búsquedas de jugadores), «pista» (un hallazgo concreto en el juego), «prensa».
- Resumen en español de España, claro y corto (3 a 8 líneas), con fechas cuando las haya. Di si algo es especulación.
- Si no hay nada nuevo que merezca la pena, devuelve una lista vacía. Es lo normal muchas semanas.
- Como mucho {maxf} fichas.

Al terminar, tu ÚLTIMO mensaje debe ser SOLO un JSON así, sin nada más:
{{"fichas": [{{"titular": "…", "tipo": "comunidad", "fuentes": ["https://…"], "resumen": "…"}}]}}"""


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


def busca(existentes, dias):
    hoy = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Madrid"))
    yaesta = "\n".join(f"- {t}" for t in existentes[0]) or "(vacío)"
    enlaces = "\n".join(sorted(existentes[1])) or "(ninguno)"
    msgs = [{"role": "user", "content": f"FICHAS QUE YA ESTÁN EN EL ARCHIVO:\n{yaesta}\n\nENLACES YA USADOS:\n{enlaces}\n\n"
                                        "Busca novedades y devuélveme el JSON."}]
    cuerpo = {"model": MODELO, "max_tokens": 16000,
              "system": INSTRUCCIONES.format(dias=dias, hoy=hoy.strftime("%d/%m/%Y"), maxf=MAX_FICHAS),
              "thinking": {"type": "adaptive"}, "output_config": {"effort": "medium"},
              "fallbacks": "default",
              "tools": [{"type": "web_search_20260318", "name": "web_search", "max_uses": 12},
                        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 8}],
              "messages": msgs}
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
    print(f"  {tin} tokens de entrada, {tout} de salida, {busquedas} búsquedas · "
          f"~{round(tin / 1e6 * 4 + tout / 1e6 * 20 + busquedas * 0.01, 3)} $")
    texto = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        raise SystemExit("La IA no devolvió el JSON:\n" + texto[-800:])
    try:
        return json.loads(m.group(0)).get("fichas") or []
    except json.JSONDecodeError as e:
        raise SystemExit(f"JSON roto ({e}):\n" + m.group(0)[:800])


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


def escribe(txt, nuevas):
    hoy = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Madrid")).strftime("%d/%m/%Y")
    bloques = [f"{hoy} · {f['titular']}\ntipo: {f['tipo']}\n" + "".join(f"fuente: {u}\n" for u in f["fuentes"]) + f["resumen"]
               for f in nuevas]
    ls = txt.split("\n")
    i = 0
    while i < len(ls) and (ls[i].lstrip().startswith("#") or not ls[i].strip()):
        i += 1
    cab, resto = "\n".join(ls[:i]).rstrip("\n"), "\n".join(ls[i:]).strip("\n")
    cuerpo = "\n---\n".join(bloques + ([resto] if resto else []))
    open(ARCHIVO, "w", encoding="utf-8").write((cab + "\n\n" if cab else "") + cuerpo + "\n")


def main():
    prueba = len(sys.argv) > 1 and sys.argv[1] == "prueba"
    dias = int(os.environ.get("RAXXLA_DIAS") or 8)
    txt = lee_archivo()
    ex = fichas_existentes(txt)
    print(f"Archivo de la red: {len(ex[0])} fichas, {len(ex[1])} enlaces. Buscando novedades de {dias} días…")
    if not prueba:   # se apunta antes de escribir: si la IA no encuentra nada, la semana cuenta igual
        json.dump({"t": int(datetime.datetime.now().timestamp()), "fecha": datetime.date.today().isoformat()},
                  open(ESTADO, "w"))
    nuevas = [x for x in (limpia(f, ex[1]) for f in busca(ex, dias)) if x][:MAX_FICHAS]
    for f in nuevas:
        print(f"  + [{f['tipo']}] {f['titular']}")
    if not nuevas:
        print("Nada nuevo esta semana.")
        return
    if prueba:
        print(json.dumps(nuevas, ensure_ascii=False, indent=1))
        return
    escribe(txt, nuevas)
    print(f"Añadidas {len(nuevas)} fichas a raxxla_red.txt")


if __name__ == "__main__":
    main()
