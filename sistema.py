import random
from datetime import datetime, timedelta

import almacenamiento as alm
import config as cfg
from config import ErrorNegocio, a_minutos, a_texto, momento, pesos


class Sistema:
    # ================================================================ arranque
    def __init__(self):
        # Origen que se anota en lo que se crea: "en vivo" (operación real del sistema) o, mientras
        # historial_ficticio genera los datos de demostración, "ficticio".
        self.origen = "en vivo"
        alm.preparar_datos()          # crea los CSV si faltan
        self._cargar()
        self.procesar_inasistencias()

    def _cargar(self):
        self.t = {nombre: alm.cargar(nombre) for nombre in alm.ESQUEMAS}   # tablas en memoria
        self.reloj = alm.cargar_reloj()                                      # None = hora real

    def restablecer(self):
        alm.restablecer_datos()
        self._cargar()

    def _guardar(self):
        for nombre, filas in self.t.items():
            alm.guardar(nombre, filas)

    # ================================================================ reloj
    def ahora(self):
        """Hora del sistema: la simulada si existe, o la real."""
        return self.reloj or datetime.now().replace(second=0, microsecond=0)

    def fijar_reloj(self, dt):
        """dt = datetime para simular, o None para volver a la hora real."""
        self.reloj = dt
        alm.guardar_reloj(dt)
        return self.procesar_inasistencias()

    def avanzar_reloj(self, minutos):
        return self.fijar_reloj(self.ahora() + timedelta(minutes=minutos))

    # ================================================================ utilidades internas
    def _siguiente_id(self, tabla, campo):
        return max((fila[campo] for fila in self.t[tabla]), default=0) + 1

    def _buscar(self, tabla, campo, valor, nombre):
        for fila in self.t[tabla]:
            if fila[campo] == valor:
                return fila
        raise ErrorNegocio(f"No existe {nombre} «{valor}».")

    def reserva(self, id_reserva):
        return self._buscar("reservas", "id_reserva", id_reserva, "la reserva")

    def _reserva_de(self, id_cliente, id_reserva):
        r = self.reserva(id_reserva)
        if r["id_cliente"] != id_cliente:
            raise ErrorNegocio("Esa reserva no pertenece a este cliente.")
        return r

    def _estacionamiento_de(self, id_propietario, id_est):
        e = self._buscar("estacionamientos", "id_estacionamiento", id_est, "el estacionamiento")
        if e["id_propietario"] != id_propietario:
            raise ErrorNegocio("Ese estacionamiento no pertenece a este propietario.")
        return e

    def _evento(self, id_reserva, tipo, anterior, nuevo, detalle=""):
        """Agrega una fila al historial."""
        self.t["eventos_reserva"].append({
            "id_evento": self._siguiente_id("eventos_reserva", "id_evento"),
            "fecha_hora": cfg.formato(self.ahora()), "id_reserva": id_reserva, "tipo": tipo,
            "estado_anterior": anterior, "estado_nuevo": nuevo, "detalle": detalle, "origen": self.origen})

    def _transaccion(self, tipo, id_reserva, persona, monto, detalle=""):
        self.t["transacciones"].append({
            "id_transaccion": self._siguiente_id("transacciones", "id_transaccion"),
            "fecha_hora": cfg.formato(self.ahora()), "tipo": tipo, "id_reserva": id_reserva,
            "id_persona": persona, "monto": monto, "detalle": detalle})

    def _cambiar_estado(self, r, nuevo, tipo_evento, detalle=""):
        """Único punto donde cambia el estado de una reserva: verifica que la
        transición esté permitida y deja el evento en el historial."""
        anterior = r["estado"]
        if nuevo not in cfg.TRANSICIONES.get(anterior, ()):
            raise ErrorNegocio(f"Transición no permitida: {anterior} -> {nuevo}.")
        r["estado"] = nuevo
        self._evento(r["id_reserva"], tipo_evento, anterior, nuevo, detalle)

    def pagos_de(self, id_reserva):
        """(total pagado, total devuelto) de una reserva, según sus transacciones."""
        pagado = sum(x["monto"] for x in self.t["transacciones"]
                     if x["id_reserva"] == id_reserva and x["tipo"] in ("pago_reserva", "pago_extension"))
        devuelto = sum(x["monto"] for x in self.t["transacciones"]
                       if x["id_reserva"] == id_reserva and x["tipo"] == "devolucion")
        return pagado, devuelto

    def _pagado(self, id_reserva):
        """Dinero neto que el cliente ha pagado por la reserva (pagos - devoluciones)."""
        pagado, devuelto = self.pagos_de(id_reserva)
        return pagado - devuelto

    def _devolver(self, r, detalle):
        monto = self._pagado(r["id_reserva"])
        if monto > 0:
            self._transaccion("devolucion", r["id_reserva"], r["id_cliente"], monto, detalle)
        return max(monto, 0)

    def _liberar_garantia(self, r, monto=cfg.GARANTIA, detalle=""):
        if monto > 0:
            self._transaccion("garantia_liberada", r["id_reserva"], r["id_cliente"], monto, detalle)

    # ================================================================ agenda y disponibilidad
    @staticmethod
    def _validar_bloques(ini, fin):
        cfg.validar_bloque(ini)
        cfg.validar_bloque(fin)
        if ini >= fin:
            raise ErrorNegocio("La hora de término debe ser posterior a la de inicio.")

    @staticmethod
    def _se_cruzan(fila, ini, fin):
        """¿La fila (ventana o reserva) se superpone con el rango [ini, fin)?"""
        return a_minutos(fila["hora_inicio"]) < fin and ini < a_minutos(fila["hora_fin"])

    @staticmethod
    def _fin_efectivo(r):
        """Hora hasta la que una reserva ocupa el espacio. Si el cliente se fue
        antes (finalizada), el resto del horario queda libre."""
        fin = a_minutos(r["hora_fin"])
        if r["estado"] == "finalizada" and r["salida"] and r["salida"][:10] == r["fecha"]:
            salida = a_minutos(r["salida"][11:16])
            return max(a_minutos(r["hora_inicio"]), min(fin, -(-salida // cfg.BLOQUE_MIN) * cfg.BLOQUE_MIN))
        return fin

    def _ventanas(self, id_est, fecha, tipo=None):
        return [v for v in self.t["disponibilidad"] if v["id_estacionamiento"] == id_est
                and v["fecha"] == fecha and (tipo is None or v["tipo"] == tipo)]

    def _cubierto(self, ventanas, ini, fin):
        """¿Cada bloque de 30 min entre ini y fin está dentro de alguna ventana?"""
        return all(any(a_minutos(v["hora_inicio"]) <= b and b + cfg.BLOQUE_MIN <= a_minutos(v["hora_fin"])
                       for v in ventanas)
                   for b in range(ini, fin, cfg.BLOQUE_MIN))

    def _ocupantes(self, fecha, ini, fin, excluir=None):
        """Reservas que ocupan algún bloque entre ini y fin de esa fecha."""
        return [r for r in self.t["reservas"]
                if r["fecha"] == fecha and r["estado"] in cfg.ESTADOS_OCUPAN and r["id_reserva"] != excluir
                and a_minutos(r["hora_inicio"]) < fin and ini < self._fin_efectivo(r)]

    def _max_simultaneos(self, fecha, ini, fin, excluir=None):
        """Mayor cantidad de vehículos externos al mismo tiempo en ese rango."""
        ocupantes = self._ocupantes(fecha, ini, fin, excluir)
        return max((sum(1 for r in ocupantes if a_minutos(r["hora_inicio"]) <= b < self._fin_efectivo(r))
                    for b in range(ini, fin, cfg.BLOQUE_MIN)), default=0)

    def _cupos_disponibles(self, fecha, ini, fin, excluir_reserva=None, excluir_est=None):
        """Estacionamientos que pueden recibir una reserva en [ini, fin):
        declarados disponibles en todo el rango, sin bloqueo y sin otra reserva."""
        ocupados = {r["id_estacionamiento"] for r in self._ocupantes(fecha, ini, fin, excluir_reserva)}
        libres = []
        for e in self.t["estacionamientos"]:
            id_e = e["id_estacionamiento"]
            if id_e == excluir_est or id_e in ocupados:
                continue
            if not self._cubierto(self._ventanas(id_e, fecha, "disponible"), ini, fin):
                continue
            if any(self._se_cruzan(v, ini, fin) for v in self._ventanas(id_e, fecha, "bloqueado")):
                continue
            libres.append(id_e)
        return libres

    def _motivo_rechazo(self, fecha, ini, fin, excluir=None):
        """None si se puede reservar; si no, el motivo (límite o falta de cupos)."""
        tope = self.limite_de(fecha)
        if self._max_simultaneos(fecha, ini, fin, excluir) >= tope:
            if tope == 0:
                return "la administración cerró las reservas externas de esa fecha"
            fijado = " (tope fijado por la administración)" if tope < cfg.LIMITE_SIMULTANEOS else ""
            return f"se alcanzó el límite de {tope} vehículos externos simultáneos{fijado}"
        if not self._cupos_disponibles(fecha, ini, fin, excluir):
            return "no hay estacionamientos disponibles en ese horario"
        return None

    def _proponer_horario(self, fecha, ini, duracion):
        """Inicio más cercano (mismo día) donde sí habría cupo, o None."""
        inicios = sorted(range(cfg.INICIO_DIA, cfg.FIN_DIA - duracion + 1, cfg.BLOQUE_MIN),
                         key=lambda x: abs(x - ini))
        for i in inicios:
            if i != ini and momento(fecha, i) > self.ahora() and self._motivo_rechazo(fecha, i, i + duracion) is None:
                return i
        return None

    def _mes_cerrado(self, fecha):
        return any(f["mes"] == fecha[:7] for f in self.t["reparto_mensual"])

    # ================================================================ PROPIETARIO
    def estacionamientos_de(self, id_propietario):
        return [e for e in self.t["estacionamientos"] if e["id_propietario"] == id_propietario]

    def ventanas_de(self, id_propietario):
        """Ventanas futuras (disponibles y bloqueadas) de los espacios del propietario."""
        ids = {e["id_estacionamiento"] for e in self.estacionamientos_de(id_propietario)}
        ahora = self.ahora()
        filas = [v for v in self.t["disponibilidad"] if v["id_estacionamiento"] in ids
                 and momento(v["fecha"], a_minutos(v["hora_fin"])) > ahora]
        return sorted(filas, key=lambda v: (v["fecha"], v["hora_inicio"], v["id_ventana"]))

    def reservas_de_estacionamiento(self, id_est):
        return sorted((r for r in self.t["reservas"] if r["id_estacionamiento"] == id_est
                       and r["estado"] in cfg.ESTADOS_ACTIVOS), key=lambda r: (r["fecha"], r["hora_inicio"]))

    def _franja_futura(self, fecha, desde, hasta):
        fecha, ini, fin = cfg.a_fecha(fecha), a_minutos(desde), a_minutos(hasta)
        self._validar_bloques(ini, fin)
        if momento(fecha, fin) <= self.ahora():
            raise ErrorNegocio("Esa franja ya terminó: indique una fecha y hora futuras.")
        return fecha, ini, fin

    def _nueva_ventana(self, id_est, fecha, ini, fin, tipo):
        self.t["disponibilidad"].append({
            "id_ventana": self._siguiente_id("disponibilidad", "id_ventana"), "id_estacionamiento": id_est,
            "fecha": fecha, "hora_inicio": a_texto(ini), "hora_fin": a_texto(fin), "tipo": tipo,
            "creada": cfg.formato(self.ahora()), "origen": self.origen})

    def _horas_disponibles(self, id_est, fecha, ini, fin):
        """Horas del tramo [ini, fin) que hoy están declaradas como disponibles."""
        ventanas = self._ventanas(id_est, fecha, "disponible")
        bloques = sum(1 for b in range(ini, fin, cfg.BLOQUE_MIN)
                      if any(a_minutos(v["hora_inicio"]) <= b and b + cfg.BLOQUE_MIN <= a_minutos(v["hora_fin"])
                             for v in ventanas))
        return bloques * cfg.BLOQUE_MIN / 60

    def _evento_disponibilidad(self, id_propietario, id_est, fecha, ini, fin, accion, horas_oferta, detalle=""):
        """Historial de la oferta: se llama solo cuando la operación ya fue validada."""
        self.t["eventos_disponibilidad"].append({
            "id_evento": self._siguiente_id("eventos_disponibilidad", "id_evento"),
            "fecha_hora": cfg.formato(self.ahora()), "id_estacionamiento": id_est,
            "id_propietario": id_propietario, "fecha": fecha, "hora_inicio": a_texto(ini),
            "hora_fin": a_texto(fin), "accion": accion, "horas_oferta": round(horas_oferta, 2),
            "detalle": detalle, "origen": self.origen})

    def _recortar(self, id_est, fecha, ini, fin, tipo):
        """Quita el tramo [ini, fin) de las ventanas de ese tipo que lo cubren y deja a cada lado
        lo que sigue igual (ej.: disponible 08-18 y bloqueo 10-14 -> disponible 08-10 y 14-18)."""
        for v in self._ventanas(id_est, fecha, tipo):
            if not self._se_cruzan(v, ini, fin):
                continue
            v_ini, v_fin = a_minutos(v["hora_inicio"]), a_minutos(v["hora_fin"])
            if v_ini < ini:
                v["hora_fin"] = a_texto(ini)          # la ventana original conserva el tramo anterior
            else:
                self.t["disponibilidad"].remove(v)
            if fin < v_fin:
                self._nueva_ventana(id_est, fecha, fin, v_fin, tipo)

    def _fusionar(self, id_est, fecha):
        """Une las ventanas contiguas o superpuestas del mismo tipo para que la agenda quede ordenada."""
        for tipo in ("disponible", "bloqueado"):
            anterior = None
            for v in sorted(self._ventanas(id_est, fecha, tipo), key=lambda w: a_minutos(w["hora_inicio"])):
                if anterior and a_minutos(v["hora_inicio"]) <= a_minutos(anterior["hora_fin"]):
                    anterior["hora_fin"] = a_texto(max(a_minutos(anterior["hora_fin"]), a_minutos(v["hora_fin"])))
                    self.t["disponibilidad"].remove(v)
                else:
                    anterior = v

    def declarar_disponibilidad(self, id_propietario, id_est, fecha, desde, hasta):
        """Liberar: el propietario declara una franja en que su espacio queda disponible para terceros.
        Si el tramo estaba bloqueado, se recorta el bloqueo y el tramo pasa a disponible."""
        self._estacionamiento_de(id_propietario, id_est)
        fecha, ini, fin = self._franja_futura(fecha, desde, hasta)
        if self._cubierto(self._ventanas(id_est, fecha, "disponible"), ini, fin):
            raise ErrorNegocio("Ese tramo ya está declarado como disponible.")
        habia_bloqueo = any(self._se_cruzan(v, ini, fin) for v in self._ventanas(id_est, fecha, "bloqueado"))
        nuevas = (fin - ini) / 60 - self._horas_disponibles(id_est, fecha, ini, fin)   # solo lo que antes no estaba ofrecido
        self._recortar(id_est, fecha, ini, fin, "bloqueado")
        self._nueva_ventana(id_est, fecha, ini, fin, "disponible")
        self._fusionar(id_est, fecha)
        self._evento_disponibilidad(id_propietario, id_est, fecha, ini, fin, "declarada", nuevas,
                                    "retiró un bloqueo que se superponía" if habia_bloqueo else "")
        self._guardar()
        mensaje = f"Disponibilidad declarada: {id_est}, {fecha} de {a_texto(ini)} a {a_texto(fin)}."
        return mensaje + (" Se retiró el bloqueo que se superponía." if habia_bloqueo else "")

    def _validar_contingencia(self, id_est, fecha, ini, fin, emergencia, ventanas_restantes=None):
        """Reservas activas que se verían afectadas por bloquear/quitar [ini, fin) y
        regla de preaviso: con reserva confirmada se exigen 24 h, salvo emergencia."""
        afectadas = [r for r in self._ocupantes(fecha, ini, fin)
                     if r["id_estacionamiento"] == id_est and r["estado"] in cfg.ESTADOS_ACTIVOS]
        if ventanas_restantes is not None:    # al quitar una ventana, otras pueden seguir cubriendo
            afectadas = [r for r in afectadas if not self._cubierto(
                ventanas_restantes, a_minutos(r["hora_inicio"]), a_minutos(r["hora_fin"]))]
        if not emergencia:
            if any(r["estado"] == "en uso" for r in afectadas):
                raise ErrorNegocio("Hay un vehículo en uso en ese horario. Si es una emergencia, use «Bloquear por "
                                   "emergencia»: se registra una incidencia y la administración la resuelve en terreno.")
            for r in afectadas:
                if momento(r["fecha"], a_minutos(r["hora_inicio"])) - self.ahora() < timedelta(hours=cfg.ANTICIPACION_HORAS):
                    raise ErrorNegocio(
                        f"La reserva {r['id_reserva']} ({r['fecha']} {r['hora_inicio']}) comienza en menos de "
                        f"{cfg.ANTICIPACION_HORAS} horas: un cambio planificado exige ese preaviso. "
                        f"Si es una emergencia, use «Bloquear por emergencia».")
        return afectadas

    def _ejecutar_contingencia(self, afectadas, motivo):
        """Reservas aún no ingresadas: se liberan y se reubican (o se devuelve el 100 %).
        Vehículo ya en uso: no se mueve solo, se abre una incidencia para resolverla en terreno."""
        avisos = []
        for r in afectadas:
            if r["estado"] == "en uso":
                avisos.append(self._abrir_incidencia(r, motivo))
                continue
            self._evento(r["id_reserva"], "liberacion_propietario", r["estado"], r["estado"], motivo)
            avisos.append(self._reubicar(r, motivo))
        return avisos

    def _abrir_incidencia(self, r, motivo):
        id_incidencia = self._siguiente_id("incidencias", "id_incidencia")
        self.t["incidencias"].append({
            "id_incidencia": id_incidencia, "fecha_hora": cfg.formato(self.ahora()),
            "tipo": "emergencia_vehiculo_en_uso", "id_reserva": r["id_reserva"],
            "id_estacionamiento": r["id_estacionamiento"], "estado": "abierta", "resuelta": "", "resolucion": "",
            "detalle": f"{motivo}: el vehículo de la reserva {r['id_reserva']} sigue en {r['id_estacionamiento']}"})
        self._evento(r["id_reserva"], "incidencia", r["estado"], r["estado"], motivo)
        return (f"Incidencia {id_incidencia} registrada: hay un vehículo en uso en {r['id_estacionamiento']} "
                f"(reserva {r['id_reserva']}). El sistema no lo reubica; la administración lo resuelve en terreno.")

    def incidencias_abiertas(self):
        return [i for i in self.t["incidencias"] if i["estado"] == "abierta"]

    def _cerrar_incidencia(self, i, resolucion):
        i["estado"], i["resuelta"], i["resolucion"] = "resuelta", cfg.formato(self.ahora()), resolucion
        self._evento(i["id_reserva"], "incidencia_resuelta", "", "", resolucion)

    def resolver_incidencia(self, id_incidencia, resolucion):
        """Administrador: marca una incidencia operativa como resuelta e indica cómo se resolvió."""
        i = self._buscar("incidencias", "id_incidencia", id_incidencia, "la incidencia")
        if i["estado"] != "abierta":
            raise ErrorNegocio("Esa incidencia ya fue resuelta.")
        self._cerrar_incidencia(i, resolucion)
        self._guardar()
        return f"Incidencia {id_incidencia} resuelta: {resolucion}."

    def bloquear_espacio(self, id_propietario, id_est, fecha, desde, hasta, emergencia=False):
        """Bloquear: el propietario reserva su espacio para uso personal. Si hay reservas
        de terceros se aplican las reglas de contingencia. Devuelve una lista de avisos."""
        self._estacionamiento_de(id_propietario, id_est)
        fecha, ini, fin = self._franja_futura(fecha, desde, hasta)
        for v in self._ventanas(id_est, fecha, "bloqueado"):
            if self._se_cruzan(v, ini, fin):
                raise ErrorNegocio(f"Ya existe un bloqueo ({v['hora_inicio']}-{v['hora_fin']}) que se superpone.")
        afectadas = self._validar_contingencia(id_est, fecha, ini, fin, emergencia)
        quitadas = self._horas_disponibles(id_est, fecha, ini, fin)           # oferta que deja de estar disponible
        self._recortar(id_est, fecha, ini, fin, "disponible")
        self._nueva_ventana(id_est, fecha, ini, fin, "bloqueado")
        self._fusionar(id_est, fecha)
        self._evento_disponibilidad(id_propietario, id_est, fecha, ini, fin,
                                    "bloqueada_emergencia" if emergencia else "bloqueada", -quitadas,
                                    f"{len(afectadas)} reserva(s) afectada(s)" if afectadas else "")
        motivo = "emergencia del propietario" if emergencia else "bloqueo planificado del propietario"
        avisos = [f"Bloqueo registrado: {id_est}, {fecha} de {a_texto(ini)} a {a_texto(fin)}."]
        avisos += self._ejecutar_contingencia(afectadas, motivo)
        self._guardar()
        return avisos

    def quitar_ventana(self, id_propietario, id_ventana):
        """Quitar un bloqueo devuelve el tramo a disponible (inmediato). Quitar una disponibilidad
        con reservas sigue la regla de 24 h de preaviso. Devuelve una lista de avisos."""
        v = self._buscar("disponibilidad", "id_ventana", id_ventana, "la ventana")
        self._estacionamiento_de(id_propietario, v["id_estacionamiento"])
        if v["tipo"] == "bloqueado":
            tramo = f"{v['hora_inicio']}-{v['hora_fin']}"
            ini, fin = a_minutos(v["hora_inicio"]), a_minutos(v["hora_fin"])
            v["tipo"] = "disponible"
            self._fusionar(v["id_estacionamiento"], v["fecha"])
            self._evento_disponibilidad(id_propietario, v["id_estacionamiento"], v["fecha"], ini, fin,
                                        "desbloqueada", (fin - ini) / 60)
            self._guardar()
            return [f"Bloqueo retirado: el tramo {tramo} vuelve a estar disponible."]
        restantes = [w for w in self._ventanas(v["id_estacionamiento"], v["fecha"], "disponible") if w is not v]
        afectadas = self._validar_contingencia(v["id_estacionamiento"], v["fecha"], a_minutos(v["hora_inicio"]),
                                               a_minutos(v["hora_fin"]), False, restantes)
        self.t["disponibilidad"].remove(v)
        ini, fin = a_minutos(v["hora_inicio"]), a_minutos(v["hora_fin"])
        self._evento_disponibilidad(id_propietario, v["id_estacionamiento"], v["fecha"], ini, fin, "retirada",
                                    -(fin - ini) / 60, f"{len(afectadas)} reserva(s) afectada(s)" if afectadas else "")
        avisos = self._ejecutar_contingencia(afectadas, "el propietario retiró su disponibilidad")
        self._guardar()
        return [f"Ventana {id_ventana} eliminada."] + avisos

    def saldo_propietario(self, id_propietario):
        """(acumulado, retirado, disponible) del fondo de propietarios ya liquidado."""
        acumulado = sum(f["monto"] for f in self.t["reparto_mensual"]
                        if f["beneficiario"] == "propietario" and f["id_propietario"] == id_propietario)
        retirado = sum(x["monto"] for x in self.t["transacciones"]
                       if x["tipo"] == "retiro" and x["id_persona"] == id_propietario)
        return acumulado, retirado, acumulado - retirado

    def liquidaciones_de(self, id_propietario):
        return [f for f in self.t["reparto_mensual"]
                if f["beneficiario"] == "propietario" and f["id_propietario"] == id_propietario]

    def retirar_saldo(self, id_propietario, monto):
        """Orden de retiro (simulada) hacia la cuenta registrada del propietario."""
        _, _, disponible = self.saldo_propietario(id_propietario)
        if monto <= 0:
            raise ErrorNegocio("El monto a retirar debe ser mayor que cero.")
        if monto > disponible:
            raise ErrorNegocio(f"Saldo insuficiente: disponible {pesos(disponible)}.")
        p = self._buscar("propietarios", "id_propietario", id_propietario, "el propietario")
        self._transaccion("retiro", None, id_propietario, monto, f"hacia: {p['cuenta_retiro']}")
        self._guardar()
        return f"Retiro de {pesos(monto)} registrado. Saldo disponible: {pesos(disponible - monto)}."

    # ================================================================ CLIENTE
    def reservas_de_cliente(self, id_cliente):
        return sorted((r for r in self.t["reservas"] if r["id_cliente"] == id_cliente),
                      key=lambda r: (r["fecha"], r["hora_inicio"], r["id_reserva"]))

    def solicitar_reserva(self, id_cliente, fecha, hora_inicio, horas):
        """Reservar: el cliente solicita fecha, hora de inicio y duración (2 a 8 h).
        Se valida de inmediato; el espacio lo asigna después la administración."""
        self._buscar("clientes", "id_cliente", id_cliente, "el cliente")
        fecha, ini = cfg.a_fecha(fecha), a_minutos(hora_inicio)
        if horas * 2 != int(horas * 2):
            raise ErrorNegocio("La duración debe ser en múltiplos de media hora (por ejemplo 2 o 2,5).")
        if not cfg.MIN_HORAS_RESERVA <= horas <= cfg.MAX_HORAS_RESERVA:
            raise ErrorNegocio(f"La duración debe estar entre {cfg.MIN_HORAS_RESERVA} y {cfg.MAX_HORAS_RESERVA} horas.")
        fin = ini + int(horas * 60)
        self._validar_bloques(ini, fin)
        if momento(fecha, ini) <= self.ahora():
            raise ErrorNegocio("La reserva debe comenzar en el futuro.")
        if self._mes_cerrado(fecha):
            raise ErrorNegocio("El mes de esa fecha ya fue cerrado: no admite nuevas reservas.")
        for r in self.reservas_de_cliente(id_cliente):
            if (r["fecha"] == fecha and r["estado"] in ("solicitada",) + cfg.ESTADOS_ACTIVOS
                    and self._se_cruzan(r, ini, fin)):
                raise ErrorNegocio(f"Ya tiene la reserva {r['id_reserva']} en ese horario ({r['hora_inicio']}-{r['hora_fin']}).")

        motivo = self._motivo_rechazo(fecha, ini, fin)
        if motivo:      # el rechazo queda registrado en el historial
            self._evento(None, "rechazo", "", "", f"cliente {id_cliente}, {fecha} {a_texto(ini)}-{a_texto(fin)}: {motivo}")
            self._guardar()
            alternativa = self._proponer_horario(fecha, ini, fin - ini)
            sugerencia = (f" Horario alternativo con cupo: {a_texto(alternativa)} a {a_texto(alternativa + fin - ini)}."
                          if alternativa is not None else "")
            raise ErrorNegocio(f"Solicitud rechazada: {motivo}.{sugerencia}")

        r = {"id_reserva": self._siguiente_id("reservas", "id_reserva"), "id_estacionamiento": "",
             "id_propietario": "", "id_cliente": id_cliente, "fecha": fecha, "hora_inicio": a_texto(ini),
             "hora_fin": a_texto(fin), "estado": "solicitada", "valor": int(horas * cfg.TARIFA_HORA),
             "entrada": "", "salida": "", "horas_computables": 0.0, "cobro_exceso": 0,
             "creada": cfg.formato(self.ahora()), "origen": self.origen}
        self.t["reservas"].append(r)
        self._evento(r["id_reserva"], "solicitud", "", "solicitada", f"{fecha} {r['hora_inicio']}-{r['hora_fin']}")
        self._guardar()
        return r

    def cancelar_reserva(self, id_cliente, id_reserva):
        """Cancelar: con 24 h o más de anticipación se devuelve el 100 %; con menos,
        se libera el cupo sin devolución ni multa. La garantía siempre se libera."""
        r = self._reserva_de(id_cliente, id_reserva)
        if r["estado"] not in ("solicitada", "confirmada", "reubicada"):
            raise ErrorNegocio(f"No se puede cancelar una reserva en estado «{r['estado']}». "
                               f"(Si está en uso, use «Liberar espacio».)")
        if r["estado"] == "solicitada":
            self._cambiar_estado(r, "cancelada", "cancelacion", "solicitud sin pago ni espacio asignado")
            mensaje = "Solicitud cancelada. No había pago que devolver."
        else:
            anticipacion = momento(r["fecha"], a_minutos(r["hora_inicio"])) - self.ahora()
            if anticipacion >= timedelta(hours=cfg.ANTICIPACION_HORAS):
                devuelto = self._devolver(r, "cancelación con 24 h o más de anticipación")
                detalle = f"con 24 h o más de anticipación: devolución del 100 % ({pesos(devuelto)})"
            else:
                devuelto = 0
                detalle = "con menos de 24 h: sin devolución ni multa adicional"
            self._liberar_garantia(r, detalle="cancelación del cliente")
            self._cambiar_estado(r, "cancelada", "cancelacion", detalle)
            mensaje = f"Reserva cancelada {detalle}. Garantía de {pesos(cfg.GARANTIA)} liberada."
        self._guardar()
        return mensaje

    def registrar_ingreso(self, id_cliente, id_reserva):
        """Simula el escaneo del QR en el portón: la reserva pasa a «en uso»."""
        self.procesar_inasistencias()
        r = self._reserva_de(id_cliente, id_reserva)
        if r["estado"] not in ("confirmada", "reubicada"):
            raise ErrorNegocio(f"No se puede ingresar con una reserva en estado «{r['estado']}».")
        ahora = self.ahora()
        if ahora < momento(r["fecha"], a_minutos(r["hora_inicio"])):
            raise ErrorNegocio(f"La franja reservada comienza a las {r['hora_inicio']}.")
        if ahora >= momento(r["fecha"], a_minutos(r["hora_fin"])):
            raise ErrorNegocio("La franja reservada ya terminó.")
        r["entrada"] = cfg.formato(ahora)
        self._cambiar_estado(r, "en uso", "ingreso", f"ingreso al estacionamiento {r['id_estacionamiento']}")
        self._guardar()
        return f"Ingreso registrado en {r['id_estacionamiento']} a las {a_texto(ahora.hour * 60 + ahora.minute)}."

    def registrar_salida(self, id_cliente, id_reserva):
        """Liberar: el cliente marca su salida. Cierra las horas efectivamente utilizadas,
        calcula las computables y aplica el cobro por exceso si corresponde."""
        r = self._reserva_de(id_cliente, id_reserva)
        if r["estado"] != "en uso":
            raise ErrorNegocio("Solo se puede liberar una reserva «en uso» (primero registre el ingreso).")
        ahora = self.ahora()
        inicio, fin = momento(r["fecha"], a_minutos(r["hora_inicio"])), momento(r["fecha"], a_minutos(r["hora_fin"]))
        entrada = cfg.a_datetime(r["entrada"])
        usado = max(timedelta(0), min(ahora, fin) - max(entrada, inicio))
        computables = round(usado.total_seconds() / 3600, 2)
        exceso_min = max(0, int((ahora - (fin + timedelta(minutes=cfg.MARGEN_SALIDA_MIN))).total_seconds() // 60))
        cobro = round(cfg.TARIFA_EXCESO_HORA * exceso_min / 60)

        r["salida"], r["horas_computables"], r["cobro_exceso"] = cfg.formato(ahora), computables, cobro
        mensaje = f"Salida registrada. Horas computables: {computables:g}."
        if cobro == 0:
            self._liberar_garantia(r, detalle="sin cobros pendientes")
            mensaje += f" Sin cobro adicional; garantía de {pesos(cfg.GARANTIA)} liberada."
        else:
            # El exceso compensa al residente afectado: NO entra a la bolsa común.
            self._transaccion("cobro_exceso", r["id_reserva"], id_cliente, cobro,
                              f"{exceso_min} min de exceso a {pesos(cfg.TARIFA_EXCESO_HORA)}/h")
            mensaje += f" Exceso de {exceso_min} min: cobro adicional {pesos(cobro)}."
            if cobro < cfg.GARANTIA:
                self._liberar_garantia(r, cfg.GARANTIA - cobro, "saldo de la garantía")
                mensaje += f" Se descuenta de la garantía; se liberan {pesos(cfg.GARANTIA - cobro)}."
            elif cobro > cfg.GARANTIA:
                self._transaccion("cobro_medio_pago", r["id_reserva"], id_cliente, cobro - cfg.GARANTIA,
                                  "diferencia sobre la garantía")
                mensaje += f" Supera la garantía: se cobran {pesos(cobro - cfg.GARANTIA)} al medio de pago."
        tipo = "liberacion" if ahora < fin else "finalizacion"
        self._cambiar_estado(r, "finalizada", tipo, f"computables {computables:g} h; exceso {exceso_min} min; cobro {pesos(cobro)}")
        for i in self.incidencias_abiertas():
            if i["id_reserva"] == r["id_reserva"]:
                self._cerrar_incidencia(i, "el vehículo salió del estacionamiento (salida registrada)")
        self._guardar()
        return mensaje

    def extender_reserva(self, id_cliente, id_reserva, horas_extra):
        """Extensión: agrega tiempo antes del término, solo si el mismo espacio
        sigue disponible, no hay otra reserva después y no se supera el límite ni las 8 h."""
        r = self._reserva_de(id_cliente, id_reserva)
        if r["estado"] not in cfg.ESTADOS_ACTIVOS:
            raise ErrorNegocio(f"No se puede extender una reserva en estado «{r['estado']}».")
        if horas_extra <= 0 or horas_extra * 2 != int(horas_extra * 2):
            raise ErrorNegocio("La extensión debe ser en múltiplos de media hora (por ejemplo 1 o 1,5).")
        fecha, ini, fin = r["fecha"], a_minutos(r["hora_inicio"]), a_minutos(r["hora_fin"])
        if self.ahora() >= momento(fecha, fin):
            raise ErrorNegocio("La extensión debe solicitarse antes del término de la reserva.")
        nuevo_fin = fin + int(horas_extra * 60)
        if nuevo_fin - ini > cfg.MAX_HORAS_RESERVA * 60:
            raise ErrorNegocio(f"La reserva no puede superar las {cfg.MAX_HORAS_RESERVA} horas en total.")
        if nuevo_fin > cfg.FIN_DIA:
            raise ErrorNegocio("La extensión no puede pasar de las 24:00.")

        id_est = r["id_estacionamiento"]
        motivo = None
        if any(self._se_cruzan(v, fin, nuevo_fin) for v in self._ventanas(id_est, fecha, "bloqueado")):
            motivo = "el propietario bloqueó ese tramo"
        elif not self._cubierto(self._ventanas(id_est, fecha, "disponible"), fin, nuevo_fin):
            motivo = "el propietario no declaró disponible ese tramo"
        elif any(o["id_estacionamiento"] == id_est for o in self._ocupantes(fecha, fin, nuevo_fin, r["id_reserva"])):
            motivo = "el espacio tiene otra reserva posterior"
        elif self._max_simultaneos(fecha, fin, nuevo_fin, r["id_reserva"]) >= self.limite_de(fecha):
            motivo = f"se alcanzaría el límite de {self.limite_de(fecha)} vehículos simultáneos"
        if motivo:
            self._evento(r["id_reserva"], "rechazo_extension", r["estado"], r["estado"], motivo)
            self._guardar()
            raise ErrorNegocio(f"Extensión rechazada: {motivo}.")

        adicional = int(horas_extra * cfg.TARIFA_HORA)
        r["hora_fin"], r["valor"] = a_texto(nuevo_fin), r["valor"] + adicional
        self._transaccion("pago_extension", r["id_reserva"], id_cliente, adicional, f"{horas_extra:g} h adicionales")
        self._evento(r["id_reserva"], "extension", r["estado"], r["estado"],
                     f"término {a_texto(fin)} -> {a_texto(nuevo_fin)}; +{pesos(adicional)}")
        self._guardar()
        return f"Reserva extendida hasta las {a_texto(nuevo_fin)}. Cobro adicional: {pesos(adicional)}."

    def procesar_inasistencias(self):
        """Sin ingreso a los 30 min del inicio: la reserva pasa a «no utilizada», se
        libera el espacio, no hay devolución y se libera la garantía."""
        avisos, ahora = [], self.ahora()
        for r in self.t["reservas"]:
            if (r["estado"] in ("confirmada", "reubicada") and ahora >= momento(r["fecha"], a_minutos(r["hora_inicio"]))
                    + timedelta(minutes=cfg.ESPERA_INASISTENCIA_MIN)):
                self._cambiar_estado(r, "no utilizada", "inasistencia",
                                     f"sin ingreso a los {cfg.ESPERA_INASISTENCIA_MIN} min del inicio; sin devolución")
                self._liberar_garantia(r, detalle="inasistencia")
                avisos.append(f"Reserva {r['id_reserva']} ({r['id_cliente']}): inasistencia, pasó a «no utilizada».")
        if avisos:
            self._guardar()
        return avisos

    # ================================================================ ADMINISTRADOR
    def pendientes(self):
        return [r for r in self.t["reservas"] if r["estado"] == "solicitada"]

    def reservas_reasignables(self):
        return [r for r in self.t["reservas"] if r["estado"] in ("confirmada", "reubicada")]

    def asignar_reserva(self, id_reserva):
        """Asignar: sortea al azar un espacio entre los disponibles y confirma la reserva
        (registra pago y garantía). Devuelve (éxito, mensaje)."""
        r = self.reserva(id_reserva)
        if r["estado"] != "solicitada":
            raise ErrorNegocio("Solo se pueden asignar reservas en estado «solicitada».")
        fecha, ini, fin = r["fecha"], a_minutos(r["hora_inicio"]), a_minutos(r["hora_fin"])
        if momento(fecha, ini) <= self.ahora():
            motivo = "la hora de inicio ya pasó"
        else:
            motivo = self._motivo_rechazo(fecha, ini, fin)      # vuelve a validar límite y cupos
        if motivo:
            self._cambiar_estado(r, "cancelada", "rechazo", f"no se pudo asignar: {motivo}")
            self._guardar()
            return False, f"Reserva {id_reserva} rechazada: {motivo}. No hubo cobro."

        candidatos = self._cupos_disponibles(fecha, ini, fin)
        elegido = random.choice(candidatos)                     # sorteo aleatorio
        r["id_estacionamiento"] = elegido
        r["id_propietario"] = self._buscar("estacionamientos", "id_estacionamiento", elegido, "el estacionamiento")["id_propietario"]
        self._cambiar_estado(r, "confirmada", "asignacion",
                             f"candidatos: {', '.join(candidatos)}; sorteado: {elegido}")
        self._transaccion("pago_reserva", id_reserva, r["id_cliente"], r["valor"], f"{fecha} {r['hora_inicio']}-{r['hora_fin']}")
        self._transaccion("garantia_retenida", id_reserva, r["id_cliente"], cfg.GARANTIA, "retención preventiva")
        self._guardar()
        return True, (f"Reserva {id_reserva} confirmada en {elegido} (sorteo entre {len(candidatos)} disponibles). "
                      f"Pago {pesos(r['valor'])} y garantía {pesos(cfg.GARANTIA)} registrados.")

    def reasignar_reserva(self, id_reserva, motivo):
        """Reasignar: mueve la reserva a otro espacio compatible ante una emergencia del
        propietario o una ocupación indebida; si no hay alternativa, devuelve el 100 %."""
        r = self.reserva(id_reserva)
        if r["estado"] not in ("confirmada", "reubicada"):
            raise ErrorNegocio(f"No se puede reasignar una reserva en estado «{r['estado']}».")
        mensaje = self._reubicar(r, motivo)
        self._guardar()
        return mensaje

    def _reubicar(self, r, motivo):
        """Busca otro espacio que cubra todo el período: sin solapes, con disponibilidad
        y sin bloqueo. Si existe, sortea uno; si no, cancela por contingencia con devolución."""
        fecha, ini, fin = r["fecha"], a_minutos(r["hora_inicio"]), a_minutos(r["hora_fin"])
        anterior = r["id_estacionamiento"]
        candidatos = self._cupos_disponibles(fecha, ini, fin, excluir_reserva=r["id_reserva"], excluir_est=anterior)
        if candidatos:
            elegido = random.choice(candidatos)
            r["id_estacionamiento"] = elegido
            r["id_propietario"] = self._buscar("estacionamientos", "id_estacionamiento", elegido, "el estacionamiento")["id_propietario"]
            self._cambiar_estado(r, "reubicada", "reasignacion",
                                 f"{motivo}: {anterior} -> {elegido} (candidatos: {', '.join(candidatos)})")
            return f"Reserva {r['id_reserva']} reubicada de {anterior} a {elegido} ({motivo})."
        devuelto = self._devolver(r, f"sin alternativa: {motivo}")
        self._liberar_garantia(r, detalle="cancelada por contingencia")
        self._cambiar_estado(r, "cancelada por contingencia", "cancelacion_contingencia",
                             f"{motivo}: sin espacio alternativo; devolución del 100 % ({pesos(devuelto)})")
        return (f"Reserva {r['id_reserva']}: no hay espacio alternativo ({motivo}). "
                f"Cancelada por contingencia con devolución del 100 % ({pesos(devuelto)}).")

    # ---- control del límite de capacidad simultánea
    def limite_de(self, fecha):
        """Tope de vehículos externos simultáneos de esa fecha: el fijado por la administración o el general."""
        for f in self.t["limites_operativos"]:
            if f["fecha"] == fecha:
                return f["tope"]
        return cfg.LIMITE_SIMULTANEOS

    def fijar_limite(self, fecha, tope, motivo=""):
        """Decisión del administrador: fija el tope de vehículos externos simultáneos de una fecha
        (de 0 al límite general). No cancela reservas ya confirmadas; solo rechaza nuevas solicitudes
        al alcanzarlo. Con el límite general se elimina el tope fijado."""
        fecha = cfg.a_fecha(fecha)
        if not 0 <= tope <= cfg.LIMITE_SIMULTANEOS:
            raise ErrorNegocio(f"El tope debe estar entre 0 y {cfg.LIMITE_SIMULTANEOS}.")
        if fecha < self.ahora().strftime(cfg.FORMATO_FECHA):
            raise ErrorNegocio("No se puede fijar un tope para una fecha pasada.")
        anterior = self.limite_de(fecha)
        self.t["limites_operativos"] = [f for f in self.t["limites_operativos"] if f["fecha"] != fecha]
        if tope < cfg.LIMITE_SIMULTANEOS:
            self.t["limites_operativos"].append({"fecha": fecha, "tope": tope, "motivo": motivo,
                                                 "creado": cfg.formato(self.ahora())})
        self._evento(None, "limite_operativo", "", "",
                     f"{fecha}: tope de {anterior} a {tope}" + (f"; motivo: {motivo}" if motivo else ""))
        self._guardar()
        mensaje = f"Tope del {fecha}: {tope} vehículo{'' if tope == 1 else 's'} externo{'' if tope == 1 else 's'} simultáneo{'' if tope == 1 else 's'}."
        ya_hay = self._max_simultaneos(fecha, cfg.INICIO_DIA, cfg.FIN_DIA)
        if ya_hay > tope:
            mensaje += (f" Ya hay hasta {ya_hay} reservas simultáneas ese día: no se cancelan, pero no se "
                        f"aceptarán nuevas solicitudes en esos horarios.")
        return mensaje

    def limites_fijados(self):
        return sorted(self.t["limites_operativos"], key=lambda f: f["fecha"], reverse=True)

    def disponibilidad_horario(self, fecha, desde, hasta):
        """Estacionamientos libres para reservar en todo el horario indicado y cuántas reservas
        más admite el límite simultáneo. Devuelve (lista de espacios, cupos restantes por el límite)."""
        fecha, ini, fin = cfg.a_fecha(fecha), a_minutos(desde), a_minutos(hasta)
        self._validar_bloques(ini, fin)
        libres = self._cupos_disponibles(fecha, ini, fin)
        restantes = max(0, self.limite_de(fecha) - self._max_simultaneos(fecha, ini, fin))
        return libres, restantes

    def libres_ahora(self):
        """Bloque de 30 minutos en que está el reloj y los estacionamientos libres en él.
        Devuelve (texto del bloque, lista de espacios)."""
        ahora = self.ahora()
        minutos = ahora.hour * 60 + ahora.minute
        ini = minutos - minutos % cfg.BLOQUE_MIN
        if not cfg.INICIO_DIA <= ini < cfg.FIN_DIA:
            return a_texto(ini), []
        libres, _ = self.disponibilidad_horario(ahora.strftime(cfg.FORMATO_FECHA), a_texto(ini),
                                                a_texto(ini + cfg.BLOQUE_MIN))
        return a_texto(ini), libres

    def vehiculos_en_recinto(self):
        """Vehículos externos dentro del recinto en este momento (reservas «en uso»)."""
        return sum(1 for r in self.t["reservas"] if r["estado"] == "en uso")

    def capacidad_del_dia(self, fecha):
        """[(hora del bloque, reservas simultáneas)] para los bloques con al menos una reserva."""
        fecha = cfg.a_fecha(fecha)
        filas = []
        for b in range(cfg.INICIO_DIA, cfg.FIN_DIA, cfg.BLOQUE_MIN):
            n = sum(1 for r in self._ocupantes(fecha, b, b + cfg.BLOQUE_MIN) if a_minutos(r["hora_inicio"]) <= b < self._fin_efectivo(r))
            if n:
                filas.append((a_texto(b), n))
        return filas

    def rechazos_recientes(self, cantidad=5):
        return [e for e in self.t["eventos_reserva"] if e["tipo"] == "rechazo"][-cantidad:]

    # ---- cierre mensual
    def cerrar_mes(self, mes):
        """Suma los pagos del mes (la bolsa común) y la reparte: 60 % a propietarios según
        horas computables, 20 % administración (15 % gestión + 5 % mantenimiento), 10 %
        operador y 10 % reinversión. El exceso y la garantía no entran a la bolsa."""
        try:
            datetime.strptime(mes, "%Y-%m")
        except ValueError:
            raise ErrorNegocio("Mes inválido: use el formato AAAA-MM (por ejemplo 2026-10).")
        if any(f["mes"] == mes for f in self.t["reparto_mensual"]):
            raise ErrorNegocio(f"El mes {mes} ya fue cerrado.")
        del_mes = [r for r in self.t["reservas"] if r["fecha"].startswith(mes)]
        if not del_mes:
            raise ErrorNegocio(f"No hay reservas en {mes}.")
        abiertas = [str(r["id_reserva"]) for r in del_mes if r["estado"] in ("solicitada",) + cfg.ESTADOS_ACTIVOS]
        if abiertas:
            raise ErrorNegocio(f"Hay reservas sin cerrar en {mes} (N° {', '.join(abiertas)}): "
                               f"deben finalizar o cancelarse antes del cierre.")

        ids = {r["id_reserva"] for r in del_mes}
        bolsa = sum(x["monto"] if x["tipo"] in ("pago_reserva", "pago_extension") else -x["monto"]
                    for x in self.t["transacciones"]
                    if x["id_reserva"] in ids and x["tipo"] in ("pago_reserva", "pago_extension", "devolucion"))
        if bolsa <= 0:
            raise ErrorNegocio(f"No hay ingresos que repartir en {mes}.")
        horas = {}
        for r in del_mes:
            if r["estado"] == "finalizada" and r["horas_computables"] > 0:
                horas[r["id_estacionamiento"]] = horas.get(r["id_estacionamiento"], 0) + r["horas_computables"]
        total_horas = sum(horas.values())

        filas = []
        fondo = round(bolsa * cfg.PORC_PROPIETARIOS)
        # Ingreso del propietario = Fondo × (horas de su estacionamiento / total de horas).
        # Los pesos que sobran por redondeo se reparten según los mayores decimales,
        # así la suma de los montos coincide exactamente con la bolsa.
        brutos = {est: fondo * h / total_horas for est, h in horas.items()}
        montos = {est: int(v) for est, v in brutos.items()}
        for est in sorted(brutos, key=lambda e: brutos[e] - montos[e], reverse=True)[:fondo - sum(montos.values())]:
            montos[est] += 1
        for est in sorted(horas):
            propietario = self._buscar("estacionamientos", "id_estacionamiento", est, "el estacionamiento")["id_propietario"]
            filas.append({"mes": mes, "beneficiario": "propietario", "id_propietario": propietario,
                          "id_estacionamiento": est, "horas_computables": round(horas[est], 2), "monto": montos[est]})
        otros = {nombre: round(bolsa * porcentaje) for nombre, porcentaje in cfg.REPARTO_RESTO[:-1]}
        otros[cfg.REPARTO_RESTO[-1][0]] = bolsa - fondo - sum(otros.values())      # el último absorbe el redondeo
        for beneficiario, monto in otros.items():
            filas.append({"mes": mes, "beneficiario": beneficiario, "id_propietario": "", "id_estacionamiento": "",
                          "horas_computables": None, "monto": monto})
        if not horas:      # sin horas computables no hay base para repartir el fondo
            filas.append({"mes": mes, "beneficiario": "fondo_propietarios_sin_distribuir", "id_propietario": "",
                          "id_estacionamiento": "", "horas_computables": 0.0, "monto": fondo})
        self.t["reparto_mensual"].extend(filas)
        self._guardar()
        return {"bolsa": bolsa, "fondo": fondo, "total_horas": total_horas, "filas": filas}
