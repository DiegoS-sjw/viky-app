# Viky: tu asistente virtual

Asistente virtual de **BADA CORP** para organizar tareas, proyectos, notas, eventos y recordatorios,
con un chat inteligente y voz. Proyecto escolar hecho con Python (Flet + FastAPI).

## Descargar (Android)

1. Abre la página de [**Releases**](../../releases/latest) de este repositorio.
2. Descarga el archivo **`viky.apk`**.
3. Ábrelo en tu teléfono. Si Android lo pide, permite instalar apps de esta fuente
   y, si aparece el aviso de Play Protect, toca **"Instalar de todos modos"**
   (la app no está en la Play Store).
4. Crea una cuenta con tu correo y una contraseña de 8 o más caracteres.

> La primera vez que se conecta puede tardar unos segundos mientras despierta el servidor gratuito.

## Qué puede hacer

- Registro e inicio de sesión, y eliminar la cuenta.
- Tareas (con prioridad, fecha, recordatorio y proyecto), proyectos, notas, eventos y recordatorios.
- Chat con Viky, que crea y consulta todo lo anterior hablándole normal.
- Voz: dictar con el micrófono y escuchar las respuestas (se puede elegir la voz).
- Modo claro y oscuro.
- Avisos de recordatorios (con la app abierta, o con la app cerrada usando la app gratuita ntfy).

## Cómo está hecha

- **App:** Python con Flet (compilada a APK con GitHub Actions).
- **Servidor:** Python con FastAPI, en Render, con base de datos PostgreSQL (Neon).
- **Inteligencia:** modelos de NVIDIA (chat) y Groq (voz a texto).
