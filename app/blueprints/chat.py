"""Chat and audio transcription blueprint."""
from __future__ import annotations

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required
from flask_login import current_user

from .. import app, db, limiter
from ..models import ChatbotQuery
from ..utils import admin_required, _safe_commit, _current_worker_id

bp = Blueprint('chat', __name__)

# Una pregunta larga no la escribe nadie: es un cliente roto o alguien probando.
MAX_CARACTERES_PREGUNTA = 4000


def _leer_consulta():
    """(mensaje, historial, error). El error ya viene listo para devolver."""
    data = request.json or {}
    mensaje = (data.get('message') or '').strip()
    if not mensaje:
        return None, None, (jsonify({'error': 'Mensaje vacío'}), 400)
    if len(mensaje) > MAX_CARACTERES_PREGUNTA:
        return None, None, (jsonify({'error': 'La pregunta es demasiado larga'}), 400)
    # El historial llega del navegador y se acota en `chat()`: aqui solo se
    # comprueba que sea una lista, para no pasarle cualquier cosa.
    historial = data.get('historial')
    return mensaje, historial if isinstance(historial, list) else [], None


def _guardar_consulta(origen: str, cleaner_id, mensaje: str, respuesta: str,
                      traza: dict) -> None:
    """Deja constancia de la consulta en `chatbot_query`.

    Nunca puede tumbar la respuesta: si el guardado falla, la trabajadora ya
    tiene lo que preguntaba y lo que se pierde es una fila de diagnostico. Por
    eso el `try` ancho y el log sin detalle —la pregunta lleva nombres de
    residentes y no entra en `app.logger` ni aqui ni en ningun sitio—.
    """
    try:
        fila = ChatbotQuery(
            cleaner_id=cleaner_id,
            origen=origen,
            pregunta=mensaje,
            respuesta=respuesta,
            herramientas=', '.join(traza.get('herramientas', [])) or None,
            vueltas=traza.get('vueltas'),
            segundos=traza.get('segundos'),
            tokens_cache_leidos=traza.get('tokens_cache_leidos'),
            sin_datos=bool(traza.get('sin_datos')),
        )
        db.session.add(fila)
        ok, _ = _safe_commit('Error al guardar el registro del asistente')
        if not ok:
            app.logger.warning('No se pudo guardar el registro del asistente.')
    except Exception:                                    # noqa: BLE001
        db.session.rollback()
        app.logger.warning('No se pudo guardar el registro del asistente.')


@bp.route('/api/chat', methods=['POST'])
@limiter.limit("10/minute")
@jwt_required()
def api_chat():
    from ..chatbot import chat
    api_key = app.config.get('ANTHROPIC_API_KEY')
    if not api_key:
        return jsonify({'error': 'Chatbot no configurado (falta ANTHROPIC_API_KEY)'}), 503
    mensaje, historial, error = _leer_consulta()
    if error:
        return error
    traza: dict = {}
    try:
        response = chat(mensaje, api_key, historial=historial, traza=traza)
        _guardar_consulta('webapp', _current_worker_id(), mensaje, response, traza)
        return jsonify({'response': response}), 200
    except Exception as e:
        app.logger.error('Error del chatbot: %s', e, exc_info=True)
        return jsonify({'error': 'Error del chatbot: no se pudo procesar la consulta'}), 500


@bp.route('/api/transcribe', methods=['POST'])
@limiter.limit("20/minute")
@jwt_required()
def api_transcribe():
    return _transcribe_audio()


@bp.route('/admin/transcribe', methods=['POST'])
@limiter.limit("20/minute")
@admin_required
def admin_transcribe():
    return _transcribe_audio()


@bp.route('/admin/chat', methods=['POST'])
@limiter.limit("10/minute")
@admin_required
def admin_chat():
    from ..chatbot import chat
    api_key = app.config.get('ANTHROPIC_API_KEY')
    if not api_key:
        return jsonify({'error': 'Chatbot no configurado (falta ANTHROPIC_API_KEY)'}), 503
    mensaje, historial, error = _leer_consulta()
    if error:
        return error
    traza: dict = {}
    try:
        response = chat(mensaje, api_key, is_admin=True, historial=historial,
                        traza=traza)
        _guardar_consulta('panel', getattr(current_user, 'id', None), mensaje,
                          response, traza)
        return jsonify({'response': response}), 200
    except Exception as e:
        app.logger.error('Error del chatbot: %s', e, exc_info=True)
        return jsonify({'error': 'Error del chatbot: no se pudo procesar la consulta'}), 500


def _transcribe_audio():
    api_key = app.config.get('OPENAI_API_KEY')
    if not api_key:
        return jsonify({'error': 'Transcripción no configurada (falta OPENAI_API_KEY)'}), 503
    audio_file = request.files.get('audio')
    if not audio_file:
        return jsonify({'error': 'No se recibió audio'}), 400
    try:
        import requests as req
        resp = req.post(
            'https://api.openai.com/v1/audio/transcriptions',
            headers={'Authorization': f'Bearer {api_key}'},
            files={'file': (audio_file.filename or 'audio.webm', audio_file.stream, audio_file.content_type or 'audio/webm')},
            data={'model': 'whisper-1', 'language': 'es'},
            timeout=30,
        )
        if resp.status_code != 200:
            app.logger.error('La API de transcripcion devolvio %s', resp.status_code)
            return jsonify({'error': 'Error en la transcripción'}), 500
        text = resp.json().get('text', '')
        return jsonify({'text': text}), 200
    except Exception as e:
        app.logger.error('Error en la transcripcion: %s', e)
        return jsonify({'error': 'Error en la transcripción'}), 500
