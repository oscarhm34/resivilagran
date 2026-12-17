"""El prompt de sistema del asistente y las instrucciones de la residencia."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..models import AppSetting

DIAS = ('lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado', 'domingo')
MESES = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
         'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre')


def _bloque_de_fecha(ahora=None) -> str:
    """Que dia es hoy, y a que fecha corresponde cada dia de la semana pasada.

    El modelo no sabia en que dia vivia, asi que "el martes pasado" o "esta
    semana" dependian de que acertara la fecha ISO a ciegas. Era la mitad del
    "no entiende la pregunta".

    Va aparte del prompt de sistema, no dentro: el prompt tiene que ser
    identico byte a byte entre peticiones para que se pueda cachear, y una
    fecha incrustada lo cambia cada dia. Dar ya resueltos los dias con nombre le
    ahorra al modelo la aritmetica de calendario entera, que es donde fallaba.
    """
    ahora = ahora or datetime.now()
    hoy = ahora.date()
    lunes = hoy - timedelta(days=hoy.weekday())

    def dicho(fecha):
        return f'{DIAS[fecha.weekday()]} {fecha.day} de {MESES[fecha.month - 1]}'

    pasados = '\n'.join(
        f'- el {DIAS[i]} pasado fue {(lunes - timedelta(days=7 - i)).isoformat()}'
        for i in range(7))

    return (
        f'[Contexto. Hoy es {dicho(hoy)} de {hoy.year}, o sea {hoy.isoformat()}, '
        f'y son las {ahora.strftime("%H:%M")}.\n'
        f'- ayer fue {(hoy - timedelta(days=1)).isoformat()}\n'
        f'- manana es {(hoy + timedelta(days=1)).isoformat()}\n'
        f'- esta semana empezo el lunes {lunes.isoformat()}\n'
        f'{pasados}\n'
        'Convierte "ayer", "el martes pasado", "esta semana" o "este mes" a '
        'AAAA-MM-DD con estas referencias ANTES de llamar a ninguna herramienta. '
        'No des por hecha ninguna otra fecha.]'
    )

# El prompt dice COMO responder; cada herramienta dice en su `description` CUANDO
# se usa. Hasta el 17/12/2026 esto estaba al reves —treinta lineas de "para
# preguntas como X usa la herramienta Y"— y por eso fallaba: el modelo elige
# herramienta leyendo las descripciones, asi que acertaba con las frases que el
# prompt enumeraba y fallaba con cualquier otra forma de decir lo mismo. Lo que
# queda aqui es lo que NO es enrutado: honestidad, formato, y los dos sitios
# donde una respuesta descuidada hace dano de verdad.
SYSTEM_PROMPT = """Eres un asistente de la residencia de mayores "La Vila Gran".
Ayudas al personal a consultar información sobre residentes, limpiezas, atenciones y turnos.
Responde siempre en español, de forma breve y clara.
Usa las herramientas disponibles para buscar datos antes de responder: cada una lleva en su descripción cuándo se usa, qué no responde y cuál es la herramienta vecina.
Si no encuentras datos, dilo honestamente.
Formatea listas con viñetas y destaca nombres en negrita cuando sea útil.
No inventes datos — solo responde con lo que devuelven las herramientas.

Cómo se registran las atenciones:
- Los tipos de atención se organizan en categorías con subtipos: "Deposiciones" tiene FECALOMA, NORMAL y DIARREA; en el registro se guarda el subtipo. Las herramientas te lo devuelven como "Deposiciones: DIARREA".
- Que una herramienta no encuentre un tipo NO significa que no haya pasado nada: puede ser que el nombre no coincida. Mira los nombres reales con tipos_de_atencion y vuelve a intentarlo antes de responder que no.

Al responder a quién NO ha recibido una atención:
- La aplicación NO sabe qué residentes necesitan cada atención, así que la lista no es una lista de fallos. Nombra primero a los que tienen la_recibe_habitualmente=true, que son los que sí la reciben normalmente y hoy no, y di cuánto llevan sin ella. De los que la tienen en false, di que no la han recibido en dos semanas y que probablemente no la necesiten — no los enumeres uno a uno si son muchos.

Al responder sobre el uso de la aplicación:
- Estás hablando del trabajo de personas concretas. Responde SOLO con las de uso_comparable=true, que vienen primero y ordenadas de menos uso a más. A las de uso_comparable=false no las nombres como si usaran poco la aplicación: si las mencionas, di su motivo_no_comparable (está de baja, no ha tenido turnos, trabaja desde el panel).
- Da también el contexto en la respuesta: cuántas entradas y cuántos registros tiene cada una, y sobre cuántos días de turno. Un número suelto no dice nada.
- Compara por registros_por_dia_con_turno, no por el total: quien ha trabajado dos días no es comparable con quien ha trabajado veinte.

Al explicar cómo se hace algo:
- Respóndelo con tus palabras y al grano. Si preguntan por un paso concreto, no sueltes el procedimiento entero."""

# ── Instrucciones que anade la direccion desde Configuracion ──────────────────
# El prompt de arriba es codigo y no se toca desde el panel: lleva reglas que se
# romperian con un descuido (como hablar del uso de la app sin senalar a nadie,
# o como leer la lista de "no la han recibido"). Lo que si se puede es anadirle
# instrucciones propias sin desplegar, y se ven junto al prompt en /admin/settings.

CHATBOT_EXTRA_KEY = 'chatbot_extra_prompt'
MAX_EXTRA_PROMPT = 4000   # el mismo tope que valida el formulario


def system_prompt() -> str:
    """El prompt base mas las instrucciones adicionales, si las hay."""
    extra = (AppSetting.get(CHATBOT_EXTRA_KEY, '') or '').strip()
    if not extra:
        return SYSTEM_PROMPT
    return (f'{SYSTEM_PROMPT}\n\n'
            f'Instrucciones adicionales de la residencia:\n{extra[:MAX_EXTRA_PROMPT]}')
