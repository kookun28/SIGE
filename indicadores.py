"""Indicadores del dashboard de SIGE.

Este módulo solo calcula: recibe las tablas del sistema (Sistema.t), la hora del reloj y un filtro, y
devuelve los KPI y las series de los gráficos. No usa Streamlit ni modifica datos, por lo que se puede
probar por separado (verificar_indicadores.py) y la página del dashboard solo dibuja lo que se calcula aquí.

Reglas comunes a todos los indicadores:
  * Período: cada reserva cuenta en su fecha de uso, igual que el cierre mensual (cerrar_mes).
  * Solo se analiza lo ocurrido hasta el reloj del sistema: las fechas posteriores se excluyen y el día
    actual cuenta solo hasta la hora actual. Las reservas confirmadas para fechas futuras se muestran
    aparte (Panel.pendientes).
  * Filtros: rango de fechas, origen de los datos (ficticio / en vivo) y estacionamientos.
"""
import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

import pandas as pd

import almacenamiento as alm
import config as cfg

ORIGENES = ("ficticio", "en vivo")
EVENTOS_CONTINGENCIA = ("liberacion_propietario", "reasignacion", "cancelacion_contingencia", "incidencia")
BLOQUES = list(range(cfg.INICIO_DIA, cfg.FIN_DIA, cfg.BLOQUE_MIN))
ORDEN_ESTADOS = ["finalizada", "cancelada por el cliente", "no utilizada", "cancelada por contingencia",
                 "rechazada al asignar", "en curso o confirmada"]

# Definición única de cada indicador (se usa en las tarjetas, en la tabla de definiciones y en el informe).
DEFINICIONES = {
    "utilizacion": dict(
        nombre="Utilización de la oferta", unidad="%",
        definicion="Parte de las horas que los propietarios dejaron disponibles que efectivamente se usó.",
        formula="Horas computables ÷ horas ofrecidas × 100",
        fuente="reservas (horas_computables) y disponibilidad (ventanas disponibles)",
        periodo="Denominador: horas de las ventanas «disponible» de los días ya transcurridos del período (el día actual, "
                "solo hasta la hora actual). Numerador: horas usadas dentro del período reservado, sin el tiempo excedente.",
        decision="Si es baja en ciertas franjas, conviene ajustar las ventanas que se sugieren a los propietarios o la tarifa; "
                 "si es alta de forma sostenida, hay demanda para ampliar la oferta."),
    "ingresos": dict(
        nombre="Ingreso de la bolsa común", unidad="$ (CLP)",
        definicion="Dinero que entra a la bolsa común por las reservas del período, neto de devoluciones. "
                   "No incluye garantías ni cobros por exceso.",
        formula="Σ pagos de reserva y de extensión − Σ devoluciones",
        fuente="transacciones, según la fecha de uso de la reserva",
        periodo="Cada reserva cuenta en su fecha de uso (igual que el cierre mensual) y solo se consideran días ya transcurridos.",
        decision="Permite proyectar el reparto mensual (60/20/10/10) y evaluar si la tarifa y la oferta sostienen el servicio."),
    "estadia": dict(
        nombre="Estadía promedio", unidad="horas",
        definicion="Tiempo promedio que un vehículo permaneció realmente en el estacionamiento.",
        formula="Σ (salida − entrada) de reservas finalizadas ÷ N.° de reservas finalizadas",
        fuente="reservas (entrada y salida registradas)",
        periodo="Solo reservas finalizadas del período, con entrada y salida registradas. Mide el tiempo real, no el reservado.",
        decision="Ayuda a revisar las duraciones mínima y máxima de reserva (2 a 8 horas) y a anticipar la rotación de los espacios."),
    "cancelacion": dict(
        nombre="Tasa de cancelación", unidad="%",
        definicion="Proporción de las reservas confirmadas que el cliente canceló.",
        formula="Reservas canceladas por el cliente ÷ reservas confirmadas × 100",
        fuente="eventos_reserva (cancelacion, asignacion)",
        periodo="Denominador: reservas que llegaron a confirmarse (tienen asignación) con fecha de uso en el período. "
                "Las rechazadas al asignar no se cuentan.",
        decision="Si es alta, revisar la política de devolución (24 horas de anticipación) o la antelación con que se reserva."),
    "contingencias": dict(
        nombre="Contingencias por 100 reservas", unidad="por 100 reservas confirmadas",
        definicion="Cuántas de cada 100 reservas confirmadas tuvieron un problema operativo: el propietario recuperó su espacio, "
                   "hubo reasignación, cancelación por contingencia o incidencia.",
        formula="Reservas afectadas por liberación del propietario, reasignación, cancelación por contingencia "
                "o incidencia ÷ reservas confirmadas × 100",
        fuente="eventos_reserva (liberacion_propietario, reasignacion, cancelacion_contingencia, incidencia)",
        periodo="Cada reserva se cuenta una sola vez aunque tenga varios eventos. Mismo período y mismo denominador que la cancelación.",
        decision="Si sube, hay que reforzar la prioridad del propietario (preaviso, restricciones por reiteración) "
                 "o contar con más espacios de respaldo."),
    "saturacion": dict(
        nombre="Tasa de saturación", unidad="%",
        definicion="Proporción de los intentos de reserva que no se pudieron atender por falta de cupo o por el límite de vehículos.",
        formula="(Rechazos al solicitar + rechazos al asignar) ÷ (solicitudes aceptadas + rechazos al solicitar) × 100",
        fuente="eventos_reserva (solicitud, rechazo)",
        periodo="Por fecha de uso, para los días ya transcurridos. Los rechazos al solicitar no tienen espacio asignado, "
                "por eso no se calcula por estacionamiento.",
        decision="Si es alta en ciertas franjas, evaluar subir el límite de 16 vehículos o ampliar la oferta; "
                 "si es baja y la utilización también, el problema es la demanda."),
}


@dataclass
class Filtro:
    desde: date
    hasta: date
    origenes: tuple = ORIGENES
    espacios: tuple = ()               # vacío = todos los estacionamientos


@dataclass
class Indicador:
    clave: str
    valor: Optional[float]             # None si no hay datos para calcularlo
    numerador: Optional[float] = None
    denominador: Optional[float] = None
    nota: str = ""

    @property
    def nombre(self): return DEFINICIONES[self.clave]["nombre"]
    @property
    def unidad(self): return DEFINICIONES[self.clave]["unidad"]
    @property
    def formula(self): return DEFINICIONES[self.clave]["formula"]
    @property
    def fuente(self): return DEFINICIONES[self.clave]["fuente"]

    def texto(self):
        """Valor listo para mostrar, con formato chileno (punto de miles, coma decimal)."""
        if self.valor is None:
            return "—"
        if self.clave == "ingresos":
            return f"${self.valor:,.0f}".replace(",", ".")
        if self.clave == "estadia":
            return f"{self.valor:.2f} h".replace(".", ",")
        if self.clave == "contingencias":
            return f"{self.valor:.1f}".replace(".", ",")
        return f"{self.valor:.1f} %".replace(".", ",")


def tabla_definiciones():
    """Definiciones de los indicadores como tabla (para la página y para el informe)."""
    return pd.DataFrame([{"Indicador": d["nombre"], "Definición": d["definicion"], "Fórmula": d["formula"],
                          "Unidad": d["unidad"], "Fuente": d["fuente"], "Denominador y período": d["periodo"],
                          "Para qué sirve (decisión)": d["decision"]} for d in DEFINICIONES.values()])


# ---------------------------------------------------------------- utilidades
def _tabla(tablas, nombre):
    return pd.DataFrame(tablas[nombre], columns=[c for c, _ in alm.ESQUEMAS[nombre]])


def _minutos(serie):
    """'HH:MM' -> minutos desde las 00:00."""
    return serie.str[:2].astype(int) * 60 + serie.str[3:5].astype(int)


def _fecha_de_detalle(detalle):
    """Los rechazos al solicitar no tienen reserva; su fecha de uso está al inicio del detalle."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", detalle or "")
    return m.group(1) if m else None


class Panel:
    """Indicadores y series para un filtro y un instante del reloj."""

    def __init__(self, tablas, ahora, filtro):
        self.ahora, self.filtro = ahora, filtro
        self.hoy = ahora.date()
        self.minuto_actual = ahora.hour * 60 + ahora.minute
        self.hasta = min(filtro.hasta, self.hoy)
        self.desde = filtro.desde
        d0, d1 = self.desde.isoformat(), self.hasta.isoformat()
        todos = [e["id_estacionamiento"] for e in tablas["estacionamientos"]]
        self.espacios = list(filtro.espacios) or todos
        self.filtra_espacios = set(self.espacios) != set(todos)
        origenes = list(filtro.origenes)

        def en_periodo(df, col="fecha"):
            return df[(df[col] >= d0) & (df[col] <= d1)]

        R = _tabla(tablas, "reservas")
        R = en_periodo(R)[lambda x: x.origen.isin(origenes)]
        # Una reserva rechazada al asignar nunca tuvo espacio: solo se descarta cuando se filtra por espacio.
        self.R = R[R.id_estacionamiento.isin(self.espacios)] if self.filtra_espacios else R
        D = _tabla(tablas, "disponibilidad")
        self.D = en_periodo(D)[lambda x: (x.tipo == "disponible") & x.origen.isin(origenes)
                               & x.id_estacionamiento.isin(self.espacios)].copy()
        ED = _tabla(tablas, "eventos_disponibilidad")
        self.ED = en_periodo(ED)[lambda x: x.origen.isin(origenes) & x.id_estacionamiento.isin(self.espacios)]

        EV = _tabla(tablas, "eventos_reserva")
        ids = set(self.R.id_reserva)
        self.EV = EV[EV.id_reserva.isin(ids)]                                    # eventos de las reservas del período
        rech = EV[(EV.tipo == "rechazo") & EV.id_reserva.isna() & EV.origen.isin(origenes)].copy()
        rech["fecha_uso"] = rech.detalle.map(_fecha_de_detalle)
        self.rechazos_al_solicitar = rech[(rech.fecha_uso >= d0) & (rech.fecha_uso <= d1)]
        TX = _tabla(tablas, "transacciones")
        self.TX = TX[TX.id_reserva.isin(ids)]
        self.RP = _tabla(tablas, "reparto_mensual")
        self._tablas = tablas
        self.D["horas"] = self._horas_ofrecidas_por_ventana(self.D)

    # ------------------------------------------------------------ oferta
    def _horas_ofrecidas_por_ventana(self, D):
        """Horas de cada ventana disponible; en el día actual solo hasta la hora actual."""
        if D.empty:
            return pd.Series(dtype=float)
        ini, fin = _minutos(D.hora_inicio), _minutos(D.hora_fin)
        fin = fin.where(D.fecha < self.hoy.isoformat(), fin.clip(upper=self.minuto_actual))
        return ((fin - ini).clip(lower=0)) / 60

    def horas_ofrecidas(self):
        return float(self.D.horas.sum()) if not self.D.empty else 0.0

    # ------------------------------------------------------------ KPI
    def indicadores(self):
        R, EV, TX = self.R, self.EV, self.TX
        nota_esp = "No se calcula por estacionamiento: una solicitud rechazada no tiene espacio asignado."

        ofrecidas = self.horas_ofrecidas()
        computables = float(R.horas_computables.sum())
        k_util = Indicador("utilizacion", computables / ofrecidas * 100 if ofrecidas > 0 else None,
                           computables, ofrecidas,
                           "" if ofrecidas > 0 else "Sin horas ofrecidas con estos filtros (el origen de las ventanas también filtra).")

        pagos = int(TX[TX.tipo.isin(["pago_reserva", "pago_extension"])].monto.sum())
        devol = int(TX[TX.tipo == "devolucion"].monto.sum())
        k_ing = Indicador("ingresos", float(pagos - devol), pagos, devol)

        fin = R[R.estado == "finalizada"]
        if len(fin):
            horas_uso = (pd.to_datetime(fin.salida) - pd.to_datetime(fin.entrada)).dt.total_seconds() / 3600
            k_est = Indicador("estadia", float(horas_uso.mean()), float(horas_uso.sum()), len(fin))
        else:
            k_est = Indicador("estadia", None, 0.0, 0)

        confirmadas = int((EV.tipo == "asignacion").sum())
        canceladas = int((EV.tipo == "cancelacion").sum())
        k_can = Indicador("cancelacion", canceladas / confirmadas * 100 if confirmadas else None,
                          canceladas, confirmadas)

        afectadas = EV[EV.tipo.isin(EVENTOS_CONTINGENCIA)].id_reserva.nunique()
        k_con = Indicador("contingencias", afectadas / confirmadas * 100 if confirmadas else None,
                          afectadas, confirmadas)

        solicitudes = int((EV.tipo == "solicitud").sum())
        rech_solicitar = len(self.rechazos_al_solicitar)
        rech_asignar = int((EV.tipo == "rechazo").sum())
        intentos = solicitudes + rech_solicitar
        if self.filtra_espacios:       # los rechazos al solicitar no pertenecen a ningún estacionamiento
            k_sat = Indicador("saturacion", None, 0, 0, nota_esp)
        else:
            k_sat = Indicador("saturacion", (rech_solicitar + rech_asignar) / intentos * 100 if intentos else None,
                              rech_solicitar + rech_asignar, intentos)
        return [k_util, k_ing, k_est, k_can, k_con, k_sat]

    # ------------------------------------------------------------ series para los gráficos
    def ingresos_por_periodo(self, agrupar="semana"):
        """Bolsa común (pagos − devoluciones) por día o por semana, según la fecha de uso."""
        if self.TX.empty:
            return pd.DataFrame({"Ingresos ($)": []})
        fecha = self.R.set_index("id_reserva").fecha
        t = self.TX[self.TX.tipo.isin(["pago_reserva", "pago_extension", "devolucion"])].copy()
        t["neto"] = t.monto.where(t.tipo != "devolucion", -t.monto)
        t["dia"] = pd.to_datetime(t.id_reserva.map(fecha))
        if agrupar == "semana":
            t["dia"] = t.dia - pd.to_timedelta(t.dia.dt.weekday, unit="D")      # lunes de la semana
        serie = t.groupby("dia").neto.sum()
        serie.index = serie.index.strftime("%Y-%m-%d")
        return serie.rename("Ingresos ($)").to_frame()

    def utilizacion_por_semana(self):
        """Utilización de la oferta por semana de uso (la semana parte el lunes): muestra la tendencia."""
        def lunes(fechas):
            f = pd.to_datetime(fechas)
            return (f - pd.to_timedelta(f.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")
        ofr = self.D.groupby(lunes(self.D.fecha)).horas.sum() if not self.D.empty else pd.Series(dtype=float)
        comp = self.R.groupby(lunes(self.R.fecha)).horas_computables.sum() if not self.R.empty else pd.Series(dtype=float)
        df = pd.DataFrame({"ofrecidas": ofr, "computables": comp}).fillna(0.0).sort_index()
        df["utilizacion"] = (df.computables / df.ofrecidas.where(df.ofrecidas > 0) * 100).fillna(0.0)
        df.index.name = "semana"
        return df

    def perfil_horario(self):
        """Promedio de estacionamientos ofrecidos y en uso en cada bloque de 30 minutos del día."""
        hoy = self.hoy.isoformat()
        D, R = self.D, self.R
        dias = sorted(set(D.fecha))                       # días con oferta (los fines de semana no ofrecen)
        etiquetas = [cfg.a_texto(b) for b in BLOQUES]
        ofrecidos, en_uso, n_dias = [], [], []
        ini = _minutos(D.hora_inicio) if len(D) else pd.Series(dtype=int)
        fin = _minutos(D.hora_fin) if len(D) else pd.Series(dtype=int)
        uso = R[R.estado.isin(["finalizada", "en uso"]) & (R.entrada != "")].copy()
        if len(uso):
            uso["ini"] = _minutos(uso.entrada.str[11:16])
            uso["fin"] = _minutos(uso.salida.where(uso.salida != "", self.ahora.strftime("%Y-%m-%d %H:%M")).str[11:16])
        for b in BLOQUES:
            cuentan = [d for d in dias if d < hoy or (d == hoy and b + cfg.BLOQUE_MIN <= self.minuto_actual)]
            n = len(cuentan)
            n_dias.append(n)
            if n == 0:
                ofrecidos.append(0.0); en_uso.append(0.0); continue
            ofrecidos.append(float(((ini <= b) & (b + cfg.BLOQUE_MIN <= fin) & D.fecha.isin(cuentan)).sum()) / n)
            en_uso.append(float(((uso.ini <= b) & (b < uso.fin) & uso.fecha.isin(cuentan)).sum()) / n) if len(uso) else 0.0
        df = pd.DataFrame({"Ofrecidos (promedio)": ofrecidos, "En uso (promedio)": en_uso}, index=etiquetas)
        return df.loc[[i for i, n in zip(etiquetas, n_dias) if n > 0 and (df.loc[i] > 0).any()]]

    def reservas_por_estado(self):
        """Cuántas reservas terminaron en cada estado (la cancelación por falta de cupo al asignar se separa
        de la cancelación del cliente, porque no es una decisión suya)."""
        R = self.R
        rechazadas = set(self.EV[self.EV.tipo == "rechazo"].id_reserva)
        def clasificar(r):
            if r.estado == "cancelada":
                return "rechazada al asignar" if r.id_reserva in rechazadas else "cancelada por el cliente"
            if r.estado in ("finalizada", "no utilizada", "cancelada por contingencia"):
                return r.estado
            return "en curso o confirmada"
        conteo = R.apply(clasificar, axis=1).value_counts() if len(R) else pd.Series(dtype=int)
        return conteo.reindex(ORDEN_ESTADOS, fill_value=0).rename("Reservas").to_frame()

    def reparto_por_beneficiario(self):
        """Reparto de los meses ya cerrados que se superponen con el período (el cierre es mensual y
        no depende de los filtros de origen ni de estacionamiento)."""
        RP = self.RP
        if RP.empty:
            return pd.DataFrame({"Monto ($)": []})
        inicio_mes = pd.to_datetime(RP.mes + "-01")
        fin_mes = inicio_mes + pd.offsets.MonthEnd(0)
        sel = RP[(inicio_mes <= pd.Timestamp(self.hasta)) & (fin_mes >= pd.Timestamp(self.desde))]
        nombres = {"propietario": "Propietarios (60 %)", "administracion_gestion": "Administración: gestión (15 %)",
                   "administracion_mantenimiento": "Administración: mantenimiento (5 %)",
                   "operador": "Operador (10 %)", "reinversion_mantenimiento": "Reinversión y mant. (10 %)"}
        suma = sel.groupby("beneficiario").monto.sum().reindex(list(nombres), fill_value=0)
        suma.index = [nombres[i] for i in suma.index]
        return suma.rename("Monto ($)").to_frame()

    def meses_cerrados_en_periodo(self):
        RP = self.RP
        if RP.empty:
            return []
        inicio_mes = pd.to_datetime(RP.mes + "-01")
        fin_mes = inicio_mes + pd.offsets.MonthEnd(0)
        sel = RP[(inicio_mes <= pd.Timestamp(self.hasta)) & (fin_mes >= pd.Timestamp(self.desde))]
        return sorted(set(sel.mes))

    def oferta_propietarios(self):
        """Historial de la oferta: operaciones y horas por tipo de acción (declarada, bloqueada, retirada...)."""
        nombres = {"declarada": "Declarada", "desbloqueada": "Bloqueo retirado", "bloqueada": "Bloqueada (planificada)",
                   "bloqueada_emergencia": "Bloqueada por emergencia", "retirada": "Retirada"}
        ED = self.ED
        filas = []
        for accion, nombre in nombres.items():
            g = ED[ED.accion == accion]
            filas.append({"Acción": nombre, "Operaciones": len(g), "Horas de oferta": round(float(g.horas_oferta.abs().sum()), 1)})
        return pd.DataFrame(filas).set_index("Acción")

    def por_espacio(self):
        """Utilización y reservas por estacionamiento (permite ver si el sorteo reparte el uso de forma pareja)."""
        ofr = self.D.groupby("id_estacionamiento").horas.sum()
        comp = self.R.groupby("id_estacionamiento").horas_computables.sum()
        n = self.R[self.R.estado == "finalizada"].groupby("id_estacionamiento").size()
        df = pd.DataFrame({"Horas ofrecidas": ofr, "Horas computables": comp, "Reservas finalizadas": n})
        df = df.reindex(self.espacios).fillna(0)
        df["Utilización (%)"] = (df["Horas computables"] / df["Horas ofrecidas"].where(df["Horas ofrecidas"] > 0) * 100).round(1)
        df.index.name = "Estacionamiento"
        return df.sort_values("Utilización (%)", ascending=False)

    def pendientes(self):
        """Lo que todavía no cuenta en los indicadores: reservas para fechas futuras e incidencias abiertas."""
        R = _tabla(self._tablas, "reservas")
        R = R[R.origen.isin(list(self.filtro.origenes)) & R.estado.isin(cfg.ESTADOS_ACTIVOS)]     # las activas ya tienen espacio
        R = R[R.id_estacionamiento.isin(self.espacios)]
        futuras = R[R.fecha > self.hoy.isoformat()]
        en_curso_hoy = R[R.fecha == self.hoy.isoformat()]
        inc = _tabla(self._tablas, "incidencias")
        return {"reservas_futuras": len(futuras), "reservas_activas_hoy": len(en_curso_hoy),
                "incidencias_abiertas": int((inc.estado != "resuelta").sum())}


def fechas_del_sistema(tablas, ahora):
    """Rango sugerido para el filtro: desde la primera fecha con datos hasta el día del reloj."""
    fechas = [r["fecha"] for r in tablas["reservas"]] + [v["fecha"] for v in tablas["disponibilidad"]]
    primera = min(fechas) if fechas else ahora.date().isoformat()
    return date.fromisoformat(primera), ahora.date()
