#!/usr/bin/env python3
"""radar.txt: resumen pequeño para el radar de la pantalla (ESP32, repo radar-cdsn, v3.9 o posterior).

Junta lo que pinta el radar: los sistemas de faccion.json con las alertas YA calculadas de alertas.json (las mismas
que la web), los sistemas por visitar, los cambios desde el último tick, el titular del SITREP y la señal de la sonda.
Se ejecuta después de tools/alertas.py, en la misma Action.

    python3 tools/radar.py          -> escribe radar.txt

Formato: ASCII, una línea por dato y campos separados por tabulador. La primera letra dice qué es:
    V  versión, hora de faccion.json, tick global, próximo tick
    N  titular del último SITREP: hora, edición, texto
    X  última transmisión de la sonda: hora, frase (solo si está encendida en ajustes.json)
    O  horas de pantalla en negro (radar_config.json): desde, hasta, en minutos del día; -1 = nunca
    K  conflictos conocidos: sistema, desde cuándo (memoria de este script; el radar no la usa)
    G  conflicto nuevo desde el tick: sistema, texto
    C  cambio de influencia desde el tick: sistema, influencia, diferencia (de más a menos importante)
    P  por visitar: sistema, días sin datos, 1 = bastión
    S  sistema (campos en linea_sistema)
    F  fin: número de sistemas. Si falta, el archivo está cortado y el radar no lo usa.
"""
import os, re, sys, time, unicodedata
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alertas as A

VER = "1"
NOW = time.time()
CAMBIO_MIN = 0.5      # puntos de influencia para salir en la página de cambios
MAX_CAMBIOS = 24
MAX_LINEA = 1000      # el radar lee las líneas en una memoria de 1100 letras
TONO = {"no": 0, "av": 1, "di": 2, "fa": 3, "gr": 4, "pu": 5}       # Tono de radar/datos.h
CORTO = {"CONFLICTO SIN CONFIRMAR": "SIN CONFIRMAR", "DISPUTADO": "EMPATE - COLABORA!"}
CAMBIA = str.maketrans({"·": "-", "—": "-", "–": "-", "−": "-", "≥": ">=", "→": ">", "«": '"', "»": '"', "“": '"', "”": '"',
                        "’": "'", "…": "...", "◆": "*", "◇": "*"})


def asc(s, n=0):
    """Sin tildes ni símbolos: las letras de la pantalla son ASCII. n = máximo de letras."""
    s = unicodedata.normalize("NFD", str(s or "").replace("[[", "").replace("]]", "").translate(CAMBIA))
    s = " ".join("".join(c for c in s if 32 <= ord(c) < 127 or c in "\t\n\r").split())
    return s[:n].rstrip() if n else s


def corto(n):
    """«Hyades Sector SU-N b7-5» -> «Hyades SU-N b7-5», como en el radar."""
    return asc(n.replace(" Sector ", " ", 1), 33)


def num(v, dec=1):
    return "" if v is None else f"{v:.{dec}f}"


def ent(v):
    return str(int(v)) if v else "0"


def es_alerta(x):
    """Las expansiones leves no son avisos en el radar: son demasiadas y ya se cuentan juntas."""
    return bool(x.get("niv")) and not (x["niv"] == 1 and x["tit"].startswith("EXPANSI"))


def orden(x):
    """Lo más grave primero."""
    return (not x["alarma"], -x["niv"], {"gr": 0, "di": 1, "pu": 2, "av": 3, "fa": 4}.get(x["tono"], 5), x.get("grupo") or 99)


def linea_sistema(n, s, x, puesto, hoy):
    conf = next(iter(s.get("conflictos") or []), None)
    act, pen, rec = s.get("activos") or [], s.get("pendientes") or [], s.get("recuperando") or []
    aviso = es_alerta(x)
    fl = ("c" if s.get("ctrl") else "") + ("e" if "Expansion" in pen else "")
    marca = en_juego = juego = ""
    if conf:
        fl += {"active": "a", "pending": "p"}.get(conf.get("estado"), "")
        g, p, dia = conf.get("ganados") or 0, conf.get("perdidos") or 0, 0
        if conf.get("estado") == "active":
            k = A.conflicto(conf)
            dia, juego = k.get("dia") or 0, k.get("juego") or ""
        marca, en_juego = f"{g},{p},{dia}", conf.get("en_juego") or ""
    if aviso:
        fl += ("t" if x["parp"] else "") + ("A" if x["alarma"] else "")
    traf = s.get("trafico") or {}
    dias = [str(traf.get((hoy - timedelta(days=k)).strftime("%Y-%m-%d")) or 0) for k in range(9)]
    facs = sorted(s.get("todas") or [], key=lambda f: -(f.get("inf") or 0))[:7]
    pos = s.get("pos") or [0, 0, 0]
    hist = [f"{int(t)}:{round(v * 100)}" for t, v in (s.get("hinf") or [])[-10:]]
    campos = [
        "S", corto(s.get("sys") or n), num(pos[0]), num(pos[2]), num(s["inf"], 2), num(s.get("prev"), 2), fl, ent(s.get("t")),
        ent(s.get("tick_ult")), ent(s.get("tick_prox")),
        "-1" if s.get("tick_marg") is None else ent(s["tick_marg"]), "-1" if s.get("tick_disp") is None else ent(s["tick_disp"]),
        ",".join(dias),
        str(x["niv"]) if aviso else "0", str(TONO.get(x["tono"], 1)) if aviso else "0",
        {"✉": "2", "⚔": "1"}.get(x["ico"], "0") if aviso else "0", str(puesto),
        asc(CORTO.get(x["tit"], x["tit"]), 23) if aviso else "", asc(x["txt"], 130) if aviso else "",
        marca, asc(juego, 90), asc(en_juego, 27),
        asc("|".join(",".join(A_ESTADO.get(e, e) for e in v) for v in (act, pen, rec)), 110),
        ";".join(f"{asc(f.get('n'), 23).replace(';', ' ').replace(':', ' ')}:{num(f.get('inf') or 0)}" for f in facs),
        ";".join(hist),
    ]
    li = "\t".join(campos)
    if len(li) > MAX_LINEA:                 # no debería pasar: se quita el histórico, que es lo menos importante
        li = "\t".join(campos[:-1] + [""])
    return li[:MAX_LINEA]


A_ESTADO = {
    "Expansion": "Expansion", "Retreat": "Retirada", "War": "Guerra", "CivilWar": "Guerra civil", "Election": "Elecciones",
    "Boom": "Auge", "Bust": "Crisis", "CivilUnrest": "Disturbios", "CivilLiberty": "Libertad civil", "Famine": "Hambruna",
    "Outbreak": "Epidemia", "Lockdown": "Cierre", "PirateAttack": "Ataque pirata", "InfrastructureFailure": "Fallo infraestr.",
    "NaturalDisaster": "Desastre", "PublicHoliday": "Festivo", "Investment": "Inversion", "Drought": "Sequia", "Blight": "Plaga",
    "TerroristAttack": "Atentado"}


def cambios(S, tick):
    """Lo que ha cambiado la influencia en los sistemas visitados después del último tick."""
    out = []
    for n, s in S:
        if not tick or (s.get("t") or 0) <= tick:
            continue
        antes = [v for t, v in s.get("hinf") or [] if t <= tick]
        if antes and abs(s["inf"] - antes[-1]) >= CAMBIO_MIN:
            out.append((n, s["inf"], s["inf"] - antes[-1]))
    return sorted(out, key=lambda c: -abs(c[2]))[:MAX_CAMBIOS]


def conocidos():
    """Conflictos que ya estaban en el radar.txt anterior: {sistema: desde}. None si no hay archivo."""
    try:
        with open(A.ruta("radar.txt"), encoding="ascii") as f:
            return {p[1]: int(p[2]) for p in (li.rstrip("\n").split("\t") for li in f) if p[0] == "K" and len(p) > 2}
    except (OSError, ValueError):
        return None


def sitrep():
    P = [p for p in (A.lee("cronica_ia.json", {}) or {}).get("partes") or [] if p.get("titular") and (p.get("t") or 0) <= NOW]
    return max(P, key=lambda p: p.get("t") or 0, default=None)


def sonda():
    if (A.lee("ajustes.json", {}) or {}).get("parte_sonda") is False:
        return None
    P = [p for p in (A.lee("raxxla_parte.json", {}) or {}).get("partes") or [] if p.get("t")]
    return max(P, key=lambda p: p["t"], default=None)


def noche():
    """Minutos del día en que se apaga y se enciende la pantalla. (-1, -1) = nunca. None = manda lo que traiga el radar."""
    v = (A.lee("radar_config.json", {}) or {}).get("noche")
    if v is None:
        return None
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", str(v))
    if not m:
        return (-1, -1) if not str(v).strip() else None
    h1, m1, h2, m2 = map(int, m.groups())
    return (h1 * 60 + m1, h2 * 60 + m2) if h1 < 24 and h2 < 24 and m1 < 60 and m2 < 60 else None


def genera(F, AL):
    """Las líneas de radar.txt."""
    S = [(n, s) for n, s in (F.get("sistemas") or {}).items() if not s.get("fuera") and s.get("inf") is not None]
    X = AL.get("sistemas") or {}
    nada = {"niv": 0, "tit": "", "txt": "", "tono": "no", "ico": "", "parp": False, "alarma": False}
    tick = int(F.get("tick_global") or 0)
    L = ["\t".join(["V", VER, ent(F.get("t")), str(tick), ent(F.get("tick_prox"))])]
    p = sitrep()
    if p:
        L.append("\t".join(["N", ent(p["t"]), asc(p.get("edicion"), 8), asc(p["titular"], 230)]))
    p = sonda()
    if p:
        L.append("\t".join(["X", ent(p["t"]), asc(p.get("frase"), 200)]))
    o = noche()
    if o:
        L.append(f"O\t{o[0]}\t{o[1]}")
    viejos = conocidos()
    for n, s in S:
        c = next((c for c in s.get("conflictos") or [] if c.get("estado") in ("active", "pending")), None)
        if not c:
            continue
        nom = corto(n)
        desde = 0 if viejos is None else viejos.get(nom, int(NOW))     # la primera vez no se da ninguno por nuevo
        L.append(f"K\t{nom}\t{desde}")
        if tick and desde > tick:
            t = A.TIPO.get((c.get("tipo") or "").lower(), "Conflicto")
            L.append("\t".join(["G", nom, asc(f"{t} contra {c.get('contra')}", 60)]))
    L += ["\t".join(["C", corto(n), num(i), f"{d:+.1f}"]) for n, i, d in cambios(S, tick)]
    vivos = dict(S)
    for v in F.get("por_visitar") or []:
        if v[0] in vivos and v[2] is not None:
            L.append("\t".join(["P", corto(v[0]), str(int(v[2] // 24)), "1" if v[1] else "0"]))
    puesto = {n: k for k, n in enumerate(sorted((n for n, _ in S if n in X and es_alerta(X[n])), key=lambda n: orden(X[n])))}
    hoy = datetime.now(timezone.utc)
    # los que tienen aviso y los controlados, delante: si algún día no cupieran todos, se quedan fuera los otros
    S.sort(key=lambda t: (puesto.get(t[0], 999), not t[1].get("ctrl")))
    L += [linea_sistema(n, s, {**nada, **X.get(n, {})}, puesto.get(n, 999), hoy) for n, s in S]
    L.append(f"F\t{len(S)}")
    return L


def main():
    F, AL = A.lee("faccion.json", {}) or {}, A.lee("alertas.json", {}) or {}
    if not F.get("sistemas") or not AL.get("sistemas"):
        sys.exit("radar.txt: faltan datos, se queda el anterior")
    L = genera(F, AL)
    with open(A.ruta("radar.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    print(f"radar.txt: {sum(li[0] == 'S' for li in L)} sistemas, {sum(map(len, L)) / 1024:.0f} KB, línea más larga {max(map(len, L))}")


if __name__ == "__main__":
    main()
