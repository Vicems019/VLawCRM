from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Despacho, Usuario

# El panel técnico solo sirve para dar de alta despachos. Los datos de los clientes no se
# registran aquí a propósito: se gestionan desde la aplicación, con sus permisos.
admin.site.register(Despacho)


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    list_display = ["username", "first_name", "last_name", "despacho", "rol", "is_active"]
    fieldsets = [*UserAdmin.fieldsets, ("Despacho", {"fields": ["despacho", "rol"]})]
