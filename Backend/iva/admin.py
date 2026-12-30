from django.contrib import admin, messages
from .models import *
# Register your models here.

class PersonaAdmin(admin.ModelAdmin):
    search_fields = ('razon_social', 'nombre_fantasia', 'cnpj')

admin.site.register(Persona, PersonaAdmin)
admin.site.register(TiposDocumento)
class DocumentoAdmin(admin.ModelAdmin):
    search_fields = ('proveedor__razon_social', 'numero', 'serie', 'fecha_documento')

admin.site.register(Documento, DocumentoAdmin)

admin.site.register(EstadoDocumento)
class ImputacionAdmin(admin.ModelAdmin):
    search_fields = ('imputacion',)
    list_display = ('imputacion',)
admin.site.register(Imputacion, ImputacionAdmin)
class ClienteProyectoAdmin(admin.ModelAdmin):
    search_fields = ('cliente_proyecto',)
    list_display = ('cliente_proyecto',)
admin.site.register(ClienteProyecto, ClienteProyectoAdmin)
class UnidadDeNegocioAdmin(admin.ModelAdmin):
    search_fields = ('unidad_de_negocio',)
    list_display = ('unidad_de_negocio',)
admin.site.register(UnidadDeNegocio, UnidadDeNegocioAdmin)

class ApiKeyAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'inicio', 'usuario', 'activa', 'creada', 'ultimo_uso')
    list_filter = ('activa',)
    readonly_fields = ('inicio', 'creada', 'ultimo_uso')

    def save_model(self, request, obj, form, change):
        clave = None if change else obj.generar_clave()
        super().save_model(request, obj, form, change)
        if clave:
            self.message_user(request, f'Clave generada: {clave} (copiala ahora, no se vuelve a mostrar)', messages.WARNING)
admin.site.register(ApiKey, ApiKeyAdmin)
