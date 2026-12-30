"""El acceso a los datos. Todo, también las herramientas, va con el usuario
`reportes` de Postgres, que sólo puede leer las vistas. Lo que impide escribir o ver
otra cosa son los permisos de ese usuario, no este código: nunca conectar con el de Django.
"""
import csv
import io
from contextlib import contextmanager

from django.conf import settings
from django.db import connection

# Gunicorn mata al worker a los 30 s: la consulta tiene que cortar antes
SEGUNDOS = 20


class ErrorConsulta(Exception):
    """Algo que Claude puede leer y corregir (o contarle a la persona)."""


def _exigir_solo_vistas(conn):
    """Este acceso está en internet: si el usuario puede escribir o leer claves, no se consulta nada."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)
                OR has_any_column_privilege('auth_user', 'SELECT')
                OR has_any_column_privilege('django_session', 'SELECT')
                OR has_any_column_privilege('iva_apikey', 'SELECT')
                OR has_table_privilege('tesoreria_registro', 'INSERT, UPDATE, DELETE')""")
        if cur.fetchone()[0]:
            raise ErrorConsulta(
                f'El usuario {settings.REPORTES_DB_USER} de Postgres tiene más permisos que leer las vistas. '
                'Hay que corregirlo antes de usar el MCP (Backend/mcp_consultas/README.md).')


@contextmanager
def _conexion():
    if connection.vendor != 'postgresql':
        raise ErrorConsulta('Las consultas sólo funcionan con PostgreSQL (en desarrollo se usa SQLite).')
    if not settings.REPORTES_DB_PASSWORD:
        raise ErrorConsulta('Falta REPORTES_DB_PASSWORD en el .env del servidor.')
    db = connection.settings_dict
    error_db = connection.Database.Error
    try:
        conn = connection.Database.connect(
            host=db['HOST'], port=db['PORT'], dbname=db['NAME'],
            user=settings.REPORTES_DB_USER, password=settings.REPORTES_DB_PASSWORD, connect_timeout=5,
            options=f'-c default_transaction_read_only=on -c statement_timeout={SEGUNDOS}s',
        )
    except error_db as e:
        raise ErrorConsulta(f'No se pudo conectar a la base: {e}')
    try:
        _exigir_solo_vistas(conn)
        yield conn
    except error_db as e:
        raise ErrorConsulta(f'Postgres: {str(e).strip()}')
    finally:
        conn.close()


def consultar(sql, limite):
    """El SQL que escribe Claude: (columnas, filas, hay_mas). Trae sólo hasta `limite` filas."""
    with _conexion() as conn:
        # Cursor del lado del servidor: un SELECT sin filtro no carga todo en memoria
        cur = conn.cursor('mcp')
        cur.execute(sql.strip().rstrip(';'))
        resultado = cur.fetchmany(limite + 1)
        columnas = [c[0] for c in cur.description or []]
    return columnas, resultado[:limite], len(resultado) > limite


def tabla(sql, parametros=()):
    """Una consulta nuestra: (columnas, filas)."""
    with _conexion() as conn, conn.cursor() as cur:
        cur.execute(sql, parametros)
        return [c[0] for c in cur.description], cur.fetchall()


def a_csv(columnas, datos):
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator='\n')
    w.writerow(columnas)
    w.writerows(datos)
    return salida.getvalue()
