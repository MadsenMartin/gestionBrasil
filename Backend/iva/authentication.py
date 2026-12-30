from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

class CookiesJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        access_token = request.COOKIES.get('access_token')
        if not access_token:
            return None
        
        validated_token = self.get_validated_token(access_token)

        try:
            user = self.get_user(validated_token)
        except:
            return None
        
        return (user, validated_token)


class ApiKeyAuthentication(BaseAuthentication):
    """
    Autenticación por header `Authorization: Api-Key <clave>`.

    No agregarla a DEFAULT_AUTHENTICATION_CLASSES: se declara vista por vista,
    y eso es lo que limita qué puede hacer una clave.
    """
    keyword = 'Api-Key'

    def authenticate(self, request):
        from .models import ApiKey

        partes = get_authorization_header(request).split()
        if not partes or partes[0].lower() != self.keyword.lower().encode():
            return None
        if len(partes) != 2:
            raise AuthenticationFailed('Formato esperado: "Authorization: Api-Key <clave>"')

        api_key = ApiKey.objects.select_related('usuario').filter(
            hash=ApiKey.hashear(partes[1].decode('latin-1')), activa=True, usuario__is_active=True
        ).first()
        if api_key is None:
            raise AuthenticationFailed('API key inválida o revocada')

        ApiKey.objects.filter(pk=api_key.pk).update(ultimo_uso=timezone.now())
        return (api_key.usuario, api_key)

    def authenticate_header(self, request):
        return self.keyword
