from io import BytesIO
import os
import tempfile
import zipfile
from datetime import date, datetime

import openpyxl
from django.core.files.base import ContentFile
from django.http import HttpResponse
from django.utils.dateparse import parse_date

from shared.models import Moneda, Municipio
from shared.filters import StableOrderingFilter
from tesoreria.models import Caja, Registro
from tesoreria.models.pagos import PagoFactura
from .authentication import ApiKeyAuthentication, CookiesJWTAuthentication
from .models import Documento, EstadoDocumento, Persona, UnidadDeNegocio, ClienteProyecto, Imputacion, TiposDocumento
from django.contrib.auth.models import Group, User
from rest_framework import permissions, viewsets
from .serializers import (GroupSerializer, UserSerializer, DocumentoSerializer, DocumentoCrudSerializer, DocumentoAltaSerializer, EstadoDocumentoSerializer, 
                          TiposDocumentoSerializer, ImputacionSerializer, PersonaSerializer, UnidadDeNegocioSerializer, ClienteProyectoSerializer)
from rest_framework import status, filters
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import api_view
from rest_framework import generics
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from django.db import IntegrityError, transaction
from django_filters import rest_framework as drf_filters

class CustomTokenObtainPairView(TokenObtainPairView):
    """
    Clase CustomTokenObtainPairView:
    Vista personalizada para obtener un par de tokens JWT (access y refresh).
    Al procesar una solicitud POST, genera los tokens y los almacena en cookies
    seguras y HTTP-only, facilitando la autenticación en futuras peticiones.
    """
    def post(self, request, *args, **kwargs):
        try:
            response = super().post(request, *args, **kwargs)
            tokens = response.data

            access_token = tokens['access']
            refresh_token = tokens['refresh']

            res = Response()
            res.data = {'success': True}
            
            # In your Django view
            res.set_cookie(
                key='access_token', 
                value=access_token, 
                httponly=True, 
                secure=False,  # Must be False if not using HTTPS
                samesite='Lax',  # 'Lax' or 'Strict' instead of 'None'
                path='/'
            )
            res.set_cookie(
                key='refresh_token', 
                value=refresh_token, 
                httponly=True, 
                secure=False, 
                samesite='Lax', 
                path='/'
            )


            return res
        except Exception as e:
            return Response({'success': False, 'error': str(e)})

class CustomTokenRefreshView(TokenRefreshView):
    """
    Vista personalizada para la renovación de tokens JWT.
    Esta clase hereda de TokenRefreshView y redefine el método POST para manejar la renovación
    del token de acceso utilizando un token de actualización almacenado en las cookies. 
    Funcionalidad:
    - Obtiene el token de actualización desde las cookies de la solicitud.
    - Clona los datos de la solicitud para evitar modificaciones directas.
    - Actualiza temporalmente los datos de la solicitud con el token de actualización.
    - Llama al método POST de la clase padre para procesar la renovación.
    - Si la renovación es exitosa, devuelve el nuevo token de acceso en la respuesta y lo
        establece como una cookie HTTP-only.
    - Maneja excepciones y devuelve una respuesta indicando el fallo en la renovación.
    Configuración de la cookie del token de acceso:
    - `httponly`: True para evitar el acceso mediante JavaScript.
    - `secure`: False (debería establecerse en True en producción con HTTPS).
    - `samesite`: 'Lax' para prevenir el envío de cookies en solicitudes cross-site.
    - `path`: '/' para que la cookie esté disponible en todo el sitio.
    """
    def post(self, request, *args, **kwargs):
        try:
            refresh_token = request.COOKIES.get('refresh_token')
            # Clona los datos para evitar modificaciones directas en `request.data`
            request_data = request.data.copy()
            request_data['refresh'] = refresh_token

            # Actualiza `request.data` temporalmente para que el `super().post` lo reciba correctamente
            request._full_data = request_data
            response = super().post(request, *args, **kwargs)

            # Si el refresh es exitoso, devuelve el access token en `res.data` además de la cookie
            access_token = response.data.get('access')
            res = Response({'refreshed': True, 'access_token': access_token})
            res.set_cookie(
                key='access_token',
                value=access_token,
                httponly=True,
                secure=False,
                samesite='Lax',
                path='/'
            )
            return res
        except Exception as e:
            return Response({'refreshed': False, 'error': str(e)})
        
@api_view(['POST'])
def logout(request):
    try:
        res = Response()
        res.delete_cookie('access_token', path='/', samesite='None', secure=True)
        res.delete_cookie('refresh_token', path='/', samesite='None', secure=True)
        res.data = {'success': True}
        return res
    except Exception as e:
        return Response({'success': False, 'error': str(e)})

class UserViewSet(viewsets.ModelViewSet):
    """
    Endpoint de la API para ver y editar los usuarios.
    """
    queryset = User.objects.all().order_by('-date_joined')
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

class GroupViewSet(viewsets.ModelViewSet):
    """
    Endpoint de la API para ver y editar los grupos.
    """
    queryset = Group.objects.all().order_by('name')
    serializer_class = GroupSerializer
    permission_classes = [permissions.IsAuthenticated]

class DocumentoActivoViewSet(generics.ListCreateAPIView):
    """
    Ednpoint de la API para listar y crear documentos activos, se usa solo para listar.
    """
    permission_classes = [permissions.IsAuthenticated]
    queryset = Documento.objects.filter(activo=True).order_by('-fecha_documento')
    serializer_class = DocumentoSerializer

class DocumentoImpagoViewSet(generics.ListCreateAPIView):
    """
    Ednpoint de la API para listar y crear documentos impagos, se usa solo para listar.  
    Filtra todos los documentos que no tengan una instancia de PagoFactura asociada.
    """
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [filters.SearchFilter]
    serializer_class = DocumentoSerializer
    search_fields = [
        'proveedor__razon_social', 'proveedor__cnpj', 'proveedor__nombre_fantasia',
        'receptor__razon_social', 'receptor__cnpj', 'receptor__nombre_fantasia',
        'unidad_de_negocio__unidad_de_negocio', 'cliente_proyecto__cliente_proyecto',
        'imputacion__imputacion', 'tipo_documento__tipo_documento', 'tipo_documento__letra',
        'concepto', 'fecha_documento', 'numero'
    ]
    queryset = Documento.objects.all().order_by('-id')

class DocumentoInactivoViewSet(generics.ListCreateAPIView):
    """Endpoint de la API para listar y crear documentos inactivos ("eliminados"), se usa solo para listar."""
    permission_classes = [permissions.IsAuthenticated]
    queryset = Documento.objects.filter(activo=False).order_by('-fecha_documento')
    serializer_class = DocumentoSerializer

class HistorialDocumento(APIView):
    """
    ## Clase HistorialDocumento  
    **APIView** para obtener el historial de estados de un documento.  
    ## Métodos:
        get(request, pk:int, format=None):
            Devuelve el historial de estados de un documento.
        get_historial(pk:int):
            Obtiene el historial de estados de un documento.
    ## Atributos:
        permission_classes (list): Clases de permisos necesarias para acceder a la vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    def get_historial(self,pk):
        try:
            return EstadoDocumento.objects.filter(documento__id=pk)
        except EstadoDocumento.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

    def get(self,request,pk,format=None):
        historial = self.get_historial(pk)
        serializer = EstadoDocumentoSerializer(historial, many=True)
        return Response(serializer.data)
    
class PersonaDetail(generics.RetrieveUpdateDestroyAPIView):
    """APIView genérica para obtener, actualizar o eliminar un usuario"""
    queryset = Persona.objects.all().order_by('id')
    serializer_class = PersonaSerializer
    permission_classes = [permissions.IsAuthenticated]

class ClienteProyectoDetail(generics.RetrieveUpdateDestroyAPIView):
    """APIView genérica para obtener, actualizar o eliminar un cliente/proyecto"""
    permission_classes = [permissions.IsAuthenticated]
    queryset = ClienteProyecto.objects.all().order_by('id')
    serializer_class = ClienteProyectoSerializer

class DocumentoList(generics.ListCreateAPIView):
    """
    Vista para listar y crear documentos.
    Esta vista utiliza `generics.ListCreateAPIView` para proporcionar la operacion
    de listado. Requiere que el usuario esté autenticado.  
    ## Métodos:
        get(request): Devuelve una lista de todos los documentos.
        post(request): Crea un nuevo documento y sus registros asociados. Actualiza el saldo del presupuesto si es necesario.
    Attributes:
        permission_classes (list): Lista de clases de permisos requeridos para acceder a la vista.
        queryset (QuerySet): Conjunto de consultas que devuelve todos los objetos `Documento`.
        serializer_class (Serializer): Clase de serializador utilizada para la validación y deserialización de datos.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = DocumentoSerializer
    filter_backends = [StableOrderingFilter, filters.SearchFilter, drf_filters.DjangoFilterBackend]
    filterset_fields = {
        'proveedor__razon_social': ['icontains', 'isnull', 'exact'],
        'proveedor__cnpj': ['icontains', 'isnull', 'exact'],
        'proveedor__nombre_fantasia': ['icontains', 'isnull', 'exact'],
        'receptor__razon_social': ['icontains', 'isnull', 'exact'],
        'receptor__cnpj': ['icontains', 'isnull', 'exact'],
        'receptor__nombre_fantasia': ['icontains', 'isnull', 'exact'],
        'unidad_de_negocio__unidad_de_negocio': ['icontains', 'isnull', 'exact'],
        'cliente_proyecto__cliente_proyecto': ['icontains', 'isnull', 'exact'],
        'imputacion__imputacion': ['icontains', 'isnull', 'exact'],
        'tipo_documento__tipo_documento': ['icontains', 'isnull', 'exact'],
        'concepto': ['icontains', 'isnull', 'exact'],
        'fecha_documento': ['exact', 'isnull'],
        'imputado': ['exact'],
    }
    search_fields = [
        'numero',
        'proveedor__razon_social', 'proveedor__cnpj', 'proveedor__nombre_fantasia',
        'receptor__razon_social', 'receptor__cnpj', 'receptor__nombre_fantasia',
        'unidad_de_negocio__unidad_de_negocio', 'cliente_proyecto__cliente_proyecto',
        'imputacion__imputacion', 'tipo_documento__tipo_documento',
        'concepto', 'fecha_documento'
    ]
    ordering_fields = search_fields + ['id', 'tipo_documento']

    def get_queryset(self):
        return Documento.objects.filter(activo=True).order_by('-fecha_documento', 'id')

    def get_authenticators(self):
        # Con API key se puede crear, pero no listar
        authenticators = super().get_authenticators()
        if self.request.method == 'POST':
            return [ApiKeyAuthentication(), *authenticators]
        return authenticators

    def post(self, request):
        """
        Crea un documento y registra su estado "Cargado". Acepta API key además de la cookie de sesión.
        Con `dry_run=true` (en la query o en el body) hace las mismas validaciones pero no guarda nada.
        Returns:
            201: documento creado.
            200: dry_run sin problemas, {"valido": true}.
            400: errores de validación, por campo.
            409: el comprobante ya existe; `documento_id` indica cuál.
        """
        try:
            dry_run = self._leer_dry_run(request)
        except ValueError as e:
            return Response({'dry_run': [str(e)]}, status=status.HTTP_400_BAD_REQUEST)

        serializer = DocumentoAltaSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        duplicado = Documento.buscar_duplicado(**serializer.validated_data)
        if duplicado:
            return self._respuesta_duplicado(duplicado)
        if dry_run:
            return Response({'valido': True})

        try:
            with transaction.atomic():
                documento = serializer.save()
                EstadoDocumento.objects.create(documento=documento, estado=1, usuario=request.user)
        except IntegrityError:
            # Otro pedido simultáneo pudo haber creado el mismo comprobante después de buscarlo
            duplicado = Documento.buscar_duplicado(**serializer.validated_data)
            if not duplicado:
                raise
            return self._respuesta_duplicado(duplicado)

        return Response(DocumentoSerializer(documento).data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _leer_dry_run(request):
        valor = request.query_params.get('dry_run', request.data.get('dry_run', False))
        normalizado = str(valor).strip().lower()
        if normalizado in ('true', '1'):
            return True
        if normalizado in ('false', '0'):
            return False
        # Ante un valor dudoso es preferible fallar a crear algo que se quería sólo probar
        raise ValueError('dry_run debe ser "true" o "false"')

    @staticmethod
    def _respuesta_duplicado(documento):
        return Response({
            'non_field_errors': [f'El comprobante ya está cargado (documento {documento.id}: {documento}).'],
            'codigo': 'duplicado',
            'documento_id': documento.id,
        }, status=status.HTTP_409_CONFLICT)

class DocumentoDetail(generics.RetrieveUpdateDestroyAPIView):
    """
    Obtener, actualizar o eliminar un documento
    """
    permission_classes = [permissions.IsAuthenticated]
    queryset = Documento.objects.all().order_by('id')
    serializer_class = DocumentoSerializer

    def get(self, request, *args, **kwargs):
        try:
            documento = self.get_object()
            return Response(DocumentoCrudSerializer(documento).data)
        except Exception as e:
            return Response({'success': False, 'error': str(e)})
        
    def patch(self, request, *args, **kwargs):
        try:
            documento = self.get_object()
            serializer = DocumentoCrudSerializer(documento, data=request.data, partial=True)
            if serializer.is_valid():
                documento = serializer.save()
                EstadoDocumento.objects.create(documento=documento, estado=2, usuario=request.user)
                return Response(DocumentoSerializer(documento).data)
            else:
                return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'success': False, 'error': str(e)})

    def delete(self, request, *args, **kwargs):
        try:
            documento: Documento = self.get_object()
            documento.delete(request.user)
            EstadoDocumento.objects.create(documento=documento, estado=4, usuario=request.user)
            return Response({'success': True}, status=status.HTTP_204_NO_CONTENT)
        except Exception as e:
            return Response({'success': False, 'error': str(e)})

class ProveedorList(generics.ListCreateAPIView):
    """
    Vista API para listar y crear personas 'Proveedor' activas.  
    Solo los usuarios autenticados pueden acceder a esta vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PersonaSerializer
    filter_backends = [filters.OrderingFilter, filters.SearchFilter, drf_filters.DjangoFilterBackend]
    filterset_fields = {
         'razon_social': ['icontains', 'isnull', 'exact'],
         'nombre_fantasia': ['icontains', 'isnull', 'exact'],
         'cnpj': ['icontains', 'isnull', 'exact']
    }
    search_fields = ['razon_social', 'nombre_fantasia', 'cnpj']
    queryset = Persona.objects.filter(proveedor_receptor=1, activo=True).order_by('id')

    def delete(self, request, *args, **kwargs):
        try:
            proveedor = self.get_object()
            proveedor.activo = False
            proveedor.save()
            return Response({'success': True})
        except Exception as e:
            return Response({'success': False, 'error': str(e)})
    
    def post(self, request, *args, **kwargs):
        try:
            serializer = self.get_serializer(data=request.data)
            if 'cnpj' in request.data:
                cnpj = request.data['cnpj']
                proveedor_receptor = request.data.get('proveedor_receptor', 1)
                persona = Persona.objects.filter(cnpj=cnpj, proveedor_receptor=proveedor_receptor)
                if cnpj and persona.exists():
                    if persona.first().activo == True:
                        return Response({'success': False, 'message': 'Ya existe un proveedor con ese cnpj'}, status=status.HTTP_400_BAD_REQUEST)
                    else:
                        persona.update(activo=True)
                        return Response({'success': True, 'message': 'Proveedor restaurado correctamente'}, status=status.HTTP_201_CREATED)

            serializer.is_valid(raise_exception=True)
            self.perform_create(serializer)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'success': False, 'error': str(e)})
        
class ReceptorList(generics.ListCreateAPIView):
    """
    Vista API para listar y crear personas 'Receptor' activas.  
    Solo los usuarios autenticados pueden acceder a esta vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PersonaSerializer  
    filter_backends = [filters.OrderingFilter, filters.SearchFilter, drf_filters.DjangoFilterBackend]
    filterset_fields = {
         'razon_social': ['icontains', 'isnull', 'exact'],
         'nombre_fantasia': ['icontains', 'isnull', 'exact'],
         'cnpj': ['icontains', 'isnull', 'exact']
    }
    search_fields = ['razon_social', 'nombre_fantasia', 'cnpj']
    queryset = Persona.objects.filter(proveedor_receptor=2, activo=True).order_by('id')

class UnidadDeNegocioList(generics.ListCreateAPIView):
    """
    Vista API para listar y crear instancias de 'UnidadDeNegocio'.  
    Solo los usuarios autenticados pueden acceder a esta vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    queryset = UnidadDeNegocio.objects.all().order_by('id')
    serializer_class = UnidadDeNegocioSerializer
    filter_backends = [filters.OrderingFilter, filters.SearchFilter, drf_filters.DjangoFilterBackend]
    filterset_fields = { 'unidad_de_negocio': ['icontains', 'isnull', 'exact'] }
    search_fields = ['unidad_de_negocio']

class ClienteProyectoList(generics.ListCreateAPIView):
    """
    Vista API para listar y crear instancias activas de 'ClienteProyecto'.  
    Solo los usuarios autenticados pueden acceder a esta vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ClienteProyectoSerializer
    filter_backends = [filters.OrderingFilter, filters.SearchFilter, drf_filters.DjangoFilterBackend]
    filterset_fields = { 'unidad_de_negocio__unidad_de_negocio': ['icontains', 'isnull', 'exact'], 'cliente_proyecto': ['icontains', 'isnull', 'exact'] }
    search_fields = ['unidad_de_negocio__unidad_de_negocio', 'cliente_proyecto']
    queryset = ClienteProyecto.objects.filter(activo=True).order_by('id')

class ImputacionList(generics.ListCreateAPIView):
    """
    Vista API para listar y crear instancias de 'Imputacion'.  
    Solo los usuarios autenticados pueden acceder a esta vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ImputacionSerializer
    queryset = Imputacion.objects.all().order_by('id')
    filter_backends = [filters.OrderingFilter, filters.SearchFilter, drf_filters.DjangoFilterBackend]
    filterset_fields = { 'imputacion': ['icontains', 'isnull', 'exact'] }
    search_fields = ['imputacion']

class TipoDocumentoList(generics.ListCreateAPIView):
    """
    Vista API para listar y crear instancias de 'TiposDocumento'.  
    Solo los usuarios autenticados pueden acceder a esta vista.
    """
    permission_classes = [permissions.IsAuthenticated]
    queryset = TiposDocumento.objects.all().order_by('id')
    serializer_class = TiposDocumentoSerializer

class CatalogosView(APIView):
    """
    Todos los catálogos necesarios para cargar un comprobante, en una sola respuesta y sin paginar.
    Sólo lectura y sólo ítems activos. Acepta API key además de la cookie de sesión.

    En cada ítem, `id` es lo que se envía al crear un comprobante y `nombre` es el texto a mostrar.
    """
    authentication_classes = [ApiKeyAuthentication, CookiesJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response({
            'proveedores': self._personas(1),
            'receptores': self._personas(2),
            'clientes_proyectos': [
                {'id': c.id, 'nombre': c.cliente_proyecto, 'unidad_de_negocio': c.unidad_de_negocio_id}
                for c in ClienteProyecto.objects.filter(activo=True).order_by('cliente_proyecto', 'id')
            ],
            'imputaciones': self._simples(Imputacion, 'imputacion'),
            'tipos_documento': self._simples(TiposDocumento, 'tipo_documento'),
            'unidades_de_negocio': self._simples(UnidadDeNegocio, 'unidad_de_negocio'),
            'monedas': self._simples(Moneda, 'nombre'),
            'municipios': self._simples(Municipio, 'nombre'),
        })

    @staticmethod
    def _personas(proveedor_receptor):
        personas = Persona.objects.filter(proveedor_receptor=proveedor_receptor, activo=True)
        return [
            {'id': p.id, 'nombre': str(p), 'razon_social': p.razon_social,
             'nombre_fantasia': p.nombre_fantasia, 'cnpj': p.cnpj}
            for p in personas.order_by('razon_social', 'nombre_fantasia', 'id')
        ]

    @staticmethod
    def _simples(modelo, campo):
        items = modelo.objects.filter(activo=True).order_by(campo, 'id')
        return [{'id': pk, 'nombre': nombre} for pk, nombre in items.values_list('id', campo)]

class RestaurarDocumento(APIView):
    """
    **APIView** para restaurar un documento.  
    Esta vista permite a un usuario autenticado restaurar un documento específico. 
    Al restaurar, se establece el estado del documento como activo y se registra un nuevo estado en la tabla EstadoDocumento.  
    ## Métodos:
        put(request, pk:int, format=None): Restaura el documento identificado por la clave primaria proporcionada.
    """
    permission_classes = [permissions.IsAuthenticated]

    @transaction.atomic
    def put(self, request, pk, format=None):
        try:
            documento = Documento.objects.get(pk=pk)
            EstadoDocumento.objects.create(documento=documento, estado=5, usuario=request.user)
            documento.activo = True
            documento.save()
            return Response({'success': True})
        except Exception as e:
            transaction.set_rollback(True)
            return Response({'success': False, 'error': str(e)})
        
class ExportarDocumentos(APIView):
    permission_classes = [permissions.IsAuthenticated]
    
    def post(self, request):
        añomes = request.data.get('añomes', None)
        if not añomes:
            return Response(
                {"error": "El campo 'añomes' es obligatorio"}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            # Aplicar filtros (ajusta según tu modelo)
            queryset = Documento.objects.filter(añomes_imputacion_contable=añomes, archivo__isnull=False, activo=True, receptor__razon_social="Quinto Diseño SRL")
            
            if not queryset.exists():
                return Response(
                    {"error": "No se encontraron documentos para el período especificado"}, 
                    status=status.HTTP_404_NOT_FOUND
                )
            
            # Crear ZIP en memoria
            zip_buffer = BytesIO()
            files_added = 0
            errors = []
            
            with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for obj in queryset:
                    if obj.archivo:
                        try:
                            if obj.archivo.storage.exists(obj.archivo.name):
                                # Leer el archivo desde el storage
                                file_content = obj.archivo.read()
                                
                                # Añadir al ZIP
                                zip_file.writestr(obj.archivo.name, file_content)
                                files_added += 1
                                
                        except Exception as e:
                            errors.append(f"Error con archivo ID {obj.id}: {str(e)}")
                            continue
            
            if files_added == 0:
                return Response(
                    {"error": "No se encontraron archivos válidos para exportar"}, 
                    status=status.HTTP_404_NOT_FOUND
                )
            
            zip_buffer.seek(0)
            
            # Crear respuesta HTTP con el ZIP
            response = HttpResponse(
                zip_buffer.getvalue(),
                content_type='application/octet-stream'
            )
            
            # Nombre del archivo con timestamp
            from django.utils import timezone
            timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
            filename = f"export_{timestamp}.zip"
            
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            response['Content-Length'] = len(zip_buffer.getvalue())
            response['Content-Transfer-Encoding'] = 'binary'
            response['Cache-Control'] = 'no-cache'
            
            return response
            
        except Exception as e:
            return Response(
                {"error": f"Error interno: {str(e)}"}, 
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        
class InformarPagoDocumento(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @transaction.atomic
    def post(self, request, format=None):
            try:
                documento_id = request.data.get('documento')
                fecha_pago = request.data.get('fecha')
                monto_pagado = request.data.get('monto')
                monto_retenido = request.data.get('monto_retenido', 0)
                caja = request.data.get('caja')

                documento = Documento.objects.get(id=documento_id)
                caja = Caja.objects.get(id=caja)

                registro_fc = documento.imputar(fecha_pago, monto_pagado + monto_retenido)
                registro_pago = self.crear_registro_pago(registro_fc, fecha_pago, monto_pagado, caja, documento)
                registro_retencion = self.crear_registro_retencion(registro_fc, fecha_pago, monto_retenido, caja, documento) if monto_retenido > 0 else None

                pago = PagoFactura.objects.create(
                    monto = monto_pagado,
                    fecha_pago = fecha_pago
                )
                pago.documentos.set([documento])
                pago.registros_fc.set([registro_fc])
                if registro_retencion:
                    pago.registros_pago.set([registro_retencion, registro_pago])
                else:
                    pago.registros_pago.set([registro_pago])

                EstadoDocumento.objects.create(documento=documento, estado=3, usuario=request.user)

                return Response({'success': True}, status=status.HTTP_201_CREATED)
            except Exception as e:
                return Response({'success': False, 'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    def crear_registro_pago(self, registro_fc, fecha_pago, monto_pagado, caja, documento):
        registro =  Registro.objects.create(
            tipo_reg = 'OP',
            fecha_reg = fecha_pago,
            añomes_imputacion = registro_fc.añomes_imputacion,
            proveedor = registro_fc.proveedor,
            observacion = registro_fc.observacion,
            monto_op_rec = -monto_pagado,
            moneda = caja.moneda,
            caja = caja
        )
        registro.documento.set([documento])
        return registro
    
    def crear_registro_retencion(self, registro_fc, fecha_pago, monto_retenido, caja, documento):
        registro =  Registro.objects.create(
            tipo_reg = 'RETH',
            fecha_reg = fecha_pago,
            añomes_imputacion = registro_fc.añomes_imputacion,
            proveedor = registro_fc.proveedor,
            observacion = f"Retención de {documento.tipo_documento} {documento.serie}-{documento.numero}",
            monto_op_rec = -monto_retenido,
            moneda = caja.moneda,
            caja = caja
        )
        registro.documento.set([documento])
        return registro


class ImportarDocumentos(APIView):
    """
    Importación masiva de documentos vía Excel + ZIP.

    Campos del request (multipart/form-data):
      - excel        : archivo .xlsx generado por el agente IA
      - archivos     : ZIP con todos los PDFs/imágenes referenciados
      - pagina       : nombre de la hoja del Excel (default: "Facturas")
      - receptor_cnpj: CNPJ del receptor (no está en el Excel, aplica a todas las filas)

    La columna "Nombre_Archivo" del Excel debe contener el nombre del PDF/imagen.
    Se usa solo el basename, por si el agente pone rutas completas.

    Mapeo de columnas Excel → campos del modelo (definido en COLUMN_MAP):
      Tipo_de_Documento_Sistema → tipo_documento
      Data_Emissao              → fecha_documento
      Fornecedor_Sistema        → proveedor  (CNPJ o Razón Social)
      Serie                     → serie
      Numero_Nota               → numero
      Año/Mes_Imputación_Gasto  → añomes_imputacion_gasto
      Año/Mes_Imputación_Contable → añomes_imputacion_contable
      Tem_CNO?                  → tiene_cno
      Unidad_de_Negocio         → unidad_de_negocio
      Cliente/Proyecto          → cliente_proyecto
      Imputación                → imputacion
      Descricao_Servicos (Concepto) → concepto
      Valor_Total               → total
      ISS                       → impuestos_retidos
      Moneda                     → moneda
      Nombre_Archivo            → archivo
      Fornecedor_Municipio      → municipio
      Estado                    → estado  (opcional: "Procesado" se saltea, "Sin procesar"/vacío se importa)

    Devuelve: { "creados": N, "omitidos": N, "errores": [{"fila": N, "error": "..."}] }
    """

    # Mapeo: header del Excel en minúsculas → nombre del campo interno
    COLUMN_MAP = {
        'tipo_de_documento_sistema':      'tipo_documento',
        'data_emissao':                   'fecha_documento',
        'fornecedor_sistema':             'proveedor',
        'fornecedor_razao_social':        'razon_social_proveedor',
        'fornecedor_cnpj':                'cnpj_proveedor',
        'serie':                          'serie',
        'numero_nota':                    'numero',
        'chave_acesso':                   '_ignorar',
        'año/mes_imputación_gasto':       'añomes_imputacion_gasto',
        'año/mes_imputación_contable':    'añomes_imputacion_contable',
        'tem_cno?':                       'tiene_cno',
        'unidad_de_negocio':              'unidad_de_negocio',
        'cliente/proyecto':               'cliente_proyecto',
        'imputación':                     'imputacion',
        'descricao_servicos (concepto)':  'concepto',
        'valor_total':                    'total',
        'iss':                            'impuestos_retidos',
        'moeda':                          'moneda',
        'nombre_archivo':                 'archivo',
        'fornecedor_municipio':           'municipio',
        'estado':                         'estado',
    }

    # Valores aceptados en la columna opcional "Estado" (normalizados a minúsculas)
    ESTADO_PROCESADO = 'procesado'
    ESTADO_SIN_PROCESAR = 'sin procesar'

    # Fila (1-indexed) donde están los encabezados en el Excel generado por el agente
    HEADER_ROW = 2

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        excel_file = request.FILES.get('excel')
        zip_file = request.FILES.get('archivos')

        if not excel_file or not zip_file:
            return Response(
                {'error': 'Se requieren los campos "excel" y "archivos"'},
                status=status.HTTP_400_BAD_REQUEST
            )

        receptor_cnpj = request.data.get('receptor_cnpj')
        if not receptor_cnpj:
            return Response(
                {'error': 'Se requiere el campo "receptor_cnpj"'},
                status=status.HTTP_400_BAD_REQUEST
            )

        pagina = request.data.get('pagina', 'Facturas')

        try:
            wb = openpyxl.load_workbook(excel_file, data_only=True)
        except Exception as e:
            return Response({'error': f'No se pudo leer el Excel: {e}'}, status=status.HTTP_400_BAD_REQUEST)

        if pagina not in wb.sheetnames:
            return Response(
                {'error': f'La hoja "{pagina}" no existe. Hojas disponibles: {wb.sheetnames}'},
                status=status.HTTP_400_BAD_REQUEST
            )
        ws = wb[pagina]

        try:
            zip_obj = zipfile.ZipFile(zip_file)
        except zipfile.BadZipFile:
            return Response({'error': 'El archivo ZIP no es válido'}, status=status.HTTP_400_BAD_REQUEST)

        # Normalizar headers: minúsculas, strip → traducir por COLUMN_MAP
        # Los encabezados están en la fila HEADER_ROW; los datos empiezan en la siguiente
        raw_headers = [
            str(cell.value).strip().lower() if cell.value is not None else ''
            for cell in ws[self.HEADER_ROW]
        ]
        headers = [self.COLUMN_MAP.get(h, h) for h in raw_headers]

        created = 0
        omitidos = 0
        errors = []

        with tempfile.TemporaryDirectory() as tmpdir:
            zip_obj.extractall(tmpdir)
            zip_obj.close()

            # Mapa flat: basename en minúsculas → ruta completa en tmpdir
            file_map = {}
            for root, _dirs, files in os.walk(tmpdir):
                for fname in files:
                    file_map[fname.lower()] = os.path.join(root, fname)

            primera_fila_datos = self.HEADER_ROW + 1
            for row_idx, row in enumerate(ws.iter_rows(min_row=primera_fila_datos, values_only=True), start=primera_fila_datos):
                if all(v is None for v in row):
                    continue
                row_data = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}

                # Columna opcional "Estado": las filas ya procesadas se saltean
                estado_val = str(self._get(row_data, 'estado', self.ESTADO_SIN_PROCESAR)).lower()
                if estado_val == self.ESTADO_PROCESADO:
                    omitidos += 1
                    continue
                if estado_val != self.ESTADO_SIN_PROCESAR:
                    errors.append({'fila': row_idx, 'error': f'Estado inválido: "{estado_val}". Valores posibles: "Procesado" o "Sin procesar"'})
                    continue

                try:
                    with transaction.atomic():
                        documento = self._crear_documento(row_data, file_map, receptor_cnpj)
                        EstadoDocumento.objects.create(documento=documento, estado=1, usuario=request.user)
                    created += 1
                except Exception as e:
                    errors.append({'fila': row_idx, 'error': str(e)})

        return Response({'creados': created, 'omitidos': omitidos, 'errores': errors}, status=status.HTTP_201_CREATED)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get(row_data, key, default=None):
        v = row_data.get(key)
        if v is None:
            return default
        if isinstance(v, str):
            v = v.strip()
            return v if v else default
        return v

    def _crear_documento(self, row_data, file_map, receptor_cnpj):
        get = lambda key, default=None: self._get(row_data, key, default)

        # --- FKs obligatorios ---
        tipo_doc_val = get('tipo_documento')
        if not tipo_doc_val:
            raise ValueError('Tipo_de_Documento_Sistema es obligatorio')
        tipo_documento = TiposDocumento.objects.get(tipo_documento__iexact=tipo_doc_val)

        # Proveedor: intenta por CNPJ primero, luego por razón social
        proveedor_val = get('proveedor')
        if not proveedor_val:
            raise ValueError('Fornecedor_Sistema es obligatorio')
        try:
            proveedor = Persona.objects.get(cnpj=proveedor_val, proveedor_receptor=1)
        except Persona.DoesNotExist:
            try:
                proveedor = Persona.objects.get(razon_social__iexact=proveedor_val, proveedor_receptor=1)
            except Persona.DoesNotExist:
                razon_social_val = get('razon_social_proveedor')
                if not razon_social_val:
                    raise ValueError('Proveedor no encontrado y no se proporcionó "Fornecedor_Razao_Social" para crear uno nuevo. Proveedor: ' + proveedor_val)
                try:
                    proveedor = Persona.objects.get(razon_social__iexact=razon_social_val, proveedor_receptor=1)
                except Persona.DoesNotExist:
                    cnpj_val = get('cnpj_proveedor')
                    if not cnpj_val:
                        raise ValueError('Proveedor no encontrado y no se proporcionó "Fornecedor_CNPJ" para crear uno nuevo. Razón social: ' + razon_social_val)
                    proveedor = Persona.objects.get_or_create(razon_social=razon_social_val, cnpj=cnpj_val, proveedor_receptor=1)[0]

        receptor = Persona.objects.get(cnpj=receptor_cnpj, proveedor_receptor=2)

        moneda_val = get('moneda')
        if not moneda_val:
            raise ValueError('Moneda es obligatorio')
        moneda = Moneda.objects.get(nombre__iexact=moneda_val)

        # --- FKs opcionales ---
        unidad_val = get('unidad_de_negocio')
        unidad = UnidadDeNegocio.objects.get(unidad_de_negocio__iexact=unidad_val) if unidad_val else None

        cliente_val = get('cliente_proyecto')
        cliente = ClienteProyecto.objects.get(cliente_proyecto__iexact=cliente_val) if cliente_val else None

        imputacion_val = get('imputacion')
        imputacion = Imputacion.objects.get(imputacion__iexact=imputacion_val) if imputacion_val else None

        municipio_val = get('municipio')
        municipio = Municipio.objects.get(nombre__iexact=municipio_val) if municipio_val else None

        # --- Archivo ---
        archivo_path = get('archivo')
        if not archivo_path:
            raise ValueError('Nombre_Archivo es obligatorio')
        filename = os.path.basename(str(archivo_path))
        if filename.lower() not in file_map:
            raise ValueError(f'Archivo "{filename}" no encontrado en el ZIP')
        with open(file_map[filename.lower()], 'rb') as f:
            archivo_contenido = ContentFile(f.read(), name=filename)

        # --- Fecha ---
        fecha_raw = get('fecha_documento')
        if isinstance(fecha_raw, datetime):
            fecha_documento = fecha_raw.date()
        elif isinstance(fecha_raw, date):
            fecha_documento = fecha_raw
        elif fecha_raw:
            fecha_documento = parse_date(str(fecha_raw))
            if not fecha_documento:
                raise ValueError(f'Data_Emissao inválida: {fecha_raw}')
        else:
            raise ValueError('Data_Emissao es obligatorio')

        # --- Campos numéricos obligatorios ---
        numero_val = get('numero')
        if numero_val is None:
            raise ValueError('Numero_Nota es obligatorio')
        try:
            numero_val = int(numero_val)
        except ValueError:
            raise ValueError(f'Numero_Nota inválido, debe ser un entero: {numero_val}')
        if numero_val > Documento.NUMERO_MAXIMO:
            raise ValueError(f'Numero_Nota inválido, no puede tener más de 15 cifras: {numero_val}')

        añomes_gasto = get('añomes_imputacion_gasto')
        if añomes_gasto is None:
            raise ValueError('Año/Mes_Imputación_Gasto es obligatorio')

        añomes_contable = get('añomes_imputacion_contable')
        if añomes_contable is None:
            raise ValueError('Año/Mes_Imputación_Contable es obligatorio')

        # --- tiene_cno: acepta "sim", "si", "true", "1", etc. ---
        tiene_cno_val = get('tiene_cno', False)
        if isinstance(tiene_cno_val, str):
            tiene_cno = tiene_cno_val.lower() in ('true', '1', 'si', 'sí', 'yes', 'sim')
        else:
            tiene_cno = bool(tiene_cno_val)

        documento = Documento(
            tipo_documento=tipo_documento,
            fecha_documento=fecha_documento,
            proveedor=proveedor,
            receptor=receptor,
            serie=int(get('serie', 0)),
            numero=int(numero_val),
            añomes_imputacion_gasto=int(añomes_gasto),
            añomes_imputacion_contable=int(añomes_contable),
            tiene_cno=tiene_cno,
            unidad_de_negocio=unidad,
            cliente_proyecto=cliente,
            imputacion=imputacion,
            concepto=str(get('concepto', '')),
            comentario=get('comentario'),
            total=get('total'),
            impuestos_retidos=get('impuestos_retidos'),
            moneda=moneda,
            municipio=municipio,
            archivo=archivo_contenido,
        )
        documento.save()
        return documento

