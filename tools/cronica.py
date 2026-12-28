#!/usr/bin/env python3
# cronica.py - «Parte del día» de Caballeros de Sion escrito por la IA (API de Claude, Batch API)
# Lo ejecuta GitHub Actions cada hora por la mañana (.github/workflows/cronica.yml). Ajustes en cronica_config.json.
#   python3 tools/cronica.py            -> modo normal: envía el lote cuando toca y recoge el parte cuando está listo
#   python3 tools/cronica.py local      -> solo prepara los datos y dice cuánto ocupan (sin API, gratis)
#   python3 tools/cronica.py contar     -> cuenta los tokens exactos con la API (gratis) y lo guarda en cronica_medida.json
#   python3 tools/cronica.py forzar     -> envía ya, sin mirar hora ni día libre, y se publica en cuanto llega (para probar)
# Resultado: cronica_ia.json (la web lo enseña a la hora de publicar). Estado interno: cronica_estado.json.
# c1.1 (27/11/2026): envío fijo («envio": "F", hora «enviar») y publicación al llegar («publicar": "al_llegar"): tras
#   enviar, espera en el mismo trabajo hasta ~30 min a que el lote termine. Traduce los #N/@N que se le escapen a la IA.
#   Marca los partes rotos («roto» + motivo + texto en bruto) y los perdidos (error de la API); c1.29: se reintenta una vez.
#   Numeración del periódico: AÑO (año galáctico - 3311) y N.º continuo desde el primer parte automático («inicio»).
# c1.2 (27/11/2026): un parte por tick («envio": "T"): SITREP PM 2 h después del tick; si a las 08:00 no hay parte en
#   20 h, SITREP AM; nunca dos con menos de 8 h. Antigüedad de los datos (no concluir con datos de más de 2 días),
#   sistemas tranquilos en una línea, esfuerzo «auto» (medio si hay algo crítico, bajo si no) y seguimiento del parte anterior.
import json, os, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

VER = "c1.31"   # c1.31: gasto del mes (partes + sonda de Raxxla) al final del último parte de cada mes
# antes: c1.30   # c1.30: el SITREP ESPECIAL sale siempre como ESPECIAL y con su indicación, aunque ya toque el PM
# antes: c1.29   # c1.29: la API obliga a que el parte sea un JSON con su forma (ESQUEMA); si llega roto o perdido, se pide otra vez (una sola)
# antes: c1.28   # c1.28: dos partes tras un tick el mismo día ya no se pisan (antes de las 15:00 es AM); el lote enviado no se pierde si falla la API
# antes: c1.27   # c1.27: si Haiku se queda sin salida, se rescata lo que llegó completo (parte «recortado»); max_salida 70.000
# antes: c1.26   # c1.26: tope de tokens realista (≈1,5 caracteres por token, contando las instrucciones) y tope 99.000
# antes: c1.25   # c1.25: una línea opcional sobre el cuaderno de MK1 EL PADRINO (campo raxxla), un día de cada tres
# antes: c1.24   # c1.24: sin la mera presencia (colonizados por otros e históricos sin control), salvo conflicto o retirada
# antes: c1.23   # c1.23: conflictos terminados (estado vacío) como TERMINADO ganado/perdido/empate
# antes: c1.22   # c1.22: parte más ligero (sin MINERÍA ni VECINOS A ≤20 LY; orígenes resumidos; diccionario solo con lo repetido)
# c1.21: órdenes del almirante (ordenes.txt) y comprobador de cifras
# c1.20: c1.20: contribuciones de los pilotos (plugin CDSN de EDMC) y efectividad por sistema
# antes: c1.19   # c1.9: siguiente tick = tick_prox del escucha (el mismo que la web)
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
import alertas as AL
MAD = ZoneInfo("Europe/Madrid")
API = "https://api.anthropic.com/v1"
MODELOS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"}
# $ por millón de tokens (Batch = 50 % del precio normal; Haiku >100k de entrada cobra la tarifa larga)
PRECIO = {"haiku": (0.05, 0.25, 0.25, 1.25), "sonnet": (1.0, 5.0, 1.0, 5.0), "opus": (2.0, 10.0, 2.0, 10.0)}
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
GUARDA_DIAS = 30
# c1.31: lo gastado en diciembre de 2026 antes de llevar la cuenta por meses, sacado del historial de git (los partes
# rehechos se borran de cronica_ia.json, pero también se pagaron). «t» = llegada del último parte incluido.
GASTO_INICIAL = {"2026-12": {"partes": 36, "coste": 0.6393, "modelos": ["haiku"], "t": 1798489634}}


def ruta(n):
    return os.path.join(RAIZ, n)


def lee(n, defecto=None):
    try:
        with open(ruta(n), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defecto


def escribe(n, d):
    with open(ruta(n), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1 if n != "cronica_ia.json" else None,
                  separators=None if n != "cronica_ia.json" else (",", ":"))


def limpio(x):
    """$economy_Industrial; -> Industrial"""
    if not isinstance(x, str):
        return x
    x = re.sub(r"^\$[a-zA-Z]+_", "", x).rstrip(";")
    return x.replace("SECURITY_", "")


def r1(x):
    return "" if x is None else (f"{x:.1f}" if isinstance(x, (int, float)) else str(x))


# ---------------------------------------------------------------------------------------------------
# 1) Datos «todo, pero limpio»: tablas de texto, #N para sistemas y @N para facciones
# ---------------------------------------------------------------------------------------------------
class Dic:
    def __init__(self, pref):
        self.p, self.d = pref, {}

    def __call__(self, nombre):
        if not nombre:
            return "-"
        if nombre not in self.d:
            self.d[nombre] = len(self.d) + 1
        return f"{self.p}{self.d[nombre]}"

    def lista(self):
        return "\n".join(f"{self.p}{i} = {n}" for n, i in sorted(self.d.items(), key=lambda t: t[1]))


def tick_sig(F, tg):
    """c1.9: el mismo próximo tick que la web y el Almirantazgo (escucha v12.7: tick_prox); si no, el de la galaxia + 24 h."""
    p, ahora = (tg + 86400 if tg else F.get("tick_prox") or 0), time.time()   # c1.10: manda el tick de la galaxia
    while p and p < ahora - 1800:
        p += 86400
    return p or tg + 86400


MINER = {"platinum": "platino", "lowtemperaturediamond": "diamantes de baja temperatura", "painite": "painita", "osmium": "osmio", "lowtemperaturediamond": "diamantes de baja temperatura",
         "rhodplumsite": "rodplumsita", "serendibite": "serendibita", "monazite": "monacita", "musgravite": "musgravita",
         "grandidierite": "grandidierita", "benitoite": "benitoíta", "alexandrite": "alejandrita", "opal": "ópalos del vacío",
         "tritium": "tritio", "bromellite": "bromelita", "palladium": "paladio", "gold": "oro", "silver": "plata"}


def rutas_bastiones(F, niv, max_ly=40, n=3):
    """c1.12: las n mejores rutas (<= 40 ly) que acaban en una estación de CDSN de un bastión, y los n minerales que mejor pagan."""
    import math
    FAC = "Caballeros de Sion"
    S = [s for s in (F.get("sistemas") or {}).values() if not s.get("fuera") and s.get("pos")]
    sup, dem, mins = [], [], {}
    ahora = time.time()
    for s in S:
        for en, e in (s.get("estaciones") or {}).items():
            m = e.get("mer") or {}
            if not m:
                continue
            for c in m.get("barato") or []:
                sup.append((c["n"].lower(), c["p"], s, en, m.get("t", 0)))
            if e.get("f") != FAC or not niv.get((s.get("sys") or "").lower()):
                continue
            for c in (m.get("vende") or []) + (m.get("alta") or []):
                k = c["n"].lower()
                dem.append((k, c["p"], s, en, e, m.get("t", 0)))
                if k in MINER and (k not in mins or c["p"] > mins[k][0]):
                    mins[k] = (c["p"], s, en, m.get("t", 0), c.get("d"))
    best = {}
    for k, pb, sa, ea, ta in sup:
        for k2, ps, sb, eb, e, tb in dem:
            if k != k2 or ps <= pb or (sa is sb and ea == eb):
                continue
            d = math.dist(sa["pos"], sb["pos"])
            if d > max_ly:
                continue
            key = (sb["sys"], eb)
            if key not in best or ps - pb > best[key][0]:
                puesto = "Outpost" in (e.get("tipo") or "") or not ((e.get("pads") or {}).get("Large", 1))
                best[key] = (ps - pb, k, sa["sys"], ea, sb["sys"], eb, d, int((ahora - min(ta, tb)) / 86400), puesto)
    R = sorted(best.values(), key=lambda r: (niv.get(r[4].lower(), 9), -r[0]))[:n]
    mil = lambda v: f"{int(v):,}".replace(",", ".")
    Lr = [f"[[{r[4]}]] ({r[5]}{', sin plataforma grande' if r[8] else ''}): {r[1]} (nombre en inglés del juego) comprado en "
          f"[[{r[2]}]] ({r[3]}) · +{mil(r[0])} cr/t · {r[6]:.1f} ly · precios de hace {r[7]} días".replace(".0 ly", " ly").replace(" ly", " ly")
          .replace(f"{r[6]:.1f} ly", f"{r[6]:.1f} ly".replace(".", ",")) for r in R]
    M = sorted(mins.items(), key=lambda x: -x[1][0])[:n]
    Lm = [f"{MINER[k]}: {mil(p)} cr/t en [[{s['sys']}]] ({en})" + (f" · demanda {mil(d)} t" if d else "")
          + f" · precio de hace {int((ahora - t) / 86400)} días" for k, (p, s, en, t, d) in M]
    return Lr, Lm


def anillos_bastiones(F, niv):
    """c1.16: qué minerales valiosos se pueden sacar en los anillos de nuestros bastiones (minerales.json + anillos del escucha)."""
    MJ = lee("minerales.json", {})
    T, val = MJ.get("m") or {}, MJ.get("valiosos") or []
    out = []
    for n, s in sorted((F.get("sistemas") or {}).items(), key=lambda t: niv.get(t[0].lower(), 9)):
        if not niv.get(n.lower()) or s.get("fuera"):
            continue
        for an, a in (s.get("anillos") or {}).items():
            c, res = a.get("c"), a.get("res")
            hot = {k.lower(): v for k, v in ((s.get("hot") or {}).get(an) or {}).items() if k != "t"}
            las = [T[k]["es"] for k in val if k in T and c in T[k]["laser"] and res == "Virgen"]
            nuc = [T[k]["es"] for k in val if k in T and c in T[k]["nucleo"]]
            hs = [f"{T[k]['es'] if k in T else k} x{v}" for k, v in hot.items()]
            if not (las or nuc or hs):
                continue
            out.append(f"[[{n}]] anillo {an.replace(n + ' ', '').replace(' Ring', '')} ({c}, reservas {res or '?'}): "
                       + (f"láser {', '.join(las)}" if las else "láser: nada valioso" + ("" if res == "Virgen" else " (no es prístino)"))
                       + (f" · núcleo {', '.join(nuc)}" if nuc else "") + (f" · hotspots {', '.join(hs)}" if hs else ""))
    return out


def hotspots_nuestros(F, niv):
    """c1.17: hotspots (edtools, hotspots_cerca.json) en anillos de sistemas donde está CDSN, bastiones primero."""
    J = lee("hotspots_cerca.json", {})
    S = {n for n, s in (F.get("sistemas") or {}).items() if not s.get("fuera")}
    G = {}
    for m, L in (J.get("m") or {}).items():
        for d, sis, an, tipo, n, ls, pri, ovr in L:
            if sis in S:
                ls_ = f"{ls:,}".replace(",", ".")
                G.setdefault(sis, []).append(f"{MINER.get(m, m)} ×{n} en {an} ({tipo}{', prístino' if pri else ''}{', SOLAPE' if ovr else ''}, {ls_} ls)")
    return [f"[[{k}]]: " + "; ".join(v) for k, v in sorted(G.items(), key=lambda t: (niv.get(t[0].lower(), 9), -len(t[1])))]


TIPO_CTB = {"mision": "misiones", "comercio": "comercio", "mineria": "minería", "bonos": "bonos", "recompensa": "recompensas",
            "exploracion": "exploración", "zc": "combate"}


def contribuciones(C, sis, S):
    """c1.20: ranking de 7 días por piloto y, por sistema, acciones por día frente a la influencia de CDSN tras cada tick."""
    if not C or not C.get("_ok"):
        return [], []
    por = {}
    for x in C.get("semana") or []:
        o = por.setdefault(x["cmdr"], {"n": 0, "inf": 0, "v": 0, "t": {}})
        o["n"] += x.get("n") or 0
        o["inf"] += x.get("inf") or 0
        o["v"] += x.get("v") or 0
        o["t"][x.get("tipo")] = o["t"].get(x.get("tipo"), 0) + (x.get("n") or 0)
    L = []
    if por:
        tn, ti = sum(o["n"] for o in por.values()), sum(o["inf"] for o in por.values())
        L.append(f"total: {len(por)} piloto{'' if len(por) == 1 else 's'} · {tn} acciones · +{ti} de influencia (misiones)")
        for c, o in sorted(por.items(), key=lambda t: (-t[1]["inf"], -t[1]["n"]))[:10]:
            L.append(f"{c}: {o['n']} acciones (" + ", ".join(f"{k} {TIPO_CTB.get(t, t)}" for t, k in sorted(o["t"].items(), key=lambda t: -t[1]))
                     + f") · +{o['inf']} inf. · {o['v'] / 1e6:.1f} M Cr")
    hace7 = (datetime.now(MAD) - timedelta(days=7)).strftime("%Y-%m-%d")
    dias = {}
    for x in C.get("dias") or []:
        if x.get("dia", "") >= hace7 and x.get("sistema") in sis:
            dias.setdefault(x["sistema"], []).append(x)
    E = []
    t8 = time.time() - 8 * 86400
    for n, X in sorted(dias.items(), key=lambda t: -sum(x.get("n") or 0 for x in t[1])):
        acc = " ".join(f"{x['dia'][8:10]}/{x['dia'][5:7]}:{x['n']}" + (f"(+{x['inf']})" if x.get("inf") else "") for x in sorted(X, key=lambda x: x["dia"]))
        hi = [(t, v) for t, v in (sis[n].get("hinf") or []) if t >= t8]
        inf = " → ".join(f"{datetime.fromtimestamp(t, MAD):%d/%m} {v:.1f}".replace(".", ",") for t, v in hi) or "sin datos de tick"
        E.append(f"{S(n)}: acciones {acc} · influencia {inf}")
    return L, E[:15]


def ordenes(nombres, S):
    """c1.21: ordenes.txt · una orden por línea · «# …» comentario · «[off]» apagada · «· hasta DD/MM[/AAAA]» opcional."""
    L = []
    for x, visto in AL.vistas("ordenes.txt").items():
        m = re.search(r"\s*[·|-]?\s*hasta (?:el )?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s*$", x, re.I)
        fin = AL.fin_hasta(m.group(1), m.group(2), m.group(3), visto) if m else None      # c1.28: ver alertas.py
        if fin and fin < time.time():
            continue
        for n in nombres:                       # los nombres de sistema, con su código como en el resto de datos
            if n in x:
                x = x.replace(n, S(n))
        L.append(x)
    return L


NUM = re.compile(r"(?<![#@\w])(\d{1,3}(?:[.,]\d+)?)(?![\d])")


def numeros(texto, ds):
    """c1.21: cifras de 0 a 100 de los datos que recibió la IA, por sistema (las de cada línea van a los #N de esa línea)."""
    out = {"_": set()}
    for lin in texto.splitlines():
        vs = {round(float(x.replace(",", ".")), 1) for x in NUM.findall(lin) if float(x.replace(",", ".")) <= 100}
        out["_"] |= vs
        for c in set(re.findall(r"#(\d+)", lin)):
            if 0 < int(c) <= len(ds):
                out.setdefault(ds[int(c) - 1], set()).update(vs)
    return {k: " ".join(str(round(x * 10)) for x in sorted(v)) for k, v in out.items() if v}   # compacto: décimas


def cifras_dudosas(p, nums):
    """c1.21: porcentajes del parte que no salen en los datos de los sistemas citados en el mismo bloque (±0,1)."""
    if not nums:
        return []
    import bisect
    nums = {k: [int(x) / 10 for x in v.split()] if isinstance(v, str) else v for k, v in nums.items()}
    bloques = [p.get("titular"), p.get("entradilla"), p.get("oportunidad")] + list(p.get("hacer") or []) + \
              [f"{q.get('titulo', '')} {q.get('texto', '')}" if isinstance(q, dict) else q for q in p.get("puntos") or []]
    malas = []
    for b in map(str, filter(None, bloques)):
        sis = [n for n in re.findall(r"\[\[(.+?)\]\]", b) if n in nums]
        ok = sorted(set().union(*(nums[n] for n in sis))) if sis else nums.get("_") or []
        for x in re.findall(r"(?<![\d,.])(\d{1,3}(?:[.,]\d+)?)\s?%", b):
            v = float(x.replace(",", "."))
            if v <= 10 and v == int(v):          # umbrales y consejos redondos (2 %, 5 %…)
                continue
            i = bisect.bisect_left(ok, v - 0.1001)
            if not (i < len(ok) and ok[i] <= v + 0.1001):
                malas.append(f"{x} %")
    return list(dict.fromkeys(malas))


TIPO_C = {"war": "guerra", "civilwar": "guerra civil", "election": "elecciones"}


def preparar(F, H, A, tope):
    S, FA = Dic("#"), Dic("@")
    ahora = time.time()
    tg = F.get("tick_global") or 0
    hoy = datetime.now(MAD)
    sis = {n: s for n, s in (F.get("sistemas") or {}).items() if not s.get("fuera")}
    ctrl = [n for n, s in sis.items() if s.get("ctrl")]
    al_dia = [n for n in ctrl if (sis[n].get("t") or 0) > tg]
    for n in sorted(sis, key=lambda n: (not sis[n].get("ctrl"), -(sis[n].get("inf") or 0))):
        S(n)                                    # nuestros sistemas primero: #1.. son los controlados

    def vis(s, dias):
        tr = s.get("trafico") or {}
        return sum(v for k, v in tr.items() if k >= (hoy - timedelta(days=dias)).strftime("%Y-%m-%d"))

    partes = {}
    # c1.21: órdenes del almirante (ordenes.txt): mandan sobre todo lo demás
    try:
        ORD = ordenes(sorted((F.get("sistemas") or {}), key=len, reverse=True), S)
        if ORD:
            partes["ÓRDENES DEL ALMIRANTE (mandan sobre todo lo demás)"] = ORD
    except Exception as e:
        print("Órdenes:", e)
    # c1.25: cuaderno de MK1 EL PADRINO (Raxxla): un día de cada tres, lo último de cada sección, corto (para una línea de ambiente)
    if hoy.timetuple().tm_yday % 3 == 0:
        try:
            CP = []
            for fi, nom in (("padrino_hipotesis.txt", "Hipótesis"), ("padrino.txt", "Dossier"), ("padrino_sistemas.txt", "Sistemas y vectores"), ("padrino_espectros.txt", "Espectrogramas")):
                try:
                    with open(ruta(fi), encoding="utf-8") as f:
                        txt = f.read()
                except OSError:
                    continue
                for b in re.split(r"^---\s*$", txt, flags=re.M):
                    if re.search(r"^\s*\[off\]\s*$", b, flags=re.M | re.I):
                        continue
                    L_ = [l for l in b.split("\n") if l.strip() and not l.strip().startswith("#") and not re.match(r"\s*(img|imagen|audio)\s*:", l, re.I)]
                    if L_:
                        cu = re.sub(r"\[\[([^\]]+)\]\]", r"\1", " ".join(L_[1:]).replace("**", ""))
                        CP.append(f"{nom} · {L_[0].strip()}: {cu[:260]}{'…' if len(cu) > 260 else ''}")
                        break
            if CP:
                partes["CUADERNO DE MK1 EL PADRINO (búsqueda de Raxxla; solo para el campo «raxxla»)"] = CP
        except Exception as e:
            print("Cuaderno del Padrino:", e)
    # --- bastiones (imprescindibles.txt, a mano) e historicos (heredados de arquitectos.txt) ---
    niv, arq, miem = AL.cargar_listas()             # c1.29: las mismas listas que alertas.py
    her = {s for s, a in arq.items() if re.match(r"heredad", a, re.I)}
    Li = []
    for v in sorted(set(niv.values())):
        ns = [S(n) for n in sis if niv.get(n.lower()) == v]
        if ns:
            Li.append(f"nivel {v}: " + ", ".join(ns))
    Li.append("históricos (anteriores a la colonización): " + (", ".join(S(n) for n in sis if n.lower() in her) or "-"))
    partes["BASTIONES (los elige el almirante; nivel 1 = los más importantes) E HISTÓRICOS"] = Li
    # huecos: otra faccion en retirada en un historico o bastión -> puede entrar una faccion de fuera
    amz = {}
    for desde, v in (F.get("vecinos") or {}).items():
        for e in v.get("exp") or []:
            for n, ly in e.get("obj") or []:
                if n not in amz or e["n"] not in amz[n] or ly < amz[n][e["n"]]:
                    amz.setdefault(n, {})[e["n"]] = ly
    Lh = []
    for n, s_ in sis.items():
        if n.lower() not in niv and n.lower() not in her:
            continue
        ret = [x["n"] for x in s_.get("todas") or [] if x.get("n") != F.get("faccion", "Caballeros de Sion")
               and "Retreat" in (x.get("act") or []) + (x.get("pend") or []) and (x.get("inf") or 0) < 2.5]   # c1.18: con 2,5 % o más se cancela
        if ret:
            E = sorted((amz.get(n) or {}).items(), key=lambda t: t[1])
            Lh.append(f"{S(n)}: se retira {', '.join(FA(r) for r in ret)} · {len(E)} facciones en expansión pueden llegar"
                      + (f" (la más cercana {FA(E[0][0])} a {E[0][1]:.1f} al)" if E else ""))
    if Lh:
        partes["HUECOS EN HISTÓRICOS/BASTIONES (otra facción se retira: puede entrar una de fuera y quitarnos influencia)"] = Lh
    # sistemas de CMDRs de CDSN: el arquitecto es miembro (miembros.txt de cdsn-web); el arquitecto no cambia nunca
    cmdr = {s: miem[a.lower()] for s, a in arq.items() if a.lower() in miem}
    # c1.24: fuera la mera presencia (colonizados por otros e históricos sin control): solo entran si hay conflicto o retirada
    if miem:   # sin la lista de miembros no se sabe cuáles son de CMDRs de CDSN: no se quita nada
        def serio(s_):
            return bool(s_.get("conflictos")) or "Retreat" in (s_.get("activos") or []) + (s_.get("pendientes") or []) \
                or 0 < (s_.get("inf") or 0) < 2.5
        quitar = [n for n, s_ in sis.items() if not (s_.get("ctrl") or niv.get(n.lower()) or n.lower() in cmdr or serio(s_))]
        for n in quitar:
            del sis[n]
        print(f"Mera presencia fuera del parte: {len(quitar)} sistemas")
    Lc = [f"{S(n)}: {cmdr[n.lower()]}" for n in sis if n.lower() in cmdr]
    if Lc:
        partes["SISTEMAS DE CMDRS DE CDSN (su arquitecto es del escuadrón: si su sistema está en peligro, «avisar a» ese CMDR)"] = Lc
    # grupos de prioridad: 1 bastiones nivel 1, 2 nivel 2..., 20 CMDRs de CDSN, 50 historicos, 99 resto
    def grupo(n):
        return niv.get(n.lower()) or (20 if n.lower() in cmdr else 50 if n.lower() in her else 99)
    # tareas obligatorias: lo que se puede perder hoy, con las MISMAS alertas que la web (tools/alertas.py, a1.0)
    ALx = AL.calcula(F, A)
    ACC = {"⚔": "zonas de conflicto y misiones de combate a favor de CDSN",
           "✉": "misiones, comercio con beneficio y datos de exploración en estaciones de CDSN (sin violencia)"}
    OB = []
    for n, x in ALx.items():
        # c1.8: también es obligatoria toda alerta grave en un bastión (nivel 1 o 2), no solo lo que se puede perder hoy
        if n in sis and (x["critico"] or (x["niv"] == 2 and x.get("imp") in (1, 2))):
            if x["tit"].startswith("HUECO") or x["tit"] == "EXPANSIÓN ENEMIGA":
                acc = "mantener la influencia de CDSN alta para que la facción que entre lo haga lo más baja posible"
            elif x["ico"] in ACC and x["tit"] != "DERROTA":   # a1.8: DERROTA = ya terminó, no hay donde combatir
                acc = ACC[x["ico"]]
            else:
                acc = "subir influencia: misiones de CDSN, comercio con beneficio y datos de exploración"
            OB.append((n, f"{acc} · {x['tit']}: {x['txt']}"))
    # c1.11: bastión sin datos desde hace más de 3 días y medio (84 h): tarea de bastión «pasar con EDMC»
    ya = {n for n, _ in OB}
    for n, s_ in sis.items():
        if n.lower() in niv and n not in ya and ahora - (s_.get("t") or 0) > 84 * 3600:
            OB.append((n, f"DATO OBSOLETO: sin datos desde hace {(ahora - (s_.get('t') or 0)) / 86400:.0f} días · "
                          "saltar al sistema con EDMC encendido y hacer el escáner de exploración (no hace falta atracar) para saber cómo está"))
    partes["ALERTAS (las mismas que ve la web; niv 2 = grave, 1 = aviso; las expansiones enemigas leves no van)"] = [
        f"{S(n)}: {x['niv']} {x['tit']} · {x['txt']}" for n, x in sorted(ALx.items(), key=lambda t: (-t[1]['niv'], t[1]['grupo']))
        if n in sis and x["niv"] and not (x["niv"] == 1 and x["tit"] == "EXPANSIÓN ENEMIGA")] or ["ninguna"]
    # c1.12: rutas comerciales y minerales hacia los BASTIONES (lo mismo que la web, v1.84), con los mercados del escucha
    try:
        Lr, Lm = rutas_bastiones(F, niv)
        if Lr:
            partes["RUTAS COMERCIALES A BASTIONES (comprar barato y vender en estación de CDSN: sube nuestra influencia)"] = Lr
        if Lm:
            partes["MINERALES QUE MEJOR PAGAN NUESTROS BASTIONES (lo minado cuenta entero como beneficio)"] = Lm
    except Exception as e:
        print("Rutas:", e)
    try:
        La = anillos_bastiones(F, niv)
        if La:
            partes["ANILLOS DE NUESTROS BASTIONES: QUÉ SE PUEDE MINAR (láser solo en anillos prístinos; los hotspots multiplican el rendimiento)"] = La[:12]
    except Exception as e:
        print("Anillos:", e)
    try:
        Lh = hotspots_nuestros(F, niv)
        if Lh:
            partes["HOTSPOTS DE MINERÍA EN NUESTROS SISTEMAS (edtools; ×N = hotspots de ese mineral en el anillo; más = mejor)"] = Lh[:14]
    except Exception as e:
        print("Hotspots:", e)
    OPS = [o for o in AL.cargar_ops().values() if o["sys"] in sis]     # c1.3: operaciones propias (operaciones.txt)
    if OPS:
        partes["OPERACIONES PROPIAS DE CDSN (las hace el escuadrón a propósito; lo que pase por ellas NO es un ataque)"] = [
            f"{S(o['sys'])}: {o['txt']}" + (f" · hasta el {datetime.fromtimestamp(o['hasta'], MAD):%d/%m}" if o.get("hasta") else "")
            for o in OPS]
    # c1.20: lo que comparten nuestros pilotos con el plugin CDSN de EDMC (servidor de Cloudflare, vía alertas.py)
    try:
        Lc2, Le = contribuciones(AL.cargar_ctb(), sis, S)
        if Lc2:
            partes["CONTRIBUCIONES DE NUESTROS PILOTOS (plugin CDSN de EDMC, últimos 7 días; no todos los pilotos lo usan)"] = Lc2
        if Le:
            partes["EFECTIVIDAD: LO QUE HICIMOS EN CADA SISTEMA Y CÓMO SE MOVIÓ LA INFLUENCIA DE CDSN (acciones por día UTC · influencia tras cada tick)"] = Le
    except Exception as e:
        print("Contribuciones:", e)
    OB.sort(key=lambda t: grupo(t[0]))
    OB = [(n, t + (f" · avisar a {cmdr[n.lower()]}" if n.lower() in cmdr else "")) for n, t in OB]
    if OB:
        partes["TAREAS OBLIGATORIAS (tienen que salir en «hacer», en este orden)"] = [f"{S(n)}: {t}" for n, t in OB]
    # --- c1.2: antigüedad de los datos y sistemas tranquilos (una línea) ---
    edad = {n: (ahora - (s_.get("t") or 0)) / 86400 for n, s_ in sis.items()}
    obn = {n for n, _ in OB}
    atk = set(((F.get("ataques") or {}).get("act") or {}))
    def tranquilo(n):
        s_ = sis[n]
        if n in obn or n in atk or s_.get("conflictos") or niv.get(n.lower()) or n.lower() in cmdr:
            return False
        mio = next((x for x in s_.get("todas") or [] if x.get("n") == F.get("faccion", "Caballeros de Sion")), {})
        if "Retreat" in (mio.get("act") or []) + (mio.get("pend") or []) or (s_.get("inf") or 0) < 5:
            return False
        dif = abs((s_.get("inf") or 0) - (s_.get("prev") or s_.get("inf") or 0))
        vent = (s_.get("inf") or 0) - (s_.get("segunda_inf") or 0)
        return dif < 2 and (not s_.get("ctrl") or vent >= 20)
    TQ = {n for n in sis if tranquilo(n)}
    viejos = [n for n in sis if edad[n] > 2 and (sis[n].get("ctrl") or niv.get(n.lower()) or n.lower() in cmdr or n.lower() in her)]
    partes["DATOS VIEJOS (más de 2 días sin datos nuevos: NO saques conclusiones de ellos; pide que alguien pase con EDMC)"] = [
        f"{S(n)}: {edad[n]:.0f} días" for n in sorted(viejos, key=lambda n: -edad[n])] or ["ninguno"]
    partes["SISTEMAS TRANQUILOS (sin conflicto, ventaja de 20+ puntos o sin control, cambio < 2 puntos): #sis inf dif edad(días)"] = [
        " ".join(f"{S(n)} {r1(sis[n].get('inf'))} {r1((sis[n].get('inf') or 0) - (sis[n].get('prev') or sis[n].get('inf') or 0))} "
                 f"{edad[n]:.0f}d" for n in sorted(TQ, key=lambda n: int(S(n)[1:])))] if TQ else ["ninguno"]
    # --- c1.2: seguimiento del parte anterior ---
    Cp = lee("cronica_ia.json", {"partes": []})
    prev = sorted([x for x in Cp.get("partes") or [] if x.get("t") and x["t"] < ahora - 6 * 3600 and not x.get("roto")
                   and not x.get("perdido")], key=lambda x: x["t"])
    if prev:
        pa = prev[-1]
        Ls = []
        th = " ".join(map(str, pa.get("hacer") or []))
        nh = re.findall(r"\[\[(.+?)\]\]", th) or [n for n in sorted(sis, key=len, reverse=True) if n in th]
        for n in dict.fromkeys(nh):
            if n not in sis:
                continue
            s_, f0 = sis[n], (pa.get("foto") or {}).get(n)
            d0 = datetime.fromtimestamp(pa["t"], MAD).strftime("%Y-%m-%d")
            v = sum(c for k, c in (s_.get("trafico") or {}).items() if k >= d0)
            ve = (s_.get("inf") or 0) - (s_.get("segunda_inf") or 0)
            Ls.append(f"{S(n)}: " + (f"{r1(f0[0])} → {r1(s_.get('inf'))} ({r1((s_.get('inf') or 0) - f0[0])}), ventaja {r1(f0[1])} → {r1(ve)}"
                                    if f0 else f"ahora {r1(s_.get('inf'))}, ventaja {r1(ve)}")
                      + f" · {v} visitas desde el parte · dato de hace {edad[n]:.0f} días")
        partes[f"SEGUIMIENTO DEL PARTE ANTERIOR ({datetime.fromtimestamp(pa['t'], MAD):%d/%m %H:%M}): lo que se pidió y qué ha pasado"] = Ls or ["sin datos"]
    # --- nuestros sistemas ---
    L = ["#sis|ctrl|inf|antes|dif|2ª|inf2ª|nfac|estados(act/pend/recup)|pob|economía|seg|Powerplay(pot,est,ref,soc)|"
         "visitas(hoy,7d,30d)|portanaves48h|est.CDSN|edad(días)|hist.inf(últimos)"]
    for n in sorted(sis, key=lambda n: int(S(n)[1:])):
        if n in TQ:
            continue
        s = sis[n]
        sx = s.get("sis") or {}
        pp = s.get("pp") or {}
        est = "/".join(",".join(s.get(k) or []) or "-" for k in ("activos", "pendientes", "recuperando"))
        pn48 = sum(1 for v in (s.get("pn") or {}).values() if (v.get("t") or 0) > ahora - 172800)
        prop = sum(1 for e in (s.get("estaciones") or {}).values() if e.get("f") == F.get("faccion"))
        hi = ",".join(r1(v) for _, v in (s.get("hinf") or [])[-6:])
        dato = f"{edad[n]:.1f}" if s.get("t") else "-"
        dif = (s.get("inf") or 0) - (s.get("prev") or s.get("inf") or 0) if s.get("inf") is not None else None
        L.append("|".join(map(str, [
            S(n), "C" if s.get("ctrl") else "", r1(s.get("inf")), r1(s.get("prev")), r1(dif) if dif else "0",
            FA(s.get("segunda")), r1(s.get("segunda_inf")), len(s.get("todas") or []), est,
            sx.get("pob") or "", f"{limpio(sx.get('eco'))}/{limpio(sx.get('eco2'))}", limpio(sx.get("seg")) or "",
            f"{pp.get('pot') or '-'},{pp.get('est') or '-'},{pp.get('ref', '')},{pp.get('soc', '')}" if pp else "-",
            f"{(s.get('trafico') or {}).get(hoy.strftime('%Y-%m-%d'), 0)},{vis(s, 7)},{vis(s, 30)}",
            pn48, prop, dato, hi])))
    partes["NUESTROS SISTEMAS (C = controlado por CDSN)"] = L
    # --- facciones de cada sistema ---
    L = ["#sis: @facción inf% gobierno [estados activos] ... (los tranquilos no van)"]
    for n in sorted(sis, key=lambda n: int(S(n)[1:])):
        if n in TQ:
            continue
        fs = sis[n].get("todas") or []
        L.append(S(n) + ": " + "; ".join(
            f"{FA(f.get('n'))} {r1(f.get('inf'))} {f.get('gov') or ''}{(' [' + ','.join(f.get('act') or []) + ']') if f.get('act') else ''}"
            for f in fs))
    partes["FACCIONES POR SISTEMA"] = L
    # --- conflictos ---
    L = []
    for n, s in sis.items():
        for c in s.get("conflictos") or []:
            if c.get("estado") not in ("active", "pending"):   # c1.23: estado vacío = el juego lo da por TERMINADO (marcador final)
                g, p_ = c.get("ganados") or 0, c.get("perdidos") or 0
                r = "GANADO" if g > p_ else "PERDIDO" if p_ > g else "EMPATE"
                q = "; ".join(x for x in ((f"conservamos {c['en_juego']}" if r != "PERDIDO" else f"perdemos {c['en_juego']}") if c.get("en_juego") else "",
                                          f"ganamos {c['en_juego_rival']}" if r == "GANADO" and c.get("en_juego_rival") else "") if x)
                L.append(f"{S(n)}: TERMINADO · {TIPO_C.get(c.get('tipo'), c.get('tipo'))} contra {FA(c.get('contra'))} · {r} {g}-{p_}"
                         + (f" · {q}" if q else "") + " (ya no se juega: no pidas combate ni votos ahí)")
                continue
            L.append(f"{S(n)}: {json.dumps(c, ensure_ascii=False)}")
    partes["CONFLICTOS EN CURSO"] = L or ["ninguno"]
    # --- ataques, rivales, avances de vecinos, minería ---
    at = (F.get("ataques") or {}).get("act") or {}
    partes["POSIBLES ATAQUES (detectados por el escucha)"] = [
        f"{S(n)}: desde {datetime.fromtimestamp(a.get('ini', 0), MAD):%d/%m %H:%M}, visitas {a.get('v')}, antes {r1(a.get('antes'))}, "
        f"ahora {r1(a.get('inf'))}, quién {FA(a.get('quien'))}" for n, a in at.items()] or ["ninguno"]
    partes["RIVALES (facciones que nos han quitado influencia)"] = [
        f"{FA(f)}: veces {r.get('veces')}, motivo {r.get('motivo')}, sistemas {' '.join(S(x) for x in r.get('sis') or [])}"
        for f, r in (F.get("rivales") or {}).items()] or ["ninguno"]
    partes["VECINOS QUE AVANZAN HACIA NOSOTROS"] = [
        f"{FA(f)}: desde " + (lambda o: (S(o[0]) + (f" y {len(o) - 1} más" if len(o) > 1 else "")) if o else "?")(v.get('orig') or []) + " -> objetivos " +   # c1.22: solo el primer origen y cuántos más
        " ".join(f"{S(x)}({r1(d)}ly)" for x, d in sorted(((x, d) for x, d in (v.get('obj') or {}).items() if x in sis), key=lambda t: t[1])[:8])
        for f, v in (F.get("vec_av") or {}).items() if any(x in sis for x in v.get('obj') or {})] or ["ninguno"]   # c1.24: solo hacia lo nuestro
    # c1.22: fuera la sección MINERÍA (compras de cada estación): ya van «minerales que mejor pagan», anillos, hotspots y ⭐ puntos
    # c1.15: puntos de minería (overlaps) DENTRO de nuestros sistemas, destacados
    OV = {(x.get("sys"), x.get("m")): x for x in ((A or {}).get("overlaps") or [])}
    est_min = []
    for n, l in ((A or {}).get("ovl_cerca") or {}).items():
        for o in l:
            if n in sis and o[0] == n and o[2] < 0.5:
                x = OV.get((o[0], o[1])) or {}
                est_min.append(f"[[{n}]]: {MINER.get(o[1].lower().replace(' ', '').replace('ltd', 'lowtemperaturediamond'), o[1])} en el anillo {x.get('anillo', '?').replace(' ring ', ' ')}"
                               + (f" · {x['nota']}" if x.get("nota") else " · solape de hotspots"))
    if est_min:
        partes["⭐ PUNTOS DE MINERÍA EN NUESTROS SISTEMAS (solapes de hotspots: lo mejor para minar)"] = est_min
    # --- anarquías ---
    L = []
    for n, a in sorted(((A or {}).get("anarquicos") or {}).items(), key=lambda t: t[1].get("min", 99)):
        cerca = sorted((a.get("cerca") or {}).items(), key=lambda t: t[1])[:4]
        L.append(f"{S(n)} {a.get('gov')} facción {FA(a.get('fac'))} est {a.get('est') or '-'} pob {a.get('pob') or '-'} "
                 f"puerto {a.get('pad') or '?'} cerca de " + " ".join(f"{S(x)}({d}ly)" for x, d in cerca))
    partes[f"SISTEMAS ANÁRQUICOS A ≤{(A or {}).get('radio', 30)} LY DE LOS NUESTROS"] = L or ["sin datos"]
    # c1.22: fuera «VECINOS A ≤20 LY»: lo que puede llegar a nuestros sistemas ya va en «VECINOS QUE AVANZAN HACIA NOSOTROS»
    # --- candidatos a expansión ---
    L = [f"{S(n)} {r1(e.get('ly'))}ly de {S(e.get('junto'))} nfac {e.get('nfac')} pob {e.get('pob')} controla {FA(e.get('ctrl_n'))}"
         for n, e in sorted((F.get("expansion") or {}).items(), key=lambda t: t[1].get("ly", 99))[:20]]
    partes["MEJORES CANDIDATOS PARA EXPANDIRNOS (20 más cercanos)"] = L or ["ninguno"]
    # --- historial de rivales (últimos puntos) ---
    L = []
    for n, fs in ((H or {}).get("rivales") or {}).items():
        if n in sis and n not in TQ:
            L.append(S(n) + ": " + "; ".join(f"{FA(f)} " + ",".join(r1(v) for _, v in p[-5:]) for f, p in fs.items()))
    partes["HISTORIAL DE INFLUENCIA DE LAS OTRAS FACCIONES (últimos puntos, del más viejo al más nuevo)"] = L or ["sin datos"]
    # --- noticias de las últimas 48 h (incluye el resumen diario de las 21:00) ---
    # agrupadas como en la web: «Expansión activo» de cada sistema -> una linea al dia; «Elecciones/Guerra activo» fuera
    # si ya esta la noticia del conflicto; vecindario -> una linea al dia (el detalle ya va en VECINOS)
    NX = (lee("noticias_extra.json", {}) or {}).get("noticias") or []     # a1.1: sistemas nuevos / perdidos (tools/alertas.py)
    N0 = [(x[0], re.sub(r"\*\*", "", str(x[1])), x[2]) for x in (F.get("noticias") or []) + NX if x[0] > ahora - 172800 and x[2] != "escucha"]
    conf = [(t, x) for t, x, sec in N0 if sec == "conflictos" and re.match(r"^(✉|⚔)", x)]
    N1, G, V = [], {}, {}
    for t, txt, sec in N0:
        dia = datetime.fromtimestamp(t, MAD).strftime("%d/%m")
        m = re.match(r"^📣 (.+?): Expansión activo$", txt)
        if m:
            G.setdefault(dia, [t, []]); G[dia][0] = max(G[dia][0], t); G[dia][1].append(m.group(1)); continue
        m = re.match(r"^📣 (.+?): (Elecciones|Guerra|Guerra civil) activo$", txt)
        if m and any(m.group(1) in x and abs(tc - t) < 86400 for tc, x in conf):
            continue
        if sec == "vecindario" or (sec == "expansion" and txt.startswith("🛸")):
            V.setdefault(dia, [t, 0]); V[dia][0] = max(V[dia][0], t); V[dia][1] += 1; continue
        N1.append((t, txt, sec))
    for dia, (t, ss) in G.items():
        ss = list(dict.fromkeys(ss))
        N1.append((t, f"📣 Expansión de CDSN activa en {len(ss)} sistemas: " + ", ".join(ss), "expansion"))
    for dia, (t, k) in V.items():
        N1.append((t, f"🔭 {k} avisos de facciones vecinas en expansión (el detalle va en VECINOS)", "vecindario"))
    L = []
    for t, txt, sec in sorted(N1):
        for nom in sorted(S.d, key=len, reverse=True):
            if nom in txt:
                txt = txt.replace(nom, S(nom))
        L.append(f"{datetime.fromtimestamp(t, MAD):%d/%m %H:%M} [{sec}] {txt}")
    partes["NOTICIAS DEL ESCUCHA (últimas 48 h; los resúmenes diarios van con [resumen])"] = L or ["ninguna"]

    def montar(p, junto=False):
        cab = (f"DATOS DE CABALLEROS DE SION (CDSN) · generados {hoy:%d/%m/%Y %H:%M} (hora de España)\n"
               f"Último tick global: {datetime.fromtimestamp(tg, MAD):%d/%m %H:%M} · siguiente tick hacia "
               f"{datetime.fromtimestamp(tick_sig(F, tg), MAD):%d/%m %H:%M}\n"
               f"Sistemas controlados por CDSN: {len(ctrl)}. De ellos, con dato nuevo recibido después del último tick: {len(al_dia)} "
               f"(los demás aún no los ha visitado nadie que suba datos; su información es de antes del tick)\n")
        cuerpo = "\n\n".join(f"== {k} ==\n" + "\n".join(v) for k, v in p.items())
        if junto:   # c1.22: los sistemas y facciones que salen una sola vez van con su nombre y no entran en el diccionario
            ls, lf = [], []
            for D_, pre, out in ((S, "#", ls), (FA, "@", lf)):
                inv = {i: n for n, i in D_.d.items()}
                rx = re.compile(re.escape(pre) + r"(\d+)(?!\d)")
                cnt = {}
                for m in rx.finditer(cab + cuerpo):
                    cnt[int(m.group(1))] = cnt.get(int(m.group(1)), 0) + 1
                uno = {i for i, c in cnt.items() if c == 1 and i in inv}
                cuerpo = rx.sub(lambda m: inv[int(m.group(1))] if int(m.group(1)) in uno else m.group(0), cuerpo)
                out.extend(f"{pre}{i} = {inv[i]}" for i in sorted(inv) if i not in uno and i in cnt)
            return cab + "\n== DICCIONARIO DE SISTEMAS ==\n" + "\n".join(ls) + "\n\n== DICCIONARIO DE FACCIONES ==\n" + "\n".join(lf) + "\n\n" + cuerpo
        return cab + "\n== DICCIONARIO DE SISTEMAS ==\n" + S.lista() + "\n\n== DICCIONARIO DE FACCIONES ==\n" + FA.lista() + "\n\n" + cuerpo

    texto = montar(partes)
    # tope: recortar primero lo menos importante. c1.26: medido con lo que se envía de verdad (texto junto + instrucciones);
    # en los partes reales sale ≈1,6 caracteres por token, se usa 1,5 para ir con margen
    orden = ["MEJORES CANDIDATOS PARA EXPANDIRNOS (20 más cercanos)", "VECINOS A ≤20 LY CON EXPANSIONES/RETIRADAS, O A ≤10 LY",
             "HISTORIAL DE INFLUENCIA DE LAS OTRAS FACCIONES (últimos puntos, del más viejo al más nuevo)",
             "NOTICIAS DEL ESCUCHA (últimas 48 h; los resúmenes diarios van con [resumen])"]
    for k in orden:
        while tokens_est(montar(partes, junto=True)) > tope and k in partes and len(partes[k]) > 5:
            partes[k] = partes[k][:len(partes[k]) * 3 // 4] + [f"... (recortado por tamaño)"]
            texto = montar(partes)
    foto = {n: [round(s_.get("inf") or 0, 2), round((s_.get("inf") or 0) - (s_.get("segunda_inf") or 0), 2)] for n, s_ in sis.items()}
    # c1.6: orden de los puntos del parte (lo hace el código al recibirlo): 0 = se puede perder hoy, luego el grupo
    orden = {n: (0 if (ALx.get(n) or {}).get("critico") else grupo(n)) for n in sis}
    orden = {n: r for n, r in orden.items() if r < 99}
    texto_n, texto = texto, montar(partes, junto=True)   # texto_n (todo con #N) solo sirve para el comprobador de cifras
    return texto, {"al_dia": len(al_dia), "ctrl": len(ctrl), "tick": tg, "car": len(texto), "oblig": OB, "critico": bool(OB), "orden": orden,
                   "foto": foto, "nums": numeros(texto_n, [n for n, _ in sorted(S.d.items(), key=lambda t: t[1])]),
                   "tokens_aprox": tokens_est(texto), "nombres": list(S.d),
                   "dic_s": [n for n, _ in sorted(S.d.items(), key=lambda t: t[1])],
                   "dic_f": [n for n, _ in sorted(FA.d.items(), key=lambda t: t[1])]}


def tokens_est(texto):
    """c1.26: tokens de entrada aproximados del lote: datos + instrucciones, a 1,5 caracteres por token (con margen)."""
    return int((len(texto) + len(INSTRUCCIONES)) / 1.5)


INSTRUCCIONES = """Eres el oficial de inteligencia de Caballeros de Sion (CDSN), una facción menor del juego Elite Dangerous dirigida por \
su escuadrón. Cada día escribes el «Parte del día», la portada de La Crónica de Sion, que leen los comandantes del escuadrón \
a las {publicar} (hora de España) antes de jugar.

Te paso los datos del BGS que recoge nuestro escucha de EDDN. Los sistemas van como #N y las facciones como @N: usa los \
diccionarios para saber sus nombres (los que salen una sola vez van ya con su nombre). En tu respuesta escribe SIEMPRE los nombres reales, nunca #N ni @N, y pon cada nombre de \
SISTEMA entre dobles corchetes, por ejemplo [[Ndabangluya]] (las facciones sin corchetes).

Reglas del BGS (cúmplelas al razonar; no las expliques):
- El control de un sistema SOLO cambia con un conflicto (guerra, guerra civil o elecciones). Que otra facción tenga más \
influencia NO nos quita el sistema por sí solo.
- Un conflicto empieza cuando dos facciones quedan a menos de 5 puntos de influencia. Si una facción nos adelanta de golpe \
sin pasar por esa franja, no hay conflicto y seguimos controlando el sistema.
- Guerra y guerra civil: se gana con combate (zonas de conflicto, misiones de combate). Elecciones: SIN violencia (misiones, \
comercio con beneficio, datos de exploración). Gana el conflicto quien gane 4 días; se pierde la estación «en juego».
- Una facción por debajo del 2,5 % puede entrar en retirada y salir del sistema; las nativas (llevan el nombre del sistema) \
no se van nunca. Si una se va, queda hueco y puede entrar otra por expansión. Una facción en estado Retirada (Retreat) que \
vuelve a estar por encima del 2,5 % cancela la retirada y no se va, aunque el estado siga activo unos días: no la des por ida. \
Para que una se vaya hay que mantenerla por debajo del 2,5 % hasta que la retirada se resuelva (unos 5 días).
- Subir influencia de CDSN: misiones para CDSN, comercio con beneficio, bonos y datos de exploración en estaciones de CDSN.

Reglas:
- Español de España, claro y directo, para jugadores. Nada de relleno.
- No pongas los códigos #N ni @N entre paréntesis detrás del nombre: escribe solo el nombre.
- Cada cifra y cada nombre que escribas tiene que estar en los datos. No te corrijas dentro del texto: si dudas, no lo pongas.
- Mira la antigüedad de los datos: de un sistema con DATOS VIEJOS (más de 2 días) no saques conclusiones ni des su estado como \
actual; di que hace falta que alguien salte al sistema con EDMC encendido y haga el escáner de exploración (no hace falta atracar).
- Si hay SEGUIMIENTO DEL PARTE ANTERIOR, empieza la entradilla o un punto valorando en una frase si lo que se pidió ha servido \
(reconoce lo que mejora, insiste en lo que sigue igual o peor, y si algo no mejora tras dos partes, propón otra forma).
- Es el {edicion}: tenlo en cuenta en el tono (por la mañana, datos de la noche; por la tarde, recién pasado el tick).
- No inventes nada: si un dato no está, no lo supongas. Si los datos del tick están incompletos, dilo.
- Distingue lo que es un peligro real de lo que no (p. ej. Powerplay, o una bajada pequeña en un sistema con mucha ventaja).
- Mira tendencias (varios días), no solo el último cambio.
- Lo que hagan los comandantes antes del próximo tick cuenta para ese tick: si algo es urgente, di cuánto queda.
- Si hay CONTRIBUCIONES DE NUESTROS PILOTOS, reconoce en una frase a los que más han aportado (por su nombre de CMDR) y dónde \
se ha empujado. No todos los pilotos usan el plugin: no digas que nadie ha hecho nada si no aparecen.
- Con EFECTIVIDAD: si se trabajó en un sistema y la influencia de CDSN no subió en el tick siguiente, dilo (puede haber alguien \
trabajando en contra o esa actividad no rinde) y propón otra (p. ej. comercio con beneficio o datos de exploración en vez de \
misiones). Si subió, reconócelo. Solo con lo que esté en los datos.
- Una alerta ACTIVIDAD NUESTRA es gente de CDSN trabajando (lo dice el plugin): no es un ataque.
- Las ÓRDENES DEL ALMIRANTE mandan sobre todo lo demás: síguelas aunque tu criterio diga otra cosa, no las discutas y \
ponlas en «hacer» cuando pidan algo a los pilotos. Si una choca con una tarea obligatoria, manda la orden.
- Copia los porcentajes tal como vienen en los datos; si calculas uno, di que es una estimación.
- Prioriza: primero lo que puede costarnos un sistema, después oportunidades.
- Las OPERACIONES PROPIAS las hace CDSN a propósito (p. ej. bajar nuestra influencia para que otra facción no se retire): \
nunca las presentes como un ataque ni como un peligro; explícalas como lo que son y di si están saliendo bien.
- Si hay una ORDEN DEL ALMIRANTE en los datos, atiéndela: céntrate en lo que pide y empieza la entradilla con \
«Por orden del Almirante: …». Sigue las demás reglas igual (cifras y nombres solo de los datos).
- Si es el SITREP FLASH (parte extraordinario): céntrate SOLO en la SITUACIÓN FLASH que lo ha provocado; titular sobre eso, \
entradilla de 2 frases, 1 a 3 puntos y como mucho 3 tareas en «hacer». Nada de repasar el resto de sistemas.
- Si mencionas un sistema que tiene un ⭐ PUNTO DE MINERÍA, o hay que subir influencia en él, recomienda minar allí (mineral y \
anillo) y vender lo minado en una estación de CDSN: cuenta entero como beneficio y sube nuestra influencia.
- Lo minado solo sube a CDSN si se vende en una ESTACIÓN DE CDSN (venderlo a un portanaves no sube a ninguna facción). \
Mira la demanda: no conviene vender de golpe más de un 5 % de lo que pide la estación (baja el precio). Para recomendar dónde \
minar usa los ⭐ PUNTOS DE MINERÍA y los ANILLOS DE NUESTROS BASTIONES (mineral, anillo y método: láser o núcleo).
- Si una tarea es de comercio o minería en un bastión y hay RUTAS COMERCIALES o MINERALES para él en los datos, di la \
ruta concreta (qué comprar, dónde y cuánto se gana por tonelada) en vez de «comercio con beneficio»; si el precio tiene más \
de 7 días, dilo.
- Los BASTIONES (sobre todo los de nivel 1) son los sistemas que el almirante no quiere perder: cualquier peligro en ellos \
va antes que el resto, aunque sea pequeño, y dilo. Los HISTÓRICOS también pesan más que un sistema cualquiera. Si en uno de ellos \
otra facción se retira (HUECOS), avisa del riesgo de que entre una facción de fuera, sobre todo si hay expansiones cerca.

Responde SOLO con un objeto JSON válido, sin texto antes ni después, con esta forma:
{{"titular": "frase corta", "entradilla": "2-3 frases con lo esencial del día",
 "puntos": [{{"titulo": "...", "texto": "..."}}],      (3 a 5 puntos clave)
 "hacer": ["[[Sistema]] · qué hacer · por qué", "..."], (máximo 5; primero las TAREAS OBLIGATORIAS en su orden; luego por \
grupos: bastiones nivel 1, nivel 2, sistemas de CMDRs de CDSN, históricos y el resto; nada de «revisar» o «visitar»: di \
la actividad concreta (combate, misiones, comercio, exploración); si el sistema es de un CMDR de CDSN, añade «avisar a NOMBRE»)
 "oportunidad": "una oportunidad para crecer o ayudar a CDSN",
 "raxxla": "SOLO si en los datos está el CUADERNO DE MK1 EL PADRINO: una frase con gancho que empiece por «Según el cuaderno del Padrino…» sobre su última hipótesis o hallazgo, sin inventar nada; si no está, cadena vacía",
 "riesgo": "bajo" | "medio" | "alto"}}"""


# ---------------------------------------------------------------------------------------------------
# 2) API de Claude
# ---------------------------------------------------------------------------------------------------
def api(metodo, camino, cuerpo=None, url=None):
    clave = os.environ.get("ANTHROPIC_API_KEY", "")
    if not clave:
        raise SystemExit("Falta el secreto ANTHROPIC_API_KEY en GitHub")
    req = urllib.request.Request(url or API + camino, method=metodo,
                                 data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                 headers={"x-api-key": clave, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Error de la API {e.code}: {e.read().decode('utf-8', 'replace')[:500]}")


def objeto(**campos):
    return {"type": "object", "properties": campos, "required": list(campos), "additionalProperties": False}


TXT = {"type": "string"}
ESQUEMA = objeto(titular=TXT, entradilla=TXT, puntos={"type": "array", "items": objeto(titulo=TXT, texto=TXT)},
                 hacer={"type": "array", "items": TXT}, oportunidad=TXT, raxxla=TXT,
                 riesgo={"type": "string", "enum": ["bajo", "medio", "alto"]})


def params(modelo, texto, cfg, critico=True, edicion="PM", esquema=True):
    nombre = {"AM": "SITREP AM, el parte matutino", "ESP": "SITREP ESPECIAL, un parte pedido a mano por el almirante", "FLASH": "SITREP FLASH, un parte extraordinario fuera de hora porque ha \
pasado algo muy grave en un bastión"}.get(edicion, "SITREP PM, el parte vespertino")
    sal = cfg.get("flash_salida", 12000) if edicion == "FLASH" else cfg.get("max_salida", 12000)
    if edicion == "FLASH":
        critico = True
    p = {"model": MODELOS[modelo], "max_tokens": int(sal),
         "system": INSTRUCCIONES.format(publicar=cfg.get("publicar", "15:00"), edicion=nombre),
         "messages": [{"role": "user", "content": texto}]}
    ef = cfg.get("esfuerzo", "medium")
    if ef == "auto":                                    # c1.2: medio si hay algo crítico, bajo si el día está tranquilo
        ef = "medium" if critico else "low"
    if ef != "sin":
        p["thinking"] = {"type": "adaptive"}
        p["output_config"] = {"effort": ef}
    if esquema:                                         # c1.29: el parte sale siempre con esta forma
        p.setdefault("output_config", {})["format"] = {"type": "json_schema", "schema": ESQUEMA}
    return p


def coste(modelo, tin, tout):
    a, b, c, d = PRECIO[modelo]
    largo = modelo == "haiku" and tin > 100000
    return round(tin / 1e6 * (c if largo else a) + tout / 1e6 * (d if largo else b), 4)


def lee_json_modelo(txt):
    txt = txt.strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt).strip()
    i, j = txt.find("{"), txt.rfind("}")
    return json.loads(txt[i:j + 1])


def rescata_json(txt):
    """c1.27: el modelo se quedó sin tokens de salida a mitad del JSON. Se corta en el último valor completo
    (cadena, objeto o lista cerrada) y se cierran las llaves y corchetes abiertos. None si no se puede."""
    i = txt.find("{")
    if i < 0:
        return None
    t, pila, cand, en_cad, esc = txt[i:], [], [], False, False
    for k, c in enumerate(t):
        if en_cad:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                en_cad = False
                cand.append((k + 1, list(pila)))
        elif c == '"':
            en_cad = True
        elif c in "{[":
            pila.append("}" if c == "{" else "]")
        elif c in "}]" and pila:
            pila.pop()
            cand.append((k + 1, list(pila)))
    for k, P in reversed(cand[-400:]):
        try:
            o = json.loads(t[:k].rstrip().rstrip(",") + "".join(reversed(P)))
        except Exception:
            continue
        if isinstance(o, dict):
            if isinstance(o.get("puntos"), list):     # un punto a medias (sin texto) no vale
                o["puntos"] = [x for x in o["puntos"] if not isinstance(x, dict) or str(x.get("texto") or "").strip()]
            return o
    return None


# ---------------------------------------------------------------------------------------------------
# 3) Cuándo enviar y recoger
# ---------------------------------------------------------------------------------------------------
def hora_hoy(ahora, hhmm):
    return datetime.combine(ahora.date(), datetime.strptime(hhmm, "%H:%M").time(), MAD)


def edicion_tick(ahora):
    """c1.28: el parte de después de un tick es PM, o AM si sale antes de las 15:00. Si ese día ya hay uno bueno con ese
    nombre, usa el otro: la web enseña un parte por edición y día, y antes el segundo PM borraba al primero."""
    hoy = ahora.strftime("%Y-%m-%d")
    ya = {x.get("edicion") for x in (lee("cronica_ia.json", {}) or {}).get("partes") or []
          if x.get("fecha") == hoy and not x.get("roto") and not x.get("perdido")}
    ed, otra = ("AM", "PM") if ahora.hour < 15 else ("PM", "AM")
    return otra if ed in ya and otra not in ya else ed


def flash(cfg, info, ahora):
    """c1.3: SITREP FLASH. Sale si: han pasado >= flash_horas (10) desde el último parte; en alertas.json hay un FLASH
    (alerta crítica en un bastión, dato fresco, sin operación propia) activo desde hace >= flash_confirma (60) min;
    no estaba ya en el parte anterior; no ha salido otro FLASH hoy; y el PM no toca en menos de 4 h."""
    if not cfg.get("flash", True):
        return ""
    t = ahora.timestamp()
    if t - (info.get("ult_t") or 0) < float(cfg.get("flash_horas", 10)) * 3600:
        return ""
    if info.get("ult_flash") == ahora.strftime("%Y-%m-%d"):
        return ""
    tg, ult, h_tras = info["tick"] or 0, info.get("ult_tick") or 0, float(cfg.get("horas_tras_tick", 2))
    pm_eta = (tg if tg > ult else tg + 86400) + h_tras * 3600
    if tg and 0 <= pm_eta - t < 4 * 3600:
        return ""
    antes = {n: str(x) for n, x in (info.get("oblig_prev") or [])}
    L = []
    for n, x in ((lee("alertas.json", {}) or {}).get("flash") or {}).items():
        if t - (x.get("desde") or t) < float(cfg.get("flash_confirma", 60)) * 60:
            continue
        if n in antes and x.get("tit", "") in antes[n]:
            continue                                  # ya salió en el parte anterior
        L.append((n, x))
    if not L:
        return ""
    info["edicion"] = "FLASH"
    info["flash"] = L
    return "SITREP FLASH: " + ", ".join(f"{n} ({x.get('tit')})" for n, x in L)


def toca_enviar(cfg, info, ahora):
    if not cfg.get("activo", True):
        return False, "desactivado en cronica_config.json"
    if DIAS[ahora.weekday()] in [d.lower().replace("é", "e") for d in cfg.get("dias_libres") or []]:
        return False, "hoy es día libre"
    modo = cfg.get("envio", "F").upper()
    if modo == "T":                             # c1.2: un parte por tick
        ult, ult_t, tg = info.get("ult_tick") or 0, info.get("ult_t") or 0, info["tick"] or 0
        h_tras = float(cfg.get("horas_tras_tick", 2))
        ult_n = info.get("ult_normal") or ult_t           # c1.3: un FLASH no cuenta para la regla de 8 h
        pm_ya = tg > ult and ahora.timestamp() >= tg + h_tras * 3600
        if ahora.timestamp() - ult_n < 8 * 3600:
            fl = flash(cfg, info, ahora)
            return (True, fl) if fl else (False, "hace menos de 8 h del último parte")
        if pm_ya:
            info["edicion"] = edicion_tick(ahora)
            return True, f"SITREP {info['edicion']}: {h_tras:g} h después del tick de las {datetime.fromtimestamp(tg, MAD):%H:%M}"
        r0 = hora_hoy(ahora, cfg.get("respaldo", "08:00"))      # c1.4: el AM de respaldo solo por la mañana (4 h tras la hora)
        if r0 <= ahora < r0 + timedelta(hours=4) and ahora.timestamp() - ult_t >= 20 * 3600:
            info["edicion"] = "AM"
            return True, f"SITREP AM: a las {cfg.get('respaldo', '08:00')} sin parte en 20 h"
        fl = flash(cfg, info, ahora)                # c1.3: el FLASH, solo si no toca un parte normal
        if fl:
            return True, fl
        if tg > ult:
            return False, f"tick de las {datetime.fromtimestamp(tg, MAD):%H:%M} detectado: el parte sale {h_tras:g} h después"
        return False, "esperando al próximo tick"
    if modo == "F":                             # c1.1: hora fija de envío
        h = hora_hoy(ahora, cfg.get("enviar", "08:00"))
        return ahora >= h, f"envío fijo a las {cfg.get('enviar', '08:00')} ({info['al_dia']}/{info['ctrl']} sistemas con dato nuevo)"
    pub = hora_hoy(ahora, cfg.get("publicar") if re.match(r"^\d\d:\d\d$", str(cfg.get("publicar"))) else "15:00")
    tarde = pub - timedelta(hours=1)            # como muy tarde 1 h antes de publicar
    if ahora >= pub:
        return False, "ya pasó la hora de publicar"
    if modo == "A":
        return ahora >= pub - timedelta(hours=3), "modo A: 3 h antes de publicar"
    if modo == "B":
        listo = (ahora.timestamp() - info["tick"]) / 3600 >= 16
        return listo or ahora >= tarde, "modo B: 16 h tras el tick"
    listo = info["ctrl"] and info["al_dia"] / info["ctrl"] >= 0.8
    return bool(listo or ahora >= tarde), f"modo C: {info['al_dia']}/{info['ctrl']} sistemas al día"


BASURA = re.compile(r"perd[oó]n|me he liado|lo siento|^\s*\{|\"titular\"", re.I)


def traducir(o, ds, df):
    """Cambia los #N (sistemas, como [[Nombre]]) y @N (facciones) que se le escapen a la IA."""
    if isinstance(o, str):
        o = re.sub(r"(?<![\w\[])#(\d+)", lambda m: f"[[{ds[int(m.group(1)) - 1]}]]" if 0 < int(m.group(1)) <= len(ds) else m.group(0), o)
        o = re.sub(r"(?<!\w)@(\d+)", lambda m: df[int(m.group(1)) - 1] if 0 < int(m.group(1)) <= len(df) else m.group(0), o)
        # c1.2: la IA a veces pone el código entre paréntesis tras el nombre: «[[Burr]] (#52, nivel 1)» -> «[[Burr]] (nivel 1)»
        o = re.sub(r"\[\[([^\]]+)\]\] \(\[\[\1\]\]\)", r"[[\1]]", o)
        return re.sub(r"\[\[([^\]]+)\]\] \(\[\[\1\]\], ", r"[[\1]] (", o)
    if isinstance(o, list):
        return [traducir(x, ds, df) for x in o]
    if isinstance(o, dict):
        return {k: traducir(v, ds, df) for k, v in o.items()}
    return o


def roto(p, m):
    """Motivo por el que el parte no vale (vacío = está bien). La web lo enseña como interceptado (c1.29: se pide otra vez, una sola)."""
    if m.get("stop_reason") == "max_tokens":
        return "cortado (llegó al límite de salida)"
    if not isinstance(p, dict):
        return "no es un JSON válido"
    if not str(p.get("titular") or "").strip() or not str(p.get("entradilla") or "").strip():
        return "falta el titular o la entradilla"
    if len(p.get("puntos") or []) < 2 or len(p.get("hacer") or []) < 1:
        return "faltan puntos clave o acciones"
    if BASURA.search(str(p.get("titular"))) or BASURA.search(str(p.get("entradilla"))[:200]):
        return "texto con basura (borradores, disculpas o JSON dentro)"
    return ""


def numeracion(C, fecha):
    """AÑO (año galáctico - 3311: 3312 = año 1) y N.º continuo desde el primer parte automático."""
    ini = C.get("inicio")
    if not ini:
        return None, None
    d = datetime.strptime(fecha, "%Y-%m-%d")
    return d.year + 1286 - 3311, (d - datetime.strptime(ini, "%Y-%m-%d")).days + 1


def ordena_puntos(p, orden):
    """c1.6: puntos del parte en el orden de siempre: primero lo que se puede perder hoy (0), luego bastiones nivel 1,
    nivel 2, sistemas de CMDRs de CDSN (20), históricos (50) y el resto (99). Sin tokens: lo hace el código."""
    P = p.get("puntos") or []
    if len(P) < 2 or not orden:
        return
    low = {n.lower(): r for n, r in orden.items()}
    def rango(x):   # sistemas del punto: los enlaces [[X]] y el sistema con que empieza el título («Burr: …»)
        t = json.dumps(x, ensure_ascii=False)
        L = [n.lower() for n in re.findall(r"\[\[(.+?)\]\]", t)]
        t0 = str((x.get("titulo") if isinstance(x, dict) else x) or "").split(":")[0].strip().lower()
        if t0:
            L += [n for n in low if n == t0 or n.startswith(t0 + " ")]
        return min([low.get(n, 99) for n in L] or [99])
    p["puntos"] = [x for _, _, x in sorted((rango(x), i, x) for i, x in enumerate(P))]


WEB = "https://ortemedder.github.io/cdsn-web/"


def discord_parte(p, cfg):
    """c1.14: publica el parte en el Discord de CDSN (secreto DISCORD_WEBHOOK; se apaga en Ajustes: «discord_parte»)."""
    url = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not url or p.get("roto") or p.get("perdido") or not p.get("titular"):
        return
    if (lee("ajustes.json", {}) or {}).get("discord_parte") is False:
        return
    ed = {"AM": "SITREP AM", "PM": "SITREP PM", "FLASH": "🚨 SITREP FLASH", "ESP": "📡 SITREP ESPECIAL"}.get(p.get("edicion"), "Parte de inteligencia")
    rie = {"alto": "🔴 riesgo alto", "medio": "🟠 riesgo medio", "bajo": "🟢 riesgo bajo"}.get(p.get("riesgo") or "", "")
    limpia = lambda x: re.sub(r"\[\[(.+?)\]\]", r"**\1**", str(x))
    H = [limpia(h).split(" · ")[0] + " · " + limpia(h).split(" · ")[1] if " · " in limpia(h) else limpia(h) for h in (p.get("hacer") or [])[:3]]
    pub = p.get("publicar_t") or 0
    cuando = f" (se publica a las {datetime.fromtimestamp(pub, MAD):%H:%M})" if pub > time.time() + 120 else ""
    txt = (f"🛰 **LA CRÓNICA DE SION · {ed} N.º {p.get('numero') or ''}**{cuando}" + (f" · {rie}" if rie else "") + "\n"
           f"**{limpia(p.get('titular'))}**\n" + "".join(f"➜ {h[:180]}\n" for h in H) + f"📰 Parte completo: {cfg.get('web', WEB)}")
    try:
        req = urllib.request.Request(url, data=json.dumps({"content": txt[:1900], "allowed_mentions": {"parse": []}}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "cdsn-cronica"}, method="POST")
        urllib.request.urlopen(req, timeout=20).read()
        print("  Discord: parte publicado")
    except Exception as e:
        print("  Discord:", e)


def guardar_parte(res, modelo, est, cfg, nombres, info_ahora=None):
    C = lee("cronica_ia.json", {"ver": VER, "partes": []})
    inf = est.get("info") or info_ahora or {"tick": 0, "al_dia": None, "ctrl": None}
    if res.get("type") != "succeeded" or "message" not in res:      # c1.1: transmisión perdida (error de la API)
        p = {"perdido": True, "motivo": res.get("type", "error"), "titular": "", "entradilla": ""}
        tin = tout = 0
    else:
        m = res["message"]
        txt = "".join(b.get("text", "") for b in m.get("content", []) if b.get("type") == "text")
        u = m.get("usage", {})
        tin = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        tout = u.get("output_tokens", 0)
        try:
            p = lee_json_modelo(txt)
        except Exception:
            p = None
        mot = roto(p, m)
        print(f"  Salida: {tout:,} tokens, {len(txt):,} caracteres de texto (el resto es razonamiento); fin: {m.get('stop_reason')}")
        if mot.startswith("cortado"):                 # c1.27: rescatar lo que llegó completo antes del corte
            r = rescata_json(txt)
            if isinstance(r, dict) and not (r.get("hacer") or []) and est.get("oblig"):
                r["hacer"] = []                       # sin acciones: se ponen abajo las TAREAS OBLIGATORIAS
                prueba = dict(r, hacer=[t for _, t in est["oblig"]])
            else:
                prueba = r
            if isinstance(r, dict) and not roto(prueba, {}):
                p, mot = r, ""
                p["recortado"] = True
                print("  Parte cortado por el límite de salida: rescatado lo que llegó completo")
        if not isinstance(p, dict):
            p = {"titular": "", "entradilla": "", "puntos": [], "hacer": [], "oportunidad": ""}
        p = traducir(p, est.get("dic_s") or [], est.get("dic_f") or [])
        if not mot:                                   # tareas obligatorias que la IA se haya saltado: van delante
            H = [str(h) for h in (p.get("hacer") or [])]
            falta = [f"[[{n}]] · {t}" for n, t in (est.get("oblig") or []) if not any(n in h for h in H)]
            if falta:
                p["hacer"] = falta + H
                p["anadidas"] = len(falta)
            ordena_puntos(p, est.get("orden") or {})
            cd = cifras_dudosas(p, est.get("nums") or [])      # c1.21: porcentajes que no salen en los datos
            if cd:
                p["cifras"] = cd
        if mot:
            p.update({"roto": True, "motivo": mot, "bruto": txt[:1500], "bruto_fin": txt[-600:], "car_texto": len(txt)})
            est["roto"] = True    # c1.4: un parte roto no cuenta para la regla de 8 h (se puede mandar el siguiente)
            est["ult_normal"] = est.get("ult_normal_prev") or 0
    citados = set(re.findall(r"\[\[(.+?)\]\]", json.dumps(p, ensure_ascii=False)))
    if est.get("auto") and not C.get("inicio"):
        C["inicio"] = est["fecha"]                  # N.º 1 = primer parte automático (no las pruebas forzadas)
    anio, num = numeracion(C, est["fecha"])
    if num is not None:                             # c1.2: N.º por parte (AM y PM llevan cada uno el suyo); si se rehace, conserva el suyo
        igual = next((x for x in C["partes"] if x.get("fecha") == est["fecha"] and x.get("modelo") == modelo
                      and x.get("edicion", "") == est.get("edicion", "") and x.get("numero")), None)
        if igual:
            num = igual["numero"]
        else:
            C["n"] = max([C.get("n") or 0] + [x.get("numero") or 0 for x in C["partes"]]) + 1
            num = C["n"]
    pub_t = int(time.time()) if est.get("al_llegar") else est["publicar_t"]
    citados_h = set(re.findall(r"\[\[(.+?)\]\]", " ".join(map(str, p.get("hacer") or []))))
    p["foto"] = {n: v for n, v in (est.get("foto") or {}).items() if n in citados_h}   # para el seguimiento del próximo parte
    p["edicion"] = est.get("edicion", "")
    p.update({"fecha": est["fecha"], "publicar_t": pub_t, "modelo": modelo, "id_modelo": MODELOS[modelo],
              "anio": anio, "numero": num,
              "tick": inf["tick"], "al_dia": inf["al_dia"], "ctrl": inf["ctrl"],
              "tokens_in": tin, "tokens_out": tout, "coste": coste(modelo, tin, tout),
              "dudosos": sorted(c for c in citados if c not in nombres), "t": int(time.time())})
    suma_gasto(C, p)
    g = None if p.get("roto") or p.get("perdido") else gasto_mes(C, est["fecha"])
    if g:
        p["gasto_mes"] = g
    C["partes"] = [x for x in C["partes"] if not (x.get("fecha") == est["fecha"] and x.get("modelo") == modelo
                                                  and x.get("edicion", "") == p["edicion"])] + [p]
    lim = (datetime.now(MAD) - timedelta(days=GUARDA_DIAS)).strftime("%Y-%m-%d")
    C["partes"] = [x for x in C["partes"] if x.get("fecha", "") >= lim]
    C.update({"ver": VER, "modelo": cfg.get("modelo"), "t": int(time.time())})
    escribe("cronica_ia.json", C)
    discord_parte(p, cfg)
    print(f"  parte de {modelo}: {tin} tokens de entrada, {tout} de salida, {p['coste']} $"
          + (f", nombres dudosos: {p['dudosos']}" if p["dudosos"] else "")
          + (f", cifras sin confirmar: {p['cifras']}" if p.get("cifras") else "")
          + (f" · ROTO: {p['motivo']}" if p.get("roto") else "") + (" · PERDIDO" if p.get("perdido") else ""))


def suma_gasto(C, p):
    """c1.31: apunta el coste del parte recién llegado en C["meses"], que no se borra a los 30 días ni al rehacer un parte.
    Se llama antes de meter p en C["partes"]."""
    M, mes = C.setdefault("meses", {}), p["fecha"][:7]
    if mes not in M:
        ini = GASTO_INICIAL.get(mes, {})
        M[mes] = {"partes": ini.get("partes", 0), "coste": ini.get("coste", 0), "modelos": list(ini.get("modelos", []))}
        previos = [x for x in C["partes"] if x.get("fecha", "")[:7] == mes and (x.get("t") or 0) > ini.get("t", 0)]
    else:
        previos = []
    for x in previos + [p]:
        M[mes]["partes"] += 1
        M[mes]["coste"] = round(M[mes]["coste"] + (x.get("coste") or 0), 4)
        if x["modelo"] not in M[mes]["modelos"]:
            M[mes]["modelos"].append(x["modelo"])


def gasto_mes(C, fecha):
    """c1.31: el gasto que se enseña al final del parte. El último día del mes, el de ese mes; si ese día no hubo ningún
    parte bueno, el primero del mes siguiente lleva el del mes anterior. El resto de los días, None."""
    d, M = datetime.strptime(fecha, "%Y-%m-%d"), C.get("meses") or {}
    mes = fecha[:7]
    if (d + timedelta(days=1)).month == d.month:
        mes = (d.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        if (M.get(mes) or {}).get("puesto"):
            return None
    if mes not in M:
        return None
    M[mes]["puesto"] = True
    g = {"mes": mes, **{k: M[mes][k] for k in ("partes", "coste", "modelos")}}
    R = [x for x in (lee("raxxla_red_estado.json", {}) or {}).get("ultimas") or []
         if str(x.get("fecha", "")).startswith(mes) and x.get("coste")]
    if R:
        g["sonda"] = {"n": len(R), "coste": round(sum(x["coste"] for x in R), 4),
                      "modelos": sorted({x.get("modelo", "?") for x in R})}
    return g


def cabecera(ed, nota, fl):
    """Lo que va delante de los datos: la orden del SITREP ESPECIAL o lo que ha provocado el FLASH (c1.3)."""
    if ed == "ESP" and nota:
        return f"ORDEN DEL ALMIRANTE (lo que pide en este parte): {nota}\n\n"
    if ed == "FLASH":
        return "SITUACIÓN FLASH (lo que ha provocado este parte extraordinario):\n" + "\n".join(
            f"- {n}: {x.get('tit')} · {x.get('txt')} · activo desde las {datetime.fromtimestamp(x.get('desde') or 0, MAD):%H:%M}"
            for n, x in fl or []) + "\n\n"
    return ""


def main():
    modo = (sys.argv[1] if len(sys.argv) > 1 else "auto").lower()
    cfg = lee("cronica_config.json", {})
    F, H, A = lee("faccion.json", {}), lee("historial.json", {}), lee("anarquicos.json", {})
    texto, info = preparar(F, H, A, int(cfg.get("tope_tokens", 99000)))
    ahora = datetime.now(MAD)
    print(f"Datos: {info['car']:,} caracteres ≈ {info['tokens_aprox']:,} tokens; {info['al_dia']}/{info['ctrl']} sistemas al día")
    if modo == "local":
        with open(ruta("cronica_datos_prueba.txt"), "w", encoding="utf-8") as f:
            f.write(texto)
        return
    modelos = [m for m in (cfg.get("prueba") or []) if m in MODELOS] or [cfg.get("modelo", "sonnet")]
    if modo == "contar":
        med = {"t": int(time.time()), "caracteres": info["car"], "aprox": info["tokens_aprox"], "modelos": {}}
        for m in modelos:
            p = params(m, texto, cfg)
            p.pop("max_tokens", None)
            p.pop("output_config", None)
            n = json.loads(api("POST", "/messages/count_tokens", p)).get("input_tokens")
            a, b, c, d = PRECIO[m]
            med["modelos"][m] = {"tokens": n, "coste_entrada": round(n / 1e6 * (c if m == "haiku" and n > 100000 else a), 4)}
            print(f"  {m}: {n:,} tokens de entrada exactos ≈ {med['modelos'][m]['coste_entrada']} $ (con Batch)")
        escribe("cronica_medida.json", med)
        return
    est = lee("cronica_estado.json", {}) or {}
    hoy = ahora.strftime("%Y-%m-%d")
    nombres = set((F.get("sistemas") or {})) | set(F.get("vecinos") or {}) | set(F.get("expansion") or {}) \
        | set(F.get("zona") or {}) | set((A or {}).get("anarquicos") or {})

    def recoger(est):
        b = json.loads(api("GET", f"/messages/batches/{est['batch']}"))
        print(f"Lote {est['batch']}: {b.get('processing_status')}")
        if b.get("processing_status") != "ended" or not b.get("results_url"):
            return False
        for linea in api("GET", "", url=b["results_url"]).splitlines():
            if linea.strip():
                r = json.loads(linea)
                guardar_parte(r["result"], r["custom_id"], est, cfg, nombres, info)
        est["recogido"] = int(time.time())
        escribe("cronica_estado.json", est)
        return True

    def reintenta(est):
        """c1.29: si algún parte llegó roto o perdido, se pide otra vez, una sola y sin el formato obligatorio (por si el fallo
        es ese). Mismo día y edición: sustituye al roto y conserva su número. Devuelve el estado nuevo, o None si no hace falta."""
        malos = [p["modelo"] for p in (lee("cronica_ia.json", {}) or {}).get("partes") or []
                 if p.get("fecha") == est["fecha"] and p.get("edicion", "") == est.get("edicion", "")
                 and p.get("modelo") in (est.get("modelos") or []) and (p.get("roto") or p.get("perdido"))]
        if not malos or est.get("reintento"):
            return None
        ed, esp_ = est.get("edicion", ""), est.get("especial") or {}
        txt = cabecera(ed, esp_.get("nota"), est.get("flash")) + texto
        try:
            b = json.loads(api("POST", "/messages/batches", {"requests": [
                {"custom_id": m, "params": params(m, txt, cfg, info.get("critico", True), ed, esquema=False)} for m in malos]}))
        except (SystemExit, Exception) as e:
            print("No se pudo reintentar:", e)
            return None
        n = {k: v for k, v in est.items() if k not in ("recogido", "roto")}
        n.update({"batch": b["id"], "enviado": int(time.time()), "modelos": malos, "reintento": True,
                  "info": {k: info[k] for k in ("tick", "al_dia", "ctrl")}, "tokens_aprox": info["tokens_aprox"]})
        n.update({k: info.get(k) or v for k, v in (("dic_s", []), ("dic_f", []), ("oblig", []), ("foto", {}), ("nums", []), ("orden", {}))})
        if ed != "FLASH" and not (ed == "ESP" and not esp_.get("cuenta")):
            n["ult_normal"] = n["enviado"]
        escribe("cronica_estado.json", n)
        print(f"Parte roto o perdido: se pide otra vez ({b['id']})")
        return n

    def espera(est):
        """c1.1: espera aquí mismo (hasta ~30 min por lote) para publicar en cuanto llegue."""
        while est:
            for _ in range(int(cfg.get("espera_min", 30)) if not est.get("reintento") else 10):
                time.sleep(60)
                try:
                    if recoger(est):
                        break
                except (SystemExit, Exception) as e:     # c1.28: un fallo suelto de la API o de la red: se vuelve a mirar
                    print("Aviso, se reintenta en 1 min:", e)
            else:
                return                                   # no ha llegado: lo recoge el siguiente arranque
            est = reintenta(est)

    # recoger un lote pendiente
    if est.get("batch") and not est.get("recogido"):
        try:
            if recoger(est):
                espera(reintenta(est))
        except (SystemExit, Exception) as e:
            if time.time() - est.get("enviado", 0) < 26 * 3600:   # los lotes caducan a las 24 h
                raise
            print("Lote perdido:", e)                    # c1.28: no se queda esperando para siempre
            for m in est.get("modelos") or modelos:
                guardar_parte({"type": "caducado"}, m, est, cfg, nombres, info)
            est["recogido"] = int(time.time())
            escribe("cronica_estado.json", est)
        return
    info["ult_tick"], info["ult_t"] = est.get("tick_parte") or 0, est.get("enviado") or 0
    info["ult_normal"], info["ult_flash"] = est.get("ult_normal") or est.get("enviado") or 0, est.get("ult_flash")
    info["oblig_prev"] = est.get("oblig") or []
    esp = modo == "especial"                        # c1.5: SITREP ESPECIAL, pedido a mano desde el Almirantazgo
    if esp:
        modo = "forzar"
        info["edicion"] = "ESP"
    cuenta = os.environ.get("CRONICA_CUENTA", "no").lower().startswith("s")   # sí = cuenta como parte normal (ocupa el sitio del siguiente)
    nota = re.sub(r"\s+", " ", os.environ.get("CRONICA_NOTA", "")).strip()[:300]
    if est.get("fecha") == hoy and modo != "forzar" and cfg.get("envio", "F").upper() != "T":
        print("El parte de hoy ya se envió")
        return
    si, motivo = toca_enviar(cfg, info, ahora)
    print(("Enviar: " if si else "Aún no: ") + motivo)
    if not si and modo != "forzar":
        return
    al_llegar = modo == "forzar" or not re.match(r"^\d\d:\d\d$", str(cfg.get("publicar", "")))
    pub = ahora if al_llegar else hora_hoy(ahora, cfg["publicar"])
    ed = "ESP" if esp else info.get("edicion") or ("AM" if ahora.hour < 14 else "PM")
    libre = ed == "FLASH" or (ed == "ESP" and not cuenta)   # no cuenta para la regla de 8 h ni para el tick
    entrada = cabecera(ed, nota, info.get("flash")) + texto
    cuerpo = {"requests": [{"custom_id": m, "params": params(m, entrada, cfg, info.get("critico", True), ed)} for m in modelos]}
    b = json.loads(api("POST", "/messages/batches", cuerpo))
    est = {"fecha": hoy, "batch": b["id"], "enviado": int(time.time()), "modelos": modelos,
           "publicar_t": int(time.time()) if al_llegar or ahora >= pub else int(pub.timestamp()),
           "al_llegar": al_llegar, "auto": modo != "forzar",
           "info": {k: info[k] for k in ("tick", "al_dia", "ctrl")},
           "dic_s": info["dic_s"], "dic_f": info["dic_f"], "oblig": info.get("oblig") or [],
           "edicion": ed, "tick_parte": info.get("ult_tick") or 0 if libre else info["tick"],
           "foto": info.get("foto") or {},
           "nums": info.get("nums") or [],
           "orden": info.get("orden") or {},
           "ult_normal": info.get("ult_normal") or 0 if libre else int(time.time()),
           "flash": info.get("flash") if ed == "FLASH" else None,
           "especial": {"cuenta": cuenta, "nota": nota} if ed == "ESP" else None,
           "ult_normal_prev": info.get("ult_normal") or 0,
           "ult_flash": hoy if ed == "FLASH" else info.get("ult_flash"),
           "tokens_aprox": info["tokens_aprox"], "motivo": motivo}
    escribe("cronica_estado.json", est)
    print(f"Lote enviado: {b['id']} ({', '.join(modelos)})")
    espera(est)


if __name__ == "__main__":
    main()
