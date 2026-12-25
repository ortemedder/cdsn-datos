#!/usr/bin/env python3
# codice.py k1.0 - Archivo del 🌿 Cuaderno de campo de la web: guarda en codice.json los hallazgos del códice
# (vida, geología, mundos y estrellas) vistos cerca de nuestros sistemas. El escucha solo deja en faccion.json
# los 30 últimos, así que aquí se van sumando. Lo lanza .github/workflows/alertas.yml con cada faccion.json.
#   python3 tools/codice.py     -> escribe codice.json solo si hay algo nuevo
import json, os

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOPE = 2000   # hallazgos que se guardan (los más nuevos); unos 170 bytes cada uno
CAMPOS = ("sys", "n", "cat", "sub", "cuerpo", "junto", "ly", "t")


def lee(n):
    try:
        with open(os.path.join(RAIZ, n), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def clave(x):
    return (x.get("sys"), x.get("cuerpo"), x.get("n"))


def junta(viejos, nuevos):
    """Suma los nuevos sin repetir (mismo sistema, cuerpo y hallazgo): se queda la primera vez que se vio."""
    K = {clave(x): x for x in viejos}
    n = 0
    for x in nuevos:
        if x.get("sys") and x.get("n") and x.get("t") and clave(x) not in K:
            K[clave(x)] = {k: x[k] for k in CAMPOS if x.get(k) is not None}
            n += 1
    return sorted(K.values(), key=lambda x: -x["t"])[:TOPE], n


def main():
    viejo = lee("codice.json").get("hallazgos") or []   # si codice.json está roto, falla: mejor eso que empezar de cero
    L, n = junta(viejo, lee("faccion.json").get("codice") or [])
    if n:
        with open(os.path.join(RAIZ, "codice.json"), "w", encoding="utf-8") as f:
            json.dump({"ver": "k1.0", "hallazgos": L}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"codice.json: {n} hallazgos nuevos · {len(L)} guardados")


if __name__ == "__main__":
    main()
