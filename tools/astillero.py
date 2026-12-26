#!/usr/bin/env python3
# astillero.py n1.0 - Novedades del astillero (pestaña 🔔 Novedades del concesionario de la web): compara lo que vende
# cada estación de CDSN con lo que vendía la última vez que alguien abrió su astillero y apunta los cambios en astillero.json.
# Lo lanza .github/workflows/alertas.yml con cada faccion.json.
#   python3 tools/astillero.py     -> escribe astillero.json solo si alguna lista es más nueva
import json, os

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAC = "Caballeros de Sion"
DIAS = 60          # días de cambios que se guardan
# Naves que entran y salen de las listas casi a diario (seguramente porque aún son de acceso anticipado y no todos
# los pilotos las ven): cuentan como estreno la primera vez, pero no como entrada o salida.
VAIVEN = {"anacondamkii", "mediumsmuggler01"}


def lee(n):
    try:
        with open(os.path.join(RAIZ, n), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def listas(fac):
    """id de mercado -> la lista más nueva de cada estación terminada de CDSN (una estación puede salir con dos nombres)"""
    L = {}
    for s, x in (fac.get("sistemas") or {}).items():
        for n, e in (x.get("estaciones") or {}).items():
            if x.get("fuera") or e.get("f") != FAC or "Construction" in n + (e.get("tipo") or "") or not e.get("naves") or not e.get("naves_t"):
                continue
            k = str(e.get("mid") or f"{s}/{n}")
            if k not in L or L[k]["t"] < e["naves_t"]:
                L[k] = {"n": n, "sys": x.get("sys") or s, "t": e["naves_t"], "naves": sorted({a.lower() for a in e["naves"]})}
    return L


def compara(A, fac):
    """Pone A al día con las listas de fac. Devuelve cuántas listas nuevas había."""
    primera = not A.get("visto")
    V, C, E = A.setdefault("visto", {}), A.setdefault("cambios", []), A.setdefault("estrenos", {})
    nuevas = 0
    for k, x in sorted(listas(fac).items(), key=lambda p: p[1]["t"]):
        v = V.get(k)
        if v and x["t"] <= v["t"]:
            continue
        nuevas += 1
        for a in x["naves"]:
            if a not in E:                      # la primera pasada solo apunta lo que ya había
                E[a] = None if primera else {"t": x["t"], "n": x["n"], "sys": x["sys"]}
        if v:
            mas = [a for a in x["naves"] if a not in v["naves"] and a not in VAIVEN]
            menos = [a for a in v["naves"] if a not in x["naves"] and a not in VAIVEN]
            if mas or menos:
                C.append({"t": x["t"], "n": x["n"], "sys": x["sys"], "mas": mas, "menos": menos, "tot": len(x["naves"])})
        V[k] = x
    if C:
        C.sort(key=lambda c: -c["t"])
        A["cambios"] = [c for c in C if c["t"] > C[0]["t"] - DIAS * 86400]
    return nuevas


def main():
    A = lee("astillero.json")          # si está roto, falla: mejor eso que empezar de cero
    n = compara(A, lee("faccion.json"))
    if n:
        with open(os.path.join(RAIZ, "astillero.json"), "w", encoding="utf-8") as f:
            json.dump({"ver": "n1.0", **{k: A[k] for k in ("estrenos", "cambios", "visto")}}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"astillero.json: {n} listas nuevas · {len(A.get('cambios', []))} cambios guardados")


if __name__ == "__main__":
    main()
