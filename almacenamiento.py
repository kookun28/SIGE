import csv
import os
import random
from datetime import date, datetime, time, timedelta

import config as cfg

# Fecha y hora iniciales del reloj simulado de los datos de demostración.
FECHA_BASE = date(2026, 11, 17)
HORA_BASE = time(9, 30)
# Día sin ventanas de disponibilidad ni reservas, para armar escenarios desde cero.
DIA_LIMPIO = date(2026, 11, 18)

ESQUEMAS = {
    "estacionamientos": [("id_estacionamiento", str), ("id_propietario", str), ("ubicacion", str)],
    "propietarios": [("id_propietario", str), ("nombre", str), ("cuenta_retiro", str)],
    "clientes": [("id_cliente", str), ("nombre", str), ("patente", str), ("medio_pago", str)],
    # Ventanas declaradas por el propietario: tipo 'disponible' o 'bloqueado'.
    "disponibilidad": [("id_ventana", int), ("id_estacionamiento", str), ("fecha", str),
                       ("hora_inicio", str), ("hora_fin", str), ("tipo", str), ("creada", str),
                       ("origen", str)],
    "reservas": [("id_reserva", int), ("id_estacionamiento", str), ("id_propietario", str),
                 ("id_cliente", str), ("fecha", str), ("hora_inicio", str), ("hora_fin", str),
                 ("estado", str), ("valor", int), ("entrada", str), ("salida", str),
                 ("horas_computables", float), ("cobro_exceso", int), ("creada", str), ("origen", str)],
    # Historial de la oferta del propietario: una fila por cada operación sobre su disponibilidad.
    # horas_oferta es la variación de la oferta (horas disponibles): positiva al declarar o desbloquear,
    # negativa al bloquear o retirar. Así la oferta declarada, bloqueada y retirada se puede reconstruir.
    "eventos_disponibilidad": [("id_evento", int), ("fecha_hora", str), ("id_estacionamiento", str),
                               ("id_propietario", str), ("fecha", str), ("hora_inicio", str),
                               ("hora_fin", str), ("accion", str), ("horas_oferta", float),
                               ("detalle", str), ("origen", str)],
    # Historial: una fila por cada cambio de una reserva.
    "eventos_reserva": [("id_evento", int), ("fecha_hora", str), ("id_reserva", int), ("tipo", str),
                        ("estado_anterior", str), ("estado_nuevo", str), ("detalle", str), ("origen", str)],
    "transacciones": [("id_transaccion", int), ("fecha_hora", str), ("tipo", str), ("id_reserva", int),
                      ("id_persona", str), ("monto", int), ("detalle", str)],
    "reparto_mensual": [("mes", str), ("beneficiario", str), ("id_propietario", str),
                        ("id_estacionamiento", str), ("horas_computables", float), ("monto", int)],
    # Tope de vehículos simultáneos fijado por el administrador para una fecha (si no hay fila, rige el general).
    "limites_operativos": [("fecha", str), ("tope", int), ("motivo", str), ("creado", str)],
    # Alertas operativas que se resuelven en terreno (ej.: emergencia del propietario con un vehículo en uso).
    "incidencias": [("id_incidencia", int), ("fecha_hora", str), ("tipo", str), ("id_reserva", int),
                    ("id_estacionamiento", str), ("detalle", str), ("estado", str), ("resuelta", str),
                    ("resolucion", str)],
}


# ------------------------------------------------------------- lectura / escritura
def _ruta(nombre):
    return cfg.CARPETA_DATOS / f"{nombre}.csv"


def _convertir(valor, tipo):
    if tipo is str:
        return valor or ""
    if valor in ("", None):
        return None
    return tipo(valor)


def cargar(nombre):
    """Lee un CSV y devuelve una lista de diccionarios con los tipos del esquema."""
    with open(_ruta(nombre), newline="", encoding="utf-8-sig") as archivo:
        return [{col: _convertir(fila.get(col, ""), tipo) for col, tipo in ESQUEMAS[nombre]}
                for fila in csv.DictReader(archivo)]


def guardar(nombre, filas):
    """Reescribe el CSV completo. Se escribe a un archivo temporal y luego se
    reemplaza, para no dejar un CSV a medias si el programa se cierra justo ahí."""
    columnas = [col for col, _ in ESQUEMAS[nombre]]
    temporal = _ruta(nombre).with_suffix(".tmp")
    with open(temporal, "w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=columnas)
        escritor.writeheader()
        for fila in filas:
            escritor.writerow({col: ("" if fila[col] is None else fila[col]) for col in columnas})
    os.replace(temporal, _ruta(nombre))


# El reloj del sistema puede ser real (None) o simulado.
def cargar_reloj():
    ruta = cfg.CARPETA_DATOS / "reloj.txt"
    texto = ruta.read_text(encoding="utf-8").strip() if ruta.exists() else "real"
    return None if texto == "real" else cfg.a_datetime(texto)


def guardar_reloj(dt):
    (cfg.CARPETA_DATOS / "reloj.txt").write_text("real" if dt is None else cfg.formato(dt), encoding="utf-8")


def preparar_datos():
    """Primera ejecución: crea los datos de demostración. Si solo faltan algunas tablas, las
    crea vacías sin tocar los datos existentes."""
    if not any(_ruta(nombre).exists() for nombre in ESQUEMAS):
        crear_datos_demo()
        return
    for nombre in ESQUEMAS:
        if not _ruta(nombre).exists():
            guardar(nombre, [])


def restablecer_datos():
    for nombre in ESQUEMAS:
        if _ruta(nombre).exists():
            _ruta(nombre).unlink()
    crear_datos_demo()


# ------------------------------------------------------------- datos de demostración
NOMBRES_PROPIETARIOS = [
    "Camila Rojas", "Matías Soto", "Valentina Muñoz", "Sebastián Díaz", "Francisca Pérez",
    "Nicolás Silva", "Javiera Fuentes", "Diego Contreras", "Constanza Araya", "Felipe Vargas",
    "Catalina Reyes", "Tomás Gutiérrez", "Antonia Castillo", "Ignacio Morales", "Fernanda Sepúlveda",
    "Joaquín Tapia", "Martina Espinoza", "Vicente Núñez", "Isidora Vega", "Benjamín Carrasco",
]
NOMBRES_CLIENTES = [
    "Andrea Lagos", "Pablo Herrera", "Daniela Campos", "Cristóbal Mena", "Paula Ortiz",
    "Rodrigo Salinas", "Carolina Bravo", "Gonzalo Pizarro", "Macarena Ruiz", "Esteban Toro",
    "Natalia Jara", "Álvaro Figueroa", "Pilar Cortés", "Hugo Navarro", "Sofía Aguilera",
    "Marcelo Peña", "Trinidad Godoy", "Ricardo Leiva",
]


def crear_datos_demo():
    """Crea las tablas maestras (20 propietarios con su estacionamiento y 18 clientes) y deja el reloj
    simulado en FECHA_BASE a las HORA_BASE. Luego historial_ficticio genera, usando las reglas reales
    del sistema, el historial de operación y la oferta de los días siguientes."""
    cfg.CARPETA_DATOS.mkdir(exist_ok=True)
    rng = random.Random(2026)            # semilla fija: los datos son siempre los mismos
    t = {nombre: [] for nombre in ESQUEMAS}

    for i in range(1, 21):
        t["propietarios"].append({"id_propietario": f"P{i:02d}", "nombre": NOMBRES_PROPIETARIOS[i - 1],
                                  "cuenta_retiro": "Cuenta bancaria registrada"})
        t["estacionamientos"].append({"id_estacionamiento": f"E{i:02d}", "id_propietario": f"P{i:02d}",
                                      "ubicacion": f"Nivel -1, N° {i}"})
    letras = "BCDFGHJKLPRSTVWXYZ"
    for i in range(1, 19):
        patente = "".join(rng.choice(letras) for _ in range(4)) + f"-{rng.randint(10, 99)}"
        t["clientes"].append({"id_cliente": f"C{i:02d}", "nombre": NOMBRES_CLIENTES[i - 1],
                              "patente": patente, "medio_pago": "Tarjeta registrada"})
    for nombre, filas in t.items():
        guardar(nombre, filas)
    guardar_reloj(datetime.combine(FECHA_BASE, HORA_BASE))

    import historial_ficticio          # aquí y no arriba: historial_ficticio usa Sistema, que usa este módulo
    historial_ficticio.generar()
