"""Conexión de la app con el backend (FastAPI)."""
import os
from concurrent.futures import ThreadPoolExecutor

import httpx

# En la misma computadora: http://127.0.0.1:8000
# Emulador de Android:     http://10.0.2.2:8000
# Celular real:            http://IP-DE-TU-PC:8000 (arranca uvicorn con --host 0.0.0.0)
try:  # en el celular la dirección viene de config.py; en la PC se usa el servidor local
    from config import URL_SERVIDOR
except ImportError:
    URL_SERVIDOR = "http://127.0.0.1:8000"

BASE_URL = os.getenv("ASISTENTE_API", URL_SERVIDOR)


class ApiError(Exception):
    def __init__(self, mensaje, status=0):
        super().__init__(mensaje)
        self.status = status


class Api:
    def __init__(self):
        self.token = None
        self.http = httpx.Client(base_url=BASE_URL, timeout=120)

    def _pedir(self, metodo, ruta, **kwargs):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            r = self.http.request(metodo, ruta, headers=headers, **kwargs)
        except httpx.TimeoutException:
            raise ApiError("Viky tardó demasiado en responder. Intenta de nuevo en un momento.")
        except httpx.HTTPError:
            raise ApiError("No se pudo conectar con el servidor. ¿Está encendido?")
        if r.status_code >= 400:
            try:
                detalle = r.json().get("detail")
            except Exception:
                detalle = None
            if isinstance(detalle, list):
                detalle = "Revisa los datos: correo válido y contraseña de 8 o más caracteres"
            raise ApiError(detalle or f"Error {r.status_code}", r.status_code)
        return r.json() if r.content else None

    # ----- sesión -----
    def entrar(self, correo, clave):
        datos = self._pedir("POST", "/auth/login", json={"email": correo, "password": clave})
        self.token = datos["access_token"]

    def registrar(self, correo, clave, nombre):
        datos = self._pedir(
            "POST", "/auth/register", json={"email": correo, "password": clave, "name": nombre}
        )
        self.token = datos["access_token"]

    def borrar_cuenta(self, clave):
        self._pedir("POST", "/me/delete", json={"password": clave})
        self.token = None

    # ----- genéricos -----
    def get(self, ruta):
        return self._pedir("GET", ruta)

    def post(self, ruta, datos):
        return self._pedir("POST", ruta, json=datos)

    def patch(self, ruta, datos):
        return self._pedir("PATCH", ruta, json=datos)

    def delete(self, ruta):
        return self._pedir("DELETE", ruta)

    def varios(self, *rutas):
        """Pide varias rutas a la vez (en paralelo) y devuelve las respuestas en el mismo orden."""
        with ThreadPoolExecutor(max_workers=len(rutas)) as pool:
            return list(pool.map(self.get, rutas))

    # ----- voz (en el servidor) -----
    def transcribir(self, datos, nombre="audio.m4a"):
        """Manda un audio al servidor y devuelve el texto que se entendió."""
        r = self._pedir("POST", "/voz/transcribir", files={"audio": (nombre, datos, "audio/mp4")})
        return r["text"]

    def hablar(self, texto, voz=None, velocidad=0):
        """Pide al servidor la voz de Viky; devuelve el audio mp3 en base64 ('' si no hay)."""
        return self._pedir(
            "POST", "/voz/hablar", json={"text": texto, "voice": voz, "rate": velocidad}
        )["audio"]

    def voces(self):
        """Voces que ofrece el servidor: {'default': código, 'voces': {código: nombre}}."""
        return self._pedir("GET", "/voz/voces")

    def datos_notificaciones(self):
        return self._pedir("GET", "/me/notificaciones")

    def probar_notificacion(self):
        return self._pedir("POST", "/me/notificaciones/probar")

    # ----- chat -----
    def chat(self, mensaje, historial):
        return self._pedir("POST", "/chat", json={"message": mensaje, "history": historial})
