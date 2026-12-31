#!/usr/bin/env python3
# evolucion.py v1.0 - Histórico común de CDSN (pestaña Evolución de la web): un apunte por día (UTC) en evolucion.json con
# n = sistemas con presencia, c = controlados y a = alertas (graves + avisos, sin las expansiones leves que van juntas).
# Lo lanza .github/workflows/alertas.yml después de alertas.py. Cada pasada pone al día el apunte de hoy: queda el último.
#   python3 tools/evolucion.py     -> escribe evolucion.json solo si cambia algo
# Los días del 25/11/2026 al 31/12/2026 se sacaron del historial de git (con la misma cuenta de alertas en todos).
import json, os, sys, time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lee(n):
    with open(os.path.join(RAIZ, n), encoding="utf-8") as f:
        return json.load(f)


def apunte(fac, alr):
    """-> (día, {n, c, a}) del dato de faccion.json, o None si no trae sistemas. Mismos sistemas que cuenta la web."""
    S = [s for s in (fac.get("sistemas") or {}).values() if not s.get("fuera") and s.get("inf") is not None]
    if not S or not fac.get("t"):
        return None
    x = {"n": len(S), "c": sum(1 for s in S if s.get("ctrl"))}
    if alr.get("dato_t") == fac["t"]:          # solo alertas calculadas con estos mismos datos
        x["a"] = alr["graves"] + alr["avisos"]
    return time.strftime("%Y-%m-%d", time.gmtime(fac["t"])), x


def main():
    try:
        E = lee("evolucion.json")              # si está roto, falla aquí y no se pisa
    except FileNotFoundError:
        E = {}
    p = apunte(lee("faccion.json"), lee("alertas.json"))
    if not p:
        sys.exit("faccion.json no trae sistemas: no se apunta nada")
    dia, x = p
    D = E.setdefault("dias", {})
    nuevo = {**D.get(dia, {}), **x}
    if D.get(dia) == nuevo:
        print(f"evolucion.json: {dia} sin cambios")
        return
    D[dia] = nuevo
    # una línea por día, para que cada subida cambie solo una
    txt = '{"dias":{\n' + ",\n".join(f'"{k}":{json.dumps(D[k], separators=(",", ":"))}' for k in sorted(D)) + "\n}}\n"
    tmp = os.path.join(RAIZ, "evolucion.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(txt)
    os.replace(tmp, os.path.join(RAIZ, "evolucion.json"))
    print(f"evolucion.json: {dia} {nuevo} · {len(D)} días")


if __name__ == "__main__":
    main()
