"""
test_presencia.py — Control de presencia: fichar la entrada y la salida.

La aplicación registraba qué se hacía —cada atención y cada limpieza con su
hora— pero no cuándo había estado cada una en la casa. Las horas de jornada se
llevaban fuera del sistema.

Lo que se fija aquí:
  - que nadie puede fichar por otra ni sin token;
  - que hay **una sola jornada abierta** por persona, aunque se toque dos veces;
  - que **no se ficha la salida con trabajo sin cerrar**, porque ese registro
    quedaría abierto para siempre y fuera de la jornada;
  - que tras la salida se vuelve a pedir la entrada (turno partido);
  - y que lo que corrige coordinación queda marcado y en la auditoría.
"""

from datetime import datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token

from app.models import (AttendanceRecord, AuditLog, CareRecord, CleaningRecord,
                        Resident)
from app.utils import _cerrar_jornadas_vencidas


@pytest.fixture
def worker_headers(db, cleaner_user, app):
    with app.app_context():
        token = create_access_token(identity=cleaner_user.username)
    return {'Authorization': f'Bearer {token}'}


@pytest.fixture
def otra_headers(db, app):
    """Una segunda trabajadora, para los cruces de identidad."""
    from app.models import Cleaner
    otra = Cleaner(username='limpiadora2', name='Otra Persona', is_admin=False)
    otra.set_password('otra1234')
    db.session.add(otra)
    db.session.commit()
    with app.app_context():
        token = create_access_token(identity=otra.username)
    return {'Authorization': f'Bearer {token}'}, otra


@pytest.fixture
def residente_simple(db):
    r = Resident(name='Josefa Ruiz', nfc_code='RES-PRE-9', active=True)
    db.session.add(r)
    db.session.commit()
    return r


def _jornada(db, cleaner_id, entrada, salida=None):
    reg = AttendanceRecord(cleaner_id=cleaner_id, check_in=entrada, check_out=salida)
    db.session.add(reg)
    db.session.commit()
    return reg


# ── Autorización ─────────────────────────────────────────────────────────────

def test_sin_token_no_se_puede_consultar_la_presencia(client, db):
    assert client.get('/api/worker/attendance').status_code == 401


def test_sin_token_no_se_puede_fichar(client, db):
    assert client.post('/api/worker/attendance/in', json={}).status_code == 401
    assert client.post('/api/worker/attendance/out', json={}).status_code == 401


def test_el_panel_de_presencia_exige_admin(client, db):
    res = client.get('/presencia')
    assert res.status_code in (302, 401, 403)


def test_corregir_exige_admin(client, db, cleaner_user):
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=2))
    res = client.post('/presencia/corregir', data={'id': reg.id})
    assert res.status_code in (302, 401, 403)
    assert db.session.get(AttendanceRecord, reg.id).corrected_by is None


def test_no_se_puede_fichar_a_nombre_de_otra(client, db, worker_headers, otra_headers):
    _, otra = otra_headers

    res = client.post('/api/worker/attendance/in', headers=worker_headers,
                      json={'worker_id': otra.id})

    assert res.status_code == 403
    assert AttendanceRecord.query.count() == 0


# ── Fichar la entrada ────────────────────────────────────────────────────────

def test_fichar_la_entrada_abre_la_jornada(client, db, cleaner_user, worker_headers):
    res = client.post('/api/worker/attendance/in', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 200
    reg = AttendanceRecord.query.one()
    assert reg.cleaner_id == cleaner_user.id
    assert reg.check_out is None
    assert res.get_json()['abierto']['id'] == reg.id


def test_al_entrar_sin_fichar_el_movil_no_recibe_jornada(
        client, db, cleaner_user, worker_headers):
    res = client.get('/api/worker/attendance', headers=worker_headers)

    assert res.status_code == 200
    assert res.get_json()['abierto'] is None


def test_un_segundo_toque_no_abre_una_segunda_jornada(
        client, db, cleaner_user, worker_headers):
    """El botón es grande y la red tarda: el doble toque pasa de verdad."""
    client.post('/api/worker/attendance/in', headers=worker_headers,
                json={'worker_id': cleaner_user.id})

    res = client.post('/api/worker/attendance/in', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 409
    assert AttendanceRecord.query.count() == 1
    # Devuelve la que ya hay, para que el móvil siga adelante con ella.
    assert res.get_json()['abierto']['id'] == AttendanceRecord.query.one().id


def test_la_jornada_de_otra_no_estorba(client, db, cleaner_user, worker_headers,
                                       otra_headers):
    _, otra = otra_headers
    _jornada(db, otra.id, datetime.now() - timedelta(hours=1))

    res = client.post('/api/worker/attendance/in', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 200
    assert AttendanceRecord.query.filter_by(cleaner_id=cleaner_user.id).count() == 1


# ── Fichar la salida ─────────────────────────────────────────────────────────

def test_fichar_la_salida_cierra_la_jornada(client, db, cleaner_user, worker_headers):
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=7))

    res = client.post('/api/worker/attendance/out', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 200
    db.session.refresh(reg)
    assert reg.check_out is not None
    assert 6.9 < reg.calculate_duration() / 3600 < 7.1
    assert res.get_json()['duration_display'].startswith('07:')


def test_sin_entrada_registrada_no_se_puede_fichar_la_salida(
        client, db, cleaner_user, worker_headers):
    res = client.post('/api/worker/attendance/out', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 400
    assert 'entrada' in res.get_json()['error'].lower()


def test_no_se_sale_con_una_atencion_abierta(
        client, db, cleaner_user, worker_headers):
    """Si no, ese registro queda abierto para siempre y fuera de la jornada."""
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=3))
    residente = Resident(name='Josefa Ruiz', nfc_code='RES-PRE-1', active=True)
    db.session.add(residente)
    db.session.commit()
    db.session.add(CareRecord(worker_id=cleaner_user.id, resident_id=residente.id,
                              start_time=datetime.now() - timedelta(minutes=20)))
    db.session.commit()

    res = client.post('/api/worker/attendance/out', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 409
    datos = res.get_json()
    assert datos['code'] == 'TRABAJO_ABIERTO'
    # El móvil monta la frase con sus traducciones, así que viajan las piezas.
    assert datos['pendiente'] == [{'tipo': 'atencion', 'nombre': 'Josefa Ruiz'}]
    db.session.refresh(reg)
    assert reg.check_out is None


def test_no_se_sale_con_una_limpieza_abierta(
        client, db, cleaner_user, worker_headers, active_record, room):
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=3))

    res = client.post('/api/worker/attendance/out', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 409
    assert res.get_json()['pendiente'][0]['tipo'] == 'limpieza'
    db.session.refresh(reg)
    assert reg.check_out is None


def test_cerrado_lo_pendiente_ya_se_puede_salir(
        client, db, cleaner_user, worker_headers, active_record):
    _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=3))
    active_record.end_time = datetime.now()
    db.session.commit()

    res = client.post('/api/worker/attendance/out', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 200


def test_tras_la_salida_se_vuelve_a_pedir_la_entrada(
        client, db, cleaner_user, worker_headers):
    """Quien hace turno partido ficha dos veces el mismo día."""
    client.post('/api/worker/attendance/in', headers=worker_headers,
                json={'worker_id': cleaner_user.id})
    client.post('/api/worker/attendance/out', headers=worker_headers,
                json={'worker_id': cleaner_user.id})

    assert client.get('/api/worker/attendance',
                      headers=worker_headers).get_json()['abierto'] is None

    res = client.post('/api/worker/attendance/in', headers=worker_headers,
                      json={'worker_id': cleaner_user.id})

    assert res.status_code == 200
    assert AttendanceRecord.query.filter_by(cleaner_id=cleaner_user.id).count() == 2


# ── El panel ─────────────────────────────────────────────────────────────────

def test_el_panel_lista_quien_esta_dentro(auth_client, db, cleaner_user):
    _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=2))

    html = auth_client.get('/presencia').get_data(as_text=True)

    assert 'Dentro ahora mismo' in html
    assert cleaner_user.name in html


def test_una_salida_olvidada_sale_marcada(auth_client, db, cleaner_user):
    """Abierta y de ayer no es alguien dentro: es una salida sin fichar."""
    _jornada(db, cleaner_user.id, datetime.now() - timedelta(days=1, hours=2))

    html = auth_client.get('/presencia').get_data(as_text=True)

    assert 'Sin cerrar' in html
    assert 'sin cerrar' in html.lower()


def test_el_panel_suma_las_horas_del_mes(auth_client, db, cleaner_user):
    hoy = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
    _jornada(db, cleaner_user.id, hoy, hoy + timedelta(hours=5))
    _jornada(db, cleaner_user.id, hoy - timedelta(days=1),
             hoy - timedelta(days=1) + timedelta(hours=3))

    html = auth_client.get('/presencia').get_data(as_text=True)

    assert '8.0 h' in html


def test_corregir_deja_marca_y_auditoria(auth_client, db, cleaner_user, admin_user):
    ayer = datetime.now() - timedelta(days=1)
    reg = _jornada(db, cleaner_user.id, ayer.replace(hour=7, minute=0))

    auth_client.post('/presencia/corregir', data={
        'id': reg.id,
        'check_in': ayer.strftime('%Y-%m-%dT07:00'),
        'check_out': ayer.strftime('%Y-%m-%dT15:00'),
        'notes': 'Olvido fichar la salida.',
    }, follow_redirects=True)

    db.session.refresh(reg)
    assert reg.check_out is not None
    assert reg.corrected_by == admin_user.id
    assert reg.corrected_at is not None
    assert 'Olvido' in reg.notes
    assert AuditLog.query.filter_by(table_name='attendance_record',
                                    record_id=reg.id, action='update').count() == 1


def test_no_se_corrige_con_la_salida_antes_de_la_entrada(
        auth_client, db, cleaner_user):
    reg = _jornada(db, cleaner_user.id, datetime(2026, 12, 1, 7, 0))

    auth_client.post('/presencia/corregir', data={
        'id': reg.id,
        'check_in': '2026-12-01T07:00',
        'check_out': '2026-12-01T06:00',
    }, follow_redirects=True)

    db.session.refresh(reg)
    assert reg.check_out is None


def test_alta_manual_de_una_jornada(auth_client, db, cleaner_user, admin_user):
    auth_client.post('/presencia/nuevo', data={
        'cleaner_id': cleaner_user.id,
        'check_in': '2026-12-01T07:00',
        'check_out': '2026-12-01T15:00',
        'notes': 'Sin movil ese dia.',
    }, follow_redirects=True)

    reg = AttendanceRecord.query.one()
    assert reg.cleaner_id == cleaner_user.id
    assert reg.calculate_duration() == 8 * 3600
    assert reg.corrected_by == admin_user.id


def test_el_alta_manual_no_crea_una_segunda_jornada_abierta(
        auth_client, db, cleaner_user):
    _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=1))

    auth_client.post('/presencia/nuevo', data={
        'cleaner_id': cleaner_user.id,
        'check_in': '2026-12-01T07:00',
    }, follow_redirects=True)

    assert AttendanceRecord.query.count() == 1


def test_eliminar_una_jornada_queda_en_la_auditoria(auth_client, db, cleaner_user):
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=2))
    reg_id = reg.id

    auth_client.post('/presencia/eliminar', data={'id': reg_id},
                     follow_redirects=True)

    assert db.session.get(AttendanceRecord, reg_id) is None
    assert AuditLog.query.filter_by(table_name='attendance_record',
                                    record_id=reg_id, action='delete').count() == 1


def test_exportar_devuelve_un_excel(auth_client, db, cleaner_user):
    hoy = datetime.now().replace(hour=7, minute=0, second=0, microsecond=0)
    _jornada(db, cleaner_user.id, hoy, hoy + timedelta(hours=8))

    res = auth_client.get('/presencia/exportar')

    assert res.status_code == 200
    assert 'spreadsheetml' in res.headers['Content-Type']


# ── La jornada que pasa de 24 h ──────────────────────────────────────────────
#
# Una jornada que lleva más de un día abierta no es nadie dentro de la casa: es
# una salida que no se fichó. La hora no se inventa —se usa la del último
# registro terminado de esa jornada, que es la última que consta que estaba
# trabajando— y si ese día no registró nada, se queda abierta.

def test_la_jornada_vencida_se_cierra_con_su_ultima_atencion(
        db, cleaner_user, residente_simple):
    entrada = datetime.now() - timedelta(days=2)
    fin_atencion = entrada + timedelta(hours=7)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=fin_atencion - timedelta(minutes=20),
                              end_time=fin_atencion))
    db.session.commit()

    assert _cerrar_jornadas_vencidas() == 1
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out == fin_atencion
    # Marcada como tocada por el sistema, no por una persona.
    assert reg.corrected_at is not None
    assert reg.corrected_by is None
    assert 'Cierre automático' in reg.notes


def test_si_lo_ultimo_es_una_limpieza_vale_la_limpieza(db, cleaner_user, room):
    """Quien tiene rol de limpieza no registra atenciones nunca."""
    entrada = datetime.now() - timedelta(days=2)
    fin_limpieza = entrada + timedelta(hours=6)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CleaningRecord(cleaner_id=cleaner_user.id, room_id=room.id,
                                  start_time=fin_limpieza - timedelta(minutes=30),
                                  end_time=fin_limpieza))
    db.session.commit()

    _cerrar_jornadas_vencidas()
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out == fin_limpieza


def test_manda_el_registro_mas_tardio_de_los_dos(
        db, cleaner_user, room, residente_simple):
    entrada = datetime.now() - timedelta(days=2)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CleaningRecord(cleaner_id=cleaner_user.id, room_id=room.id,
                                  start_time=entrada + timedelta(hours=1),
                                  end_time=entrada + timedelta(hours=2)))
    ultima = entrada + timedelta(hours=8)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=ultima - timedelta(minutes=15),
                              end_time=ultima))
    db.session.commit()

    _cerrar_jornadas_vencidas()
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out == ultima


def test_no_se_usa_un_registro_de_dos_dias_despues(
        db, cleaner_user, residente_simple):
    """El caso real: una jornada del 08 cerrada con una hora del 10 (49 h).

    Con la jornada abierta ella no podia volver a fichar, asi que siguio
    registrando atenciones los dias siguientes sin jornada. Esas horas no son
    de esta jornada y no pueden salir como su hora de salida.
    """
    entrada = datetime.now() - timedelta(days=3)
    de_esa_jornada = entrada + timedelta(hours=7)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=de_esa_jornada - timedelta(minutes=20),
                              end_time=de_esa_jornada))
    # Lo de dos dias despues: trabajo real, pero de otro dia.
    suelto = datetime.now() - timedelta(hours=2)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=suelto - timedelta(minutes=15),
                              end_time=suelto))
    db.session.commit()

    assert _cerrar_jornadas_vencidas() == 1
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out == de_esa_jornada
    assert reg.calculate_duration() <= 24 * 3600


def test_si_lo_unico_registrado_es_de_otro_dia_se_queda_abierta(
        db, cleaner_user, residente_simple):
    """Sin ninguna hora de esa jornada no hay de donde tirar."""
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(days=4))
    suelto = datetime.now() - timedelta(hours=3)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=suelto - timedelta(minutes=10),
                              end_time=suelto))
    db.session.commit()

    assert _cerrar_jornadas_vencidas() == 0
    db.session.commit()
    db.session.refresh(reg)
    assert reg.check_out is None


def test_vale_el_inicio_cuando_el_final_cae_fuera_de_la_ventana(
        db, cleaner_user, room):
    """El caso de la limpieza que se cierra al dia siguiente.

    Una limpieza se cierra volviendo a pasar el movil por la misma etiqueta
    (`blueprints/nfc.py`), asi que quien la abre un dia y la cierra al
    siguiente deja un registro de 24 h cuya **duracion** no significa nada,
    pero cuyo inicio y final son los dos momentos reales. Si el final cae
    fuera de la jornada, el inicio sigue probando que estaba trabajando.
    """
    entrada = datetime.now() - timedelta(days=4)
    empezo = entrada + timedelta(hours=11)              # dentro de la ventana
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CleaningRecord(cleaner_id=cleaner_user.id, room_id=room.id,
                                  start_time=empezo,
                                  # Cerrada al dia siguiente: fuera de la ventana.
                                  end_time=empezo + timedelta(hours=24, minutes=3)))
    db.session.commit()

    assert _cerrar_jornadas_vencidas() == 1
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out == empezo


def test_entre_inicio_y_final_dentro_de_la_ventana_manda_el_final(
        db, cleaner_user, residente_simple):
    """Para una sesion normal no cambia nada: el final sigue siendo la hora."""
    entrada = datetime.now() - timedelta(days=2)
    fin = entrada + timedelta(hours=9)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=fin - timedelta(minutes=25),
                              end_time=fin))
    db.session.commit()

    _cerrar_jornadas_vencidas()
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out == fin


def test_sin_ningun_registro_la_jornada_se_queda_abierta(db, cleaner_user):
    """No hay hora real de la que tirar: inventarla sería lo peor."""
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(days=3))

    assert _cerrar_jornadas_vencidas() == 0
    db.session.commit()

    db.session.refresh(reg)
    assert reg.check_out is None


def test_una_sesion_todavia_abierta_no_sirve_de_hora_de_salida(
        db, cleaner_user, residente_simple):
    """De una atención sin cerrar no se sabe a qué hora acabó."""
    entrada = datetime.now() - timedelta(days=2)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=entrada + timedelta(hours=3),
                              end_time=None))
    db.session.commit()

    assert _cerrar_jornadas_vencidas() == 0
    db.session.commit()
    db.session.refresh(reg)
    assert reg.check_out is None


def test_no_se_usa_un_registro_anterior_a_la_entrada(
        db, cleaner_user, residente_simple):
    """Lo de la jornada de antes no dice nada de esta."""
    antiguo = datetime.now() - timedelta(days=5)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=antiguo,
                              end_time=antiguo + timedelta(hours=1)))
    db.session.commit()
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(days=2))

    assert _cerrar_jornadas_vencidas() == 0
    db.session.commit()
    db.session.refresh(reg)
    assert reg.check_out is None


def test_una_jornada_de_hoy_no_se_toca(db, cleaner_user, residente_simple):
    reg = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=3))
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=datetime.now() - timedelta(hours=1),
                              end_time=datetime.now() - timedelta(minutes=40)))
    db.session.commit()

    assert _cerrar_jornadas_vencidas() == 0
    db.session.commit()
    db.session.refresh(reg)
    assert reg.check_out is None


def test_al_abrir_la_webapp_la_jornada_vencida_ya_no_estorba(
        client, db, cleaner_user, worker_headers, residente_simple):
    """Con una jornada antigua abierta no volvía a salir la pantalla de fichar."""
    entrada = datetime.now() - timedelta(days=2)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=entrada + timedelta(hours=5),
                              end_time=entrada + timedelta(hours=6)))
    db.session.commit()
    _jornada(db, cleaner_user.id, entrada)

    res = client.get('/api/worker/attendance', headers=worker_headers)

    assert res.get_json()['abierto'] is None     # la vieja ya está cerrada
    # Y ahora sí puede fichar la entrada de hoy.
    assert client.post('/api/worker/attendance/in', headers=worker_headers,
                       json={'worker_id': cleaner_user.id}).status_code == 200


def test_el_panel_cierra_las_vencidas_al_abrirse(
        auth_client, db, cleaner_user, residente_simple):
    entrada = datetime.now() - timedelta(days=2)
    fin = entrada + timedelta(hours=7)
    reg = _jornada(db, cleaner_user.id, entrada)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=fin - timedelta(minutes=10), end_time=fin))
    db.session.commit()

    auth_client.get('/')

    db.session.refresh(reg)
    assert reg.check_out == fin


def test_el_cierre_automatico_sale_distinguido_del_manual(
        auth_client, db, cleaner_user, residente_simple):
    entrada = datetime.now() - timedelta(days=2)
    fin = entrada + timedelta(hours=7)
    _jornada(db, cleaner_user.id, entrada)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=fin - timedelta(minutes=10), end_time=fin))
    db.session.commit()

    html = auth_client.get('/presencia').get_data(as_text=True)

    assert 'Cerrada automáticamente' in html
    assert 'Corregido a mano' not in html


def test_una_salida_de_otro_dia_lleva_su_fecha_en_el_panel(
        auth_client, db, cleaner_user):
    """El turno de noche cruza la medianoche: la hora sola no basta."""
    entrada = datetime.now().replace(hour=22, minute=0) - timedelta(days=2)
    _jornada(db, cleaner_user.id, entrada, entrada + timedelta(hours=8))

    html = auth_client.get('/presencia').get_data(as_text=True)

    assert 'del ' + (entrada + timedelta(hours=8)).strftime('%d/%m') in html


# ── El arreglo de las que se cerraron mal ────────────────────────────────────
#
# La primera version del cierre automatico cogia la hora del ultimo trabajo de
# cualquier dia posterior, asi que dejo escritas jornadas de 49 y de 77 horas.
# El comando las recalcula **sin reabrirlas**: una jornada abierta le impide a
# esa trabajadora fichar la entrada de hoy.

def _correr_arreglo(app, *args):
    runner = app.test_cli_runner()
    return runner.invoke(args=['arreglar-jornadas-mal-cerradas'] + list(args))


def _mal_cerrada(db, cleaner_id, entrada, salida):
    """Una fila tal como la dejo el cierre automatico viejo."""
    reg = AttendanceRecord(cleaner_id=cleaner_id, check_in=entrada,
                           check_out=salida, corrected_at=datetime.now(),
                           corrected_by=None,
                           notes='Cierre automático: la jornada pasó de 24 h '
                                 'sin fichar la salida. Se usa la hora de su '
                                 'último registro de ese día.')
    db.session.add(reg)
    db.session.commit()
    return reg


def test_el_arreglo_recalcula_la_hora_dentro_de_la_ventana(
        app, db, cleaner_user, residente_simple):
    entrada = datetime.now() - timedelta(days=5)
    buena = entrada + timedelta(hours=6)
    reg = _mal_cerrada(db, cleaner_user.id, entrada,
                       entrada + timedelta(days=3))     # las 77 h del caso real
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=buena - timedelta(minutes=20),
                              end_time=buena))
    db.session.commit()

    res = _correr_arreglo(app, '--aplicar')

    assert res.exit_code == 0
    db.session.refresh(reg)
    assert reg.check_out == buena
    assert 'recalculada' in reg.notes
    # Sigue siendo del sistema, no de una persona.
    assert reg.corrected_by is None


def test_sin_aplicar_no_escribe_nada(app, db, cleaner_user, residente_simple):
    entrada = datetime.now() - timedelta(days=5)
    mala = entrada + timedelta(days=3)
    reg = _mal_cerrada(db, cleaner_user.id, entrada, mala)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=entrada + timedelta(hours=5),
                              end_time=entrada + timedelta(hours=6)))
    db.session.commit()

    res = _correr_arreglo(app)

    assert res.exit_code == 0
    assert cleaner_user.name in res.output
    db.session.refresh(reg)
    assert reg.check_out == mala


def test_el_arreglo_no_toca_lo_que_corrigio_una_persona(
        app, db, cleaner_user, admin_user, residente_simple):
    """La hora que escribio coordinacion manda sobre cualquier calculo."""
    entrada = datetime.now() - timedelta(days=5)
    a_mano = entrada + timedelta(days=3)
    reg = _mal_cerrada(db, cleaner_user.id, entrada, a_mano)
    reg.corrected_by = admin_user.id
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=entrada + timedelta(hours=5),
                              end_time=entrada + timedelta(hours=6)))
    db.session.commit()

    _correr_arreglo(app, '--aplicar')

    db.session.refresh(reg)
    assert reg.check_out == a_mano


def test_el_arreglo_no_toca_una_jornada_de_duracion_normal(
        app, db, cleaner_user, residente_simple):
    entrada = datetime.now() - timedelta(days=5)
    salida = entrada + timedelta(hours=8)
    reg = _mal_cerrada(db, cleaner_user.id, entrada, salida)
    db.session.add(CareRecord(worker_id=cleaner_user.id,
                              resident_id=residente_simple.id,
                              start_time=entrada + timedelta(hours=1),
                              end_time=entrada + timedelta(hours=2)))
    db.session.commit()

    _correr_arreglo(app, '--aplicar')

    db.session.refresh(reg)
    assert reg.check_out == salida


def test_sin_hora_en_la_ventana_se_queda_cerrada_pero_avisando(
        app, db, cleaner_user):
    """Reabrirla le impediria fichar la entrada de hoy: eso seria peor."""
    entrada = datetime.now() - timedelta(days=5)
    mala = entrada + timedelta(days=3)
    reg = _mal_cerrada(db, cleaner_user.id, entrada, mala)

    _correr_arreglo(app, '--aplicar')

    db.session.refresh(reg)
    assert reg.check_out == mala
    assert 'NO es fiable' in reg.notes
    assert 'a mano' in reg.notes


# ── El modelo ────────────────────────────────────────────────────────────────

def test_una_jornada_sin_cerrar_no_tiene_duracion(db, cleaner_user):
    reg = _jornada(db, cleaner_user.id, datetime.now())

    assert reg.calculate_duration() is None


def test_abierto_de_devuelve_la_mas_reciente(db, cleaner_user):
    """Un arrastre antiguo no puede tapar la jornada de hoy."""
    vieja = _jornada(db, cleaner_user.id, datetime.now() - timedelta(days=4))
    nueva = _jornada(db, cleaner_user.id, datetime.now() - timedelta(hours=1))

    assert AttendanceRecord.abierto_de(cleaner_user.id).id == nueva.id
    assert vieja.check_out is None
