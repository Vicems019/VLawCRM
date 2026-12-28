from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Despacho, Usuario


# El panel técnico solo sirve para dar de alta despachos. Los datos de los clientes no se
# registran aquí a propósito: se gestionan desde la aplicación, con sus permisos.
@admin.register(Despacho)
class DespachoAdmin(admin.ModelAdmin):
    list_display = ["nombre", "creado"]
    fields = ["nombre"]

    def has_delete_permission(self, request, obj=None):
        return False  # Se llevaría por delante todos sus clientes y documentos.


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    list_display = ["username", "first_name", "last_name", "despacho", "rol", "is_active"]
    fieldsets = [*UserAdmin.fieldsets, ("Despacho", {"fields": ["despacho", "rol", "puede_editar_plazos"]})]
    add_fieldsets = [
        *UserAdmin.add_fieldsets,
        ("Despacho", {"fields": ["first_name", "last_name", "despacho", "rol"]}),
    ]
