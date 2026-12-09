"""Verifica la coherencia del historial ficticio contra las reglas del sistema (solo lee los datos).

Uso:  python verificar_historial.py
"""
import sys
import pandas as pd
import config as cfg
from config import a_minutos
from sistema import Sistema

s = Sistema()
R = pd.DataFrame(s.t["reservas"]); D = pd.DataFrame(s.t["disponibilidad"])
ED = pd.DataFrame(s.t["eventos_disponibilidad"]); EV = pd.DataFrame(s.t["eventos_reserva"])
TX = pd.DataFrame(s.t["transacciones"]); RP = pd.DataFrame(s.t["reparto_mensual"])
hoy = s.ahora().strftime("%Y-%m-%d")
dur = lambda a, b: (R[b].map(a_minutos) - R[a].map(a_minutos)) / 60
fallas = []

# 1. sin solapes por espacio entre reservas que ocuparon el espacio (usa la salida real si finalizó antes)
oc = R[R.estado.isin(cfg.ESTADOS_OCUPAN)].copy()
oc["ini"] = oc.hora_inicio.map(a_minutos)
oc["fin"] = [s._fin_efectivo(r) for r in oc.to_dict("records")]
solapes = 0
for (est, f), g in oc.groupby(["id_estacionamiento", "fecha"]):
    g = g.sort_values("ini")
    solapes += int((g.ini.values[1:] < g.fin.values[:-1]).sum())
print("solapes por espacio:", solapes)
if solapes: fallas.append("solapes")

# 2. máximo simultáneo por día y bloque <= límite vigente
max_sim, sobre = 0, 0
for f, g in oc.groupby("fecha"):
    for b in range(cfg.INICIO_DIA, cfg.FIN_DIA, 30):
        n = int(((g.ini <= b) & (b < g.fin)).sum())
        max_sim = max(max_sim, n)
        if n > s.limite_de(f): sobre += 1
print("máximo simultáneo observado:", max_sim, "| bloques sobre el límite vigente:", sobre)
if sobre: fallas.append("limite")

# 3. cada reserva finalizada: entrada/salida coherentes y horas computables <= horas reservadas
fin = R[R.estado == "finalizada"]
print("finalizadas:", len(fin), "| computables > reservadas:", int((fin.horas_computables > dur("hora_inicio", "hora_fin")[fin.index] + 1e-9).sum()))
print("finalizadas con salida < entrada:", int((fin.salida < fin.entrada).sum()))

# 4. reservas que no tuvieron ventana disponible el día (posible solo por bloqueos/retiros posteriores)
sin_ventana = 0
for r in R[R.estado.isin(cfg.ESTADOS_OCUPAN)].to_dict("records"):
    if not s._cubierto(s._ventanas(r["id_estacionamiento"], r["fecha"], "disponible"),
                       a_minutos(r["hora_inicio"]), a_minutos(r["hora_fin"])):
        sin_ventana += 1
print("reservas hoy no cubiertas por una ventana disponible (cortadas después por el propietario):", sin_ventana)

# 5. cierres: bolsa del reparto == pagos - devoluciones del mes; suma del reparto == bolsa
for mes, g in RP.groupby("mes"):
    ids = set(R[R.fecha.str.startswith(mes)].id_reserva)
    t = TX[TX.id_reserva.isin(ids)]
    bolsa = t[t.tipo.isin(["pago_reserva", "pago_extension"])].monto.sum() - t[t.tipo == "devolucion"].monto.sum()
    prop = g[g.beneficiario == "propietario"].monto.sum()
    print(f"cierre {mes}: bolsa {bolsa:,} | reparto {g.monto.sum():,} | propietarios {prop:,} ({prop/bolsa:.1%}) | horas {g.horas_computables.sum():.1f}")
    if bolsa != g.monto.sum(): fallas.append("reparto " + mes)

# 6. garantía: retenida == liberada + aplicada para reservas cerradas
gr = TX[TX.tipo == "garantia_retenida"].groupby("id_reserva").monto.sum()
gl = TX[TX.tipo == "garantia_liberada"].groupby("id_reserva").monto.sum()
ex = TX[TX.tipo == "cobro_exceso"].groupby("id_reserva").monto.sum().clip(upper=5000)
cerradas = R[R.estado.isin(["finalizada", "cancelada", "cancelada por contingencia", "no utilizada"])].id_reserva
desc = [i for i in cerradas if i in gr.index and gr[i] != gl.get(i, 0) + ex.get(i, 0)]
print("reservas con garantía que no cuadra:", len(desc))
if desc: fallas.append("garantia")

# 7. oferta: horas declaradas netas del historial vs horas en la tabla de disponibilidad (solo días pasados)
pas = D[(D.tipo == "disponible") & (D.fecha < hoy)]
horas_tab = ((pas.hora_fin.map(a_minutos) - pas.hora_inicio.map(a_minutos)) / 60).sum()
epas = ED[ED.fecha < hoy]
print(f"oferta días pasados: tabla {horas_tab:.1f} h | suma horas_oferta del historial {epas.horas_oferta.sum():.1f} h")
if abs(horas_tab - epas.horas_oferta.sum()) > 0.01: fallas.append("oferta vs historial")

# 8. métricas de negocio
ofrecidas = horas_tab
comput = R[(R.fecha < hoy)].horas_computables.sum()
print(f"utilización = {comput:.1f} / {ofrecidas:.1f} = {comput/ofrecidas:.1%}")
print("origen reservas:", R.origen.value_counts().to_dict(), "| origen ventanas:", D.origen.value_counts().to_dict())
print("RESULTADO:", "OK" if not fallas else f"FALLAS {fallas}")
sys.exit(1 if fallas else 0)
