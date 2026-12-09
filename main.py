import re
from datetime import datetime

import pandas as pd
import streamlit as st

import config as cfg
from config import ErrorNegocio, a_minutos, a_texto, pesos
from dashboard import pagina_dashboard
from sistema import Sistema

# Horas disponibles en los selectores (bloques de 30 minutos)
HORAS = [a_texto(m) for m in range(cfg.INICIO_DIA, cfg.FIN_DIA + 1, cfg.BLOQUE_MIN)]
HORAS_DESDE = HORAS[:-1]
HORAS_INICIO_RESERVA = [h for h in HORAS if a_minutos(h) <= cfg.FIN_DIA - cfg.MIN_HORAS_RESERVA * 60]

ACCIONES_PROPIETARIO = [
    "Declarar disponibilidad (liberar espacio)",
    "Bloquear espacio para uso personal (exige 24 h de preaviso si hay reservas)",
    "Bloquear por emergencia (liberación inmediata y reubicación)",
]
RESOLUCIONES = [
    "Vehículo retirado por el conductor",
    "Vehículo trasladado a otro espacio por la administración",
    "El propietario esperó hasta el término de la reserva",
    "Otra resolución en terreno",
]
BENEFICIARIOS = {
    "propietario": "Propietario",
    "administracion_gestion": "Administración (gestión)",
    "administracion_mantenimiento": "Administración (mantenimiento)",
    "operador": "Operador",
    "reinversion_mantenimiento": "Reinversión y mantenimiento",
    "fondo_propietarios_sin_distribuir": "Fondo de propietarios sin distribuir",
}


# ================================================================ mensajes y ejecución de operaciones
def avisar(tipo, mensaje):
    """Guarda un mensaje (success, info, warning o error) para mostrarlo tras recargar la página."""
    st.session_state.setdefault("mensajes", []).append((tipo, mensaje))


def mostrar_mensajes():
    for tipo, mensaje in st.session_state.pop("mensajes", []):
        getattr(st, tipo)(mensaje.replace("$", "\\$"))      # un "$" suelto se mostraría como fórmula


def como_mensajes(resultado):
    """Convierte el resultado de una operación en una lista de (tipo, texto)."""
    if resultado is None:
        return []
    if isinstance(resultado, str):
        return [("success", resultado)]
    return [("success", resultado[0])] + [("info", texto) for texto in resultado[1:]]


def ejecutar(operacion, *args, formato=None):
    """Ejecuta una operación del sistema, deja su resultado (o el error de negocio) como
    mensaje y recarga la página para que las tablas muestren los datos actualizados."""
    try:
        resultado = operacion(*args)
        for tipo, texto in (formato or como_mensajes)(resultado):
            avisar(tipo, texto)
    except ErrorNegocio as error:
        avisar("error", str(error))
    st.rerun()


# ================================================================ tablas
def tabla(filas, estilo=None, vacio="Sin registros.", **opciones):
    """Muestra una lista de diccionarios como tabla (o un aviso si está vacía)."""
    if not filas:
        st.info(vacio)
        return
    datos = pd.DataFrame(filas)
    st.dataframe(datos.style.apply(estilo, axis=1) if estilo else datos, hide_index=True, **opciones)


def color_ventana(fila):
    """Verde para disponible, rojo para bloqueado."""
    fondo = "rgba(220, 53, 69, 0.28)" if fila["Tipo"] == "Bloqueado" else "rgba(40, 167, 69, 0.22)"
    return [f"background-color: {fondo}"] * len(fila)


def filas_reservas(reservas, con_cliente=True, valor=None):
    """valor: función opcional que recibe la reserva y devuelve el texto de la columna Valor."""
    valor = valor or (lambda r: pesos(r["valor"]))
    filas = []
    for r in reservas:
        fila = {"N°": r["id_reserva"], "Fecha": r["fecha"], "Horario": f"{r['hora_inicio']}-{r['hora_fin']}",
                "Espacio": r["id_estacionamiento"] or "-"}
        if con_cliente:
            fila["Cliente"] = r["id_cliente"]
        fila.update({"Estado": r["estado"], "Valor": valor(r)})
        filas.append(fila)
    return filas


def valor_cobrado(s, r):
    """Monto que realmente quedó cobrado: en una cancelación se descuenta lo devuelto."""
    if r["estado"] not in ("cancelada", "cancelada por contingencia"):
        return pesos(r["valor"])
    pagado, devuelto = s.pagos_de(r["id_reserva"])
    if devuelto:
        return "$0 (devuelto)" if devuelto >= pagado else pesos(pagado - devuelto)
    return pesos(pagado) if pagado else "$0 (sin cobro)"


def filas_ventanas(ventanas):
    return [{"N°": v["id_ventana"], "Espacio": v["id_estacionamiento"], "Fecha": v["fecha"],
             "Horario": f"{v['hora_inicio']}-{v['hora_fin']}", "Tipo": v["tipo"].capitalize()} for v in ventanas]


def filas_incidencias(incidencias):
    return [{"N°": i["id_incidencia"], "Fecha y hora": i["fecha_hora"], "Reserva": f"#{i['id_reserva']}",
             "Espacio": i["id_estacionamiento"], "Detalle": i["detalle"], "Estado": i["estado"].capitalize(),
             "Resolución": i["resolucion"] or "-"} for i in incidencias]


def describir_evento(e):
    """Texto en lenguaje claro para un evento del historial de una reserva."""
    tipo, detalle = e["tipo"], e["detalle"]
    if tipo == "solicitud":
        return "Solicitud creada"
    if tipo == "asignacion":
        m = re.search(r"sorteado: (\w+)", detalle)
        return f"Estacionamiento {m.group(1)} asignado" if m else "Estacionamiento asignado"
    if tipo == "rechazo":
        motivo = detalle.split("no se pudo asignar: ", 1)[-1]
        return f"Solicitud rechazada: {motivo}. No hubo cobro"
    if tipo == "ingreso":
        m = re.search(r"estacionamiento (\w+)", detalle)
        return f"Ingreso registrado en {m.group(1)}" if m else "Ingreso registrado"
    if tipo == "liberacion":
        m = re.search(r"computables ([\d.]+) h", detalle)
        return "Espacio liberado antes del término" + (f" (tiempo utilizado: {m.group(1).replace('.', ',')} h)" if m else "")
    if tipo == "finalizacion":
        m = re.search(r"cobro (\$[\d.]+)", detalle)
        extra = f", con cobro adicional de {m.group(1)} por exceso de tiempo" if m and m.group(1) != "$0" else ""
        return "Reserva finalizada" + extra
    if tipo == "cancelacion":
        if "devolución del 100" in detalle:
            m = re.search(r"\((\$[\d.]+)\)", detalle)
            return "Reserva cancelada con devolución del 100 %" + (f" ({m.group(1)})" if m else "")
        if "sin devolución" in detalle:
            return "Reserva cancelada sin devolución (con menos de 24 horas de anticipación)"
        if "sin pago" in detalle:
            return "Solicitud cancelada (aún no había pago)"
        return "Reserva cancelada"
    if tipo == "cancelacion_contingencia":
        motivo = detalle.split(": sin espacio", 1)[0] if ": sin espacio" in detalle else ""
        return ("Reserva cancelada por contingencia" + (f" ({motivo})" if motivo else "")
                + ": no había otro estacionamiento disponible y se devolvió el 100 % del pago")
    if tipo == "liberacion_propietario":
        return f"Contingencia: {detalle}"
    if tipo == "reasignacion":
        m = re.match(r"(.*?): (\w+) -> (\w+)", detalle)
        return (f"Reserva reubicada de {m.group(2)} a {m.group(3)} ({m.group(1)})" if m
                else "Reserva reubicada a otro estacionamiento")
    if tipo == "inasistencia":
        return "No se registró el ingreso a tiempo: la reserva pasó a no utilizada, sin devolución"
    if tipo == "extension":
        m = re.search(r"-> (\d\d:\d\d); \+(\$[\d.]+)", detalle)
        return (f"Reserva extendida hasta las {m.group(1)} (cobro adicional de {m.group(2)})" if m
                else "Reserva extendida")
    if tipo == "rechazo_extension":
        return f"Extensión rechazada: {detalle}"
    if tipo == "incidencia":
        return ("Aviso: el propietario necesita su espacio por una emergencia. La administración coordinará "
                "con usted, en terreno, el retiro o traslado del vehículo")
    if tipo == "incidencia_resuelta":
        return f"Incidencia resuelta: {detalle}"
    return tipo.replace("_", " ").capitalize()


def historial_por_reserva(s, reservas, con_cliente=False):
    """Un desplegable por reserva, de la más reciente a la más antigua, con su línea de tiempo
    (eventos en orden cronológico y en lenguaje claro)."""
    if not reservas:
        st.info("Sin reservas.")
        return
    for r in sorted(reservas, key=lambda r: (r["fecha"], r["hora_inicio"], r["id_reserva"]), reverse=True):
        eventos = sorted((e for e in s.t["eventos_reserva"] if e["id_reserva"] == r["id_reserva"]),
                         key=lambda e: (e["fecha_hora"], e["id_evento"]))
        cliente = f"{r['id_cliente']} · " if con_cliente else ""
        with st.expander(f"Reserva #{r['id_reserva']} · {cliente}{r['fecha']} ({r['hora_inicio']}-{r['hora_fin']}) · "
                         f"{r['id_estacionamiento'] or 'sin espacio'} · {r['estado'].capitalize()}"):
            lineas = [f"- **{e['fecha_hora']}** · {describir_evento(e)}" for e in eventos]
            st.markdown("\n".join(lineas).replace("$", "\\$") if lineas else "Sin eventos registrados.")


def selector_reserva(reservas, etiqueta):
    """Lista desplegable con las reservas dadas. Devuelve la elegida, o None si no hay ninguna."""
    if not reservas:
        st.info("No hay reservas en un estado que permita esta operación.")
        return None
    opciones = {f"N° {r['id_reserva']} · {r['fecha']} {r['hora_inicio']}-{r['hora_fin']} · "
                f"{r['id_estacionamiento'] or 'sin espacio'} · {r['estado']}": r for r in reservas}
    return opciones[st.selectbox(etiqueta, list(opciones))]


def seccion(clave, nombres):
    """Selector de sección. Se usa en vez de pestañas para que la sección activa
    se mantenga al recargar la página después de una operación."""
    return st.radio("Sección", nombres, horizontal=True, label_visibility="collapsed", key=clave)


# ================================================================ propietario
def pagina_propietario(s):
    st.subheader("Propietario")
    propietarios = {f"{p['id_propietario']} - {p['nombre']}": p["id_propietario"] for p in s.t["propietarios"]}
    if not propietarios:
        st.warning("No hay propietarios registrados.")
        return
    prop = propietarios[st.selectbox("Propietario:", list(propietarios))]
    espacios = [e["id_estacionamiento"] for e in s.estacionamientos_de(prop)]
    pestana = seccion("seccion_propietario", ["Mis ventanas y reservas", "Declarar o bloquear", "Saldo y retiros"])

    if pestana == "Mis ventanas y reservas":
        st.write("**Agenda de mi estacionamiento** (verde: disponible, rojo: bloqueado)")
        ventanas = s.ventanas_de(prop)
        if ventanas:
            fechas = sorted({v["fecha"] for v in ventanas})
            filtro = st.selectbox("Mostrar fecha:", ["Todas"] + fechas)
            if filtro != "Todas":
                ventanas = [v for v in ventanas if v["fecha"] == filtro]
            tabla(filas_ventanas(ventanas), estilo=color_ventana)

            opciones = {f"N° {v['id_ventana']} · {v['id_estacionamiento']} · {v['fecha']} "
                        f"{v['hora_inicio']}-{v['hora_fin']} · {v['tipo']}": v for v in ventanas}
            col1, col2 = st.columns([3, 1])
            elegida = opciones[col1.selectbox("Ventana a modificar:", list(opciones))]
            boton = "Desbloquear" if elegida["tipo"] == "bloqueado" else "Quitar disponibilidad"
            if col2.button(boton):
                ejecutar(s.quitar_ventana, prop, elegida["id_ventana"])
            st.caption("Desbloquear devuelve el tramo a disponible. Quitar una disponibilidad con "
                       "reservas exige 24 h de preaviso. Declarar disponibilidad sobre un tramo bloqueado "
                       "lo libera sin tener que eliminar el bloqueo completo.")
        else:
            st.info("No tiene ventanas programadas.")
        st.divider()
        for est in espacios:
            st.write(f"**Reservas activas en {est}** *(sin datos personales del usuario)*")
            tabla(filas_reservas(s.reservas_de_estacionamiento(est), con_cliente=False),
                  vacio="Sin reservas activas en este espacio.")

    elif pestana == "Declarar o bloquear":
        hoy = s.ahora().date()
        # Sin st.form: cada cambio de un campo recarga la página y la agenda de abajo se actualiza al instante.
        c1, c2 = st.columns(2)
        est = c1.selectbox("Estacionamiento:", espacios)
        accion = c2.selectbox("Acción a realizar:", ACCIONES_PROPIETARIO)
        f1, f2, f3 = st.columns(3)
        fecha = f1.date_input("Fecha", value=hoy, min_value=hoy)
        desde = f2.selectbox("Desde", HORAS_DESDE, index=HORAS_DESDE.index("08:00"))
        hasta = f3.selectbox("Hasta", HORAS[1:], index=HORAS[1:].index("18:00"))
        enviar = st.button("Registrar operación", type="primary")
        if enviar:
            if accion == ACCIONES_PROPIETARIO[0]:
                ejecutar(s.declarar_disponibilidad, prop, est, fecha.isoformat(), desde, hasta)
            else:
                ejecutar(s.bloquear_espacio, prop, est, fecha.isoformat(), desde, hasta,
                         accion == ACCIONES_PROPIETARIO[2])
        st.write(f"**Agenda de {est} el {fecha.isoformat()}**")
        agenda = [v for v in s.ventanas_de(prop) if v["id_estacionamiento"] == est and v["fecha"] == fecha.isoformat()]
        tabla(filas_ventanas(agenda), estilo=color_ventana, vacio="No hay ventanas ese día.")

    else:
        acumulado, retirado, disponible = s.saldo_propietario(prop)
        col1, col2, col3 = st.columns(3)
        col1.metric("Acumulado por liquidaciones", pesos(acumulado))
        col2.metric("Retirado", pesos(retirado))
        col3.metric("Disponible", pesos(disponible))
        if disponible > 0:
            with st.form("form_retiro"):
                monto = st.number_input(f"Monto a retirar ($, hasta {disponible})", min_value=1,
                                        max_value=int(disponible), value=int(disponible), step=1)
                enviar = st.form_submit_button("Retirar saldo", type="primary")
            if enviar:
                ejecutar(s.retirar_saldo, prop, int(monto))
        else:
            st.info("No tiene saldo disponible para retirar.")
        st.write("**Detalle de liquidaciones**")
        tabla([{"Mes": f["mes"], "Espacio": f["id_estacionamiento"], "Horas computables": f"{f['horas_computables']:g}",
                "Monto": pesos(f["monto"])} for f in s.liquidaciones_de(prop)], vacio="Aún no hay liquidaciones.")


# ================================================================ cliente
def pagina_cliente(s):
    st.subheader("Cliente (usuario externo)")
    clientes = {f"{c['id_cliente']} - {c['nombre']}": c["id_cliente"] for c in s.t["clientes"]}
    if not clientes:
        st.warning("No hay clientes registrados.")
        return
    cli = clientes[st.selectbox("Cliente:", list(clientes))]
    mis = s.reservas_de_cliente(cli)
    ids_mios = {r["id_reserva"] for r in mis}
    for i in s.incidencias_abiertas():
        if i["id_reserva"] in ids_mios:
            st.warning(f"Aviso sobre la reserva #{i['id_reserva']}: el propietario necesita su espacio por una "
                       f"emergencia. La administración coordinará con usted el retiro o traslado del vehículo.")
    pestana = seccion("seccion_cliente", ["Solicitar reserva", "Ingresar y liberar", "Cancelar o extender",
                                          "Mis reservas e historial"])

    if pestana == "Solicitar reserva":
        st.caption(f"Reservas de {cfg.MIN_HORAS_RESERVA} a {cfg.MAX_HORAS_RESERVA} horas, tarifa "
                   f"{pesos(cfg.TARIFA_HORA)} por hora. La administración asigna el espacio al azar.")
        hoy = s.ahora().date()
        with st.form("form_reserva"):
            c1, c2, c3 = st.columns(3)
            fecha = c1.date_input("Fecha", value=hoy, min_value=hoy)
            inicio = c2.selectbox("Hora de inicio", HORAS_INICIO_RESERVA, index=HORAS_INICIO_RESERVA.index("10:00"))
            horas = c3.number_input("Duración (horas)", min_value=float(cfg.MIN_HORAS_RESERVA),
                                    max_value=float(cfg.MAX_HORAS_RESERVA), value=2.0, step=0.5)
            enviar = st.form_submit_button("Solicitar reserva", type="primary")
        if enviar:
            ejecutar(s.solicitar_reserva, cli, fecha.isoformat(), inicio, horas, formato=lambda r: [(
                "success", f"Solicitud N° {r['id_reserva']} registrada ({r['fecha']} {r['hora_inicio']}-"
                           f"{r['hora_fin']}). Valor: {pesos(r['valor'])}. Queda pendiente de asignación.")])

    elif pestana == "Ingresar y liberar":
        col1, col2 = st.columns(2)
        with col1:
            st.write("**Registrar ingreso** (simula el QR)")
            r = selector_reserva([x for x in mis if x["estado"] in ("confirmada", "reubicada")], "Reserva a ingresar:")
            if r and st.button("Registrar ingreso"):
                ejecutar(s.registrar_ingreso, cli, r["id_reserva"])
        with col2:
            st.write("**Liberar espacio** (registrar salida)")
            r = selector_reserva([x for x in mis if x["estado"] == "en uso"], "Reserva a liberar:")
            if r and st.button("Registrar salida"):
                ejecutar(s.registrar_salida, cli, r["id_reserva"])

    elif pestana == "Cancelar o extender":
        col1, col2 = st.columns(2)
        with col1:
            st.write("**Cancelar reserva**")
            st.caption("Con 24 h o más de anticipación se devuelve el 100 %; con menos, no hay devolución.")
            r = selector_reserva([x for x in mis if x["estado"] in ("solicitada", "confirmada", "reubicada")],
                                 "Reserva a cancelar:")
            if r and st.button("Cancelar reserva"):
                ejecutar(s.cancelar_reserva, cli, r["id_reserva"])
        with col2:
            st.write("**Extender reserva activa**")
            st.caption("Solo si el mismo espacio sigue disponible y no tiene otra reserva después.")
            r = selector_reserva([x for x in mis if x["estado"] in cfg.ESTADOS_ACTIVOS], "Reserva a extender:")
            if r:
                ini, fin = a_minutos(r["hora_inicio"]), a_minutos(r["hora_fin"])
                maximo = min(cfg.MAX_HORAS_RESERVA * 60 - (fin - ini), cfg.FIN_DIA - fin) / 60
                if maximo < 0.5:
                    st.info("Esta reserva no admite extensión (límite de 8 horas o de las 24:00).")
                else:
                    extra = st.number_input("Horas adicionales", min_value=0.5, max_value=float(maximo),
                                            value=0.5, step=0.5)
                    if st.button("Extender reserva"):
                        ejecutar(s.extender_reserva, cli, r["id_reserva"], extra)

    else:
        recientes = sorted(mis, key=lambda r: (r["fecha"], r["hora_inicio"], r["id_reserva"]), reverse=True)
        tabla(filas_reservas(recientes, con_cliente=False, valor=lambda r: valor_cobrado(s, r)),
              vacio="Aún no tiene reservas.")
        st.write("**Historial de cambios por reserva**")
        historial_por_reserva(s, recientes)


# ================================================================ administrador
def pagina_admin(s):
    st.subheader("Administrador")
    abiertas = s.incidencias_abiertas()
    if abiertas:
        st.warning(f"Hay {len(abiertas)} incidencia(s) operativa(s) abierta(s) por resolver en terreno. "
                   f"Revísalas en la sección «Incidencias».")
    pestana = seccion("seccion_admin", ["Asignar", "Reasignar", "Control de capacidad", "Cierre mensual",
                                        "Reservas e historial", "Incidencias"])

    if pestana == "Asignar":
        pendientes = s.pendientes()
        if not pendientes:
            st.info("No hay solicitudes pendientes de asignación.")
        else:
            tabla(filas_reservas(pendientes))
            r = selector_reserva(pendientes, "Solicitud a asignar:")
            col1, col2 = st.columns(2)
            if col1.button("Asignar la seleccionada (sorteo)"):
                ejecutar(s.asignar_reserva, r["id_reserva"],
                         formato=lambda res: [("success" if res[0] else "warning", res[1])])
            if col2.button("Asignar todas las pendientes"):
                ejecutar(lambda: [s.asignar_reserva(p["id_reserva"]) for p in pendientes],
                         formato=lambda resultados: [("success" if ok else "warning", m) for ok, m in resultados])

    elif pestana == "Reasignar":
        st.caption("Mueve la reserva a otro espacio compatible; si no hay alternativa, se devuelve el 100 %.")
        r = selector_reserva(s.reservas_reasignables(),
                             "Reserva a reasignar:")
        motivo = st.radio("Motivo", ["emergencia del propietario", "ocupación indebida reportada"], horizontal=True)
        if r and st.button("Reasignar reserva"):
            ejecutar(s.reasignar_reserva, r["id_reserva"], motivo)

    elif pestana == "Control de capacidad":
        fecha = st.date_input("Fecha a revisar", value=s.ahora().date())
        iso = fecha.isoformat()
        limite = s.limite_de(iso)
        bloque, libres_ahora = s.libres_ahora()
        col1, col2, col3 = st.columns(3)
        col1.metric("Vehículos externos en el recinto ahora", s.vehiculos_en_recinto())
        col2.metric("Tope simultáneo de la fecha", limite)
        col3.metric(f"Estacionamientos libres ahora ({bloque})", len(libres_ahora))
        st.caption("Al alcanzar el tope, el sistema rechaza automáticamente las nuevas solicitudes de reserva. "
                   "Un estacionamiento está libre si su propietario lo declaró disponible, no está bloqueado "
                   "y no tiene una reserva en ese horario.")

        st.write("**Decisión del administrador: tope de vehículos para esta fecha**")
        if limite < cfg.LIMITE_SIMULTANEOS:
            st.caption(f"Tope fijado por la administración (el general es {cfg.LIMITE_SIMULTANEOS}).")
        c1, c2 = st.columns([1, 3])
        tope = c1.number_input("Nuevo tope", min_value=0, max_value=cfg.LIMITE_SIMULTANEOS, value=limite, step=1)
        motivo = c2.text_input("Motivo (opcional)", placeholder="Ej.: evento en el edificio")
        b1, b2 = st.columns(2)
        if b1.button("Aplicar tope a esta fecha", type="primary"):
            ejecutar(s.fijar_limite, iso, int(tope), motivo.strip())
        if b2.button(f"Restablecer a {cfg.LIMITE_SIMULTANEOS}", disabled=limite == cfg.LIMITE_SIMULTANEOS):
            ejecutar(s.fijar_limite, iso, cfg.LIMITE_SIMULTANEOS)
        st.caption("Con 0 se cierran las reservas externas de la fecha. Las reservas ya confirmadas no se cancelan.")
        topes = s.limites_fijados()
        if topes:
            st.write("**Topes fijados**")
            tabla([{"Fecha": f["fecha"], "Tope": f["tope"], "Motivo": f["motivo"] or "-", "Fijado": f["creado"]}
                   for f in topes])

        st.write("**Estacionamientos libres para reservar en un horario**")
        ahora = s.ahora()
        siguiente = (ahora.hour * 60 + ahora.minute) // cfg.BLOQUE_MIN * cfg.BLOQUE_MIN + cfg.BLOQUE_MIN
        desde_inicial = min(max(siguiente, cfg.INICIO_DIA), cfg.FIN_DIA - cfg.MIN_HORAS_RESERVA * 60)
        hasta_inicial = min(desde_inicial + cfg.MIN_HORAS_RESERVA * 60, cfg.FIN_DIA)
        c1, c2 = st.columns(2)
        desde = c1.selectbox("Desde", HORAS_DESDE, index=HORAS_DESDE.index(a_texto(desde_inicial)))
        hasta = c2.selectbox("Hasta", HORAS[1:], index=HORAS[1:].index(a_texto(hasta_inicial)))
        try:
            libres, restantes = s.disponibilidad_horario(iso, desde, hasta)
        except ErrorNegocio as error:
            st.warning(str(error))
        else:
            m1, m2 = st.columns(2)
            m1.metric(f"Estacionamientos libres de {desde} a {hasta}", len(libres))
            m2.metric("Reservas más que admite el límite", restantes)
            st.caption("Libres: " + (", ".join(libres) if libres else "ninguno"))
        st.write("**Reservas simultáneas por bloque**")
        tabla([{"Bloque": b, "Reservas simultáneas": n,
                "Estado": "COMPLETO: se rechaza" if n >= limite else "Con cupo"}
               for b, n in s.capacidad_del_dia(iso)],
              vacio="No hay reservas ese día.",
              column_config={"Reservas simultáneas": st.column_config.ProgressColumn(
                  "Reservas simultáneas", min_value=0, max_value=max(limite, 1), format=f"%d / {limite}")})
        st.write("**Últimas solicitudes rechazadas**")
        tabla([{"Fecha y hora": e["fecha_hora"], "Detalle": e["detalle"]} for e in s.rechazos_recientes()],
              vacio="No hay rechazos registrados.")

    elif pestana == "Cierre mensual":
        cerrados = sorted({f["mes"] for f in s.t["reparto_mensual"]})
        abiertos = sorted({r["fecha"][:7] for r in s.t["reservas"]} - set(cerrados))
        st.write("**Cerrar un mes**")
        st.caption("Reparte la bolsa común: 60 % propietarios (según horas computables), 20 % administración, "
                   "10 % operador y 10 % reinversión.")
        if abiertos:
            mes = st.selectbox("Mes a cerrar:", abiertos)
            if st.button("Cerrar mes y repartir", type="primary"):
                ejecutar(s.cerrar_mes, mes, formato=lambda r: [(
                    "success", f"Mes {mes} cerrado. Bolsa: {pesos(r['bolsa'])}; fondo de propietarios: "
                               f"{pesos(r['fondo'])}; horas computables: {r['total_horas']:g}.")])
        else:
            st.info("No hay meses abiertos con reservas.")
        st.divider()
        st.write("**Reparto de los meses cerrados**")
        if cerrados:
            ver = st.selectbox("Ver reparto del mes:", cerrados, index=len(cerrados) - 1)
            filas = [f for f in s.t["reparto_mensual"] if f["mes"] == ver]
            st.metric("Bolsa del mes", pesos(sum(f["monto"] for f in filas)))
            tabla([{"Beneficiario": BENEFICIARIOS.get(f["beneficiario"], f["beneficiario"]),
                    "Propietario": f["id_propietario"] or "-", "Espacio": f["id_estacionamiento"] or "-",
                    "Horas computables": "" if f["horas_computables"] is None else f"{f['horas_computables']:g}",
                    "Monto": pesos(f["monto"])} for f in filas])
        else:
            st.info("Aún no hay meses cerrados.")

    elif pestana == "Incidencias":
        st.caption("Alertas que se resuelven en terreno, por ejemplo una emergencia del propietario con un "
                   "vehículo ya estacionado: el sistema no lo reubica porque el conductor puede no estar disponible.")
        if abiertas:
            tabla(filas_incidencias(abiertas))
            opciones = {f"N° {i['id_incidencia']} · reserva #{i['id_reserva']} · {i['id_estacionamiento']}": i
                        for i in abiertas}
            elegida = opciones[st.selectbox("Incidencia a resolver:", list(opciones))]
            resolucion = st.selectbox("Resolución en terreno:", RESOLUCIONES)
            if st.button("Marcar como resuelta", type="primary"):
                ejecutar(s.resolver_incidencia, elegida["id_incidencia"], resolucion)
        else:
            st.info("No hay incidencias abiertas.")
        st.write("**Incidencias resueltas**")
        tabla(filas_incidencias([i for i in s.t["incidencias"] if i["estado"] == "resuelta"][::-1]),
              vacio="Aún no hay incidencias resueltas.")

    else:
        st.write("**Reservas**")
        fechas = sorted({r["fecha"] for r in s.t["reservas"]} | {s.ahora().date().isoformat()}, reverse=True)
        fecha = st.selectbox("Fecha:", ["Últimas 20"] + fechas)
        reservas = s.t["reservas"][-20:] if fecha == "Últimas 20" else [r for r in s.t["reservas"] if r["fecha"] == fecha]
        tabla(filas_reservas(reservas))
        st.write("**Historial de eventos por reserva**")
        ids = sorted((r["id_reserva"] for r in s.t["reservas"]), reverse=True)
        filtro = st.selectbox("Reserva:", ["Últimas 20 reservas"] + ids)
        if filtro == "Últimas 20 reservas":
            elegidas = sorted(s.t["reservas"], key=lambda r: (r["fecha"], r["hora_inicio"], r["id_reserva"]))[-20:]
        else:
            elegidas = [r for r in s.t["reservas"] if r["id_reserva"] == filtro]
        historial_por_reserva(s, elegidas, con_cliente=True)


# ================================================================ herramientas de demostración
def llenar_capacidad(s, fecha, inicio, horas):
    """Crea y asigna una reserva para cada uno de los primeros clientes registrados (hasta el límite),
    usando las reglas normales. Devuelve los mensajes a mostrar."""
    mensajes = []
    for cliente in s.t["clientes"][:cfg.LIMITE_SIMULTANEOS]:
        try:
            s.asignar_reserva(s.solicitar_reserva(cliente["id_cliente"], fecha, inicio, horas)["id_reserva"])
        except ErrorNegocio as error:
            mensajes.append(("warning", f"{cliente['id_cliente']}: {error}"))
    maximo = max((n for _, n in s.capacidad_del_dia(fecha)), default=0)
    return mensajes + [("success", f"Reservas simultáneas máximas ese día: {maximo}/{cfg.LIMITE_SIMULTANEOS}.")]


def pagina_demo(s):
    st.subheader("Herramientas de demostración")
    pestana = seccion("seccion_demo", ["Reloj simulado", "Llenar la capacidad", "Restablecer datos"])

    if pestana == "Reloj simulado":
        modo = "reloj real del computador" if s.reloj is None else "reloj simulado"
        st.write(f"Hora actual del sistema: **{cfg.formato(s.ahora())}** ({modo})")

        def respuesta(avisos):
            return [("warning", a) for a in avisos] + [("success", "Reloj actualizado.")]

        with st.form("form_reloj"):
            c1, c2 = st.columns(2)
            fecha = c1.date_input("Nueva fecha", value=s.ahora().date())
            hora = c2.time_input("Nueva hora", value=s.ahora().time().replace(second=0, microsecond=0), step=60)
            enviar = st.form_submit_button("Cambiar fecha y hora", type="primary")
        if enviar:
            ejecutar(s.fijar_reloj, datetime.combine(fecha, hora), formato=respuesta)
        st.write("**Avanzar el reloj**")
        for columna, (texto, minutos) in zip(st.columns(4), [("30 min", 30), ("1 hora", 60), ("3 horas", 180), ("1 día", 1440)]):
            if columna.button(f"+ {texto}"):
                ejecutar(s.avanzar_reloj, minutos, formato=respuesta)
        if st.button("Volver a la hora real"):
            ejecutar(s.fijar_reloj, None, formato=respuesta)

    elif pestana == "Llenar la capacidad":
        st.caption(f"Crea {cfg.LIMITE_SIMULTANEOS} reservas simultáneas con los primeros clientes registrados, "
                   f"usando las reglas normales. Luego otro cliente puede intentar reservar el mismo horario.")
        hoy = s.ahora().date()
        with st.form("form_llenar"):
            c1, c2, c3 = st.columns(3)
            fecha = c1.date_input("Fecha", value=hoy, min_value=hoy)
            inicio = c2.selectbox("Hora de inicio", HORAS_INICIO_RESERVA, index=HORAS_INICIO_RESERVA.index("10:00"))
            horas = c3.number_input("Duración (horas)", min_value=float(cfg.MIN_HORAS_RESERVA),
                                    max_value=float(cfg.MAX_HORAS_RESERVA), value=3.0, step=0.5)
            enviar = st.form_submit_button("Llenar la capacidad", type="primary")
        if enviar:
            ejecutar(llenar_capacidad, s, fecha.isoformat(), inicio, horas, formato=lambda mensajes: mensajes)

    else:
        st.warning("Esto borra todos los datos actuales y recrea los de demostración (el reloj vuelve a su fecha inicial).")
        confirmar = st.checkbox("Confirmo que quiero restablecer los datos")
        if st.button("Restablecer datos de demostración", disabled=not confirmar):
            with st.spinner("Generando el historial ficticio con las reglas del sistema (unos segundos)..."):
                ejecutar(s.restablecer, formato=lambda _: [("success", "Datos de demostración restablecidos.")])


# ================================================================ programa principal
def main():
    st.set_page_config(page_title="SIGE", layout="wide")
    if "s" not in st.session_state:
        st.session_state.s = Sistema()
    s = st.session_state.s

    st.title("SIGE - Sistema Inteligente de Gestión de Estacionamientos")
    modo = "" if s.reloj else " (real)"
    st.caption(f"Fecha/hora del sistema: **{cfg.formato(s.ahora())}{modo}** · Datos en: `{cfg.CARPETA_DATOS}`")
    for aviso in s.procesar_inasistencias():
        st.warning(aviso)
    mostrar_mensajes()

    paginas = {
        "Propietario": pagina_propietario,
        "Cliente (usuario externo)": pagina_cliente,
        "Administrador": pagina_admin,
        "Dashboard": pagina_dashboard,
        "Herramientas de demostración": pagina_demo,
    }
    opcion = st.sidebar.radio("Menú principal", list(paginas))
    paginas[opcion](s)


if __name__ == "__main__":
    main()
