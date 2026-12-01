class SGISecurityHeadersMiddleware:
    """
    Aplica cabeceras defensivas OWASP / ISO-IEC 27001 (A.8.20 / A.8.26)
    y evita almacenamiento en caché de vistas autenticadas (ISO 27001 A.8.11).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("X-Frame-Options", "DENY")
        response.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), payment=(), usb=()")
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")

        user = getattr(request, "user", None)
        if user and user.is_authenticated:
            response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response["Pragma"] = "no-cache"
        return response