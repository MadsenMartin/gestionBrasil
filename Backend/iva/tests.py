import shutil
import tempfile
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from shared.models import Moneda
from .models import ApiKey, ClienteProyecto, Documento, EstadoDocumento, Imputacion, Persona, TiposDocumento

CATALOGOS = '/api/iva/catalogos/'


class ApiKeyTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user('app-externa')
        self.api_key = ApiKey(nombre='Test', usuario=self.usuario)
        self.clave = self.api_key.generar_clave()
        self.api_key.save()
        self.client = APIClient()

    def get(self, url=CATALOGOS, clave=None):
        return self.client.get(url, HTTP_AUTHORIZATION=f'Api-Key {clave or self.clave}')

    def test_clave_valida(self):
        self.assertEqual(self.get().status_code, 200)
        self.api_key.refresh_from_db()
        self.assertIsNotNone(self.api_key.ultimo_uso)

    def test_no_se_guarda_en_texto_plano(self):
        self.assertNotIn(self.clave, [str(v) for v in ApiKey.objects.values_list().get()])

    def test_sin_clave_o_mal_formada(self):
        self.assertEqual(self.client.get(CATALOGOS).status_code, 401)
        for header in ('Api-Key', 'Api-Key a b', 'Api-Key \xf1', f'Bearer {self.clave}'):
            with self.subTest(header=header):
                self.assertEqual(self.client.get(CATALOGOS, HTTP_AUTHORIZATION=header).status_code, 401)

    def test_clave_incorrecta(self):
        self.assertEqual(self.get(clave='gbr_cualquiera').status_code, 401)

    def test_clave_revocada(self):
        ApiKey.objects.update(activa=False)
        self.assertEqual(self.get().status_code, 401)

    def test_usuario_inactivo(self):
        User.objects.filter(pk=self.usuario.pk).update(is_active=False)
        self.assertEqual(self.get().status_code, 401)

    def test_no_sirve_en_el_resto_de_la_api(self):
        for url in ('/api/iva/', '/api/iva/proveedores/', '/api/user/', '/api/shared/monedas/',
                    '/api/tesoreria/registros/', '/api/inversiones/inversores/'):
            with self.subTest(url=url):
                self.assertEqual(self.get(url).status_code, 401)

    def test_no_permite_modificar_ni_borrar_documentos(self):
        for metodo in ('get', 'put', 'patch', 'delete'):
            with self.subTest(metodo=metodo):
                r = getattr(self.client, metodo)('/api/iva/1/', HTTP_AUTHORIZATION=f'Api-Key {self.clave}')
                self.assertEqual(r.status_code, 401)

    def test_admin_muestra_la_clave_una_sola_vez(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        r = self.client.post('/admin/iva/apikey/add/',
                             {'nombre': 'Nueva', 'usuario': self.usuario.pk, 'activa': 'on'}, follow=True)
        clave = str(list(r.context['messages'])[0]).split('Clave generada: ')[1].split(' ')[0]
        nueva = ApiKey.objects.get(nombre='Nueva')
        self.assertEqual(self.get(clave=clave).status_code, 200)

        # Editarla no cambia la clave
        r = self.client.post(f'/admin/iva/apikey/{nueva.pk}/change/',
                             {'nombre': 'Otra', 'usuario': self.usuario.pk, 'activa': 'on'}, follow=True)
        self.assertNotContains(r, 'Clave generada')
        self.assertEqual(self.get(clave=clave).status_code, 200)


class CatalogosTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(User.objects.create_user('u'))

    def test_contenido(self):
        p = Persona.objects.create(razon_social='ACME LTDA', nombre_fantasia='Acme')
        data = self.client.get(CATALOGOS).json()
        self.assertEqual(set(data), {'proveedores', 'receptores', 'clientes_proyectos', 'imputaciones',
                                     'tipos_documento', 'unidades_de_negocio', 'monedas', 'municipios'})
        self.assertIn({'id': p.id, 'nombre': 'ACME LTDA (Acme)', 'razon_social': 'ACME LTDA',
                       'nombre_fantasia': 'Acme', 'cnpj': None}, data['proveedores'])
        self.assertEqual([r['cnpj'] for r in data['receptores']], ['53.303.800/0001-48'])

    def test_sin_paginar_y_solo_activos(self):
        Imputacion.objects.bulk_create([Imputacion(imputacion=f'Imp {i}') for i in range(30)])
        Imputacion.objects.create(imputacion='Vieja', activo=False)
        Persona.objects.create(razon_social='Baja', activo=False)
        ClienteProyecto.objects.create(cliente_proyecto='Obra cerrada', activo=False)
        data = self.client.get(CATALOGOS).json()
        self.assertEqual(len(data['imputaciones']), Imputacion.objects.filter(activo=True).count())
        self.assertNotIn('Vieja', [i['nombre'] for i in data['imputaciones']])
        self.assertNotIn('Baja', [i['nombre'] for i in data['proveedores']])
        self.assertNotIn('Obra cerrada', [i['nombre'] for i in data['clientes_proyectos']])

    def test_solo_lectura(self):
        for metodo in ('post', 'put', 'patch', 'delete'):
            self.assertEqual(getattr(self.client, metodo)(CATALOGOS).status_code, 405)


class AltaDocumentoTests(TestCase):
    CHAVE = '35260112345678000195550010000000011000000017'

    def setUp(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        ajustes = override_settings(MEDIA_ROOT=media)
        ajustes.enable()
        self.addCleanup(ajustes.disable)

        self.usuario = User.objects.create_user('app-externa')
        api_key = ApiKey(nombre='Test', usuario=self.usuario)
        clave = api_key.generar_clave()
        api_key.save()
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Api-Key {clave}')
        self.proveedor = Persona.objects.create(razon_social='ACME LTDA')

    def post(self, url='/api/iva/', **campos):
        datos = {
            'tipo_documento': TiposDocumento.objects.get(tipo_documento='NF-e').id,
            'fecha_documento': '2026-01-05',
            'proveedor': self.proveedor.id,
            'receptor': Persona.objects.get(proveedor_receptor=2).id,
            'numero': 1,
            'añomes_imputacion_gasto': 202601,
            'añomes_imputacion_contable': 202601,
            'concepto': 'Cemento',
            'total': '10.50',
            'moneda': Moneda.objects.first().id,
            'archivo': SimpleUploadedFile('nota.pdf', b'%PDF'),
            **campos,
        }
        return self.client.post(url, datos, format='multipart')

    def test_crea_con_api_key(self):
        r = self.post(chave_de_acesso=self.CHAVE)
        self.assertEqual(r.status_code, 201, r.data)
        documento = Documento.objects.get()
        self.assertEqual(r.data['id'], documento.id)
        self.assertEqual(documento.chave_de_acesso, self.CHAVE)
        self.assertEqual(EstadoDocumento.objects.get().usuario, self.usuario)

    def test_crea_con_sesion(self):
        self.client.credentials()
        self.client.force_authenticate(self.usuario)
        self.assertEqual(self.post().status_code, 201)

    def test_duplicado_informa_el_existente(self):
        existente = self.post().data['id']
        r = self.post()
        self.assertEqual((r.status_code, r.data['codigo'], r.data['documento_id']), (409, 'duplicado', existente))
        self.assertEqual(Documento.objects.count(), 1)

    def test_se_puede_recargar_uno_eliminado(self):
        self.post(chave_de_acesso=self.CHAVE)
        Documento.objects.get().delete()
        self.assertEqual(self.post(chave_de_acesso=self.CHAVE).status_code, 201)

    def test_duplicado_por_chave(self):
        self.post(chave_de_acesso=self.CHAVE)
        con_espacios = ' '.join(self.CHAVE[i:i + 4] for i in range(0, 44, 4))
        self.assertEqual(self.post(numero=2, chave_de_acesso=con_espacios).status_code, 409)

    def test_codigo_corto_o_vacio_no_es_duplicado(self):
        for numero, chave in enumerate(('AB12', 'AB12', '', ''), start=1):
            self.assertEqual(self.post(numero=numero, chave_de_acesso=chave).status_code, 201)
        self.assertIsNone(Documento.objects.get(numero=4).chave_de_acesso)

    def test_chave_demasiado_larga(self):
        r = self.post(chave_de_acesso='1' * 51)
        self.assertEqual(r.status_code, 400)
        self.assertIn('chave_de_acesso', r.data)

    def test_numero_hasta_15_cifras(self):
        r = self.post(numero=999999999999999)
        self.assertEqual((r.status_code, r.data['numero']), (201, 999999999999999))
        r = self.post(numero=1000000000000000)
        self.assertEqual(r.status_code, 400)
        self.assertIn('numero', r.data)

    def test_altas_simultaneas(self):
        existente = self.post().data['id']
        original = Documento.buscar_duplicado
        # La primera búsqueda no ve el documento que el otro pedido está creando
        with patch.object(Documento, 'buscar_duplicado', side_effect=[None, original(
                TiposDocumento.objects.get(tipo_documento='NF-e'), 1, self.proveedor)]):
            r = self.post()
        self.assertEqual((r.status_code, r.data['documento_id']), (409, existente))

    def test_dry_run_no_guarda(self):
        for r in (self.post('/api/iva/?dry_run=true'), self.post(dry_run='true')):
            self.assertEqual((r.status_code, r.data), (200, {'valido': True}))
        self.assertEqual(Documento.objects.count(), 0)

    def test_dry_run_informa_errores(self):
        self.assertEqual(self.post(dry_run='true', concepto='x' * 101).status_code, 400)
        self.assertEqual(self.post(dry_run='si').status_code, 400)
        self.post()
        self.assertEqual(self.post(dry_run='true').status_code, 409)

    def test_proveedor_solo_con_alias(self):
        proveedor = Persona.objects.create(nombre_fantasia='Solo Alias')
        r = self.post(proveedor=proveedor.id)
        self.assertEqual(r.status_code, 201)
        self.assertIn('Solo_Alias', r.data['archivo'])

    def test_proveedor_con_nombre_largo(self):
        proveedor = Persona.objects.create(razon_social='X' * 100)
        self.assertEqual(self.post(proveedor=proveedor.id).status_code, 201)

    def test_ignora_campos_internos(self):
        self.post(activo='false', imputado='true', fecha_pago='2026-01-01')
        documento = Documento.objects.get()
        self.assertEqual((documento.activo, documento.imputado, documento.fecha_pago), (True, False, None))
