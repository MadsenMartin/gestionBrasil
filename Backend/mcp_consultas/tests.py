"""El MCP está en internet: acá se prueba que sin la clave no se entra y que los avisos
llegan. La conexión con `reportes` es de Postgres y no corre en SQLite: se reemplaza."""
import json
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from mcp_consultas import base, consultas, herramientas

TOKEN = 'x' * 40


@override_settings(MCP_TOKEN=TOKEN)
class McpTests(SimpleTestCase):
    def rpc(self, metodo, params=None, token=TOKEN):
        cuerpo = {'jsonrpc': '2.0', 'id': 1, 'method': metodo, 'params': params or {}}
        return self.client.post('/mcp', json.dumps(cuerpo), content_type='application/json',
                                headers={'Authorization': f'Bearer {token}'})

    def llamar(self, nombre, **argumentos):
        r = self.rpc('tools/call', {'name': nombre, 'arguments': argumentos}).json()['result']
        return r['content'][0]['text'], r['isError']

    def test_sin_la_clave_no_entra(self):
        self.assertEqual(self.client.post('/mcp').status_code, 401)
        self.assertEqual(self.client.get('/mcp').status_code, 401)
        for token in ('', 'otra', 'ñandú'):
            self.assertEqual(self.rpc('tools/list', token=token).status_code, 401)

    def test_sin_configurar_o_con_clave_corta_queda_cerrado(self):
        for clave in ('', 'corta'):
            with override_settings(MCP_TOKEN=clave):
                self.assertEqual(self.rpc('tools/list', token=clave).status_code, 401)

    def test_protocolo(self):
        r = self.rpc('initialize', {'protocolVersion': '2025-06-18'}).json()['result']
        self.assertEqual((r['protocolVersion'], r['serverInfo']['name']), ('2025-06-18', 'gestion-brasil'))
        self.assertEqual(self.rpc('no/existe').json()['error']['code'], -32601)
        self.assertEqual(self.rpc('tools/call', {'name': 'guia', 'arguments': {'otro': 1}}).json()['error']['code'], -32602)
        r = self.client.post('/mcp', '{"jsonrpc":"2.0","method":"notifications/initialized"}',
                             content_type='application/json', headers={'Authorization': f'Bearer {TOKEN}'})
        self.assertEqual((r.status_code, r.content), (202, b''))

    def test_todas_son_de_solo_lectura(self):
        tools = self.rpc('tools/list').json()['result']['tools']
        self.assertEqual(len(tools), len(herramientas.HERRAMIENTAS))
        self.assertTrue(all(t['annotations']['readOnlyHint'] for t in tools))

    def test_avisa_cuando_faltan_filas(self):
        with patch.object(base, 'consultar', return_value=(['a'], [(1,), (None,)], True)):
            texto, fallo = self.llamar('consultar_sql', sql='SELECT 1', limite=2)
        self.assertFalse(fallo)
        self.assertTrue(texto.startswith('INCOMPLETO'), texto)

    def test_avisa_si_falta_cotizacion_al_consultar_dolares(self):
        with patch.object(base, 'consultar', return_value=(['a'], [(1,)], False)), \
                patch.object(base, 'tabla', return_value=([], [(3, '2026-12-11', '2026-12-24', 100)])):
            self.assertIn('OJO: 3 movimientos', self.llamar('consultar_sql', sql='SELECT "Mov. US$" FROM x')[0])
            self.assertNotIn('OJO', self.llamar('consultar_sql', sql='SELECT "ID" FROM x')[0])

    def test_un_nombre_ambiguo_no_se_suma_en_silencio(self):
        with patch.object(base, 'tabla', return_value=(['c'], [('Lote 10',), ('Lote 11',)])):
            texto, fallo = self.llamar('gastos', agrupar_por='mes', obra='lote 1')
            self.assertTrue(fallo)
            self.assertIn('Lote 10; Lote 11', texto)
            self.assertEqual(consultas.elegir('c', 'LOTE 10', 'obra'), 'Lote 10')

    def test_argumentos_invalidos(self):
        for nombre, argumentos in (('gastos', {'agrupar_por': 'otro'}), ('gastos', {'agrupar_por': 'mes', 'desde': 202613}),
                                   ('buscar_movimientos', {'limite': 9999}), ('consultar_sql', {'sql': ' '})):
            self.assertTrue(self.llamar(nombre, **argumentos)[1], nombre)

    def test_un_error_interno_no_muestra_el_detalle(self):
        with patch.object(base, 'tabla', side_effect=RuntimeError('secreto')), self.assertLogs('mcp_consultas', 'ERROR'):
            texto, fallo = self.llamar('saldos_cajas')
        self.assertTrue(fallo)
        self.assertNotIn('secreto', texto)
