"""Voz para Viky (solo escritorio/Windows): dictar con el micrófono y leer las respuestas en voz alta.

Dictado:  sounddevice (graba) + SpeechRecognition (usa el reconocimiento gratuito de Google, requiere internet).
Lectura:  voces de Windows mediante PowerShell, sin instalar nada.
Instalación del dictado:  py -3.13 -m pip install sounddevice SpeechRecognition
"""
import os
import re
import subprocess
import sys
import tempfile

try:
    import sounddevice as sd
    import speech_recognition as sr

    DICTADO_OK = True
except ImportError:  # sin los paquetes la app funciona igual, solo sin micrófono
    DICTADO_OK = False

LECTURA_OK = sys.platform == "win32"
RATE = 16000


class Grabadora:
    """Graba del micrófono hasta que se llame a detener()."""

    def __init__(self):
        self.frames = []
        self.stream = None
        self.rate = RATE

    def iniciar(self):
        """Abre el micrófono predeterminado; si Windows lo rechaza, prueba los demás micrófonos."""
        self.frames = []
        candidatos = [None] + [
            i for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0
        ]
        ultimo = None
        for dispositivo in candidatos:
            try:
                info = sd.query_devices(dispositivo, "input")
                self.rate = int(info["default_samplerate"])
                self.stream = sd.RawInputStream(
                    samplerate=self.rate,
                    channels=1,
                    dtype="int16",
                    device=dispositivo,
                    callback=lambda datos, n, t, estado: self.frames.append(bytes(datos)),
                )
                self.stream.start()
                return
            except Exception as exc:
                ultimo = exc
                self.stream = None
        raise RuntimeError(
            "Windows no dejó abrir ningún micrófono. Revisa Configuración > Privacidad y seguridad > "
            f"Micrófono y activa 'Permitir que las aplicaciones de escritorio accedan al micrófono'. ({ultimo})"
        )

    def detener(self):
        """Termina la grabación y devuelve el texto dictado ('' si no se entendió nada)."""
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        audio = b"".join(self.frames)
        if len(audio) < self.rate * 2 * 0.4:  # menos de 0.4 s: fue un toque sin hablar
            return ""
        reconocedor = sr.Recognizer()
        try:
            return reconocedor.recognize_google(sr.AudioData(audio, self.rate, 2), language="es-MX")
        except sr.UnknownValueError:
            return ""


_proceso = None


def callar():
    global _proceso
    if _proceso and _proceso.poll() is None:
        _proceso.kill()
    _proceso = None


def hablar(texto):
    """Lee el texto con una voz en español de Windows (si hay una instalada)."""
    global _proceso
    if not LECTURA_OK:
        return
    callar()
    # quita emojis y símbolos raros para que no los deletree
    limpio = re.sub(r"[^\w\s.,;:¿?¡!()\-/%$@áéíóúüñÁÉÍÓÚÜÑ]", " ", texto)
    archivo = os.path.join(tempfile.gettempdir(), "viky_voz.txt")
    with open(archivo, "w", encoding="utf-8") as f:
        f.write(limpio)
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "foreach ($v in $s.GetInstalledVoices()) {"
        "  if ($v.VoiceInfo.Culture.Name -like 'es*') { $s.SelectVoice($v.VoiceInfo.Name); break } };"
        f"$s.Speak((Get-Content -Raw -Encoding UTF8 '{archivo}'))"
    )
    _proceso = subprocess.Popen(
        ["powershell", "-NoProfile", "-Command", script],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
