"""El protocolo MCP sobre HTTP (streamable HTTP, sin sesión): un POST con un
mensaje JSON-RPC, una respuesta JSON. Se necesita tan poco que no hace falta el SDK.
https://modelcontextprotocol.io/specification
"""
import json
import logging

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt

from .base import ErrorConsulta
from .herramientas import HERRAMIENTAS, INSTRUCCIONES, cortar

logger = logging.getLogger('mcp_consultas')

VERSIONES = ('2025-11-25', '2025-06-18', '2025-03-26')  # la primera es la preferida
LARGO_MINIMO_TOKEN = 32


class ErrorRpc(Exception):
    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo = codigo


def _autorizado(request):
    token = settings.MCP_TOKEN
    tipo, _, recibido = request.headers.get('Authorization', '').partition(' ')
    return (len(token) >= LARGO_MINIMO_TOKEN and tipo.lower() == 'bearer'
            and constant_time_compare(recibido.strip(), token))


# Se entra con un token en el encabezado, no con cookies: no hay CSRF posible
@csrf_exempt
def mcp(request):
    if not _autorizado(request):
        return JsonResponse({'error': 'No autorizado'}, status=401, headers={'WWW-Authenticate': 'Bearer'})
    if request.method != 'POST':
        return HttpResponse(status=405, headers={'Allow': 'POST'})
    try:
        mensaje = json.loads(request.body)
    except ValueError:
        return _error(None, -32700, 'JSON inválido', status=400)
    if not isinstance(mensaje, dict) or not isinstance(mensaje.get('params', {}), dict):
        return _error(None, -32600, 'Se espera un mensaje JSON-RPC', status=400)
    if 'id' not in mensaje:  # notificación: no lleva respuesta
        return HttpResponse(status=202)
    try:
        resultado = _atender(mensaje.get('method'), mensaje.get('params', {}))
    except ErrorRpc as e:
        return _error(mensaje['id'], e.codigo, str(e))
    return JsonResponse({'jsonrpc': '2.0', 'id': mensaje['id'], 'result': resultado})


def _error(id_, codigo, texto, status=200):
    return JsonResponse({'jsonrpc': '2.0', 'id': id_, 'error': {'code': codigo, 'message': texto}},
                        status=status)


def _atender(metodo, params):
    if metodo == 'initialize':
        pedida = params.get('protocolVersion')
        return {
            'protocolVersion': pedida if pedida in VERSIONES else VERSIONES[0],
            'capabilities': {'tools': {}},
            'serverInfo': {'name': 'gestion-brasil', 'title': 'Gestión Brasil', 'version': '1.0.0'},
            'instructions': INSTRUCCIONES,
        }
    if metodo == 'ping':
        return {}
    if metodo == 'tools/list':
        return {'tools': [definicion for _, definicion in HERRAMIENTAS.values()]}
    if metodo == 'tools/call':
        return _llamar(params.get('name'), params.get('arguments') or {})
    raise ErrorRpc(-32601, f'Método desconocido: {metodo}')


def _llamar(nombre, argumentos):
    if nombre not in HERRAMIENTAS:
        raise ErrorRpc(-32602, f'Herramienta desconocida: {nombre}')
    funcion, definicion = HERRAMIENTAS[nombre]
    esquema = definicion['inputSchema']
    if (not isinstance(argumentos, dict) or set(argumentos) - set(esquema['properties'])
            or set(esquema['required']) - set(argumentos)):
        raise ErrorRpc(-32602, f'Argumentos de {nombre}: {", ".join(esquema["properties"])}')
    logger.info('MCP %s %s', nombre, json.dumps(argumentos, ensure_ascii=False)[:2000])
    try:
        texto, fallo = cortar(funcion(**argumentos)), False
    except ErrorConsulta as e:
        texto, fallo = str(e), True
    except Exception:
        # El detalle queda en el log: puede tener datos internos
        logger.exception('MCP %s', nombre)
        texto, fallo = 'Error interno del servidor (el detalle está en el log).', True
    return {'content': [{'type': 'text', 'text': texto}], 'isError': fallo}
