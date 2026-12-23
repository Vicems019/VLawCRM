from django.conf import settings

from .models import Plazo
from .services import ia


def general(request):
    """Datos que necesitan todas las pantallas."""
    if not request.user.is_authenticated:
        return {"nombre_app": settings.NOMBRE_APP}
    vencidos = [p for p in Plazo.objects.de(request.user).pendientes()[:50] if p.dias_restantes < 0]
    return {
        "nombre_app": settings.NOMBRE_APP,
        "ia_disponible": ia.disponible(),
        "max_subida_mb": settings.MAX_SUBIDA_MB,
        "plazos_vencidos": len(vencidos),
    }
