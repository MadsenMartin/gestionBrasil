"""Las consultas ya armadas, sobre las vistas que puede leer `reportes`."""
from reportes.views import EXCLUDED_TIPO_REGS

from . import base
from .base import ErrorConsulta

# Los importes están en R$ aunque la moneda sea U$D, salvo cuando el tipo de cambio es 1: ahí
# quedaron en dólares. Es el criterio de la vista cuenta_corriente_inversores; las columnas
# en USD de db_total no contemplan ese caso.
EN_DOLARES = """("Moneda" = 'U$D' AND "Tipo de cambio" = 1)"""


def usd(columna):
    return f"""(CASE WHEN {EN_DOLARES} THEN {columna}
        WHEN "Tipo de cambio" <> 1 THEN {columna} / "Tipo de cambio"
        ELSE {columna} / "Tipo de cambio MEP" END)"""


def reales(columna):
    return f'(CASE WHEN {EN_DOLARES} THEN {columna} * "Tipo de cambio MEP" ELSE {columna} END)'


GASTO = '"Total Gasto/Ingreso"'
CAJA = '"Monto OP/REC"'


def sin_acentos(expresion):
    return f"translate(lower({expresion}), 'áéíóúàâêôãõüçñ', 'aeiouaaeoaoucn')"


def contiene(columna):
    return f"position({sin_acentos('%s::text')} in {sin_acentos(columna)}) > 0"


def elegir(columna, texto, que, vista='db_total'):
    """El valor exacto de la columna que nombró la persona. Si hay varios posibles, que elija:
    "Lote 1" no puede sumar en silencio Lote 10, 11 y 14."""
    if not isinstance(texto, str) or not texto.strip():
        raise ErrorConsulta(f'{que} es un texto.')
    texto = texto.strip()
    _, filas = base.tabla(f'SELECT DISTINCT {columna} FROM {vista} WHERE {contiene(columna)} ORDER BY 1', (texto,))
    valores = [f[0] for f in filas]
    exactos = [v for v in valores if v.lower() == texto.lower()]
    if exactos:
        return exactos[0]
    if len(valores) == 1:
        return valores[0]
    if not valores:
        _, filas = base.tabla(f'SELECT DISTINCT {columna} FROM {vista} WHERE {columna} IS NOT NULL ORDER BY 1')
        valores = [f[0] for f in filas]
        raise ErrorConsulta(f'No hay {que} "{texto}". Hay: {"; ".join(valores[:100])}')
    raise ErrorConsulta(f'"{texto}" puede ser: {"; ".join(valores[:30])}. Preguntar cuál o pedirlo exacto.')


def aviso_mep():
    """Los movimientos que no se pueden pasar a dólares quedan afuera de cualquier suma en USD."""
    _, [(cantidad, desde, hasta, monto)] = base.tabla(f"""
        SELECT count(*), min("Fecha Reg"), max("Fecha Reg"), round(sum(abs({GASTO})), 2) FROM db_total
        WHERE {usd('1')} IS NULL AND (coalesce({GASTO}, 0) <> 0 OR coalesce({CAJA}, 0) <> 0)""")
    if cantidad:
        return (f'OJO: {cantidad} movimientos entre el {desde} y el {hasta} (R$ {monto} de gastos e ingresos) no '
                'tienen cotización MEP y NO están en los importes en dólares. Se arregla cargando el MEP de esas fechas.')


def _responder(columnas, filas, *notas):
    return '\n'.join([*filter(None, notas), base.a_csv(columnas, filas)])


def saldos_cajas(hasta=None):
    filtro, parametros = ('WHERE "Fecha Reg" <= %s::date', (hasta,)) if hasta \
        else ('WHERE "Fecha Reg" <= current_date', ())
    columnas, filas = base.tabla(f"""
        SELECT "Caja",
            CASE WHEN "Caja" ILIKE '%%usd%%' THEN 'US$' ELSE 'R$' END AS moneda,
            round(CASE WHEN "Caja" ILIKE '%%usd%%' THEN sum({usd(CAJA)}) ELSE sum({reales(CAJA)}) END, 2) AS saldo,
            count(*) FILTER (WHERE {CAJA} <> 0 AND
                CASE WHEN "Caja" ILIKE '%%usd%%' THEN {usd(CAJA)} ELSE {reales(CAJA)} END IS NULL) AS sin_cotizacion,
            max("Fecha Reg") AS ultimo_movimiento
        FROM db_total {filtro} GROUP BY 1, 2 ORDER BY 1""", parametros)
    return _responder(
        columnas, filas,
        f'Saldo según lo cargado al {hasta or "día de hoy"}. La moneda sale del nombre de la caja.',
        'Con sin_cotizacion mayor que 0, a ese saldo le faltan movimientos. No está comparado con el banco.')


AGRUPAR = {
    'obra': '"Cliente/Proyecto"', 'proveedor': '"Contrapartida"', 'imputacion': '"Imputación"',
    'mes': '"Mes imputación"', 'unidad': '"Unidad de negocio"',
}


def gastos(agrupar_por, desde=None, hasta=None, obra=None, proveedor=None, imputacion=None):
    if agrupar_por not in AGRUPAR:
        raise ErrorConsulta(f'agrupar_por es: {", ".join(AGRUPAR)}.')
    where, parametros = ['"Tipo Reg" <> ALL(%s)'], [[*EXCLUDED_TIPO_REGS, 'MC']]
    elegidos = []
    for signo, mes in (('>=', desde), ('<=', hasta)):
        if mes is not None:
            if not isinstance(mes, int) or not (200001 <= mes <= 209912 and 1 <= mes % 100 <= 12):
                raise ErrorConsulta('Los meses van como AAAAMM, ej. 202612.')
            where.append(f'"Mes imputación" {signo} %s')
            parametros.append(mes)
    for columna, valor, que in (('"Cliente/Proyecto"', obra, 'obra'), ('"Contrapartida"', proveedor, 'proveedor'),
                                ('"Imputación"', imputacion, 'imputacion')):
        if valor:
            exacto = elegir(columna, valor, que)
            elegidos.append(f'{que}: {exacto}')
            where.append(f'{columna} = %s')
            parametros.append(exacto)
    orden = '1' if agrupar_por == 'mes' else 'gasto_brl DESC NULLS LAST'
    # GROUPING SETS: el total lo suma Postgres, no Claude
    columnas, filas = base.tabla(f"""
        SELECT CASE WHEN grouping({AGRUPAR[agrupar_por]}) = 1 THEN 'TOTAL'
                    ELSE coalesce({AGRUPAR[agrupar_por]}::text, '(sin {agrupar_por})') END AS {agrupar_por},
            round(-sum({reales(GASTO)}), 2) AS gasto_brl,
            round(-sum({usd(GASTO)}), 2) AS gasto_usd,
            count(*) AS registros,
            count(*) FILTER (WHERE {GASTO} <> 0 AND ({usd(GASTO)} IS NULL OR {reales(GASTO)} IS NULL)) AS sin_cotizacion,
            round(-sum({reales(GASTO)}) FILTER (WHERE {usd(GASTO)} IS NULL AND {reales(GASTO)} IS NOT NULL), 2) AS brl_que_falta_en_usd,
            round(-sum({GASTO}) FILTER (WHERE {reales(GASTO)} IS NULL), 2) AS usd_que_falta_en_brl
        FROM db_total WHERE {' AND '.join(where)}
        GROUP BY GROUPING SETS (({AGRUPAR[agrupar_por]}), ())
        ORDER BY grouping({AGRUPAR[agrupar_por]}), {orden}""", parametros)
    return _responder(
        columnas, filas, '; '.join(elegidos),
        'Devengado (facturas y pagos sin factura), con impuestos, por mes de imputación. Los indirectos no están '
        'repartidos entre las obras. Negativo: ingreso o devolución.',
        'Con sin_cotizacion mayor que 0, las dos últimas columnas dicen cuánto falta en cada total.')


def inversores(proyecto=None, inversor=None):
    where, parametros = ['true'], []
    for columna, valor, que in (('"Filtro proyecto"', proyecto, 'proyecto'), ('"Filtro inversor"', inversor, 'inversor')):
        if valor:
            where.append(f'{columna} = %s')
            parametros.append(elegir(columna, valor, que, 'cuenta_corriente_inversores'))
    columnas, filas = base.tabla(f"""
        SELECT "Filtro proyecto" AS proyecto, "Filtro inversor" AS inversor,
            round(coalesce(sum("Mov. US$") FILTER (WHERE "Pagado ARS" IS NOT NULL), 0), 2) AS aportes_netos_usd,
            round(-coalesce(sum("Mov. US$") FILTER (WHERE "Pagado ARS" IS NULL), 0), 2) AS su_parte_de_gastos_usd,
            round(sum("Mov. US$"), 2) AS saldo_usd,
            count(*) FILTER (WHERE "Mov. US$" IS NULL) AS sin_cotizacion,
            max("Fecha") AS ultimo_movimiento
        FROM cuenta_corriente_inversores WHERE {' AND '.join(where)}
        GROUP BY 1, 2 ORDER BY 1, 2""", parametros)
    return _responder(
        columnas, filas,
        'Saldo positivo: aportó más que su parte de los gastos. Negativo: le falta aportar. '
        'Incluye los indirectos repartidos. aportes_netos: aportes y compensaciones menos retiros.',
        'Con sin_cotizacion mayor que 0 faltan movimientos en ese saldo.' if any(f[5] for f in filas) else None)


def saldo_proveedores(proveedor=None):
    where, parametros, having = '', [['MC']], (
        f'HAVING abs(sum(coalesce({CAJA}, 0)) - sum(coalesce({GASTO}, 0))) > 0.01')
    if proveedor:
        where, having = 'AND "Contrapartida" = %s', ''
        parametros.append(elegir('"Contrapartida"', proveedor, 'proveedor'))
    # La cuenta de reportes.views.CuentasCorrientes, con el signo dado vuelta
    columnas, filas = base.tabla(f"""
        SELECT "Contrapartida" AS proveedor,
            round(-sum(coalesce({GASTO}, 0)), 2) AS facturado_brl,
            round(-sum(coalesce({CAJA}, 0)), 2) AS pagado_brl,
            round(sum(coalesce({CAJA}, 0)) - sum(coalesce({GASTO}, 0)), 2) AS se_le_debe_brl,
            max("Fecha Reg") AS ultimo_movimiento
        FROM db_total
        WHERE "Tipo Reg" <> ALL(%s) AND "Contrapartida" IS NOT NULL
            AND "Imputación" IS DISTINCT FROM 'Diferencia de cambio' {where}
        GROUP BY 1 {having} ORDER BY 4 DESC""", parametros)
    return _responder(
        columnas, filas,
        'Según los registros de tesorería. se_le_debe negativo: se pagó de más o falta cargar la factura. '
        'Una factura cargada que todavía no se imputó no aparece acá.')


def buscar_movimientos(texto=None, obra=None, caja=None, tipo=None, desde=None, hasta=None, limite=50):
    if not isinstance(limite, int) or not 1 <= limite <= 500:
        raise ErrorConsulta('limite va de 1 a 500.')
    donde = """concat_ws(' ', "Observación", "Contrapartida", "Presupuesto", "N° Documento", "Imputación")"""
    where, parametros = ['true'], []
    for palabra in (texto or '').split():
        where.append(contiene(donde))
        parametros.append(palabra)
    for columna, valor, que in (('"Cliente/Proyecto"', obra, 'obra'), ('"Caja"', caja, 'caja')):
        if valor:
            where.append(f'{columna} = %s')
            parametros.append(elegir(columna, valor, que))
    for condicion, valor in (('"Tipo Reg" = %s', tipo), ('"Fecha Reg" >= %s::date', desde), ('"Fecha Reg" <= %s::date', hasta)):
        if valor:
            where.append(condicion)
            parametros.append(valor)
    columnas, filas = base.tabla(f"""
        SELECT "ID", "Fecha Reg", "Tipo Reg", "Caja", "Contrapartida", "Cliente/Proyecto", "Imputación", "Observación",
            "N° Documento", round({GASTO}, 2) AS gasto_ingreso, round({CAJA}, 2) AS caja_op_rec,
            CASE WHEN {EN_DOLARES} THEN 'US$' ELSE 'R$' END AS importes_en,
            round(coalesce(nullif({usd(GASTO)}, 0), {usd(CAJA)}), 2) AS usd,
            count(*) OVER () AS encontrados
        FROM db_total WHERE {' AND '.join(where)}
        ORDER BY "Fecha Reg" DESC, "ID" DESC LIMIT %s""", [*parametros, limite])
    encontrados = filas[0][-1] if filas else 0
    return _responder(
        columnas[:-1], [f[:-1] for f in filas],
        f'INCOMPLETO: {len(filas)} de {encontrados}, los más nuevos. No sumar sobre esto.' if encontrados > len(filas)
        else f'{encontrados} movimientos.')


REVISIONES = [
    ('Fechas sin cotización MEP que la necesitan (no suman en dólares)', f"""
        SELECT "Fecha Reg", count(*) AS movimientos FROM db_total
        WHERE {usd('1')} IS NULL AND (coalesce({GASTO}, 0) <> 0 OR coalesce({CAJA}, 0) <> 0)
        GROUP BY 1 ORDER BY 1"""),
    ('Mes de imputación imposible o a más de 6 meses de la fecha', """
        SELECT "ID", "Tipo Reg", "Fecha Reg", "Mes imputación", "Contrapartida", "Observación" FROM db_total
        WHERE "Mes imputación" NOT BETWEEN 200001 AND 209912 OR "Mes imputación" %% 100 NOT BETWEEN 1 AND 12
            OR abs(("Mes imputación" / 100 * 12 + "Mes imputación" %% 100)
                - (extract(year FROM "Fecha Reg") * 12 + extract(month FROM "Fecha Reg"))) > 6
        ORDER BY 1 DESC"""),
    ('Gastos sin obra o sin imputación', f"""
        SELECT "ID", "Tipo Reg", "Fecha Reg", "Cliente/Proyecto", "Imputación", "Contrapartida", round({GASTO}, 2) AS total
        FROM db_total WHERE "Tipo Reg" IN ('FC', 'PSF') AND ("Cliente/Proyecto" IS NULL OR "Imputación" IS NULL)
        ORDER BY 1 DESC"""),
    ('Posibles repetidos: misma fecha, caja, tipo, contrapartida, obra, importe y observación', f"""
        SELECT string_agg("ID"::text, ' ' ORDER BY "ID") AS ids, "Fecha Reg", "Tipo Reg", "Caja", "Contrapartida",
            "Cliente/Proyecto", round(coalesce(nullif({GASTO}, 0), {CAJA}), 2) AS importe, "Observación"
        FROM db_total WHERE "Tipo Reg" <> 'MC'
        GROUP BY 2, 3, 4, 5, 6, 7, 8, "N° Documento" HAVING count(*) > 1 ORDER BY 2 DESC"""),
]


def revisar_datos():
    partes = []
    for titulo, sql in REVISIONES:
        columnas, filas = base.tabla(sql, ())
        partes.append(f'## {titulo}: {len(filas)}' + (' (se muestran 30)' if len(filas) > 30 else ''))
        if filas:
            partes.append(base.a_csv(columnas, filas[:30]))
    return '\n'.join(partes)


def columnas_de_las_vistas():
    _, filas = base.tabla("""
        SELECT table_name, string_agg('"' || column_name || '" ' || data_type, ', ' ORDER BY ordinal_position)
        FROM information_schema.columns WHERE table_schema = 'public' GROUP BY 1 ORDER BY 1""")
    return '\n'.join(f'- `{vista}`: {columnas}' for vista, columnas in filas)
