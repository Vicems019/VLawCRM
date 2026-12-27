from django.conf import settings
from django.utils import timezone

from .models import Aviso, Documento, Plazo
from .services import ia


def general(request):
    """Datos que necesitan todas las pantallas."""
    if not getattr(request, "user", None) or not request.user.is_authenticated:  # Sin usuario, en errores tempranos.
        return {"nombre_app": settings.NOMBRE_APP}
    yo = request.user
    return {
        "nombre_app": settings.NOMBRE_APP,
        "avisos_sin_leer": Aviso.objects.de(yo).sin_leer().count(),
        "avisos_por_confirmar": Documento.objects.de(yo).a_cargo_de(yo).con_plazos_por_confirmar().count(),
        "ia_disponible": ia.disponible(),
        "max_subida_mb": settings.MAX_SUBIDA_MB,
        "plazos_vencidos": Plazo.objects.de(yo).a_cargo_de(yo).pendientes().filter(vence__lt=timezone.localdate()).count(),
    }
