from datetime import datetime, timedelta
from pathlib import Path

# Carpeta donde se guardan los CSV.
CARPETA_DATOS = Path(__file__).resolve().parent / "datos"

# ---------------------------------------------------------------- parámetros
TARIFA_HORA = 1500            # tarifa base de referencia por hora reservada
TARIFA_EXCESO_HORA = 3000     # tarifa por hora de exceso (se prorratea por minuto)
GARANTIA = 5000               # retención preventiva: no es multa ni ingreso
MARGEN_SALIDA_MIN = 10        # minutos de salida sin cobro tras el término
MIN_HORAS_RESERVA = 2
MAX_HORAS_RESERVA = 8
LIMITE_SIMULTANEOS = 16       # vehículos externos al mismo tiempo
ANTICIPACION_HORAS = 24       # preaviso: cancelar con devolución / bloquear con reserva
ESPERA_INASISTENCIA_MIN = 30  # minutos sin ingreso para marcar inasistencia
BLOQUE_MIN = 30               # la agenda se maneja en bloques de 30 minutos
INICIO_DIA = 6 * 60           # el servicio opera de 06:00 ...
FIN_DIA = 24 * 60             # ... a 24:00

# Reparto de la bolsa común al cierre del mes (suma 100 %).
PORC_PROPIETARIOS = 0.60      # proporcional a las horas computables
REPARTO_RESTO = [
    ("administracion_gestion", 0.15),
    ("administracion_mantenimiento", 0.05),   # 25 % del 20 % de administración
    ("operador", 0.10),
    ("reinversion_mantenimiento", 0.10),
]

# ---------------------------------------------------------------- estados
# Una reserva "activa" es la que todavía puede usarse; "ocupa" cuenta también
# las finalizadas (hasta su salida real) para no solapar horarios.
ESTADOS_ACTIVOS = ("confirmada", "reubicada", "en uso")
ESTADOS_OCUPAN = ESTADOS_ACTIVOS + ("finalizada",)

# Transiciones de estado permitidas de una reserva; cualquier otro cambio se rechaza.
TRANSICIONES = {
    "solicitada": ("confirmada", "cancelada"),
    "confirmada": ("en uso", "cancelada", "no utilizada", "reubicada", "cancelada por contingencia"),
    "reubicada": ("en uso", "cancelada", "no utilizada", "reubicada", "cancelada por contingencia"),
    "en uso": ("finalizada",),
    "finalizada": (),
    "cancelada": (),
    "cancelada por contingencia": (),
    "no utilizada": (),
}

# ---------------------------------------------------------------- errores
class ErrorNegocio(Exception):
    """Una operación que viola una regla del negocio. El mensaje se muestra al usuario."""


# ------------------------------------------------------- fecha y hora
FORMATO_FECHA = "%Y-%m-%d"
FORMATO_FECHA_HORA = "%Y-%m-%d %H:%M"


def a_minutos(texto):
    """'08:30' -> 510 (minutos desde la medianoche). Acepta hasta '24:00'."""
    try:
        horas, minutos = str(texto).strip().split(":")
        total = int(horas) * 60 + int(minutos)
        if not (0 <= int(minutos) < 60 and 0 <= total <= FIN_DIA):
            raise ValueError
    except ValueError:
        raise ErrorNegocio("Hora inválida: use el formato HH:MM (por ejemplo 08:30).")
    return total


def a_texto(minutos):
    """510 -> '08:30'."""
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def validar_bloque(minutos):
    """Verifica que la hora sea múltiplo de 30 minutos y esté dentro del horario de servicio."""
    if minutos % BLOQUE_MIN:
        raise ErrorNegocio("Las horas deben ser múltiplos de 30 minutos (por ejemplo 08:00 o 08:30).")
    if not INICIO_DIA <= minutos <= FIN_DIA:
        raise ErrorNegocio("El servicio opera entre las 06:00 y las 24:00.")
    return minutos


def a_fecha(texto):
    """Valida 'AAAA-MM-DD' y la devuelve normalizada."""
    try:
        return datetime.strptime(str(texto).strip(), FORMATO_FECHA).strftime(FORMATO_FECHA)
    except ValueError:
        raise ErrorNegocio("Fecha inválida: use el formato AAAA-MM-DD (por ejemplo 2026-11-17).")


def momento(fecha, minutos):
    """('2026-11-17', 510) -> datetime del 17-11-2026 a las 08:30."""
    return datetime.strptime(fecha, FORMATO_FECHA) + timedelta(minutes=minutos)


def formato(dt):
    return dt.strftime(FORMATO_FECHA_HORA)


def a_datetime(texto):
    return datetime.strptime(texto, FORMATO_FECHA_HORA)


def pesos(monto):
    return "$" + f"{monto:,.0f}".replace(",", ".")
