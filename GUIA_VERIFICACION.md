# Guía para verificar el dashboard

El historial ficticio es determinista: con los datos que trae el zip, **todos los valores de esta guía deben salir exactamente iguales**. Si algo difiere, mira la sección 9.

## 0. Cómo abrirlo

```
pip install -r requirements.txt
streamlit run main.py
```

En la barra lateral elige **Dashboard**. Los chips del encabezado deben decir: reloj `2026-11-17 09:30`, historial ficticio `1.470` reservas, registradas en vivo `0`, reservas futuras `0`, incidencias abiertas `0`. Si no es así: **Herramientas de demostración → Restablecer datos** (tarda unos segundos).

## 1. Qué debes ver (revisión visual)

- Un banner con degradado verde–azul, con 5 chips.
- Un panel de filtros (período, origen, estacionamientos).
- Seis tarjetas con borde superior de color y una cifra grande. Al dejar el cursor sobre una tarjeta aparecen la fórmula, la unidad y la fuente.
- Seis gráficos dentro de paneles con borde: barras azules con línea punteada ámbar, línea verde con puntos, áreas azul y línea ámbar, barras de colores por resultado, un gráfico de anillo y barras en degradé.
- Tres tarjetas pequeñas de oferta del propietario y una tabla plegable.

Si algún gráfico se ve sencillo y sin colores, Altair no se cargó y se usó el gráfico de respaldo (la página sigue funcionando). Avísame.

## 2. Valores al abrir (sin filtros)

| Tarjeta | Valor | Texto bajo la cifra |
|---|---|---|
| Utilización de la oferta | 40,1 % | 3.764,8 h usadas de 9.396,0 h ofrecidas |
| Ingreso de la bolsa común | $6.739.500 | Cobrado $7.299.750 · devuelto $560.250 |
| Estadía promedio | 3,42 h | 1.188 reservas finalizadas |
| Tasa de cancelación | 12,1 % | 177 de 1.463 reservas confirmadas |
| Contingencias por 100 reservas | 2,5 | 36 reservas afectadas de 1.463 |
| Tasa de saturación | 9,6 % | 156 solicitudes no atendidas de 1.619 |

## 3. Gráficos al abrir

| Gráfico | Qué debe verse |
|---|---|
| Ingreso por semana | 12 barras. Primera (31/08): $424.500. La más alta (26/10): $666.000. Última (16/11): $139.500, incompleta. |
| Utilización por semana | 12 puntos. Parte en 32,0 % (31/08), sube y llega a su máximo de 47,6 % (26/10). El promedio ronda 40 %. |
| Ofrecidos y en uso por hora | Eje de 08:00 a 21:30. Ofrecidos: máximo 17,7 a las 12:00 y cae casi a 0 pasadas las 20:00. En uso: máximo 9,9 a las 14:00. |
| Cómo terminaron las reservas | finalizada 1.188 · cancelada por el cliente 177 · no utilizada 97 · cancelada por contingencia 1 · rechazada al asignar 7 · en curso o confirmada 0 (suman 1.470). |
| Reparto de la bolsa | Meses 2026-09 y 2026-10, total $5.334.000: propietarios $3.200.400 · gestión $800.100 · mantenimiento $266.700 · operador $533.400 · reinversión $533.400. |
| Oferta de los propietarios | Declarada 9.834 h (1.025 operaciones) · Bloqueada 118 h (1,2 % de lo declarado) · Retirada 130 h (1,3 %). En el detalle: planificada 25 op./79 h, emergencia 13 op./39 h, retirada 15 op./130 h, bloqueo retirado 0. |
| Utilización por estacionamiento | 20 barras. Mayor: E02 con 48,2 %. Menor: E15 con 34,1 %. Promedio: 39,5 %. |

## 4. Filtros

Elige el rango en «Período» (dos clics: inicio y término) y comprueba:

| Filtro | Utilización | Ingreso | Estadía | Cancelación | Contingencias | Saturación |
|---|---|---|---|---|---|---|
| 01/09 al 30/09 | 38,0 % | $2.607.000 | 3,49 h | 10,2 % | 1,3 | 5,1 % |
| 01/10 al 31/10 | 41,4 % | $2.727.000 | 3,36 h | 12,6 % | 2,5 | 11,6 % |
| 01/11 al 17/11 | 41,9 % | $1.405.500 | 3,41 h | 14,4 % | 4,5 | 13,1 % |
| Estacionamiento E03 | 44,6 % | $432.750 | 3,63 h | 10,2 % | 0,0 | — |
| Origen «en vivo» (sin haber operado) | — | $0 | — | — | — | — |

- Con E03, la saturación muestra «—» y una nota: una solicitud rechazada no tiene espacio asignado.
- Con origen «en vivo» la utilización muestra «—» porque las ventanas de oferta son del historial ficticio.
- En septiembre, el total del gráfico de reparto debe ser $2.607.000, y en octubre $2.727.000 (coinciden con el ingreso del mes). Con noviembre aparece el aviso «Ningún mes cerrado dentro del período».

## 5. Prueba antes y después (con la página abierta en el mismo navegador)

1. **Dashboard → «Fijar punto de referencia»** (con los filtros por defecto).
2. **Cliente** → C01 → «Solicitar reserva»: fecha 2026-11-17, inicio 15:00, duración 2 horas.
3. **Administrador** → «Asignar» → «Asignar la seleccionada (sorteo)».
4. **Dashboard.** Debe verse:
   - Ingreso **$6.742.500** con ▲ +$3.000.
   - Cancelación 12,1 % con ▼ -0,01 pp y saturación 9,6 % con ▼ -0,01 pp. Las otras tres tarjetas, «sin cambios».
   - «Cómo terminaron las reservas»: en curso o confirmada = **1**. La última barra semanal sube a $142.500.
   - Con el filtro Origen = «en vivo»: ingreso $3.000, cancelación 0,0 %, contingencias 0,0, saturación 0,0 %; utilización y estadía «—».
5. **Herramientas de demostración → Reloj simulado**: 17/11/2026 15:00 → «Cambiar fecha y hora». En **Cliente → «Ingresar y liberar»** pulsa «Registrar ingreso». Cambia el reloj a 17:00 y pulsa «Registrar salida».
6. **Dashboard.** Debe verse:
   - Utilización **39,5 %** con ▼ -0,59 pp. Baja porque el reloj avanzó: hoy ya cuentan 164 h ofrecidas en vez de 18, y la reserva suma 2,0 h usadas (3.766,8 h de 9.542,0 h).
   - Estadía 3,42 h con ▼ -0,001 h.
   - finalizada **1.189** y en curso 0.
   - Con Origen = «en vivo»: ingreso $3.000 y estadía **2,00 h**.

## 6. Oferta del propietario (historial de disponibilidad)

**Propietario** (P01) → «Declarar o bloquear»: estacionamiento E01, acción «Bloquear por emergencia», fecha 2026-11-17, desde 18:00 hasta 20:00 → «Registrar operación». En el Dashboard:

- «Bloqueada por el propietario» pasa de 118 h a **120 h**.
- En «Ver el detalle»: bloqueada por emergencia **14 operaciones / 41,0 h**.
- Con Origen = «en vivo»: bloqueada por emergencia 1 operación / 2,0 h, y declarada 0.
- La utilización no cambia (el tramo es posterior a la hora del reloj).

## 7. Cierre de noviembre (hazlo al final; no se puede deshacer salvo restableciendo)

**Administrador → «Cierre mensual»**: mes 2026-11 → «Cerrar mes y repartir». En el Dashboard:

- El pie del gráfico de reparto dice «Meses cerrados incluidos: 2026-09, 2026-10, 2026-11» y el **total repartido es igual al ingreso de la tarjeta**: $6.742.500 si hiciste la sección 5, o $6.739.500 si no.
- Con la sección 5 hecha: propietarios $4.045.500, gestión $1.011.375, mantenimiento $337.125, operador $674.250, reinversión $674.250.
- Después del cierre el sistema rechaza nuevas reservas de noviembre. Es lo esperado.

## 8. Restablecer

**Herramientas de demostración → Restablecer datos → confirmar.** Tarda unos 5 segundos y el Dashboard debe volver a mostrar exactamente los valores de la sección 2.

## 9. Pruebas automáticas y qué hacer si algo no coincide

```
python pruebas/verificar_historial.py     # coherencia del historial ficticio
python pruebas/verificar_indicadores.py   # 41 comprobaciones de los indicadores
python pruebas/verificar_dashboard.py     # la página, sin abrir Streamlit
python pruebas/regresion_entrega2.py ../codigo_v3   # mismo comportamiento que la Entrega 2
```

Deben terminar en `OK` / «41 de 41» / «99 de 99». Las pruebas de indicadores y de la página restauran los datos al terminar; la de regresión trabaja sobre copias. La carpeta `analisis/` trae el dataset del Hito 1, el script `analisis_disponibilidad.py` y sus resultados (`python analisis_disponibilidad.py` dentro de esa carpeta).

- **Valores distintos al abrir:** restablece los datos (sección 8).
- **Gráficos simples y sin colores:** Altair no se cargó. Envíame el resultado de `streamlit --version`.
- **Aparece código HTML en vez de tarjetas:** Streamlit muy antiguo. Envíame la versión.
- **Cualquier otro caso:** envíame una captura o el mensaje de error.
