from ast import mod
import hashlib
import secrets
from django.db import models
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import transaction
from tesoreria.models import Caja, Registro

class Persona(models.Model):
    proveedor_receptor_choices = [
        (1, "Proveedor"),
        (2, "Receptor")
    ]
    razon_social = models.CharField(max_length=100, null=True, blank=True)
    nombre_fantasia = models.CharField(max_length=100, null=True, blank=True)
    proveedor_receptor = models.IntegerField(choices=proveedor_receptor_choices, default=1)
    cnpj = models.CharField(max_length=18, null=True, blank=True)
    cbu_alias = models.CharField(max_length=35, null=True, blank=True)
    #empleado = models.BooleanField(default=False)
    imputacion = models.ForeignKey('iva.imputacion', on_delete=models.DO_NOTHING, null=True, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        if self.razon_social and self.nombre_fantasia:
            return f"{self.razon_social} ({self.nombre_fantasia})"
        return self.razon_social or self.nombre_fantasia or "Sin nombre"

    def delete(self, *args, **kwargs):
        self.activo = False
        self.save()
    
    def nombre(self):
        return self.razon_social or self.nombre_fantasia or "Sin nombre"

    class Meta:
        verbose_name = "Persona"
        verbose_name_plural = "Personas"
        ordering = ['nombre_fantasia']

class TiposDocumento(models.Model):
    tipo_documento = models.CharField(max_length=30)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.tipo_documento

class UnidadDeNegocio(models.Model):
    unidad_de_negocio = models.CharField(max_length=30)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.unidad_de_negocio

class ClienteProyecto(models.Model):
    cliente_proyecto = models.CharField(max_length=50)
    activo = models.BooleanField(default=True)
    unidad_de_negocio = models.ForeignKey(UnidadDeNegocio, on_delete=models.DO_NOTHING, default=1)
    porcentaje = models.DecimalField(decimal_places=2, max_digits= 5, default=100.00)

    def __str__(self):
        return self.cliente_proyecto
    
    def delete(self, *args, **kwargs):
        self.activo = False
        self.save()

class Imputacion(models.Model):
    imputacion = models.CharField(max_length=100)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.imputacion

class Documento(models.Model):

    def ruta_archivo(instance, filename):
        # Obtener el nombre del proveedor
        proveedor_nombre = instance.proveedor.nombre().replace(" ", "_")
        # Obtener el año actual o de la fecha de la factura
        año = instance.fecha_documento.year
        # Crear la ruta completa
        ruta = f"documentos/{proveedor_nombre}/{año}/{filename}"  
        return ruta

    tipo_documento = models.ForeignKey(TiposDocumento, on_delete=models.DO_NOTHING, blank=False,null=False)
    fecha_documento = models.DateField()
    proveedor = models.ForeignKey(Persona, on_delete=models.DO_NOTHING, related_name="proveedor_documento")
    receptor = models.ForeignKey(Persona, on_delete=models.DO_NOTHING, related_name="receptor_documento")
    serie = models.SmallIntegerField(default=0)
    # Hasta 15 cifras: con más, el navegador lo redondea (Number de JavaScript)
    NUMERO_MAXIMO = 10 ** 15 - 1
    numero = models.BigIntegerField(validators=[MaxValueValidator(NUMERO_MAXIMO)])
    # Texto y no número: tiene 44 dígitos (NF-e) o 50 (NFS-e nacional) y puede llevar letras
    chave_de_acesso = models.CharField(max_length=50, null=True, blank=True, db_index=True)
    añomes_imputacion_gasto = models.IntegerField()
    añomes_imputacion_contable = models.IntegerField(
    validators=[
        MinValueValidator(202001),  # Enero 2020
        MaxValueValidator(209912)   # Diciembre 2099
    ], default=202509)
    tiene_cno = models.BooleanField(default=False)
    unidad_de_negocio = models.ForeignKey(UnidadDeNegocio, on_delete=models.DO_NOTHING, null=True)
    cliente_proyecto = models.ForeignKey(ClienteProyecto, on_delete=models.DO_NOTHING, null=True)
    imputacion = models.ForeignKey(Imputacion, on_delete=models.DO_NOTHING, null=True)
    concepto = models.CharField(max_length=100)
    comentario = models.CharField(max_length=100, null=True, blank=True)
    total = models.DecimalField(decimal_places=2, max_digits= 15, null=True, blank=True)
    impuestos_retidos = models.DecimalField(decimal_places=2, max_digits= 15, null=True, blank=True)
    moneda = models.ForeignKey('shared.Moneda', on_delete=models.DO_NOTHING)
    fecha_pago = models.DateField(null=True, blank=True)
    # La ruta incluye el nombre del proveedor (hasta 100 caracteres), no entra en el default de 100
    archivo = models.FileField(upload_to=ruta_archivo, max_length=255)
    fecha_carga = models.DateTimeField(auto_now_add=True)
    municipio = models.ForeignKey('shared.Municipio', on_delete=models.DO_NOTHING, null=True)
    imputado = models.BooleanField(default=False) # Indica si el documento tiene un registro FC asociado
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.proveedor} - {self.tipo_documento} {self.serie}-{self.numero}"
    
    def delete(self, user=None, *args, **kwargs):
        # Marcar como eliminado en lugar de borrar realmente
        self.activo = False
        self.save()

    @transaction.atomic
    def imputar(self, fecha_reg, monto_pagado=None):
        self.imputado = True
        self.save(update_fields=['imputado'])
        registro = Registro.objects.create(
            tipo_reg = 'FC',
            fecha_reg = fecha_reg,
            añomes_imputacion = self.añomes_imputacion_gasto,
            unidad_de_negocio = self.unidad_de_negocio,
            cliente_proyecto = self.cliente_proyecto,
            proveedor = self.proveedor,
            imputacion = self.imputacion,
            observacion = self.concepto,
            monto_gasto_ingreso_neto = -monto_pagado if monto_pagado else -self.total,
            moneda = self.moneda,
            caja = Caja.objects.get_or_create(caja='Facturas')[0]
        )
        registro.documento.set([self])
        return registro

    
    class Meta:
        unique_together = ('tipo_documento', 'serie', 'numero', 'proveedor', 'activo')
    ordering = ['-fecha_documento', '-id']

    # Largo mínimo para tomar la chave como única entre todos los proveedores. Las NFS-e
    # municipales usan códigos cortos que sí pueden repetirse.
    LARGO_CHAVE_UNICA = 44

    @classmethod
    def buscar_duplicado(cls, tipo_documento, numero, proveedor, serie=0, chave_de_acesso=None, **_):
        """Documento activo que ya representa al mismo comprobante, o None."""
        filtro = models.Q(tipo_documento=tipo_documento, serie=serie, numero=numero, proveedor=proveedor)
        if chave_de_acesso and len(chave_de_acesso) >= cls.LARGO_CHAVE_UNICA:
            filtro |= models.Q(chave_de_acesso=chave_de_acesso)
        return cls.objects.filter(filtro, activo=True).order_by('id').first()

    def validate_unique(self, exclude=None):
        super().validate_unique(exclude)
        if Documento.objects.filter(
            tipo_documento=self.tipo_documento,
            serie=self.serie,
            numero=self.numero,
            proveedor=self.proveedor,
            activo=self.activo
        ).exclude(pk=self.pk).exists():
            raise ValidationError(
                {'__all__': 'Ya existe un documento activo con ese tipo, Serie, número y proveedor.'}
            )

class EstadoDocumento(models.Model):

    ESTADOS_CHOICES = [
        (1,"Cargado"),
        (2, "Modificado"),
        (3,"Pagado"),
        (4,"Eliminado"),
        (5,"Restaurado")
    ]

    documento = models.ForeignKey(Documento,on_delete=models.DO_NOTHING)
    estado = models.IntegerField(choices=ESTADOS_CHOICES, default=1)
    usuario = models.ForeignKey(User, null=True, blank=True,related_name='documentos_eliminados', on_delete=models.DO_NOTHING)
    timestamp = models.DateTimeField(auto_now_add=True)

class ApiKey(models.Model):
    """
    Clave de larga duración para que una app externa use la API sin navegador.
    Sólo sirve en las vistas que declaran ApiKeyAuthentication; en el resto de la API da 401.
    Se guarda únicamente el hash: la clave en texto plano se ve una sola vez, al generarla.
    """
    PREFIJO = 'gbr_'

    nombre = models.CharField(max_length=100, help_text='Para qué app o persona es esta clave')
    usuario = models.ForeignKey(User, on_delete=models.CASCADE, related_name='api_keys',
                                help_text='Usuario a nombre del cual actúa la clave')
    inicio = models.CharField(max_length=12, editable=False, help_text='Primeros caracteres, para reconocerla')
    hash = models.CharField(max_length=64, unique=True, editable=False)
    activa = models.BooleanField(default=True, help_text='Desmarcar para revocarla')
    creada = models.DateTimeField(auto_now_add=True)
    ultimo_uso = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "API key"
        verbose_name_plural = "API keys"

    def __str__(self):
        return f"{self.nombre} ({self.inicio}...)"

    @staticmethod
    def hashear(clave):
        # Alcanza con SHA-256 porque la clave es aleatoria de 256 bits, no una contraseña elegida
        return hashlib.sha256(clave.encode()).hexdigest()

    def generar_clave(self):
        """Asigna una clave nueva (sin guardar) y la devuelve en texto plano."""
        clave = self.PREFIJO + secrets.token_urlsafe(32)
        self.inicio = clave[:12]
        self.hash = self.hashear(clave)
        return clave
