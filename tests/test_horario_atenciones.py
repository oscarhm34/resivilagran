"""
test_horario_atenciones.py — Tipos de atención con horario e instrucciones.

Hay atenciones que se hacen siempre a la misma hora: levantar por la mañana,
acostar por la noche. El sistema no lo sabía, así que al terminar la trabajadora
elegía el tipo de una lista donde todo pesaba igual, y no había ningún sitio
donde consultar qué hay que hacer en esa atención.

Lo que se fija aquí:
  - qué tipos toca a cada hora, incluida la franja que cruza la medianoche;
  - que al iniciar la atención llegan las instrucciones;
  - que la sugerencia se calcula con la hora en que EMPEZÓ la atención, no con
    la de cierre;
  - y que un tipo sin horario se comporta exactamente como antes.
"""

from datetime import datetime, time, timedelta

import pytest
from flask_jwt_extended import create_access_token

from app.models import AppSetting, CareRecord, CareType, Resident
from app.utils import _tipos_de_atencion_a_esta_hora


@pytest.fixture(autouse=True)
def sin_minimo(db):
    """La duración mínima es otra cosa; aquí estorba."""
    AppSetting.set('min_session_seconds', '0')
    yield
    AppSetting.set('min_session_seconds', '60')


@pytest.fixture
def worker_headers(db, cleaner_user, app):
    with app.app_context():
        token = create_access_token(identity=cleaner_user.username)
    return {'Authorization': f'Bearer {token}'}


@pytest.fixture
def residente(db):
    r = Resident(name='Josefa Ruiz', nfc_code='RES-HOR-1', active=True)
    db.session.add(r)
    db.session.commit()
    return r


def _tipo(db, nombre, inicio=None, fin=None, instrucciones=None, activo=True):
    ct = CareType(name=nombre, active=activo, instructions=instrucciones,
                  start_time=inicio, end_time=fin)
    db.session.add(ct)
    db.session.commit()
    return ct


def _en(h, m=0):
    return datetime(2026, 9, 1, h, m)


# ── El helper ────────────────────────────────────────────────────────────────

def test_dentro_de_la_franja_el_tipo_toca(db):
    _tipo(db, 'Levantar', time(7, 0), time(11, 0))

    assert [t.name for t in _tipos_de_atencion_a_esta_hora(_en(9))] == ['Levantar']


def test_fuera_de_la_franja_no_toca(db):
    _tipo(db, 'Levantar', time(7, 0), time(11, 0))

    assert _tipos_de_atencion_a_esta_hora(_en(15)) == []


def test_los_bordes_de_la_franja_entran(db):
    _tipo(db, 'Levantar', time(7, 0), time(11, 0))

    assert _tipos_de_atencion_a_esta_hora(_en(7, 0))
    assert _tipos_de_atencion_a_esta_hora(_en(11, 0))


def test_una_franja_que_cruza_la_medianoche_funciona(db):
    """«Acostar» de 21:00 a 01:00: sin esto habria que partirla en dos."""
    _tipo(db, 'Acostar', time(21, 0), time(1, 0))

    assert _tipos_de_atencion_a_esta_hora(_en(22))      # antes de medianoche
    assert _tipos_de_atencion_a_esta_hora(_en(0, 30))   # despues
    assert not _tipos_de_atencion_a_esta_hora(_en(12))  # a mediodia no


def test_un_tipo_sin_horario_no_se_sugiere_nunca(db):
    """Los 23 tipos que ya existen no cambian de comportamiento."""
    _tipo(db, 'Otro')

    assert _tipos_de_atencion_a_esta_hora(_en(9)) == []
    assert _tipos_de_atencion_a_esta_hora(_en(23)) == []


def test_un_tipo_inactivo_no_se_sugiere(db):
    _tipo(db, 'Levantar', time(7, 0), time(11, 0), activo=False)

    assert _tipos_de_atencion_a_esta_hora(_en(9)) == []


def test_si_coinciden_varios_se_devuelven_todos(db):
    """No hay motivo para elegir por la trabajadora cual de los dos era."""
    _tipo(db, 'Levantar', time(7, 0), time(11, 0))
    _tipo(db, 'Aseo', time(8, 0), time(10, 0))

    assert len(_tipos_de_atencion_a_esta_hora(_en(9))) == 2


# ── Antes de empezar ───────────────────────────────────────────────────────────

def _escanear(client, headers, residente, cleaner_user, confirm=False):
    cuerpo = {'nfc_code': residente.nfc_code, 'mode': 'care',
              'worker_id': cleaner_user.id}
    if confirm:
        cuerpo['confirm'] = True
    return client.post('/api/nfc/scan', headers=headers, json=cuerpo)


def test_el_primer_escaneo_no_arranca_el_tiempo(
        client, db, residente, cleaner_user, worker_headers):
    """Leer que la residente es sorda con el cronometro corriendo no sirve."""
    _tipo(db, 'Levantar', time(0, 0), time(23, 59))

    datos = _escanear(client, worker_headers, residente, cleaner_user).get_json()

    assert datos['action'] == 'confirm_start'
    assert 'record_id' not in datos
    assert 'start_time' not in datos
    assert CareRecord.query.count() == 0


def test_al_confirmar_empieza_la_atencion(
        client, db, residente, cleaner_user, worker_headers):
    _tipo(db, 'Levantar', time(0, 0), time(23, 59))
    _escanear(client, worker_headers, residente, cleaner_user)

    datos = _escanear(client, worker_headers, residente, cleaner_user,
                      confirm=True).get_json()

    assert datos['action'] == 'started'
    assert datos['start_time']
    registros = CareRecord.query.all()
    assert len(registros) == 1
    assert registros[0].id == datos['record_id']
    assert registros[0].end_time is None


def test_mirar_la_pantalla_varias_veces_no_duplica_la_atencion(
        client, db, residente, cleaner_user, worker_headers):
    """La trabajadora puede acercar el movil varias veces mientras lee."""
    _tipo(db, 'Levantar', time(0, 0), time(23, 59))
    for _ in range(3):
        assert _escanear(client, worker_headers, residente,
                         cleaner_user).get_json()['action'] == 'confirm_start'

    _escanear(client, worker_headers, residente, cleaner_user, confirm=True)

    assert CareRecord.query.count() == 1


def test_con_la_atencion_en_curso_el_escaneo_pasa_a_cerrarla(
        client, db, residente, cleaner_user, worker_headers):
    """El paso previo es solo para empezar; con sesion abierta toca cerrar."""
    _tipo(db, 'Levantar', time(0, 0), time(23, 59))
    _escanear(client, worker_headers, residente, cleaner_user, confirm=True)

    datos = _escanear(client, worker_headers, residente, cleaner_user).get_json()

    assert datos['action'] == 'select_care_type_end'
    assert CareRecord.query.count() == 1



def test_al_iniciar_llegan_las_instrucciones_de_lo_que_toca(
        client, db, residente, cleaner_user, worker_headers):
    ahora = datetime.now()
    _tipo(db, 'Levantar', time(0, 0), time(23, 59),
          instrucciones='Subir la persiana, asear y vestir.')

    res = client.post('/api/nfc/scan', headers=worker_headers,
                      json={'nfc_code': residente.nfc_code, 'mode': 'care',
                            'worker_id': cleaner_user.id})

    datos = res.get_json()
    assert datos['action'] == 'confirm_start'
    assert datos['care_hint']['name'] == 'Levantar'
    assert 'persiana' in datos['care_hint']['types'][0]['instructions']
    assert datos['subject_sub'] == 'Levantar'


def test_sin_ningun_tipo_en_horario_no_se_manda_nada(
        client, db, residente, cleaner_user, worker_headers):
    """Sin horario configurado, la trabajadora ve exactamente lo de siempre."""
    _tipo(db, 'Otro')

    res = client.post('/api/nfc/scan', headers=worker_headers,
                      json={'nfc_code': residente.nfc_code, 'mode': 'care',
                            'worker_id': cleaner_user.id})

    assert 'care_hint' not in res.get_json()


def test_un_tipo_en_horario_pero_sin_instrucciones_se_anuncia_igual(
        client, db, residente, cleaner_user, worker_headers):
    """Saber que toca ya sirve, aunque nadie haya escrito los pasos."""
    _tipo(db, 'Levantar', time(0, 0), time(23, 59))

    res = client.post('/api/nfc/scan', headers=worker_headers,
                      json={'nfc_code': residente.nfc_code, 'mode': 'care',
                            'worker_id': cleaner_user.id})

    hint = res.get_json()['care_hint']
    assert hint['name'] == 'Levantar'
    assert hint['types'][0]['instructions'] is None


# ── Al finalizar ─────────────────────────────────────────────────────────────

def test_al_finalizar_viene_sugerido_el_tipo_de_esa_hora(
        client, db, residente, cleaner_user, worker_headers):
    ct = _tipo(db, 'Levantar', time(0, 0), time(23, 59))
    rec = CareRecord(worker_id=cleaner_user.id, resident_id=residente.id,
                     start_time=datetime.now() - timedelta(minutes=5))
    db.session.add(rec)
    db.session.commit()

    res = client.post('/api/nfc/scan', headers=worker_headers,
                      json={'nfc_code': residente.nfc_code, 'mode': 'care',
                            'worker_id': cleaner_user.id})

    datos = res.get_json()
    assert datos['action'] == 'select_care_type_end'
    assert datos['suggested_care_type_ids'] == [ct.id]


def test_la_sugerencia_usa_la_hora_de_inicio_no_la_de_cierre(
        client, db, residente, cleaner_user, worker_headers):
    """Quien abre a las 10:55 y cierra a las 11:10 estuvo levantando."""
    ahora = datetime.now()
    inicio = ahora - timedelta(hours=2)
    levantar = _tipo(db, 'Levantar',
                     (inicio - timedelta(minutes=30)).time(),
                     (inicio + timedelta(minutes=30)).time())
    _tipo(db, 'Comida', (ahora - timedelta(minutes=5)).time(),
          (ahora + timedelta(minutes=30)).time())
    rec = CareRecord(worker_id=cleaner_user.id, resident_id=residente.id,
                     start_time=inicio)
    db.session.add(rec)
    db.session.commit()

    res = client.post('/api/nfc/scan', headers=worker_headers,
                      json={'nfc_code': residente.nfc_code, 'mode': 'care',
                            'worker_id': cleaner_user.id})

    assert res.get_json()['suggested_care_type_ids'] == [levantar.id]


def test_sin_horarios_la_lista_de_sugerencias_viene_vacia(
        client, db, residente, cleaner_user, worker_headers):
    _tipo(db, 'Otro')
    rec = CareRecord(worker_id=cleaner_user.id, resident_id=residente.id,
                     start_time=datetime.now() - timedelta(minutes=5))
    db.session.add(rec)
    db.session.commit()

    res = client.post('/api/nfc/scan', headers=worker_headers,
                      json={'nfc_code': residente.nfc_code, 'mode': 'care',
                            'worker_id': cleaner_user.id})

    assert res.get_json()['suggested_care_type_ids'] == []


def test_la_webapp_recibe_las_instrucciones_en_la_lista_de_tipos(
        client, db, worker_headers):
    _tipo(db, 'Levantar', time(7, 0), time(11, 0), instrucciones='Asear y vestir.')

    res = client.get('/api/care-types', headers=worker_headers)

    assert res.get_json()[0]['instructions'] == 'Asear y vestir.'


# ── La franja que recibe el móvil ────────────────────────────────────────────
#
# El filtro de la pantalla de finalizar vive en JavaScript (`atencionEnHorario`
# en worker.html), así que lo que se asegura aquí es el contrato que consume:
# que la franja llega, en 'HH:MM', y que un tipo sin horario llega con las dos
# horas vacías — que es lo que hace que se ofrezca siempre.

def test_la_franja_llega_al_movil_en_horas_y_minutos(client, db, worker_headers):
    _tipo(db, 'Levantar', time(7, 0), time(11, 30))

    tipo = client.get('/api/care-types', headers=worker_headers).get_json()[0]

    assert tipo['start_time'] == '07:00'
    assert tipo['end_time'] == '11:30'


def test_un_tipo_sin_horario_llega_sin_franja(client, db, worker_headers):
    _tipo(db, 'Cambio de pañal')

    tipo = client.get('/api/care-types', headers=worker_headers).get_json()[0]

    assert tipo['start_time'] is None
    assert tipo['end_time'] is None


def test_el_subtipo_tambien_trae_su_propia_franja(client, db, worker_headers):
    padre = _tipo(db, 'Higiene')
    hijo = CareType(name='Ducha', parent_id=padre.id, active=True,
                    start_time=time(9, 0), end_time=time(13, 0))
    db.session.add(hijo)
    db.session.commit()

    tipo = client.get('/api/care-types', headers=worker_headers).get_json()[0]

    assert tipo['start_time'] is None          # la categoría no tiene horario
    assert tipo['children'][0]['start_time'] == '09:00'
    assert tipo['children'][0]['end_time'] == '13:00'


def test_una_franja_que_cruza_la_medianoche_llega_tal_cual(
        client, db, worker_headers):
    """Sin invertir ni partir en dos: el móvil sabe leerla así."""
    _tipo(db, 'Acostar', time(21, 0), time(1, 0))

    tipo = client.get('/api/care-types', headers=worker_headers).get_json()[0]

    assert (tipo['start_time'], tipo['end_time']) == ('21:00', '01:00')


# ── El formulario del panel ──────────────────────────────────────────────────

def test_el_panel_guarda_horario_e_instrucciones(auth_client, db):
    auth_client.post('/care-types/add_edit', data={
        'name': 'Levantar', 'start_time': '07:00', 'end_time': '11:00',
        'instructions': 'Subir la persiana, asear y vestir.',
    }, follow_redirects=True)

    ct = CareType.query.filter_by(name='Levantar').one()
    assert ct.start_time == time(7, 0)
    assert ct.end_time == time(11, 0)
    assert 'persiana' in ct.instructions


def test_con_una_sola_hora_avisa_y_no_guarda_horario(auth_client, db):
    """Media franja no significa nada: el tipo no se sugeriria nunca."""
    res = auth_client.post('/care-types/add_edit', data={
        'name': 'Levantar', 'start_time': '07:00', 'end_time': '',
    }, follow_redirects=True)

    ct = CareType.query.filter_by(name='Levantar').one()
    assert ct.start_time is None and ct.end_time is None
    assert 'hora de inicio y hora de fin' in res.get_data(as_text=True)


def test_una_hora_mal_formada_no_revienta(auth_client, db):
    res = auth_client.post('/care-types/add_edit', data={
        'name': 'Levantar', 'start_time': 'a media mañana', 'end_time': '11:00',
    }, follow_redirects=True)

    assert res.status_code == 200
    assert CareType.query.filter_by(name='Levantar').one().start_time is None


def test_editar_un_tipo_puede_quitarle_el_horario(auth_client, db):
    ct = _tipo(db, 'Levantar', time(7, 0), time(11, 0), instrucciones='Algo')

    auth_client.post('/care-types/add_edit', data={
        'care_type_id': ct.id, 'name': 'Levantar',
        'start_time': '', 'end_time': '', 'instructions': '',
    }, follow_redirects=True)

    ct = db.session.get(CareType, ct.id)
    assert ct.start_time is None and ct.instructions is None


def test_guardar_el_horario_queda_en_la_auditoria(auth_client, db):
    from app.models import AuditLog

    auth_client.post('/care-types/add_edit', data={
        'name': 'Acostar', 'start_time': '21:00', 'end_time': '01:00',
        'instructions': 'Poner el pijama.',
    }, follow_redirects=True)

    registro = AuditLog.query.filter_by(table_name='care_type').order_by(
        AuditLog.id.desc()).first()
    assert '21:00' in (registro.details or '')
