from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import ApiKey, ClienteProyecto, Imputacion, Persona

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
