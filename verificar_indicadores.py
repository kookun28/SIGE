"""Pruebas de indicadores.py.

Cada indicador se recalcula de forma independiente (con ciclos de Python sobre las tablas del sistema, sin
pandas) y se compara con el resultado del módulo; además se contrastan con el cierre mensual, se prueban
los filtros y se comprueba que una operación en vivo cambia los indicadores como corresponde.

Uso:  python verificar_indicadores.py        (restaura los datos al terminar)
"""
import shutil
import sys
from datetime import date, datetime, timedelta

import almacenamiento as alm
import config as cfg
import indicadores as ind
from config import a_minutos
from sistema import Sistema

resultados = []


def comprobar(nombre, condicion, detalle=""):
    resultados.append((nombre, bool(condicion)))
    print(("  OK   " if condicion else "  FALLA"), nombre, detalle)


def cerca(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


def panel(s, desde=None, hasta=None, **kw):
    f = ind.Filtro(desde or date(2026, 9, 1), hasta or s.ahora().date(), **kw)
    return ind.Panel(s.t, s.ahora(), f)


def kpis(p):
    return {k.clave: k for k in p.indicadores()}


# ---------------------------------------------------------------- cálculo independiente (sin pandas)
def independiente(s, desde, hasta, origenes=("ficticio", "en vivo"), espacios=None):
    ahora = s.ahora()
    hoy, hasta = ahora.date(), min(hasta, ahora.date())
    ok_esp = lambda e: espacios is None or e in espacios
    R = [r for r in s.t["reservas"] if desde.isoformat() <= r["fecha"] <= hasta.isoformat()
         and r["origen"] in origenes and ok_esp(r["id_estacionamiento"])]
    ids = {r["id_reserva"] for r in R}
    ofrecidas = 0.0
    for v in s.t["disponibilidad"]:
        if (v["tipo"] == "disponible" and desde.isoformat() <= v["fecha"] <= hasta.isoformat()
                and v["origen"] in origenes and ok_esp(v["id_estacionamiento"])):
            fin = a_minutos(v["hora_fin"])
            if v["fecha"] == hoy.isoformat():
                fin = min(fin, ahora.hour * 60 + ahora.minute)
            ofrecidas += max(0, fin - a_minutos(v["hora_inicio"])) / 60
    computables = sum(r["horas_computables"] for r in R)
    pagos = sum(x["monto"] for x in s.t["transacciones"] if x["id_reserva"] in ids and x["tipo"] in ("pago_reserva", "pago_extension"))
    devol = sum(x["monto"] for x in s.t["transacciones"] if x["id_reserva"] in ids and x["tipo"] == "devolucion")
    fins = [(cfg.a_datetime(r["salida"]) - cfg.a_datetime(r["entrada"])).total_seconds() / 3600
            for r in R if r["estado"] == "finalizada"]
    ev = [e for e in s.t["eventos_reserva"] if e["id_reserva"] in ids]
    confirmadas = sum(e["tipo"] == "asignacion" for e in ev)
    canceladas = sum(e["tipo"] == "cancelacion" for e in ev)
    afectadas = len({e["id_reserva"] for e in ev if e["tipo"] in ind.EVENTOS_CONTINGENCIA})
    solicitudes = sum(e["tipo"] == "solicitud" for e in ev)
    rech_asignar = sum(e["tipo"] == "rechazo" for e in ev)
    rech_solicitar = 0
    for e in s.t["eventos_reserva"]:
        if e["tipo"] == "rechazo" and e["id_reserva"] is None and e["origen"] in origenes:
            f = ind._fecha_de_detalle(e["detalle"])
            if f and desde.isoformat() <= f <= hasta.isoformat():
                rech_solicitar += 1
    return {
        "utilizacion": computables / ofrecidas * 100 if ofrecidas else None,
        "ingresos": pagos - devol,
        "estadia": sum(fins) / len(fins) if fins else None,
        "cancelacion": canceladas / confirmadas * 100 if confirmadas else None,
        "contingencias": afectadas / confirmadas * 100 if confirmadas else None,
        "saturacion": (rech_solicitar + rech_asignar) / (solicitudes + rech_solicitar) * 100 if solicitudes + rech_solicitar else None,
        "_ofrecidas": ofrecidas, "_reservas": len(R)}


def main():
    respaldo = cfg.CARPETA_DATOS.parent / "datos_respaldo_pruebas"
    shutil.rmtree(respaldo, ignore_errors=True)
    shutil.copytree(cfg.CARPETA_DATOS, respaldo)
    try:
        ejecutar()
    finally:
        shutil.rmtree(cfg.CARPETA_DATOS)
        shutil.move(str(respaldo), str(cfg.CARPETA_DATOS))
    fallas = [n for n, ok in resultados if not ok]
    print(f"\n{len(resultados) - len(fallas)} de {len(resultados)} comprobaciones correctas")
    sys.exit(1 if fallas else 0)


def ejecutar():
    s = Sistema()
    hoy = s.ahora().date()
    print(f"Reloj del sistema: {s.ahora():%Y-%m-%d %H:%M}\n")

    print("1. Cada KPI contra un cálculo independiente (todo el período)")
    p = panel(s)
    k, ref = kpis(p), independiente(s, date(2026, 9, 1), hoy)
    for clave in ind.DEFINICIONES:
        comprobar(f"{clave}", (k[clave].valor is None and ref[clave] is None) or cerca(k[clave].valor, ref[clave], 1e-6),
                  f"({k[clave].texto()})")

    print("\n2. Contra el cierre mensual (septiembre y octubre cerrados)")
    for mes, d0, d1 in (("2026-09", date(2026, 9, 1), date(2026, 9, 30)), ("2026-10", date(2026, 10, 1), date(2026, 10, 31))):
        pm = panel(s, d0, d1)
        rp = [x for x in s.t["reparto_mensual"] if x["mes"] == mes]
        bolsa = sum(x["monto"] for x in rp)
        horas = sum(x["horas_computables"] for x in rp if x["beneficiario"] == "propietario")
        km = kpis(pm)
        comprobar(f"{mes}: ingreso del indicador = bolsa repartida", km["ingresos"].valor == bolsa, f"(${bolsa:,})")
        comprobar(f"{mes}: horas computables = horas del reparto", cerca(km["utilizacion"].numerador, horas, 0.01), f"({horas:.1f} h)")
        rep = pm.reparto_por_beneficiario()
        comprobar(f"{mes}: serie de reparto suma la bolsa", int(rep["Monto ($)"].sum()) == bolsa)

    print("\n3. Oferta: tabla de ventanas = historial de disponibilidad")
    ayer = hoy - timedelta(days=1)
    pa = panel(s, hasta=ayer)
    neta = sum(e["horas_oferta"] for e in s.t["eventos_disponibilidad"] if e["fecha"] <= ayer.isoformat())
    comprobar("horas ofrecidas (ventanas) = Σ horas_oferta (eventos)", cerca(pa.horas_ofrecidas(), neta, 0.01),
              f"({pa.horas_ofrecidas():.1f} h)")
    comprobar("día actual: la oferta cuenta solo hasta la hora actual",
              cerca(panel(s).horas_ofrecidas() - pa.horas_ofrecidas(), 12 * 1.5, 1e-9),
              "(12 espacios × 1,5 h desde las 08:00 hasta las 09:30)")

    print("\n4. Filtros")
    mitad = date(2026, 10, 15)
    a, b = kpis(panel(s, hasta=mitad)), kpis(panel(s, desde=mitad + timedelta(days=1)))
    comprobar("ingreso por tramos suma el total", a["ingresos"].valor + b["ingresos"].valor == k["ingresos"].valor)
    comprobar("horas computables por tramos suman el total",
              cerca(a["utilizacion"].numerador + b["utilizacion"].numerador, k["utilizacion"].numerador, 1e-6))
    esp = [e["id_estacionamiento"] for e in s.t["estacionamientos"]]
    suma_esp = sum(kpis(panel(s, espacios=(e,)))["utilizacion"].numerador for e in esp)
    comprobar("horas computables por espacio suman el total", cerca(suma_esp, k["utilizacion"].numerador, 1e-6))
    ref_esp = independiente(s, date(2026, 9, 1), hoy, espacios={"E03", "E15"})
    ke = kpis(panel(s, espacios=("E03", "E15")))
    comprobar("filtro de espacios coincide con el cálculo independiente",
              cerca(ke["utilizacion"].valor, ref_esp["utilizacion"]) and ke["ingresos"].valor == ref_esp["ingresos"]
              and cerca(ke["cancelacion"].valor, ref_esp["cancelacion"]))
    kv = kpis(panel(s, origenes=("en vivo",)))
    comprobar("origen «en vivo» sin datos devuelve valores vacíos, no errores",
              kv["utilizacion"].valor is None and kv["ingresos"].valor == 0 and kv["estadia"].valor is None)
    comprobar("el período vacío tampoco falla", kpis(panel(s, date(2025, 1, 1), date(2025, 1, 31)))["saturacion"].valor is None)

    print("\n5. Series de los gráficos")
    for agrupar in ("dia", "semana"):
        comprobar(f"ingresos por {agrupar} suman el KPI", int(p.ingresos_por_periodo(agrupar)["Ingresos ($)"].sum()) == k["ingresos"].valor)
    comprobar("reservas por estado suman las reservas del período", int(p.reservas_por_estado()["Reservas"].sum()) == len(p.R))
    ph = panel(s, hasta=ayer).perfil_horario()
    n_dias = len(set(panel(s, hasta=ayer).D.fecha))
    comprobar("perfil horario: Σ ofrecidos × 0,5 h × días = horas ofrecidas",
              cerca(ph["Ofrecidos (promedio)"].sum() * 0.5 * n_dias, pa.horas_ofrecidas(), 0.01))
    por_esp = p.por_espacio()
    comprobar("tabla por espacio suma las horas computables", cerca(por_esp["Horas computables"].sum(), k["utilizacion"].numerador, 1e-6))
    oferta = p.oferta_propietarios()
    comprobar("oferta del propietario: cuenta todas las operaciones", int(oferta["Operaciones"].sum()) == len(p.ED))

    print("\n6. Recarga desde los CSV (valores vacíos, tipos)")
    kr = kpis(panel(Sistema()))
    comprobar("los KPI no cambian al volver a cargar los archivos",
              all(cerca(kr[c].valor, k[c].valor, 1e-9) for c in ind.DEFINICIONES))

    print("\n7. Operación en vivo: reservar hoy 15:00–17:00, usar y salir")
    antes = kpis(panel(s))
    pend_antes = panel(s).pendientes()
    r = s.solicitar_reserva("C01", hoy.isoformat(), "15:00", 2)
    ok, _ = s.asignar_reserva(r["id_reserva"])
    d = kpis(panel(s))
    comprobar("la reserva confirmada suma $3.000 al ingreso", ok and d["ingresos"].valor - antes["ingresos"].valor == 3000)
    comprobar("las confirmadas suben en 1 (denominador de cancelación)", d["cancelacion"].denominador - antes["cancelacion"].denominador == 1)
    comprobar("la utilización aún no cambia su numerador (no se ha usado)", d["utilizacion"].numerador == antes["utilizacion"].numerador)
    comprobar("aparece como reserva activa de hoy", panel(s).pendientes()["reservas_activas_hoy"] == pend_antes["reservas_activas_hoy"] + 1)
    s.fijar_reloj(datetime.combine(hoy, datetime.min.time()) + timedelta(hours=15))
    s.registrar_ingreso("C01", r["id_reserva"])
    s.fijar_reloj(datetime.combine(hoy, datetime.min.time()) + timedelta(hours=17, minutes=0))
    s.registrar_salida("C01", r["id_reserva"])
    f = kpis(panel(s))
    comprobar("al salir, las horas computables suben 2 h", cerca(f["utilizacion"].numerador - antes["utilizacion"].numerador, 2.0, 1e-9))
    comprobar("al salir, la estadía promedio cambia", f["estadia"].numerador > antes["estadia"].numerador)
    ref2 = independiente(s, date(2026, 9, 1), hoy)
    comprobar("después de operar, todos los KPI siguen coincidiendo con el cálculo independiente",
              all(cerca(f[c].valor, ref2[c], 1e-6) for c in ind.DEFINICIONES if ref2[c] is not None))
    r2 = s.solicitar_reserva("C02", (hoy + timedelta(days=2)).isoformat(), "10:00", 2)
    s.asignar_reserva(r2["id_reserva"])
    comprobar("una reserva para una fecha futura no altera los KPI de lo ocurrido hasta hoy",
              all(cerca(kpis(panel(s))[c].valor, f[c].valor, 1e-9) for c in ind.DEFINICIONES if f[c].valor is not None))
    comprobar("pero aparece como reserva futura pendiente", panel(s).pendientes()["reservas_futuras"] >= 1)
    s.cancelar_reserva("C02", r2["id_reserva"])
    comprobar("al cancelarla deja de estar pendiente", panel(s).pendientes()["reservas_futuras"] == 0)


if __name__ == "__main__":
    main()
