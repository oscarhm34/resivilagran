"""Control de presencia: fichar la entrada y la salida de la jornada.

La aplicacion sabia **que** se habia hecho —cada atencion y cada limpieza, con su
hora de inicio y de fin— pero no **cuando habia estado cada una en la casa**. Las
horas de jornada se llevaban fuera del sistema.

Aqui viven las dos puntas: lo que ficha la trabajadora desde el movil (tres rutas
JWT, y la webapp no la deja hacer nada mas hasta que ficha la entrada) y lo que ve
y corrige coordinacion desde el panel.

Dos reglas que no son evidentes y estan comprobadas con tests:

- **Una jornada abierta por persona.** Un segundo toque en "Registrar entrada" no
  abre otra fila: devuelve la que ya hay.
- **No se ficha la salida con trabajo sin cerrar.** Una atencion o una limpieza
  abierta quedaria abierta para siempre y, encima, fuera de la jornada.

Y una que es decision de negocio: una jornada **no se cierra sola nunca**. Ver el
comentario de `AttendanceRecord` en `app/models.py`.
"""
from __future__ import annotations

from datetime import datetime, date
from io import BytesIO

import pandas as pd
from flask import (Blueprint, request, jsonify, render_template, redirect,
                   url_for, flash, send_file)
from flask_jwt_extended import jwt_required
from flask_login import current_user
from sqlalchemy.orm import joinedload

from .. import db, app, limiter
from ..models import (AttendanceRecord, CareRecord, CleaningRecord, Cleaner)
from ..utils import (admin_required, _verify_worker_id, _current_worker_id,
                     _safe_commit, _safe_flush, log_audit, _dispositivo_actual,
                     _iso_con_zona, _format_duration, volver_atras,
                     _cerrar_jornadas_vencidas)

bp = Blueprint('attendance', __name__)


# ── HELPERS ─────────────────────────────────────────────────────────────────

def _trabajo_sin_cerrar(cleaner_id: int) -> list[dict]:
    """Que tiene abierto ahora mismo: `[{'tipo': ..., 'nombre': ...}]`.

    No sirve `_check_single_session_conflict()`: ese solo responde si esta
    activado el ajuste `single_session`, y aqui la comprobacion es siempre.

    Sale en piezas y no como frase hecha porque el movil se ve tambien en arabe,
    frances e ingles: la frase la monta el cliente con sus traducciones, y aqui
    solo viajan el tipo y el nombre propio, que no se traducen.
    """
    pendiente = []
    for rec in CareRecord.query.options(joinedload(CareRecord.resident))\
            .filter_by(worker_id=cleaner_id, end_time=None).all():
        pendiente.append({'tipo': 'atencion',
                          'nombre': rec.resident.name if rec.resident else None})
    for rec in CleaningRecord.query.options(joinedload(CleaningRecord.room))\
            .filter_by(cleaner_id=cleaner_id, end_time=None).all():
        pendiente.append({'tipo': 'limpieza',
                          'nombre': rec.room.number if rec.room else None})
    return pendiente


def _frase_pendiente(pendiente: list[dict]) -> str:
    """Lo mismo en castellano, para quien no monte la frase (tests, logs)."""
    partes = []
    for p in pendiente:
        if p['tipo'] == 'limpieza':
            partes.append(f'limpieza de {p["nombre"]}' if p['nombre'] else 'una limpieza')
        else:
            partes.append(f'atención de {p["nombre"]}' if p['nombre'] else 'una atención')
    return ', '.join(partes)


def _dict_jornada(reg: AttendanceRecord) -> dict:
    """La jornada tal como la lee el movil."""
    return {
        'id': reg.id,
        'check_in': _iso_con_zona(reg.check_in),
        'check_out': _iso_con_zona(reg.check_out),
    }


def _parse_momento(texto: str):
    """Un `datetime-local` del formulario del panel, o None si no vale."""
    for formato in ('%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.strptime((texto or '').strip(), formato)
        except ValueError:
            continue
    return None


def _horas(segundos: float | None) -> float:
    """Segundos a horas con dos decimales, que es como se suman en la hoja."""
    return round((segundos or 0) / 3600, 2)


# ── WEBAPP DE TRABAJADORAS (JWT) ────────────────────────────────────────────

@bp.route('/api/worker/attendance')
@jwt_required()
def estado_presencia():
    """Si esta dentro ahora mismo y desde cuando.

    Lo pide la webapp al entrar, antes de dejar hacer nada mas.
    """
    cleaner_id = _current_worker_id()
    if not cleaner_id:
        return jsonify({'error': 'Trabajador no encontrado'}), 404
    # Se comprueba tambien aqui y no solo en el panel: con una jornada de hace
    # tres dias abierta, a esta trabajadora no le saldria nunca la pantalla de
    # fichar y no podria registrar la entrada de hoy.
    if _cerrar_jornadas_vencidas():
        ok, error = _safe_commit('Error al cerrar las jornadas vencidas')
        if not ok:
            app.logger.error('No se pudieron cerrar las jornadas vencidas: %s', error)
    abierto = AttendanceRecord.abierto_de(cleaner_id)
    return jsonify({'abierto': _dict_jornada(abierto) if abierto else None}), 200


@bp.route('/api/worker/attendance/in', methods=['POST'])
@jwt_required()
@limiter.limit("10/minute", methods=["POST"])
def fichar_entrada():
    data = request.json or {}
    worker_id = data.get('worker_id')
    if worker_id and not _verify_worker_id(worker_id):
        return jsonify({'error': 'No autorizado'}), 403
    # Manda siempre el del token: el `worker_id` del cliente solo se comprueba.
    cleaner_id = _current_worker_id()
    if not cleaner_id:
        return jsonify({'error': 'Trabajador no encontrado'}), 404

    # Un segundo toque no abre otra jornada. Pasa de verdad: el boton es grande
    # y la respuesta tarda lo que tarde la red.
    abierto = AttendanceRecord.abierto_de(cleaner_id)
    if abierto:
        return jsonify({'error': 'Ya tienes la entrada registrada.',
                        'abierto': _dict_jornada(abierto)}), 409

    reg = AttendanceRecord(cleaner_id=cleaner_id, check_in=datetime.now(),
                           device_in_id=_dispositivo_actual())
    db.session.add(reg)
    ok, error = _safe_flush('Error al registrar la entrada')
    if not ok:
        return jsonify({'error': error}), 500
    log_audit('create', 'attendance_record', reg.id, {'tipo': 'entrada'})
    ok, error = _safe_commit('Error al registrar la entrada')
    if not ok:
        return jsonify({'error': error}), 500
    return jsonify({'ok': True, 'abierto': _dict_jornada(reg)}), 200


@bp.route('/api/worker/attendance/out', methods=['POST'])
@jwt_required()
@limiter.limit("10/minute", methods=["POST"])
def fichar_salida():
    data = request.json or {}
    worker_id = data.get('worker_id')
    if worker_id and not _verify_worker_id(worker_id):
        return jsonify({'error': 'No autorizado'}), 403
    cleaner_id = _current_worker_id()
    if not cleaner_id:
        return jsonify({'error': 'Trabajador no encontrado'}), 404

    abierto = AttendanceRecord.abierto_de(cleaner_id)
    if not abierto:
        return jsonify({'error': 'No tienes ninguna entrada registrada.'}), 400

    # Se comprueba antes de tocar la fila: un rechazo no puede dejar la jornada
    # a medio cerrar.
    pendiente = _trabajo_sin_cerrar(cleaner_id)
    if pendiente:
        return jsonify({
            'error': f'Antes de salir tienes que cerrar: {_frase_pendiente(pendiente)}.',
            'code': 'TRABAJO_ABIERTO',
            'pendiente': pendiente,
        }), 409

    abierto.check_out = datetime.now()
    abierto.device_out_id = _dispositivo_actual()
    log_audit('update', 'attendance_record', abierto.id, {'tipo': 'salida'})
    ok, error = _safe_commit('Error al registrar la salida')
    if not ok:
        return jsonify({'error': error}), 500
    return jsonify({
        'ok': True,
        'duration_display': _format_duration(abierto.check_in, abierto.check_out),
    }), 200


# ── PANEL ───────────────────────────────────────────────────────────────────

@bp.route('/presencia')
@admin_required
def control_presencia():
    """Quien esta dentro ahora, y las jornadas de una persona en un mes."""
    # Tambien aqui, y no solo en la portada: a esta pagina se entra directa
    # desde el menu y desde el acceso rapido, y es justamente donde se ven y se
    # corrigen esas filas. Llegar y encontrarse una jornada de hace tres dias
    # contada como "dentro ahora" seria el peor sitio para que pasara.
    if _cerrar_jornadas_vencidas():
        ok, error = _safe_commit('Error al cerrar las jornadas vencidas')
        if not ok:
            app.logger.error('No se pudieron cerrar las jornadas vencidas: %s', error)

    worker_id = request.args.get('worker_id', '', type=str)
    mes = request.args.get('month', '') or date.today().strftime('%Y-%m')

    try:
        anyo, numero_mes = int(mes[:4]), int(mes[5:7])
        desde = date(anyo, numero_mes, 1)
    except (ValueError, IndexError):
        flash('Formato de mes no válido.', 'warning')
        return redirect(url_for('attendance.control_presencia'))
    hasta = date(anyo + (numero_mes == 12), (numero_mes % 12) + 1, 1)

    consulta = AttendanceRecord.query.options(
        joinedload(AttendanceRecord.cleaner),
        joinedload(AttendanceRecord.corrector),
    ).filter(AttendanceRecord.check_in >= datetime.combine(desde, datetime.min.time()),
             AttendanceRecord.check_in < datetime.combine(hasta, datetime.min.time()))
    if worker_id:
        consulta = consulta.filter(AttendanceRecord.cleaner_id == int(worker_id))
    jornadas = consulta.order_by(AttendanceRecord.check_in.desc()).all()

    hoy_inicio = datetime.combine(date.today(), datetime.min.time())
    filas = [{
        'reg': j,
        'duracion': _format_duration(j.check_in, j.check_out),
        'horas': _horas(j.calculate_duration()),
        # Abierta y de hoy es alguien que esta dentro; abierta y de ayer es una
        # salida olvidada, y eso hay que corregirlo a mano.
        'dentro': j.check_out is None and j.check_in >= hoy_inicio,
        'olvidada': j.check_out is None and j.check_in < hoy_inicio,
    } for j in jornadas]

    # Las dos listas van separadas a proposito. "Cuanta gente hay ahora" es la
    # pregunta que se hace en el momento, y contar ahi a quien se fue ayer sin
    # fichar la salida daria un numero falso. Las olvidadas son otra cosa: una
    # tarea pendiente de corregir.
    abiertas = AttendanceRecord.query.options(joinedload(AttendanceRecord.cleaner))\
        .filter(AttendanceRecord.check_out.is_(None))\
        .order_by(AttendanceRecord.check_in).all()
    dentro_ahora = [j for j in abiertas if j.check_in >= hoy_inicio]
    olvidadas = [j for j in abiertas if j.check_in < hoy_inicio]

    return render_template(
        'admin_attendance.html',
        filas=filas,
        total_horas=round(sum(f['horas'] for f in filas), 2),
        dentro_ahora=dentro_ahora,
        olvidadas=olvidadas,
        ahora=datetime.now(),
        hoy_inicio=hoy_inicio,
        workers=Cleaner.query.filter_by(active=True).order_by(Cleaner.name).all(),
        filters={'worker_id': worker_id, 'month': mes},
    )


@bp.route('/presencia/nuevo', methods=['POST'])
@admin_required
def alta_presencia():
    """Da de alta una jornada a mano, para quien no pudo fichar."""
    cleaner_id = request.form.get('cleaner_id', type=int)
    entrada = _parse_momento(request.form.get('check_in', ''))
    salida_txt = (request.form.get('check_out') or '').strip()
    salida = _parse_momento(salida_txt) if salida_txt else None
    motivo = (request.form.get('notes') or '').strip()

    destino = volver_atras(url_for('attendance.control_presencia'))
    if not cleaner_id or not db.session.get(Cleaner, cleaner_id):
        flash('Selecciona una trabajadora.', 'warning')
        return redirect(destino)
    if not entrada:
        flash('La hora de entrada no es válida.', 'warning')
        return redirect(destino)
    if salida_txt and not salida:
        flash('La hora de salida no es válida.', 'warning')
        return redirect(destino)
    if salida and salida <= entrada:
        flash('La salida tiene que ser posterior a la entrada.', 'warning')
        return redirect(destino)
    # Sin salida seria una jornada abierta mas, y solo puede haber una.
    if not salida and AttendanceRecord.abierto_de(cleaner_id):
        flash('Esa trabajadora ya tiene una jornada sin cerrar.', 'warning')
        return redirect(destino)

    reg = AttendanceRecord(cleaner_id=cleaner_id, check_in=entrada, check_out=salida,
                           notes=motivo or None, corrected_by=current_user.id,
                           corrected_at=datetime.now())
    db.session.add(reg)
    ok, error = _safe_flush('Error al guardar la jornada')
    if not ok:
        flash(error, 'danger')
        return redirect(destino)
    log_audit('create', 'attendance_record', reg.id,
              {'alta_manual': True, 'trabajadora_id': cleaner_id})
    ok, error = _safe_commit('Error al guardar la jornada')
    flash('Jornada añadida.' if ok else error, 'success' if ok else 'danger')
    return redirect(destino)


@bp.route('/presencia/corregir', methods=['POST'])
@admin_required
def corregir_presencia():
    """Cambia las horas de una jornada, o cierra una salida olvidada."""
    reg = db.session.get(AttendanceRecord, request.form.get('id', type=int) or 0)
    destino = volver_atras(url_for('attendance.control_presencia'))
    if not reg:
        flash('Jornada no encontrada.', 'warning')
        return redirect(destino)

    entrada = _parse_momento(request.form.get('check_in', ''))
    salida_txt = (request.form.get('check_out') or '').strip()
    salida = _parse_momento(salida_txt) if salida_txt else None
    if not entrada:
        flash('La hora de entrada no es válida.', 'warning')
        return redirect(destino)
    if salida_txt and not salida:
        flash('La hora de salida no es válida.', 'warning')
        return redirect(destino)
    if salida and salida <= entrada:
        flash('La salida tiene que ser posterior a la entrada.', 'warning')
        return redirect(destino)

    antes = (_format_duration(reg.check_in, reg.check_out),
             reg.check_in.strftime('%d/%m %H:%M'))
    reg.check_in = entrada
    reg.check_out = salida
    nota = (request.form.get('notes') or '').strip()
    if nota:
        reg.notes = nota
    reg.corrected_by = current_user.id
    reg.corrected_at = datetime.now()
    log_audit('update', 'attendance_record', reg.id,
              {'antes': antes[1], 'duracion_antes': antes[0],
               'ahora': reg.check_in.strftime('%d/%m %H:%M'),
               'duracion_ahora': _format_duration(reg.check_in, reg.check_out)})
    ok, error = _safe_commit('Error al corregir la jornada')
    flash('Jornada corregida.' if ok else error, 'success' if ok else 'danger')
    return redirect(destino)


@bp.route('/presencia/eliminar', methods=['POST'])
@admin_required
def eliminar_presencia():
    id = request.form.get('id', type=int) or 0
    reg = db.session.get(AttendanceRecord, id)
    destino = volver_atras(url_for('attendance.control_presencia'))
    if not reg:
        flash('Jornada no encontrada.', 'warning')
        return redirect(destino)
    log_audit('delete', 'attendance_record', id,
              {'trabajadora_id': reg.cleaner_id,
               'entrada': reg.check_in.strftime('%d/%m/%Y %H:%M')})
    db.session.delete(reg)
    ok, error = _safe_commit('Error al eliminar la jornada')
    flash('Jornada eliminada.' if ok else error, 'success' if ok else 'danger')
    return redirect(destino)


@bp.route('/presencia/exportar')
@admin_required
def exportar_presencia():
    """Lo mismo que se ve en pantalla, en Excel."""
    worker_id = request.args.get('worker_id', '', type=str)
    mes = request.args.get('month', '') or date.today().strftime('%Y-%m')
    try:
        anyo, numero_mes = int(mes[:4]), int(mes[5:7])
        desde = date(anyo, numero_mes, 1)
    except (ValueError, IndexError):
        flash('Formato de mes no válido.', 'warning')
        return redirect(url_for('attendance.control_presencia'))
    hasta = date(anyo + (numero_mes == 12), (numero_mes % 12) + 1, 1)

    consulta = AttendanceRecord.query.options(joinedload(AttendanceRecord.cleaner))\
        .filter(AttendanceRecord.check_in >= datetime.combine(desde, datetime.min.time()),
                AttendanceRecord.check_in < datetime.combine(hasta, datetime.min.time()))
    if worker_id:
        consulta = consulta.filter(AttendanceRecord.cleaner_id == int(worker_id))
    jornadas = consulta.order_by(AttendanceRecord.check_in).all()

    filas = [{
        'Trabajadora': j.cleaner.name if j.cleaner else '',
        'Fecha': j.check_in.strftime('%d/%m/%Y'),
        'Entrada': j.check_in.strftime('%H:%M'),
        'Salida': j.check_out.strftime('%H:%M') if j.check_out else 'SIN CERRAR',
        'Duracion': _format_duration(j.check_in, j.check_out),
        'Horas': _horas(j.calculate_duration()),
        'Corregido a mano': 'Sí' if j.corrected_by else '',
        'Cierre automatico': 'Sí' if (j.corrected_at and not j.corrected_by) else '',
        'Observaciones': j.notes or '',
    } for j in jornadas]

    salida = BytesIO()
    with pd.ExcelWriter(salida, engine='xlsxwriter') as writer:
        pd.DataFrame(filas).to_excel(writer, index=False, sheet_name='Presencia')
    salida.seek(0)
    return send_file(
        salida, as_attachment=True,
        download_name=f'presencia_{mes}.xlsx',
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
