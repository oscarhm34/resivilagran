"""Las definiciones de las herramientas que ve el modelo.

Viven en un fichero aparte y en **orden fijo** a proposito: estos bytes van en
la posicion 0 del prefijo que se cachea en cada peticion, asi que montar la
lista iterando modulos o un set la reordenaria y tiraria la cache sin que nadie
se entere. Un fichero, una lista, un orden.
"""
from __future__ import annotations



TOOLS = [
    {
        "name": "buscar_residente",
        "description": (
            "Busca residentes por nombre y devuelve su id. **Es el primer paso de "
            "cualquier pregunta sobre un residente concreto**: las demás herramientas "
            "de residente piden el id, no el nombre. Acepta el nombre incompleto, las "
            "palabras en cualquier orden (nombre y apellidos dan igual), sin tildes y "
            "con erratas leves: pásale el nombre tal cual te lo digan, no intentes "
            "corregirlo. Devuelve id, nombre, habitación y grupo. Si no encuentra a "
            "nadie devuelve nombres parecidos en 'sugerencias' —entonces no digas que "
            "esa persona no existe: pregunta si se refieren a alguno de esos—; si "
            "devuelve varias coincidencias no elijas tú, enuméralas con la habitación y "
            "pide que concreten; y si la devuelve en 'inactivos', esa persona consta "
            "dada de baja: dilo y no consultes sus datos. NO busca trabajadoras: para "
            "eso, buscar_trabajador."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre del residente, entero o en parte, en el orden que sea"}
            },
            "required": ["nombre"]
        }
    },
    {
        "name": "info_residente",
        "description": (
            "Todo lo que se sabe de un residente, de una sola llamada. Úsala para "
            "'cómo está María', 'qué le pasa a Juan', 'cuéntame de ella', 'resumen de', "
            "'información de', 'qué sabemos de'. Trae: habitación y grupo, perfil "
            "médico (incluido el texto de medicación de su ficha), valoraciones Barthel, "
            "Norton y Pfeiffer —o sea dependencia y riesgo de úlceras—, notas recientes "
            "del personal, incidencias, últimas atenciones y el **contenido** de sus "
            "documentos (PIA, informes), así que también sirve para preguntas sobre lo "
            "que pone en ellos: dietas, objetivos, pautas. NO devuelve constantes "
            "vitales medidas (tensión, glucemia, temperatura): eso es "
            "constantes_vitales_residente. Necesita el id: si te dan un nombre, primero "
            "buscar_residente."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "residente_id": {"type": "integer", "description": "ID del residente"}
            },
            "required": ["residente_id"]
        }
    },
    {
        "name": "atenciones_residente",
        "description": (
            "Las atenciones de UN residente en UN día: 'qué le han hecho hoy a María', "
            "'qué atenciones ha tenido Juan el lunes', 'cuántas veces han entrado a su "
            "habitación'. Sin fecha, hoy. Para la pregunta al revés —qué residentes han "
            "recibido cierta atención— usa atenciones_por_tipo; para el día entero de "
            "toda la casa, atenciones_hoy. Necesita el id del residente."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "residente_id": {"type": "integer", "description": "ID del residente"},
                "fecha": {"type": "string", "description": "Fecha en formato YYYY-MM-DD (opcional, por defecto hoy)"}
            },
            "required": ["residente_id"]
        }
    },
    {
        "name": "atenciones_hoy",
        "description": (
            "Todas las atenciones de hoy en toda la residencia, agrupadas por residente: "
            "'qué se ha hecho hoy', 'cómo va el día', 'qué atenciones llevamos'. Solo "
            "hoy y sin filtros. Si preguntan por un tipo concreto o por una franja "
            "horaria, usa atenciones_por_tipo; por un residente, atenciones_residente; "
            "por otro día, resumen_dia."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        }
    },
    {
        "name": "atenciones_por_tipo",
        "description": (
            "Qué residentes han recibido un tipo de atención, y cuándo. Es la "
            "herramienta de 'quién ha...', 'a quién se le ha...', 'cuántas/cuántos... ha "
            "habido', 'se le ha dado/cambiado/duchado a alguien': 'quién ha hecho "
            "deposiciones', 'a quién se le ha cambiado el pañal esta mañana', 'cuántas "
            "diarreas ha habido esta semana', 'quién se ha duchado hoy', 'a quién han "
            "levantado'. El término puede ser una categoría (Deposiciones, Higiene) o un "
            "subtipo (DIARREA, FECALOMA): con la categoría devuelve todos sus subtipos. "
            "Acepta varios días con 'dias' y una franja horaria con 'desde_hora' y "
            "'hasta_hora' —para 'esta mañana', 'por la tarde', 'de noche'—. "
            "**Para la pregunta en negativo NO sirve** ('a quién NO se le ha...', 'quién "
            "se ha quedado sin...'): esta herramienta solo ve lo que sí se ha "
            "registrado y no sabe quiénes son todos los residentes; para eso está "
            "residentes_sin_atencion. Si no encuentra el tipo, mira los nombres reales "
            "con tipos_de_atencion y vuelve a intentarlo antes de decir que no ha pasado "
            "nada."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "description": "Nombre de la categoría o del subtipo de atención a buscar"},
                "fecha": {"type": "string", "description": "Día final del periodo, en formato YYYY-MM-DD (opcional, por defecto hoy)"},
                "dias": {"type": "integer", "description": "Cuántos días hacia atrás mirar, contando el de la fecha (por defecto 1, solo ese día)"},
                "desde_hora": {"type": "string", "description": "Hora de inicio de la franja, HH:MM o HH (opcional). Solo tiene sentido con dias=1"},
                "hasta_hora": {"type": "string", "description": "Hora de fin de la franja, HH:MM o HH (opcional)"}
            },
            "required": ["tipo"]
        }
    },
    {
        "name": "residentes_sin_atencion",
        "description": ("Residentes que NO han recibido un tipo de atención en un día, "
                        "opcionalmente dentro de una franja horaria. **Cualquier pregunta "
                        "en negativo es esta**: 'a quién no se le ha cambiado el pañal "
                        "entre las 9 y las 13', 'quién no ha desayunado', 'quién se ha "
                        "quedado sin ducha', 'qué residentes faltan por levantar', 'a "
                        "quién nos hemos dejado'. De cada uno dice cuándo recibió esa "
                        "atención por última vez y si la recibe habitualmente, que es lo "
                        "que distingue a quien se ha quedado sin ella de quien no la "
                        "necesita. Léela con cuidado: la aplicación no sabe qué residente "
                        "necesita cada atención, así que la lista NO es una lista de "
                        "fallos."),
        "input_schema": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "description": "Tipo o categoría de atención (ej. 'Cambio de pañal', 'Deposiciones')"},
                "fecha": {"type": "string", "description": "Fecha YYYY-MM-DD (opcional, por defecto hoy)"},
                "desde_hora": {"type": "string", "description": "Hora de inicio de la franja, HH:MM o HH (opcional)"},
                "hasta_hora": {"type": "string", "description": "Hora de fin de la franja, HH:MM o HH (opcional)"},
            },
            "required": ["tipo"],
        }
    },
    {
        "name": "tipos_de_atencion",
        "description": (
            "Lista los tipos de atención configurados, con sus subtipos y su horario. "
            "Úsala cuando no sepas con qué nombre se registra algo ('cómo se llama aquí "
            "lo de...', 'qué atenciones se registran'), y **úsala antes de rendirte**: si "
            "atenciones_por_tipo o residentes_sin_atencion no encuentran el tipo, mira "
            "aquí el nombre real y vuelve a intentarlo. Que no coincida el nombre no es "
            "lo mismo que que no haya pasado nada, y contestar lo segundo sería un error "
            "grave."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        }
    },
    {
        "name": "limpiezas_hoy",
        "description": (
            "Qué zonas se han limpiado hoy y cuáles quedan pendientes: 'qué falta por "
            "limpiar', 'cómo van las limpiezas', 'se ha limpiado ya el comedor', 'qué "
            "habitaciones quedan'. Solo hoy y la casa entera. Para una zona concreta —y "
            "para cualquier fecha— usa ultima_limpieza_zona."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        }
    },
    {
        "name": "ultima_limpieza_zona",
        "description": (
            "Cuándo se limpió por última vez una zona o habitación concreta: 'cuándo se "
            "limpió la 203', 'hace cuánto que no se limpia el baño de la primera "
            "planta', 'cuándo tocó el comedor'. Pide el número de la zona tal como se "
            "usa en la casa."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "numero_zona": {"type": "string", "description": "Número de la zona/habitación"}
            },
            "required": ["numero_zona"]
        }
    },
    {
        "name": "trabajadores_activos",
        "description": (
            "Quién tiene una limpieza o una atención **abierta ahora mismo**: 'quién está "
            "trabajando en este momento', 'qué se está haciendo ahora', 'quién tiene algo "
            "a medias'. No confundir con el cuadrante —quién tiene turno hoy es "
            "consultar_turnos—: aquí solo sale quien tiene una sesión sin cerrar."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        }
    },
    {
        "name": "uso_de_la_aplicacion",
        "description": ("Cuánto usa cada trabajadora la webapp del móvil en un periodo: "
                        "veces que ha entrado, limpiezas y atenciones que ha registrado y "
                        "cuándo se la vio por última vez. Para 'quién usa menos la "
                        "aplicación', 'quién no entra en la webapp', 'quién no registra "
                        "nada', 'quién lleva días sin aparecer', 'quién no la está "
                        "usando'. Devuelve también los días de turno y de ausencia de "
                        "cada una, que hacen falta para interpretar los ceros, y viene "
                        "ordenada de menos uso a más. Habla del trabajo de personas "
                        "concretas: mira el campo uso_comparable antes de nombrar a "
                        "nadie."),
        "input_schema": {
            "type": "object",
            "properties": {
                "dias": {"type": "integer", "description": "Días hacia atrás que se miran (por defecto 30)"}
            },
        }
    },
    {
        "name": "resumen_dia",
        "description": (
            "Los números de un día: cuántas limpiezas, cuántas atenciones, quién estuvo "
            "activo y qué zonas quedaron pendientes. Para 'cómo ha ido el día', 'resumen "
            "de ayer', 'cuántas atenciones hubo el lunes', 'qué tal el fin de semana'. "
            "**Acepta cualquier fecha**, al contrario que atenciones_hoy y limpiezas_hoy, "
            "así que es la que vale para días pasados."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "fecha": {"type": "string", "description": "Fecha en formato YYYY-MM-DD (opcional, por defecto hoy)"}
            },
        }
    },
    {
        "name": "buscar_trabajador",
        "description": (
            "Busca trabajadoras por nombre y devuelve su id: el primer paso de cualquier "
            "pregunta sobre una trabajadora concreta. Acepta el nombre incompleto, en "
            "cualquier orden, sin tildes y con erratas leves. Si no encuentra a nadie "
            "devuelve nombres parecidos en 'sugerencias': pregunta si se refieren a "
            "alguno de esos en vez de decir que no existe. NO busca residentes: para "
            "eso, buscar_residente."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre de la trabajadora, entero o en parte, en el orden que sea"}
            },
            "required": ["nombre"]
        }
    },
    {
        "name": "leer_documento_residente",
        "description": "Lee el contenido de un documento de un residente (PIA, informe médico, etc). Normalmente no necesitas usar esto porque info_residente ya incluye el contenido.",
        "input_schema": {
            "type": "object",
            "properties": {
                "documento_id": {"type": "integer", "description": "ID del documento a leer"}
            },
            "required": ["documento_id"]
        }
    },
    {
        "name": "residentes_con_documentos",
        "description": (
            "Qué residentes tienen documentos adjuntos, y de qué tipo: 'quién tiene PIA', "
            "'qué residentes tienen informe médico', 'a quién le falta el PIA', 'quién "
            "tiene pauta farmacológica'. Filtra por tipo. Para leer lo que pone **dentro** "
            "de los documentos de un residente, usa info_residente, que ya trae su "
            "contenido."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "description": "Filtrar por tipo: PIA, Informe médico, Pauta farmacológica, Consentimiento, Otros. Dejar vacío para todos."}
            },
        }
    },
    {
        "name": "constantes_vitales_residente",
        "description": (
            "Las constantes vitales **medidas** a un residente: tensión, glucemia, "
            "temperatura, saturación, peso. Para 'cuál es la tensión de María', 'cómo "
            "tiene el azúcar', 'la última glucemia de Juan', 'ha tenido fiebre estos "
            "días', 'cuánto pesa'. Filtra por tipo y por número de días. Necesita el id: "
            "si te dan un nombre, primero buscar_residente. Lo que es el estado general "
            "—valoraciones, notas, medicación de la ficha— va en info_residente."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "residente_id": {"type": "integer", "description": "ID del residente"},
                "dias": {"type": "integer", "description": "Últimos N días (por defecto 7)"},
                "tipo": {"type": "string", "description": "Filtrar por nombre del campo vital (ej: Sistólica, Glucosa). Vacío para todos."}
            },
            "required": ["residente_id"]
        }
    },
    {
        "name": "consultar_turnos",
        "description": (
            "El cuadrante de un día: quién trabaja, en qué turno y quién está ausente. "
            "Para 'quién trabaja hoy', 'quién está de tarde', 'quién hace noche el "
            "sábado', 'quién libra mañana', 'quién entra a las siete', 'está María hoy'. "
            "Sin fecha, hoy. Es el **plan**, no lo que está pasando: quién tiene algo "
            "abierto ahora mismo es trabajadores_activos. Si lo que preguntan es quién "
            "podría cubrir una falta, usa sugerir_cobertura."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "fecha": {"type": "string", "description": "Fecha en formato YYYY-MM-DD. Si no se indica, se usa hoy."}
            },
        }
    },
    {
        "name": "sugerir_cobertura",
        "description": (
            "Quién puede cubrir un turno que se ha quedado sin nadie. Para 'quién puede "
            "cubrir mañana por la mañana', 'María está de baja, quién la sustituye', "
            "'falta una persona el martes por la tarde', 'a quién llamo', 'quién puede "
            "entrar esta noche'. Tiene en cuenta horas trabajadas, descansos, "
            "competencias y equidad, así que explica el porqué de la sugerencia, no solo "
            "el nombre. Para ver quién está asignado y quién falta, antes "
            "consultar_turnos."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "fecha": {"type": "string", "description": "Fecha del turno a cubrir (YYYY-MM-DD)"},
                "turno": {"type": "string", "description": "Nombre corto del turno (ej: M, T, N1). Si no se sabe, dejarlo vacío."},
                "motivo": {"type": "string", "description": "Motivo de la búsqueda (ej: 'María está de baja', 'falta 1 persona por la tarde')"}
            },
            "required": ["fecha"]
        }
    },
    {
        "name": "como_funciona",
        "description": (
            "Explica COMO SE HACE algo en la aplicación: el procedimiento, paso a paso. "
            "Úsala cuando pregunten 'cómo se hace una cura', 'cómo funciona el control "
            "diario', 'qué tengo que hacer para...', o cualquier duda de procedimiento. "
            "No consulta datos de nadie: devuelve las instrucciones. Si la pregunta es de "
            "procedimiento, usa esta ANTES que ninguna otra: las demás miran la base de "
            "datos y no sabrían contestar."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tema": {
                    "type": "string",
                    "enum": ["curas", "control_diario"],
                    "description": "Sobre qué se pregunta. 'curas' cubre heridas, úlceras, apósitos y su seguimiento."
                }
            },
            "required": ["tema"]
        }
    },
]
