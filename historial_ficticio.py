"""Historial ficticio de demostración.

Simula ~11 semanas de operación (días hábiles desde INICIO_HISTORIAL hasta el día anterior al
reloj de demostración) llamando a los mismos métodos que usa la interfaz: declarar y bloquear
disponibilidad, solicitar, asignar, ingresar, salir, cancelar y extender reservas, emergencias de
propietarios, topes del administrador, cierres mensuales y retiros de saldo.

Nada se inserta "a mano": reservas, eventos, transacciones y repartos salen de las reglas reales,
por lo que son coherentes entre sí. Todo lo creado aquí queda con origen = "ficticio" para
distinguirlo de lo que se haga después en el sistema ("en vivo").

La simulación es determinista (semilla fija) y avanza por orden cronológico con una cola de acciones.
"""
import heapq
import itertools
import math
import random
from datetime import date, datetime, time, timedelta

import almacenamiento as alm
import config as cfg
from config import ErrorNegocio, a_minutos, a_texto, momento
from sistema import Sistema

INICIO_HISTORIAL = date(2026, 9, 1)
SEMILLA = 2026

# Demanda: reservas solicitadas por día hábil (lun..vie) antes de aplicar tendencia y días especiales.
# Martes y miércoles concentran más demanda y el viernes menos (mismo patrón que el análisis del Hito 1).
DEMANDA_BASE = {0: 26, 1: 30, 2: 30, 3: 28, 4: 21}
FACTOR_DEMANDA = 2.4                           # calibrado para una utilización cercana al 40 % de la oferta
TENDENCIA = (0.75, 1.10)                       # la demanda crece durante el período (adopción del servicio)
DIAS_ALTA_DEMANDA = {date(2026, 9, 23): 2.3, date(2026, 10, 14): 2.3,
                     date(2026, 10, 28): 2.3, date(2026, 11, 11): 2.3}
DIAS_CON_TOPE = {date(2026, 10, 8): 8, date(2026, 11, 5): 8}   # el administrador baja el tope por un evento

ANTICIPACION_SOLICITUD = ([0, 1, 2, 3], [15, 35, 30, 20])      # días de anticipación con que se reserva
DURACIONES = ([2, 2.5, 3, 3.5, 4, 5, 6, 8], [22, 8, 20, 8, 17, 9, 11, 5])
PROB_CANCELA, PROB_INASISTENCIA, PROB_EXTENSION = 0.12, 0.07, 0.10
PROB_EMERGENCIA = 0.12            # por cada revisión (11:00 y 14:00) de un día hábil
PROB_BLOQUEO_PLANIFICADO = 0.03   # por espacio y día
PROB_RETIRO_VENTANA = 0.015       # por espacio y día
PROB_NO_OFRECE = 0.10             # el propietario no ofrece su espacio ese día

# Ventana base de cada espacio (igual que en la Entrega 2): E01-E12 de 08:00 a 20:00 y E13-E20 de 10:00 a 18:00.
def ventana_base(numero):
    return (8 * 60, 20 * 60) if numero <= 12 else (10 * 60, 18 * 60)


class Cola:
    """Cola de acciones ordenadas por hora. Cada acción puede agendar otras más adelante."""

    def __init__(self, s):
        self.s, self.pila, self.contador = s, [], itertools.count()

    def agendar(self, cuando, accion, estricta=False):
        """estricta=True: si la acción falla con ErrorNegocio es un error del generador, no se ignora."""
        cuando = max(cuando, self.s.reloj + timedelta(minutes=1))
        heapq.heappush(self.pila, (cuando, next(self.contador), accion, estricta))

    def correr(self):
        while self.pila:
            cuando, _, accion, estricta = heapq.heappop(self.pila)
            self.s.reloj = max(cuando, self.s.reloj)
            try:
                accion()
            except ErrorNegocio:
                if estricta:
                    raise     # una operación que el sistema rechaza es normal; en las estrictas no


def dias_habiles(desde, hasta):
    d = desde
    while d <= hasta:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


# ================================================================ disponibilidad de los propietarios
def ventana_del_dia(rng, numero, dia):
    """(inicio, fin) en minutos que el propietario ofrece ese día, o None si no ofrece."""
    if rng.random() < PROB_NO_OFRECE:
        return None
    ini, fin = ventana_base(numero)
    if dia.weekday() == 4 and rng.random() < 0.5:        # los viernes los propietarios regresan antes
        fin -= 120
    if rng.random() < 0.20:
        ini += rng.choice([60, 120])
    if rng.random() < 0.20:
        fin -= rng.choice([60, 120])
    return (ini, fin) if fin - ini >= 4 * 60 else (ini, ini + 4 * 60)


def planear_disponibilidad(cola, s, rng, dia, ventanas_dia):
    """Agenda la declaración (4 días antes), el bloqueo planificado y el retiro (2 días antes)."""
    declara = datetime.combine(dia - timedelta(days=4), time(8, 0))
    fecha = dia.isoformat()
    for e in s.t["estacionamientos"]:
        est, prop = e["id_estacionamiento"], e["id_propietario"]
        numero = int(est[1:])
        ventana = ventana_del_dia(rng, numero, dia)
        if ventana is None:
            continue
        ini, fin = ventana
        ventanas_dia[(est, dia)] = ventana
        cola.agendar(declara + timedelta(minutes=numero),
                     lambda p=prop, e=est, i=ini, f=fin: s.declarar_disponibilidad(p, e, fecha, a_texto(i), a_texto(f)),
                     estricta=True)
        previo = datetime.combine(dia - timedelta(days=2), time(12, 0))
        if rng.random() < PROB_BLOQUEO_PLANIFICADO:
            largo = rng.choice([120, 180, 240])
            desde = rng.randrange(ini, max(ini + 1, fin - largo + 1), cfg.BLOQUE_MIN)
            cola.agendar(previo + timedelta(minutes=numero),
                         lambda p=prop, e=est, a=desde, b=min(desde + largo, fin):
                         s.bloquear_espacio(p, e, fecha, a_texto(a), a_texto(b)))
        elif rng.random() < PROB_RETIRO_VENTANA:
            def retirar(p=prop, e=est):
                libres = s._ventanas(e, fecha, "disponible")
                if libres:
                    s.quitar_ventana(p, libres[0]["id_ventana"])
            cola.agendar(previo + timedelta(hours=1, minutes=numero), retirar)


# ================================================================ reservas de los clientes
def planear_reserva(cola, s, rng, cliente, dia, ini, horas, anticipacion):
    """Una reserva y su comportamiento: asignación, y luego cancelación, inasistencia o uso
    (con ingreso, extensión opcional y salida anticipada, a tiempo o con exceso)."""
    fecha = dia.isoformat()
    inicio = momento(fecha, ini)
    fin = inicio + timedelta(hours=horas)
    if anticipacion == 0:
        pedida = max(inicio - timedelta(minutes=rng.randint(90, 300)), momento(fecha, 6 * 60))
        pedida = min(pedida, inicio - timedelta(minutes=60))
    else:
        pedida = datetime.combine(dia - timedelta(days=anticipacion),
                                  time(rng.randint(7, 20), rng.choice([0, 15, 30, 45])))
    caso = {}

    def solicitar():
        caso["id"] = s.solicitar_reserva(cliente, fecha, a_texto(ini), horas)["id_reserva"]
        espera = timedelta(minutes=rng.randint(5, 90))
        cola.agendar(min(s.reloj + espera, inicio - timedelta(minutes=10)), asignar)

    def asignar():
        confirmada, _ = s.asignar_reserva(caso["id"])
        if confirmada:
            comportamiento()

    def comportamiento():
        ahora, u = s.reloj, rng.random()
        if u < PROB_CANCELA:
            margen_h = (inicio - ahora).total_seconds() / 3600
            if margen_h > 26 and rng.random() < 0.7:        # con 24 h o más: devolución del 100 %
                cuando = inicio - timedelta(hours=rng.uniform(24.5, margen_h - 0.5))
            else:                                           # con menos de 24 h: sin devolución
                cuando = ahora + (inicio - timedelta(minutes=30) - ahora) * rng.random()
            cola.agendar(cuando, lambda: s.cancelar_reserva(cliente, caso["id"]))
        elif u < PROB_CANCELA + PROB_INASISTENCIA:
            cola.agendar(inicio + timedelta(minutes=31), s.procesar_inasistencias)
        else:
            cola.agendar(inicio + timedelta(minutes=rng.randint(0, 12)), ingreso)

    def ingreso():
        s.registrar_ingreso(cliente, caso["id"])
        if horas <= 6 and rng.random() < PROB_EXTENSION:
            cola.agendar(s.reloj + timedelta(minutes=int(horas * 60 * 0.45)),
                         lambda: s.extender_reserva(cliente, caso["id"], rng.choice([1, 1.5, 2])))
        cola.agendar(fin - timedelta(minutes=20), preparar_salida)

    def preparar_salida():
        r = s.reserva(caso["id"])
        if r["estado"] != "en uso":
            return
        fin_actual = momento(r["fecha"], a_minutos(r["hora_fin"]))      # considera una extensión aceptada
        v = rng.random()
        if v < 0.22:
            desvio = -rng.choice([30, 60, 90, 120])        # se va antes: libera el resto
        elif v < 0.68:
            desvio = rng.randint(-5, 10)                   # a tiempo o dentro del margen de 10 min
        elif v < 0.94:
            desvio = rng.randint(15, 50)                   # se pasa: cobro por exceso
        else:
            desvio = rng.randint(60, 120)                  # se pasa mucho: el exceso supera la garantía
        entrada = cfg.a_datetime(r["entrada"])
        cuando = max(fin_actual + timedelta(minutes=desvio), entrada + timedelta(minutes=30))
        cola.agendar(cuando, lambda: s.registrar_salida(cliente, caso["id"]))

    cola.agendar(pedida, solicitar)


def demanda_del_dia(rng, dia, indice, total):
    media = DEMANDA_BASE[dia.weekday()] * FACTOR_DEMANDA * (TENDENCIA[0] + (TENDENCIA[1] - TENDENCIA[0]) * indice / max(total - 1, 1))
    media *= DIAS_ALTA_DEMANDA.get(dia, 1.0)
    return max(0, round(rng.gauss(media, math.sqrt(media))))


def inicios_posibles():
    inicios = list(range(8 * 60, 16 * 60 + 1, cfg.BLOQUE_MIN))
    pesos = [math.exp(-(((m - 12 * 60) / 240) ** 2)) for m in inicios]         # más demanda hacia el mediodía
    return inicios, pesos


def planear_demanda(cola, s, rng, dia, indice, total):
    inicios, pesos = inicios_posibles()
    clientes = [c["id_cliente"] for c in s.t["clientes"]]
    for _ in range(demanda_del_dia(rng, dia, indice, total)):
        ini = rng.choices(inicios, pesos)[0]
        horas = rng.choices(*DURACIONES)[0]
        if ini + int(horas * 60) > 22 * 60:
            continue
        anticipacion = rng.choices(*ANTICIPACION_SOLICITUD)[0]
        planear_reserva(cola, s, rng, rng.choice(clientes), dia, ini, horas, anticipacion)


# ================================================================ contingencias, administración y cierres
def planear_emergencias(cola, s, rng, dia):
    """Dos revisiones por día: con cierta probabilidad un propietario necesita su espacio y lo bloquea
    por emergencia mientras hay una reserva activa (reubicación, devolución o incidencia)."""
    fecha = dia.isoformat()

    def emergencia():
        ahora = s.reloj
        candidatas = [r for r in s.t["reservas"] if r["fecha"] == fecha and r["estado"] in cfg.ESTADOS_ACTIVOS
                      and momento(fecha, a_minutos(r["hora_fin"])) > ahora + timedelta(minutes=30)]
        if not candidatas or rng.random() >= PROB_EMERGENCIA:
            return
        r = rng.choice(candidatas)
        ini = max(-(-(ahora.hour * 60 + ahora.minute) // cfg.BLOQUE_MIN) * cfg.BLOQUE_MIN, cfg.INICIO_DIA)
        fin = min(ini + rng.choice([120, 180, 240]), cfg.FIN_DIA)
        if ini < fin:
            s.bloquear_espacio(r["id_propietario"], r["id_estacionamiento"], fecha, a_texto(ini), a_texto(fin), True)

    for hora in (11, 14):
        cola.agendar(datetime.combine(dia, time(hora, 0)), emergencia)


def planear_cierre(cola, s, rng, mes, cuando):
    """Cierre mensual (estricto: si hubiera reservas sin cerrar sería un error del generador) y retiros."""
    def cerrar():
        s.procesar_inasistencias()
        s.cerrar_mes(mes)

    def retirar():
        for p in s.t["propietarios"]:
            disponible = s.saldo_propietario(p["id_propietario"])[2]
            if disponible > 1000 and rng.random() < 0.6:
                s.retirar_saldo(p["id_propietario"], int(disponible * rng.uniform(0.4, 1.0)))

    cola.agendar(cuando, cerrar, estricta=True)
    cola.agendar(cuando + timedelta(days=2, hours=2), retirar, estricta=True)


# ================================================================ programa principal del generador
def generar(semilla=SEMILLA):
    """Genera el historial y lo guarda una sola vez. Devuelve un resumen de lo creado."""
    rng = random.Random(semilla)
    random.seed(semilla)                 # el sorteo de asignación del sistema usa el generador global
    s = Sistema()                        # las tablas maestras ya existen; el resto está vacío
    s.origen = "ficticio"
    s._guardar = lambda: None            # se escribe una vez al final, no en cada operación
    s._proponer_horario = lambda *a, **k: None      # la sugerencia de otro horario no cambia los datos y es lenta
    s.reloj = datetime.combine(INICIO_HISTORIAL - timedelta(days=10), time(0, 0))
    cola = Cola(s)

    ultimo = alm.FECHA_BASE - timedelta(days=1)
    dias = list(dias_habiles(INICIO_HISTORIAL, ultimo))
    ventanas_dia = {}
    for i, dia in enumerate(dias):
        planear_disponibilidad(cola, s, rng, dia, ventanas_dia)
        planear_demanda(cola, s, rng, dia, i, len(dias))
        planear_emergencias(cola, s, rng, dia)
        if dia in DIAS_CON_TOPE:
            cola.agendar(datetime.combine(dia - timedelta(days=4), time(12, 0)),
                         lambda d=dia: s.fijar_limite(d.isoformat(), DIAS_CON_TOPE[d], "evento en el edificio"))
    planear_cierre(cola, s, rng, "2026-09", datetime(2026, 10, 1, 8, 0))
    planear_cierre(cola, s, rng, "2026-10", datetime(2026, 11, 2, 8, 0))
    cola.correr()

    # Estado inicial de la demostración: el reloj en FECHA_BASE y la oferta de los próximos 14 días
    # (salvo DIA_LIMPIO, que queda sin ventanas para armar escenarios desde cero).
    s.reloj = datetime.combine(alm.FECHA_BASE, alm.HORA_BASE)
    for e in s.t["estacionamientos"]:
        ini, fin = ventana_base(int(e["id_estacionamiento"][1:]))
        for dia in range(14):
            fecha = alm.FECHA_BASE + timedelta(days=dia)
            if fecha != alm.DIA_LIMPIO:
                s.declarar_disponibilidad(e["id_propietario"], e["id_estacionamiento"], fecha.isoformat(),
                                          a_texto(ini), a_texto(fin))
    s.procesar_inasistencias()
    del s._guardar
    s._guardar()
    alm.guardar_reloj(s.reloj)
    random.seed()                        # la operación en vivo vuelve a ser realmente aleatoria
    return {nombre: len(filas) for nombre, filas in s.t.items()}


if __name__ == "__main__":
    import time as _t
    inicio = _t.time()
    alm.restablecer_datos()
    print(f"Historial generado en {_t.time() - inicio:.1f} s")
