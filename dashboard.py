"""Página «Dashboard» de SIGE.

Solo dibuja: todos los cálculos están en indicadores.py. La página lee el mismo estado en memoria (Sistema.t)
que las demás páginas y arma sus tablas en cada ejecución, sin caché, por lo que cualquier operación hecha en
el sistema (reservar, asignar, ingresar, salir, bloquear, cerrar un mes...) se refleja al volver a abrirla.

Los gráficos usan Altair (viene con Streamlit). Si un gráfico no se puede armar, se dibuja en su lugar el
gráfico nativo de Streamlit, de modo que la página nunca se queda sin mostrar los datos.
"""
import html

import pandas as pd
import streamlit as st

import config as cfg
import indicadores as ind

# Paleta (se ve bien en tema claro y oscuro)
AZUL, VERDE, AMBAR, ROJO = "#2563EB", "#10B981", "#F59E0B", "#EF4444"
VIOLETA, GRIS, TURQUESA, ROSA = "#8B5CF6", "#94A3B8", "#0F766E", "#EC4899"

# En estos indicadores, subir es una mala señal.
MENOR_ES_MEJOR = ("cancelacion", "contingencias", "saturacion")
ACENTOS = {"utilizacion": TURQUESA, "ingresos": AZUL, "estadia": VIOLETA,
           "cancelacion": AMBAR, "contingencias": ROJO, "saturacion": ROSA}
ICONOS = {"utilizacion": "📈", "ingresos": "💰", "estadia": "⏱️", "cancelacion": "↩️", "contingencias": "⚠️", "saturacion": "🚦"}
COLORES_ESTADO = {"finalizada": VERDE, "cancelada por el cliente": AMBAR, "no utilizada": GRIS,
                  "cancelada por contingencia": ROJO, "rechazada al asignar": VIOLETA, "en curso o confirmada": AZUL}
COLORES_BENEFICIARIO = {"Propietarios (60 %)": TURQUESA, "Administración: gestión (15 %)": AZUL,
                        "Administración: mantenimiento (5 %)": VIOLETA, "Operador (10 %)": AMBAR,
                        "Reinversión y mant. (10 %)": ROSA}

ESTILO = """<style>
.sige-banner{background:linear-gradient(120deg,#0F766E 0%,#1D4ED8 100%);color:#fff;padding:22px 26px 14px;border-radius:16px;margin:0 0 14px}
.sige-banner .tt{font-size:1.6rem;font-weight:700;line-height:1.2}
.sige-banner .st{opacity:.92;font-size:.92rem;margin:4px 0 12px}
.sige-chip{display:inline-block;background:rgba(255,255,255,.2);border-radius:999px;padding:3px 13px;margin:0 8px 8px 0;font-size:.8rem}
.sige-h{font-size:1.15rem;font-weight:700;margin:26px 0 8px;padding-left:10px;border-left:5px solid #0F766E}
.sige-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;margin:4px 0 6px}
.sige-card{border-radius:14px;padding:16px 18px 14px;background:rgba(128,128,128,.08);border:1px solid rgba(128,128,128,.22)}
.sige-card .t{font-size:.76rem;text-transform:uppercase;letter-spacing:.05em;opacity:.78}
.sige-card .v{font-size:2.15rem;font-weight:700;line-height:1.15;margin:5px 0 2px}
.sige-card .s{font-size:.8rem;opacity:.72;min-height:2.3em}
.sige-delta{display:inline-block;font-size:.78rem;font-weight:600;border-radius:999px;padding:2px 11px;margin-top:6px}
.sige-bien{background:rgba(16,185,129,.18);color:#059669}
.sige-mal{background:rgba(239,68,68,.18);color:#DC2626}
.sige-igual{background:rgba(128,128,128,.2)}
</style>"""


# ================================================================ formato y HTML
def _n(valor, decimales=0):
    """Número con formato chileno: punto de miles y coma decimal."""
    return f"{valor:,.{decimales}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pesos(valor):
    return f"${_n(valor)}"


def _h(texto):
    """Escapa texto para HTML; el «$» se escribe como entidad para que Streamlit no lo lea como fórmula."""
    return html.escape(str(texto)).replace("$", "&#36;").replace("\n", "&#10;")


def _html(codigo):
    st.markdown(codigo, unsafe_allow_html=True)


def _titulo(texto):
    _html(f'<div class="sige-h">{_h(texto)}</div>')


def _panel():
    """Contenedor con borde (si la versión de Streamlit no lo permite, uno sin borde)."""
    try:
        return st.container(border=True)
    except TypeError:
        return st.container()


# ================================================================ tarjetas de indicadores
def _cambio(k, antes):
    """(texto, clase CSS) del cambio de un indicador respecto de la referencia; None si no se puede comparar."""
    if antes is None or k.valor is None:
        return None
    d = k.valor - antes
    decimales = {"ingresos": 0, "estadia": 3, "contingencias": 2}.get(k.clave, 2)
    if round(abs(d), decimales) == 0:
        return "sin cambios", "sige-igual"
    unidad = {"ingresos": "", "estadia": " h", "contingencias": ""}.get(k.clave, " pp")
    texto = f"{'▲ +' if d > 0 else '▼ -'}{'$' if k.clave == 'ingresos' else ''}{_n(abs(d), decimales)}{unidad}"
    if k.clave == "estadia":
        return texto, "sige-igual"
    mejora = d < 0 if k.clave in MENOR_ES_MEJOR else d > 0
    return texto, "sige-bien" if mejora else "sige-mal"


def _subtexto(k):
    num, den = k.numerador or 0, k.denominador or 0
    return {
        "utilizacion": f"{_n(num, 1)} h usadas de {_n(den, 1)} h ofrecidas",
        "ingresos": f"Cobrado {_pesos(num)} · devuelto {_pesos(den)}",
        "estadia": f"{_n(den)} reservas finalizadas",
        "cancelacion": f"{_n(num)} de {_n(den)} reservas confirmadas",
        "contingencias": f"{_n(num)} reservas afectadas de {_n(den)}",
        "saturacion": f"{_n(num)} solicitudes no atendidas de {_n(den)}",
    }[k.clave]


def _tarjeta(k, referencia):
    cambio = _cambio(k, (referencia or {}).get(k.clave))
    chip = f'<div><span class="sige-delta {cambio[1]}">{_h(cambio[0])}</span></div>' if cambio else ""
    ayuda = f"Fórmula: {k.formula}\nUnidad: {k.unidad}\nFuente: {k.fuente}"
    return (f'<div class="sige-card" style="border-top:5px solid {ACENTOS[k.clave]}" title="{_h(ayuda)}">'
            f'<div class="t">{ICONOS[k.clave]} {_h(k.nombre)}</div><div class="v">{_h(k.texto())}</div>'
            f'<div class="s">{_h(k.nota or _subtexto(k))}</div>{chip}</div>')


# ================================================================ gráficos (Altair, con plan B nativo)
def _alt():
    import altair as alt
    return alt


def _dibujar(construir, datos, respaldo):
    """Dibuja el gráfico de Altair; si algo falla al armarlo o mostrarlo, usa el gráfico nativo."""
    try:
        grafico = construir(_alt(), datos)
        try:
            st.altair_chart(grafico, width="stretch")
        except TypeError:                                  # versiones antiguas de Streamlit
            st.altair_chart(grafico, use_container_width=True)
    except Exception:
        respaldo(datos)


def _grafico_ingresos(alt, df, agrupar):
    d = df.reset_index()
    d.columns = ["inicio", "ingreso"]
    d["etiqueta"] = pd.to_datetime(d.inicio).dt.strftime("%d/%m")
    d["monto"] = d.ingreso.map(_pesos)
    d["miles"] = d.ingreso / 1000
    cabecera = "Semana que parte el" if agrupar == "semana" else "Día"
    x = alt.X("etiqueta:N", sort=None, title=cabecera, axis=alt.Axis(labelAngle=-45))
    barras = alt.Chart(d).mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5, color=AZUL).encode(
        x=x, y=alt.Y("miles:Q", title="Ingreso (miles de pesos)"),
        tooltip=[alt.Tooltip("etiqueta:N", title=cabecera), alt.Tooltip("monto:N", title="Ingreso")])
    promedio = alt.Chart(d).mark_rule(color=AMBAR, strokeDash=[6, 4], size=2).encode(y="mean(miles):Q")
    return (barras + promedio).properties(height=300)


def _grafico_tendencia(alt, df):
    d = df.reset_index()
    d["etiqueta"] = pd.to_datetime(d.semana).dt.strftime("%d/%m")
    d["util"] = d.utilizacion.round(1)
    x = alt.X("etiqueta:N", sort=None, title="Semana que parte el", axis=alt.Axis(labelAngle=0))
    tooltip = [alt.Tooltip("etiqueta:N", title="Semana que parte el"), alt.Tooltip("util:Q", title="Utilización (%)", format=".1f"),
               alt.Tooltip("computables:Q", title="Horas usadas", format=".1f"), alt.Tooltip("ofrecidas:Q", title="Horas ofrecidas", format=".1f")]
    linea = alt.Chart(d).mark_line(color=VERDE, strokeWidth=3, point=alt.OverlayMarkDef(size=70, filled=True, color=VERDE)).encode(
        x=x, y=alt.Y("util:Q", title="Utilización de la oferta (%)", scale=alt.Scale(zero=True)), tooltip=tooltip)
    promedio = alt.Chart(d).mark_rule(color=GRIS, strokeDash=[6, 4], size=2).encode(y="mean(util):Q")
    return (linea + promedio).properties(height=300)


def _grafico_perfil(alt, df):
    d = df.reset_index()
    d.columns = ["hora", "Ofrecidos", "En uso"]
    largo = d.melt("hora", var_name="serie", value_name="valor")
    marcas = [h for h in d.hora if h.endswith(":00") and int(h[:2]) % 2 == 0]
    x = alt.X("hora:N", sort=None, title="Hora del día", axis=alt.Axis(values=marcas, labelAngle=0))
    area = alt.Chart(largo).transform_filter(alt.datum.serie == "Ofrecidos").mark_area(opacity=0.2, color=AZUL).encode(
        x=x, y=alt.Y("valor:Q", title="Estacionamientos (promedio)"))
    lineas = alt.Chart(largo).mark_line(strokeWidth=3, interpolate="monotone").encode(
        x=x, y="valor:Q",
        color=alt.Color("serie:N", scale=alt.Scale(domain=["Ofrecidos", "En uso"], range=[AZUL, AMBAR]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=[alt.Tooltip("hora:N", title="Hora"), alt.Tooltip("serie:N", title="Serie"),
                 alt.Tooltip("valor:Q", title="Promedio", format=".1f")])
    return (area + lineas).properties(height=300)


def _grafico_estados(alt, df):
    d = df.reset_index()
    d.columns = ["resultado", "reservas"]
    barras = alt.Chart(d).mark_bar(cornerRadiusEnd=5).encode(
        y=alt.Y("resultado:N", sort=list(COLORES_ESTADO), title=None, axis=alt.Axis(labelLimit=240)),
        x=alt.X("reservas:Q", title="N.° de reservas"),
        color=alt.Color("resultado:N", scale=alt.Scale(domain=list(COLORES_ESTADO), range=list(COLORES_ESTADO.values())), legend=None),
        tooltip=[alt.Tooltip("resultado:N", title="Resultado"), alt.Tooltip("reservas:Q", title="Reservas")])
    texto = alt.Chart(d).mark_text(align="left", dx=5).encode(
        y=alt.Y("resultado:N", sort=list(COLORES_ESTADO)), x="reservas:Q", text="reservas:Q")
    return (barras + texto).properties(height=300)


def _grafico_reparto(alt, df):
    d = df.reset_index()
    d.columns = ["beneficiario", "monto"]
    total = d.monto.sum()
    d["texto"] = d.monto.map(_pesos)
    d["porcentaje"] = (d.monto / total * 100).round(1) if total else 0.0
    return alt.Chart(d).mark_arc(innerRadius=60, outerRadius=125).encode(
        theta=alt.Theta("monto:Q"),
        color=alt.Color("beneficiario:N", scale=alt.Scale(domain=list(COLORES_BENEFICIARIO), range=list(COLORES_BENEFICIARIO.values())),
                        legend=alt.Legend(orient="bottom", title=None, columns=1)),
        tooltip=[alt.Tooltip("beneficiario:N", title="Beneficiario"), alt.Tooltip("texto:N", title="Monto"),
                 alt.Tooltip("porcentaje:Q", title="% de la bolsa", format=".1f")]).properties(height=330)


def _grafico_espacios(alt, df):
    d = df.reset_index()
    d.columns = ["espacio", "ofrecidas", "computables", "finalizadas", "util"]
    barras = alt.Chart(d).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=alt.X("espacio:N", sort="-y", title="Estacionamiento", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("util:Q", title="Utilización de la oferta (%)"),
        color=alt.Color("util:Q", scale=alt.Scale(scheme="tealblues"), legend=None),
        tooltip=[alt.Tooltip("espacio:N", title="Estacionamiento"), alt.Tooltip("util:Q", title="Utilización (%)", format=".1f"),
                 alt.Tooltip("ofrecidas:Q", title="Horas ofrecidas", format=".1f"), alt.Tooltip("computables:Q", title="Horas usadas", format=".1f"),
                 alt.Tooltip("finalizadas:Q", title="Reservas finalizadas")])
    promedio = alt.Chart(d).mark_rule(color=AMBAR, strokeDash=[6, 4], size=2).encode(y="mean(util):Q")
    return (barras + promedio).properties(height=280)


# ================================================================ filtros y encabezado
def _filtros(s, primera, hoy):
    """Filtros de la página. El rango se reinicia cuando cambia la fecha del reloj del sistema."""
    with _panel():
        c1, c2, c3 = st.columns([2, 2, 3])
        rango = c1.date_input("Período", value=(primera, hoy), min_value=primera, max_value=hoy,
                              key=f"dash_rango_{primera}_{hoy}", format="DD/MM/YYYY")
        origenes = c2.multiselect("Origen de los datos", list(ind.ORIGENES), default=list(ind.ORIGENES),
                                  help="«ficticio» es el historial de demostración generado con las reglas del sistema; "
                                       "«en vivo» es lo que se registre desde la demostración en adelante.")
        espacios = c3.multiselect("Estacionamientos (vacío = todos)",
                                  [e["id_estacionamiento"] for e in s.t["estacionamientos"]])
    if not isinstance(rango, (tuple, list)) or len(rango) != 2:
        return None                         # el usuario aún está eligiendo la segunda fecha
    return ind.Filtro(rango[0], rango[1], tuple(origenes), tuple(espacios))


def _banner(s, ahora, pendientes):
    n_ficticias = sum(r["origen"] == "ficticio" for r in s.t["reservas"])
    n_vivo = sum(r["origen"] == "en vivo" for r in s.t["reservas"])
    chips = [f"🕒 Reloj del sistema: {cfg.formato(ahora)}",
             f"🧪 Historial ficticio: {_n(n_ficticias)} reservas",
             f"🟢 Registradas en vivo: {_n(n_vivo)}",
             f"📅 Reservas futuras: {_n(pendientes['reservas_futuras'])}",
             f"🔧 Incidencias abiertas: {_n(pendientes['incidencias_abiertas'])}"]
    _html('<div class="sige-banner"><div class="tt">Dashboard de gestión</div>'
          '<div class="st">Sistema Inteligente de Gestión de Estacionamientos · indicadores calculados con las reglas reales del sistema. '
          'El día actual cuenta solo hasta la hora actual y las fechas futuras no se incluyen.</div>'
          + "".join(f'<span class="sige-chip">{_h(c)}</span>' for c in chips) + '</div>')


# ================================================================ página
def pagina_dashboard(s):
    _html(ESTILO)
    ahora = s.ahora()
    primera, hoy = ind.fechas_del_sistema(s.t, ahora)
    if primera > hoy:
        st.info("El reloj del sistema es anterior a todos los registros: no hay datos para mostrar.")
        return

    filtro = _filtros(s, primera, hoy)
    if filtro is None:
        st.info("Elige la fecha de término del período.")
        return
    if not filtro.origenes:
        st.warning("Elige al menos un origen de datos.")
        return

    panel = ind.Panel(s.t, ahora, filtro)
    pendientes = panel.pendientes()
    _banner(s, ahora, pendientes)
    indicadores = panel.indicadores()

    # ---- indicadores y prueba antes/después
    referencia = st.session_state.get("dash_ref")
    _titulo("Indicadores")
    b1, b2, texto = st.columns([2, 2, 5])
    if b1.button("📌 Fijar punto de referencia", help="Guarda los valores actuales: luego cada tarjeta muestra cuánto cambió."):
        st.session_state["dash_ref"] = {"valores": {k.clave: k.valor for k in indicadores}, "hora": cfg.formato(ahora)}
        st.rerun()
    if referencia and b2.button("Quitar referencia"):
        st.session_state.pop("dash_ref")
        st.rerun()
    texto.caption(f"Las variaciones comparan con el punto de referencia fijado a las {referencia['hora']} (reloj del sistema)."
                  if referencia else "Fija un punto de referencia, opera en el sistema (reservar, asignar, ingresar, salir) y vuelve aquí.")
    _html('<div class="sige-grid">' + "".join(_tarjeta(k, referencia["valores"] if referencia else None) for k in indicadores) + "</div>")
    if filtro.espacios or set(filtro.origenes) != set(ind.ORIGENES):
        st.caption("Hay filtros activos: las tarjetas y los gráficos muestran solo lo que cumple los filtros.")

    if panel.R.empty and panel.D.empty:
        st.info("No hay registros con los filtros elegidos.")
        return

    # ---- evolución
    _titulo("Evolución")
    g1, g2 = st.columns(2)
    with g1, _panel():
        agrupar = st.radio("Ingresos agrupados por", ["Semana", "Día"], horizontal=True, key="dash_agrupar")
        clave = "semana" if agrupar == "Semana" else "dia"
        st.markdown("**Ingreso de la bolsa común** (por fecha de uso)")
        _dibujar(lambda alt, d: _grafico_ingresos(alt, d, clave), panel.ingresos_por_periodo(clave), lambda d: st.bar_chart(d, height=300))
        st.caption("La línea punteada es el promedio. La primera y la última semana pueden estar incompletas.")
    with g2, _panel():
        st.markdown("**Utilización de la oferta por semana**")
        tendencia = panel.utilizacion_por_semana()
        _dibujar(_grafico_tendencia, tendencia, lambda d: st.line_chart(d[["utilizacion"]], height=300))
        st.caption("Horas efectivamente usadas ÷ horas ofrecidas. La línea punteada es el promedio del período.")

    # ---- demanda y resultado de las reservas
    _titulo("Demanda y resultado de las reservas")
    g3, g4 = st.columns(2)
    with g3, _panel():
        st.markdown("**Estacionamientos ofrecidos y en uso, por hora del día**")
        _dibujar(_grafico_perfil, panel.perfil_horario(), lambda d: st.line_chart(d, height=300))
        st.caption("Promedio sobre los días con oferta: muestra en qué franjas la oferta se aprovecha.")
    with g4, _panel():
        st.markdown("**Cómo terminaron las reservas**")
        _dibujar(_grafico_estados, panel.reservas_por_estado(), lambda d: st.bar_chart(d, height=300))
        st.caption("La cancelación por falta de cupo al asignar se separa de la cancelación del cliente.")

    # ---- ingresos y oferta
    _titulo("Reparto de los ingresos y oferta de los propietarios")
    g5, g6 = st.columns(2)
    with g5, _panel():
        meses = panel.meses_cerrados_en_periodo()
        st.markdown("**Reparto de la bolsa por beneficiario** (meses cerrados)")
        if meses:
            reparto = panel.reparto_por_beneficiario()
            _dibujar(_grafico_reparto, reparto, lambda d: st.bar_chart(d, height=300))
            st.caption(f"Meses cerrados incluidos: {', '.join(meses)} · total repartido {_pesos(reparto['Monto ($)'].sum())}. "
                       "El cierre es mensual y no depende de los filtros de origen ni de estacionamiento.")
        else:
            st.info("Ningún mes cerrado dentro del período. El reparto se calcula al cerrar el mes en la página Administrador.")
    with g6, _panel():
        st.markdown("**Oferta de los propietarios** (historial de disponibilidad)")
        oferta = panel.oferta_propietarios()
        horas = oferta["Horas de oferta"]
        declaradas = horas["Declarada"] + horas["Bloqueo retirado"]
        bloqueadas = horas["Bloqueada (planificada)"] + horas["Bloqueada por emergencia"]
        retiradas = horas["Retirada"]
        pct = lambda x: f"{_n(x / declaradas * 100, 1)} % de lo declarado" if declaradas else "—"
        minis = [("Declarada", declaradas, f"{_n(int(oferta.loc['Declarada', 'Operaciones']))} operaciones", VERDE),
                 ("Bloqueada por el propietario", bloqueadas, pct(bloqueadas), AMBAR),
                 ("Retirada", retiradas, pct(retiradas), ROJO)]
        _html('<div class="sige-grid">' + "".join(
            f'<div class="sige-card" style="border-top:5px solid {c}"><div class="t">{_h(t)}</div>'
            f'<div class="v">{_n(h, 0)} h</div><div class="s">{_h(sub)}</div></div>' for t, h, sub, c in minis) + "</div>")
        with st.expander("Ver el detalle por tipo de operación"):
            st.dataframe(oferta)
        st.caption("Sale de `eventos_disponibilidad`: cada vez que un propietario declara, bloquea, desbloquea o retira "
                   "disponibilidad queda registrado, y la oferta retirada deja de perderse.")

    # ---- uso por estacionamiento
    _titulo("Uso por estacionamiento")
    with _panel():
        st.markdown("**Utilización de la oferta de cada estacionamiento**")
        espacios = panel.por_espacio().fillna(0.0)
        _dibujar(_grafico_espacios, espacios, lambda d: st.bar_chart(d[["Utilización (%)"]], height=280))
        st.caption("Muestra si el sorteo reparte el uso de forma pareja. La línea punteada es el promedio; los espacios con "
                   "ventanas más largas ofrecen más horas.")
        with st.expander("Ver la tabla"):
            st.dataframe(espacios)

    with st.expander("Definición de los indicadores: fórmula, unidad, fuente, denominador, período y uso para decidir"):
        st.dataframe(ind.tabla_definiciones(), hide_index=True)
