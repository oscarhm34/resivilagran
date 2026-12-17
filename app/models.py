from __future__ import annotations
from . import db
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from flask_login import UserMixin
from sqlalchemy import extract, func
import hashlib


cleaner_groups = db.Table(
    'cleaner_groups',
    db.Column('cleaner_id', db.Integer, db.ForeignKey('cleaner.id'), primary_key=True),
    db.Column('group_id', db.Integer, db.ForeignKey('resident_group.id'), primary_key=True),
)

care_record_types = db.Table(
    'care_record_types',
    db.Column('care_record_id', db.Integer, db.ForeignKey('care_record.id'), primary_key=True),
    db.Column('care_type_id', db.Integer, db.ForeignKey('care_type.id'), primary_key=True),
)

# Un item del checklist vale para varias zonas a la vez. Casi ninguno es de una
# sola: "luces apagadas" toca en las nueve, "papel WC" en banos y apartamentos.
# Con una FK simple habria que duplicar el mismo item una vez por zona y
# repasar la lista entera cada vez que se da de alta un tipo de zona nuevo.
checklist_item_room_types = db.Table(
    'checklist_item_room_types',
    db.Column('checklist_item_id', db.Integer,
              db.ForeignKey('checklist_item.id', name='fk_chkrt_item'), primary_key=True),
    db.Column('room_type_id', db.Integer,
              db.ForeignKey('room_type.id', name='fk_chkrt_room_type'), primary_key=True),
)


class Cleaner(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    name = db.Column(db.String(50), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    identity_verified = db.Column(db.Boolean, nullable=False, default=False)
    role = db.Column(db.String(20), nullable=False, default='atenciones')  # 'limpieza', 'atenciones', 'mixto', 'gestion'
    last_active = db.Column(db.DateTime, nullable=True, index=True)
    # Idioma de la webapp. NULL = castellano, que es lo que ve quien no ha
    # elegido nada; asi nadie cambia de idioma por el hecho de anadir la columna.
    lang = db.Column(db.String(5), nullable=True)
    # Tono del aviso de mensaje. NULL = el de siempre. Se guarda en el perfil y
    # no solo en el movil para que la siga si cambia de telefono, igual que el
    # idioma. El servidor lo necesita ademas para mandar el patron de vibracion
    # en el aviso push: con la aplicacion cerrada, la vibracion es lo unico del
    # aviso que se puede elegir (el sonido lo pone Android).
    msg_tone = db.Column(db.String(20), nullable=True)
    # Color con el que sale en el tablero de turnos. NULL = se le deriva uno
    # estable de su id: nadie tiene que pintar treinta personas a mano antes de
    # poder planificar nada.
    color = db.Column(db.String(7), nullable=True)
    # Solo para mandarle su horario por WhatsApp desde el panel. No sale por
    # ninguna ruta de la webapp: es dato de personal.
    phone = db.Column(db.String(20), nullable=True)
    # Como se pinta en el tablero: 'liso', 'rayas', 'puntos' o 'malla'. Quince
    # colores no llegan para una plantilla de treinta, y dos naranjas iguales en
    # la vista del mes no se distinguen. El relleno multiplica por cuatro las
    # combinaciones y ademas se ve en blanco y negro y con daltonismo.
    pattern = db.Column(db.String(10), nullable=True)

    groups = db.relationship('ResidentGroup', secondary=cleaner_groups, back_populates='workers', lazy=True)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class CleaningRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False, index=True)
    room_id = db.Column(db.Integer, nullable=False, index=True)
    start_time = db.Column(db.DateTime, nullable=True, index=True)
    end_time = db.Column(db.DateTime, nullable=True)
    checklist_json = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    # Con que movil se registro. Como los telefonos rotan, saberlo por la persona
    # ya no vale: si una lectura NFC sale rara hay que poder ir al aparato.
    # NULL en todo lo anterior a septiembre de 2026 y en lo que entre por la app
    # Android antigua, que no manda la cabecera.
    device_id = db.Column(db.Integer,
                          db.ForeignKey('worker_device.id', name='fk_cleaning_device',
                                        ondelete='SET NULL'),
                          nullable=True, index=True)

    device = db.relationship('WorkerDevice')
    room = db.relationship('Room', primaryjoin='CleaningRecord.room_id == foreign(Room.id)', uselist=False)
    cleaner = db.relationship('Cleaner', backref=db.backref('cleaning_records', lazy=True))

    def calculate_duration(self) -> float | None:
        if self.start_time and self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return None

    @classmethod
    def current_year_records(cls):
        current_year = datetime.now().year
        return cls.query.filter(
            extract('year', func.coalesce(cls.end_time, cls.start_time)) == current_year
        )


class RoomType(db.Model):
    __tablename__ = 'room_type'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    rooms = db.relationship('Room', back_populates='room_type')


class Floor(db.Model):
    __tablename__ = 'floor'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    rooms = db.relationship('Room', back_populates='floor')


class Room(db.Model):
    __tablename__ = 'room'
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(10), nullable=False)
    room_type_id = db.Column(db.Integer, db.ForeignKey('room_type.id'), nullable=False)
    floor_id = db.Column(db.Integer, db.ForeignKey('floor.id', name='fk_floor_id'), nullable=False)
    description = db.Column(db.Text, nullable=True)

    room_type = db.relationship('RoomType', back_populates='rooms')
    floor = db.relationship('Floor', back_populates='rooms')

    def __repr__(self) -> str:
        return f'<Room {self.number} Type {self.room_type.name} Floor {self.floor.name}>'


class ResidentGroup(db.Model):
    __tablename__ = 'resident_group'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    color = db.Column(db.String(7), nullable=False)

    residents = db.relationship('Resident', back_populates='group', lazy=True)
    workers = db.relationship('Cleaner', secondary=cleaner_groups, back_populates='groups', lazy=True)


class Resident(db.Model):
    __tablename__ = 'resident'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    nfc_code = db.Column(db.String(100), unique=True, nullable=False)
    room_number = db.Column(db.String(10), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    group_id = db.Column(db.Integer, db.ForeignKey('resident_group.id'), nullable=True)
    photo_path = db.Column(db.String(255), nullable=True)
    relevant_info = db.Column(db.Text, nullable=True)
    # Medical profile
    diagnoses = db.Column(db.Text, nullable=True)
    allergies = db.Column(db.Text, nullable=True)
    current_medication = db.Column(db.Text, nullable=True)
    blood_type = db.Column(db.String(10), nullable=True)
    dependency_level = db.Column(db.String(20), nullable=True)  # autonomous, mild, moderate, severe, total
    emergency_contact_name = db.Column(db.String(100), nullable=True)
    emergency_contact_phone = db.Column(db.String(30), nullable=True)
    emergency_contact_relation = db.Column(db.String(50), nullable=True)

    group = db.relationship('ResidentGroup', back_populates='residents')
    care_records = db.relationship('CareRecord', back_populates='resident', lazy=True)


class ResidentDocument(db.Model):
    __tablename__ = 'resident_document'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    doc_type = db.Column(db.String(50), nullable=True)
    description = db.Column(db.Text, nullable=True)
    uploaded_at = db.Column(db.DateTime, default=datetime.now)

    resident = db.relationship('Resident', backref=db.backref('documents', lazy=True, cascade='all, delete-orphan'))


class CareType(db.Model):
    __tablename__ = 'care_type'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    icon = db.Column(db.String(10), nullable=True)
    icon_path = db.Column(db.String(255), nullable=True)
    parent_id = db.Column(db.Integer, db.ForeignKey('care_type.id'), nullable=True)
    sort_order = db.Column(db.Integer, default=0)
    active = db.Column(db.Boolean, default=True)

    # Franja horaria en la que toca esta atencion. Las dos a NULL = sin horario,
    # que es como se comportan todos los tipos existentes. Si `start_time` es
    # mayor que `end_time`, la franja cruza la medianoche (p. ej. 21:00 a 01:00),
    # que es justo lo que hace falta para "Acostar".
    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)
    # Que hay que hacer en esta atencion. Hoy eso solo vive en la cabeza de quien
    # lleva tiempo, asi que quien entra nueva trabaja de memoria o preguntando.
    instructions = db.Column(db.Text, nullable=True)

    # Atenciones que se repasan cada dia una por una: levantar, acostar, WC. El
    # informe de control diario avisa de quien no la ha recibido. Antes eso se
    # miraba a mano sobre un Excel, de madrugada.
    control_diario = db.Column(db.Boolean, nullable=False, default=False)
    # Cuantas veces al dia se espera por residente. NULL o 0 = basta con una.
    # Es lo que distingue "no ha ido al WC" de "solo ha ido una vez de dos".
    minimo_diario = db.Column(db.Integer, nullable=True)
    # Como sale en el informe: "NO WC" cabe en la hoja, "NO ACOMPANAR AL WC"
    # no. NULL = se usa el nombre del tipo en mayusculas.
    control_etiqueta = db.Column(db.String(12), nullable=True)

    children = db.relationship('CareType', backref=db.backref('parent', remote_side='CareType.id'), lazy=True)
    care_records = db.relationship('CareRecord', back_populates='care_type', lazy=True)
    vital_sign_types = db.relationship('VitalSignType', backref='care_type', lazy=True, order_by='VitalSignType.sort_order')


class VitalSignType(db.Model):
    __tablename__ = 'vital_sign_type'
    id = db.Column(db.Integer, primary_key=True)
    care_type_id = db.Column(db.Integer, db.ForeignKey('care_type.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    unit = db.Column(db.String(30), nullable=False)
    min_value = db.Column(db.Float, nullable=True)
    max_value = db.Column(db.Float, nullable=True)
    input_type = db.Column(db.String(20), default='number')
    # Los campos que comparten etiqueta de grupo se piden juntos en una sola
    # linea: la tension arterial es una toma, no dos constantes sueltas.
    # NULL = campo suelto, que es como estaba todo antes de existir la columna.
    group_label = db.Column(db.String(60), nullable=True)
    sort_order = db.Column(db.Integer, default=0)
    active = db.Column(db.Boolean, default=True)


class VitalSignReading(db.Model):
    __tablename__ = 'vital_sign_reading'
    id = db.Column(db.Integer, primary_key=True)
    care_record_id = db.Column(db.Integer, db.ForeignKey('care_record.id'), nullable=False)
    vital_sign_type_id = db.Column(db.Integer, db.ForeignKey('vital_sign_type.id'), nullable=False)
    value = db.Column(db.Float, nullable=False)
    recorded_at = db.Column(db.DateTime, default=datetime.now)

    care_record = db.relationship('CareRecord', backref=db.backref('vital_sign_readings', lazy=True))
    vital_sign_type = db.relationship('VitalSignType', backref=db.backref('readings', lazy=True))


class CareRecord(db.Model):
    __tablename__ = 'care_record'
    id = db.Column(db.Integer, primary_key=True)
    worker_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    care_type_id = db.Column(db.Integer, db.ForeignKey('care_type.id'), nullable=True)
    start_time = db.Column(db.DateTime, nullable=False, index=True)
    end_time = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    # Con que movil se registro. Ver el comentario de CleaningRecord.device_id.
    device_id = db.Column(db.Integer,
                          db.ForeignKey('worker_device.id', name='fk_care_device',
                                        ondelete='SET NULL'),
                          nullable=True, index=True)

    device = db.relationship('WorkerDevice')
    worker = db.relationship('Cleaner', backref=db.backref('care_records', lazy=True))
    resident = db.relationship('Resident', back_populates='care_records')
    care_type = db.relationship('CareType', back_populates='care_records')
    care_types = db.relationship('CareType', secondary=care_record_types, lazy=True)

    def calculate_duration(self) -> float | None:
        if self.start_time and self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return None

    def constantes_agrupadas(self) -> list[dict]:
        """Las constantes listas para mostrar, juntando las del mismo grupo.

        La tension arterial se toma de una vez, asi que se ensena de una vez:
        "Tension arterial: 120/80 mmHg" en lugar de una linea para la sistolica
        y otra para la diastolica. Lo que se guarda no cambia — cada valor sigue
        siendo su propia lectura, con su minimo y su maximo.
        """
        from .utils import formato_constante

        grupos: list[dict] = []
        por_clave: dict[tuple, dict] = {}
        lecturas = sorted(
            self.vital_sign_readings,
            # Con el mismo orden manda el id, el alta: por nombre saldria
            # "Diastolica" antes que "Sistolica" y la tension leeria 80/120.
            key=lambda r: (r.vital_sign_type.sort_order or 0, r.vital_sign_type.id))
        for lectura in lecturas:
            vst = lectura.vital_sign_type
            etiqueta = (vst.group_label or '').strip()
            clave = (vst.care_type_id, etiqueta) if etiqueta else None
            if clave is not None and clave in por_clave:
                por_clave[clave]['valores'].append(formato_constante(lectura.value))
                continue
            grupo = {
                'name': etiqueta or vst.name,
                'valores': [formato_constante(lectura.value)],
                'unit': vst.unit,
            }
            grupos.append(grupo)
            if clave is not None:
                por_clave[clave] = grupo
        return grupos


class ChecklistItem(db.Model):
    """Tarea que la trabajadora confirma al finalizar la limpieza de una zona.

    Cada item vale para las zonas que se le marquen y solo sale en las limpiezas
    de esos tipos. Un item sin ninguna zona no aparece en ninguna parte: son los
    heredados de cuando el checklist era una lista unica, y el panel los marca
    para que se les asigne alguna.
    """
    __tablename__ = 'checklist_item'
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.String(200), nullable=False)
    sort_order = db.Column(db.Integer, default=0)
    active = db.Column(db.Boolean, default=True)

    room_types = db.relationship('RoomType', secondary=checklist_item_room_types,
                                 backref=db.backref('checklist_items', lazy=True),
                                 lazy='selectin')


class ContentTranslation(db.Model):
    """Un texto de la residencia en otro idioma.

    Generica y no una tabla por modelo: lo que hay que traducir son campos
    sueltos de sitios distintos —las instrucciones de un tipo de atencion, un
    item del checklist, la informacion relevante de un residente— y una tabla
    para cada uno serian cuatro esquemas y cuatro pantallas de administracion
    para el mismo problema.

    `source_hash` es el resumen del castellano en el momento de traducirlo. Si
    despues alguien cambia el original, deja de coincidir y la traduccion se
    marca como desfasada en vez de seguir mostrandose como si estuviera al dia:
    una instruccion de trabajo que ya no dice lo que dice la de castellano es
    peor que no tener traduccion.
    """
    __tablename__ = 'content_translation'
    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(30), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    field = db.Column(db.String(30), nullable=False)
    lang = db.Column(db.String(5), nullable=False, index=True)
    text = db.Column(db.Text, nullable=False)
    source_hash = db.Column(db.String(32), nullable=False)
    generated_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    reviewed = db.Column(db.Boolean, nullable=False, default=False)

    __table_args__ = (
        db.UniqueConstraint('entity_type', 'entity_id', 'field', 'lang',
                            name='uq_content_translation'),
        db.Index('ix_content_translation_lookup', 'entity_type', 'entity_id', 'lang'),
    )


class AppSetting(db.Model):
    __tablename__ = 'app_setting'
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True, nullable=False)
    # Text y no String(500): aqui caben desde un 'true' hasta las instrucciones
    # adicionales del chatbot o el JSON de las frases rapidas.
    value = db.Column(db.Text, nullable=False, default='')

    @staticmethod
    def get(key: str, default: str = '') -> str:
        s = AppSetting.query.filter_by(key=key).first()
        return s.value if s else default

    @staticmethod
    def set(key: str, value: str):
        from . import db as _db
        s = AppSetting.query.filter_by(key=key).first()
        if s:
            s.value = value
        else:
            _db.session.add(AppSetting(key=key, value=value))
        _db.session.commit()


# ── IDENTITAT ─────────────────────────────────────────────────────────────────

class WorkerSelfie(db.Model):
    __tablename__ = 'worker_selfie'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    photo_path = db.Column(db.String(255), nullable=False)
    is_reference = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    purpose = db.Column(db.String(50), nullable=True)

    cleaner = db.relationship('Cleaner', backref=db.backref('selfies', lazy=True))


# ── DOCUMENTS LEGALS ──────────────────────────────────────────────────────────

class LegalDocument(db.Model):
    __tablename__ = 'legal_document'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    doc_type = db.Column(db.String(50), nullable=True)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    signatures = db.relationship('DocumentSignature', back_populates='document', lazy=True)
    creator = db.relationship('Cleaner', foreign_keys=[created_by])


class DocumentSignature(db.Model):
    __tablename__ = 'document_signature'
    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey('legal_document.id'), nullable=False)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    signed_at = db.Column(db.DateTime, default=datetime.now)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(500), nullable=True)
    selfie_path = db.Column(db.String(255), nullable=True)
    content_hash = db.Column(db.String(64), nullable=True)

    document = db.relationship('LegalDocument', back_populates='signatures')
    cleaner = db.relationship('Cleaner', backref=db.backref('document_signatures', lazy=True))


# ── PÍNDOLES FORMATIVES ──────────────────────────────────────────────────────

class TrainingPill(db.Model):
    __tablename__ = 'training_pill'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    video_url = db.Column(db.String(500), nullable=True)
    video_duration_seconds = db.Column(db.Integer, nullable=True)
    pass_threshold = db.Column(db.Integer, default=80)
    active = db.Column(db.Boolean, default=True)
    assign_mode = db.Column(db.String(20), default='all')  # 'all' or 'selected'
    mandatory = db.Column(db.Boolean, default=False)  # blocks webapp until completed
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    questions = db.relationship('TrainingQuestion', back_populates='pill', lazy=True,
                                order_by='TrainingQuestion.sort_order')
    completions = db.relationship('TrainingCompletion', back_populates='pill', lazy=True)
    assignments = db.relationship('TrainingAssignment', back_populates='pill', lazy=True, cascade='all, delete-orphan')
    creator = db.relationship('Cleaner', foreign_keys=[created_by])


class TrainingQuestion(db.Model):
    __tablename__ = 'training_question'
    id = db.Column(db.Integer, primary_key=True)
    pill_id = db.Column(db.Integer, db.ForeignKey('training_pill.id'), nullable=False)
    question_text = db.Column(db.Text, nullable=False)
    # 'multiple' = test A/B/C/D | 'instruccion' = escuchar el audio y responder Si/No
    question_type = db.Column(db.String(20), nullable=False, default='multiple')
    option_a = db.Column(db.String(200), nullable=False)
    option_b = db.Column(db.String(200), nullable=False)
    option_c = db.Column(db.String(200), nullable=False)
    option_d = db.Column(db.String(200), nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)
    sort_order = db.Column(db.Integer, default=0)

    pill = db.relationship('TrainingPill', back_populates='questions')
    translations = db.relationship('TrainingTranslation', back_populates='question',
                                   lazy=True, cascade='all, delete-orphan')

    def translation(self, lang: str):
        """Devuelve la traduccion en ese idioma, o None si no existe."""
        return next((t for t in self.translations if t.lang == lang), None)


class TrainingTranslation(db.Model):
    """Texto y audio de una instruccion formativa en un idioma concreto."""
    __tablename__ = 'training_translation'
    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer,
                            db.ForeignKey('training_question.id', name='fk_tt_question'),
                            nullable=False, index=True)
    lang = db.Column(db.String(5), nullable=False, index=True)  # es, ar, en, fr, ro, uk
    text = db.Column(db.Text, nullable=False)
    yes_label = db.Column(db.String(50), nullable=False, default='Sí')
    no_label = db.Column(db.String(50), nullable=False, default='No')
    audio_path = db.Column(db.String(255), nullable=True)
    generated_at = db.Column(db.DateTime, nullable=True, default=datetime.now)

    question = db.relationship('TrainingQuestion', back_populates='translations')

    __table_args__ = (db.UniqueConstraint('question_id', 'lang',
                                          name='uq_training_translation'),)


class TrainingCompletion(db.Model):
    __tablename__ = 'training_completion'
    id = db.Column(db.Integer, primary_key=True)
    pill_id = db.Column(db.Integer, db.ForeignKey('training_pill.id'), nullable=False)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    started_at = db.Column(db.DateTime, default=datetime.now)
    completed_at = db.Column(db.DateTime, nullable=True)
    score = db.Column(db.Integer, nullable=True)
    passed = db.Column(db.Boolean, nullable=True)
    answers_json = db.Column(db.Text, nullable=True)
    video_watched = db.Column(db.Boolean, default=False)
    time_spent_seconds = db.Column(db.Integer, nullable=True)
    shuffle_map = db.Column(db.Text, nullable=True)

    pill = db.relationship('TrainingPill', back_populates='completions')
    cleaner = db.relationship('Cleaner', backref=db.backref('training_completions', lazy=True))


class TrainingAssignment(db.Model):
    """Assigns a training pill to a specific worker."""
    __tablename__ = 'training_assignment'
    id = db.Column(db.Integer, primary_key=True)
    pill_id = db.Column(db.Integer, db.ForeignKey('training_pill.id'), nullable=False)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    assigned_at = db.Column(db.DateTime, default=datetime.now)
    assigned_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    pill = db.relationship('TrainingPill', back_populates='assignments')
    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id])
    assigner = db.relationship('Cleaner', foreign_keys=[assigned_by])

    __table_args__ = (db.UniqueConstraint('pill_id', 'cleaner_id', name='uq_training_assignment'),)


# ── TURNOS / CUADRANTES ──────────────────────────────────────────────────────

class ShiftType(db.Model):
    __tablename__ = 'shift_type'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False, unique=True)
    short_name = db.Column(db.String(5), nullable=False)
    color = db.Column(db.String(7), nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    breaks_minutes = db.Column(db.Integer, default=0)
    sort_order = db.Column(db.Integer, default=0)
    active = db.Column(db.Boolean, default=True)
    # Fila del recuadro del dia en el tablero: 'manana', 'tarde', 'noche' o
    # 'lateral' (cocina, recepcion...). NULL = no se dibuja, que es como se
    # quedan los turnos que ya existian hasta que alguien los coloque.
    board_row = db.Column(db.String(10), nullable=True)

    assignments = db.relationship('ShiftAssignment', back_populates='shift_type', lazy=True)
    positions = db.relationship('ShiftPosition', back_populates='shift_type', lazy=True,
                                cascade='all, delete-orphan',
                                order_by='ShiftPosition.sort_order, ShiftPosition.id')


class ShiftPosition(db.Model):
    """Una casilla del recuadro del dia: M1, M2, CRM, RFM, NIT A, Cocina...

    Hasta ahora el unico eje era el tipo de turno, que es un tramo horario, y
    con eso se sabe que alguien trabaja de manana pero no si es la coordinadora
    o el refuerzo. El puesto hereda el horario de su turno, asi que un refuerzo
    que entra de 7:30 a 9:30 es un `ShiftType` propio con un puesto dentro, no
    un puesto de la manana.
    """
    __tablename__ = 'shift_position'
    id = db.Column(db.Integer, primary_key=True)
    shift_type_id = db.Column(db.Integer,
                              db.ForeignKey('shift_type.id', name='fk_position_shift_type'),
                              nullable=False, index=True)
    code = db.Column(db.String(8), nullable=False)        # 'M1', 'CRM', 'NIT A'
    name = db.Column(db.String(50), nullable=True)        # 'Coordinadora de manana'
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    # Un puesto de noche ocupa su casilla en la franja de noche, pero esa
    # persona esta ademas dentro de otra franja: quien entra por la tarde (NIT
    # A) esta toda la tarde, y quien hizo la noche (NIT C) sigue aqui media
    # manana del dia siguiente. El reflejo sale al principio de esa fila, en
    # solo lectura, porque es la misma asignacion y se cambia en su sitio.
    echo_row = db.Column(db.String(10), nullable=True)
    echo_previous_day = db.Column(db.Boolean, nullable=False, default=False)

    shift_type = db.relationship('ShiftType', back_populates='positions')
    assignments = db.relationship('ShiftAssignment', back_populates='position', lazy=True)

    __table_args__ = (db.UniqueConstraint('shift_type_id', 'code', name='uq_position_code'),)

    @property
    def etiqueta(self) -> str:
        """Lo que se lee en la casilla."""
        return self.code


class ShiftWeekPublication(db.Model):
    """Una semana dada por buena y enviada al personal.

    Publicar no congela nada: se sigue pudiendo arrastrar, porque las bajas
    salen cuando salen. Lo que marca es la foto, para poder decir si la semana
    se ha tocado despues y avisar solo a quien le haya cambiado algo.
    """
    __tablename__ = 'shift_week_publication'
    id = db.Column(db.Integer, primary_key=True)
    week_start = db.Column(db.Date, nullable=False, unique=True, index=True)   # siempre lunes
    published_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    published_by = db.Column(db.Integer,
                             db.ForeignKey('cleaner.id', name='fk_week_pub_cleaner'),
                             nullable=True)
    notified_at = db.Column(db.DateTime, nullable=True)

    publisher = db.relationship('Cleaner', foreign_keys=[published_by])


class ShiftWeekReceipt(db.Model):
    """Lo que le ha pasado al horario de una persona en una semana.

    Publicar deja constancia de la semana entera, pero no de si a Maria le
    llego el mensaje ni de si se ha enterado. Aqui caben los cuatro estados que
    importan: sin enviar, enviado, visto y aceptado. El `error` se guarda para
    poder decir por que no salio sin ir a mirar los registros del servidor.
    """
    __tablename__ = 'shift_week_receipt'
    id = db.Column(db.Integer, primary_key=True)
    week_start = db.Column(db.Date, nullable=False, index=True)       # siempre lunes
    cleaner_id = db.Column(db.Integer,
                           db.ForeignKey('cleaner.id', name='fk_receipt_cleaner'),
                           nullable=False, index=True)
    sent_at = db.Column(db.DateTime, nullable=True)
    channel = db.Column(db.String(20), nullable=True)                 # 'whatsapp' | 'enlace'
    provider_id = db.Column(db.String(80), nullable=True)             # el id que devuelve Meta
    error = db.Column(db.Text, nullable=True)
    opened_at = db.Column(db.DateTime, nullable=True)
    accepted_at = db.Column(db.DateTime, nullable=True)

    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id])

    __table_args__ = (db.UniqueConstraint('week_start', 'cleaner_id',
                                          name='uq_receipt_semana'),)

    @property
    def estado(self) -> str:
        if self.accepted_at:
            return 'aceptado'
        if self.opened_at:
            return 'visto'
        if self.error:
            return 'error'
        if self.sent_at:
            return 'enviado'
        return 'pendiente'


class ShiftAssignment(db.Model):
    __tablename__ = 'shift_assignment'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    shift_type_id = db.Column(db.Integer, db.ForeignKey('shift_type.id'), nullable=True)
    is_override = db.Column(db.Boolean, default=False)
    source = db.Column(db.String(20), default='manual')
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    # Que casilla del recuadro ocupa. Nullable porque lo que genera el
    # planificador automatico y todo lo que habia antes no tiene puesto.
    position_id = db.Column(db.Integer,
                            db.ForeignKey('shift_position.id', name='fk_assignment_position'),
                            nullable=True, index=True)
    # Sin esto no se puede saber si una semana se ha tocado despues de
    # publicarla, que es justo el caso de la baja de ultima hora.
    updated_at = db.Column(db.DateTime, nullable=True)

    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id],
                              backref=db.backref('shift_assignments', lazy=True))
    shift_type = db.relationship('ShiftType', back_populates='assignments')
    position = db.relationship('ShiftPosition', back_populates='assignments')
    creator = db.relationship('Cleaner', foreign_keys=[created_by])

    # Un puesto, una persona al dia. Los NULL de position_id no chocan entre si
    # en ninguno de los dos motores, asi que lo que no tiene puesto convive.
    #
    # Al reves no: una persona puede tener dos puestos el mismo dia, porque
    # doblar un M1 con un T1 pasa cuando falta alguien. Hasta aqui lo impedia
    # un uq_worker_date, y la unica salida era no apuntarlo.
    __table_args__ = (
        db.UniqueConstraint('date', 'position_id', name='uq_date_position'),
    )

    @property
    def net_hours(self):
        """Effective working hours for this assignment."""
        if not self.shift_type:
            return 0.0
        st = self.shift_type
        from datetime import datetime as _dt, timedelta as _td
        start = _dt.combine(self.date, st.start_time)
        end = _dt.combine(self.date, st.end_time)
        if end <= start:
            end += _td(days=1)  # night shift crosses midnight
        total_min = (end - start).total_seconds() / 60
        return (total_min - (st.breaks_minutes or 0)) / 60


class RotationPattern(db.Model):
    __tablename__ = 'rotation_pattern'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    cycle_days = db.Column(db.Integer, nullable=False, default=7)
    active = db.Column(db.Boolean, default=True)

    days = db.relationship('RotationPatternDay', back_populates='pattern',
                           lazy=True, order_by='RotationPatternDay.day_number',
                           cascade='all, delete-orphan')
    worker_configs = db.relationship('WorkerShiftConfig', back_populates='pattern', lazy=True)


class RotationPatternDay(db.Model):
    __tablename__ = 'rotation_pattern_day'
    id = db.Column(db.Integer, primary_key=True)
    pattern_id = db.Column(db.Integer, db.ForeignKey('rotation_pattern.id'), nullable=False)
    day_number = db.Column(db.Integer, nullable=False)
    shift_type_id = db.Column(db.Integer, db.ForeignKey('shift_type.id'), nullable=True)

    pattern = db.relationship('RotationPattern', back_populates='days')
    shift_type = db.relationship('ShiftType')

    __table_args__ = (db.UniqueConstraint('pattern_id', 'day_number', name='uq_pattern_day'),)


class WorkerShiftConfig(db.Model):
    __tablename__ = 'worker_shift_config'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    pattern_id = db.Column(db.Integer, db.ForeignKey('rotation_pattern.id'), nullable=True)
    fixed_shift_type_id = db.Column(db.Integer, db.ForeignKey('shift_type.id'), nullable=True)
    cycle_start_date = db.Column(db.Date, nullable=False)
    effective_from = db.Column(db.Date, nullable=False)
    effective_until = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    cleaner = db.relationship('Cleaner', backref=db.backref('shift_configs', lazy=True))
    pattern = db.relationship('RotationPattern', back_populates='worker_configs')
    fixed_shift_type = db.relationship('ShiftType')


class AbsenceType(db.Model):
    __tablename__ = 'absence_type'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False, unique=True)
    short_name = db.Column(db.String(5), nullable=False)
    color = db.Column(db.String(7), nullable=False)
    counts_as_worked = db.Column(db.Boolean, default=False)
    active = db.Column(db.Boolean, default=True)


class Absence(db.Model):
    __tablename__ = 'absence'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    absence_type_id = db.Column(db.Integer, db.ForeignKey('absence_type.id'), nullable=False)
    start_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=False, index=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id],
                              backref=db.backref('absences', lazy=True))
    absence_type = db.relationship('AbsenceType')
    creator = db.relationship('Cleaner', foreign_keys=[created_by])


class ShiftCoverageRequirement(db.Model):
    __tablename__ = 'shift_coverage_requirement'
    id = db.Column(db.Integer, primary_key=True)
    shift_type_id = db.Column(db.Integer, db.ForeignKey('shift_type.id'), nullable=False)
    day_type = db.Column(db.String(20), default='all')  # 'all', 'weekday', 'weekend'
    min_workers = db.Column(db.Integer, nullable=False, default=1)
    ideal_workers = db.Column(db.Integer, nullable=True)

    shift_type = db.relationship('ShiftType')

    __table_args__ = (db.UniqueConstraint('shift_type_id', 'day_type', name='uq_coverage_shift_day'),)


# ── CONTROL DE PRESENCIA ─────────────────────────────────────────────────────

class AttendanceRecord(db.Model):
    """Una jornada: a que hora entro y a que hora salio.

    La aplicacion sabia que se habia hecho —cada atencion y cada limpieza con su
    hora— pero no cuando habia estado cada una en la casa. Las horas de jornada
    se llevaban fuera del sistema.

    Es un documento laboral, asi que **no se cierra solo nunca**: un registro sin
    `check_out` es o alguien que esta dentro ahora, o una salida que se olvido.
    El panel distingue las dos por la fecha, y la segunda se corrige a mano con
    la hora real. Inventar una hora de salida que nadie ha fichado seria peor que
    dejar la fila abierta.
    """
    __tablename__ = 'attendance_record'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'),
                           nullable=False, index=True)
    check_in = db.Column(db.DateTime, nullable=False, index=True)
    check_out = db.Column(db.DateTime, nullable=True)
    # Con que movil se ficho cada punta. Ver el comentario de
    # CleaningRecord.device_id: el telefono se apunta, no se exige.
    device_in_id = db.Column(db.Integer,
                             db.ForeignKey('worker_device.id', name='fk_attendance_device_in',
                                           ondelete='SET NULL'),
                             nullable=True, index=True)
    device_out_id = db.Column(db.Integer,
                              db.ForeignKey('worker_device.id', name='fk_attendance_device_out',
                                            ondelete='SET NULL'),
                              nullable=True, index=True)
    # El motivo que escribe coordinacion al corregir o al dar de alta una
    # jornada a mano. Lo que ficha el movil no lleva nota.
    notes = db.Column(db.Text, nullable=True)
    # La marca visible de que esta fila la ha tocado una persona. El detalle va
    # ademas a `log_audit`, pero en un registro de horas saber que una hora la
    # escribio coordinacion y no el movil no puede estar solo en el log: sale
    # tambien en la pantalla y en el Excel.
    corrected_by = db.Column(db.Integer,
                             db.ForeignKey('cleaner.id', name='fk_attendance_corrected_by'),
                             nullable=True)
    corrected_at = db.Column(db.DateTime, nullable=True)

    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id],
                              backref=db.backref('attendance_records', lazy=True))
    corrector = db.relationship('Cleaner', foreign_keys=[corrected_by])
    device_in = db.relationship('WorkerDevice', foreign_keys=[device_in_id])
    device_out = db.relationship('WorkerDevice', foreign_keys=[device_out_id])

    # El listado del panel es siempre "esta persona, este mes".
    __table_args__ = (db.Index('ix_attendance_cleaner_check_in', 'cleaner_id', 'check_in'),)

    def calculate_duration(self) -> float | None:
        """Segundos de jornada, o None si todavia no ha fichado la salida."""
        if self.check_in and self.check_out:
            return (self.check_out - self.check_in).total_seconds()
        return None

    @classmethod
    def abierto_de(cls, cleaner_id: int):
        """La jornada sin cerrar de esta persona, si la hay.

        Una abierta por persona es la regla, y se garantiza aqui y en el
        endpoint: un indice unico parcial no es portable entre SQLite y
        PostgreSQL. Se devuelve la mas reciente para que un arrastre antiguo no
        tape la de hoy.
        """
        return cls.query.filter_by(cleaner_id=cleaner_id, check_out=None)\
                        .order_by(cls.check_in.desc()).first()


# ── RUTAS DE LIMPIEZA ────────────────────────────────────────────────────────

class CleaningZoneAssignment(db.Model):
    """Assigns a worker to specific floors for cleaning."""
    __tablename__ = 'cleaning_zone_assignment'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    floor_id = db.Column(db.Integer, db.ForeignKey('floor.id'), nullable=False)

    cleaner = db.relationship('Cleaner', backref=db.backref('zone_assignments', lazy=True))
    floor = db.relationship('Floor')

    __table_args__ = (db.UniqueConstraint('cleaner_id', 'floor_id', name='uq_cleaner_floor'),)


class CleaningTargetTime(db.Model):
    """Admin-defined target cleaning time per room type."""
    __tablename__ = 'cleaning_target_time'
    id = db.Column(db.Integer, primary_key=True)
    room_type_id = db.Column(db.Integer, db.ForeignKey('room_type.id'), nullable=False, unique=True)
    target_minutes = db.Column(db.Float, nullable=False, default=15)

    room_type = db.relationship('RoomType')


class DailyCleaningAssignment(db.Model):
    """Persisted per-day room assignment for a worker (manual or auto-generated)."""
    __tablename__ = 'daily_cleaning_assignment'
    id = db.Column(db.Integer, primary_key=True)
    cleaner_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False, index=True)
    room_id = db.Column(db.Integer, db.ForeignKey('room.id'), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    source = db.Column(db.String(20), default='manual')
    position = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id])
    room = db.relationship('Room')
    creator = db.relationship('Cleaner', foreign_keys=[created_by])

    __table_args__ = (db.UniqueConstraint('cleaner_id', 'room_id', 'date', name='uq_daily_clean'),)


# ── ACTIVIDADES ───────────────────────────────────────────────────────────────

class ActivityTemplate(db.Model):
    """Template for recurring activities."""
    __tablename__ = 'activity_template'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    weekday = db.Column(db.Integer, nullable=False)  # 0=Monday, 6=Sunday
    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)
    location = db.Column(db.String(100), nullable=True)
    category = db.Column(db.String(50), default='general')
    recurrence = db.Column(db.String(20), default='weekly')  # weekly, biweekly, monthly
    resident_ids_json = db.Column(db.Text, nullable=True)  # JSON array of invited resident IDs
    active = db.Column(db.Boolean, default=True)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    creator = db.relationship('Cleaner', foreign_keys=[created_by])
    activities = db.relationship('Activity', backref='template', lazy=True)


class Activity(db.Model):
    """Scheduled activity (taller, gimnàsia, bingo, etc.)."""
    __tablename__ = 'activity'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    activity_date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)
    location = db.Column(db.String(100), nullable=True)
    category = db.Column(db.String(50), default='general')
    template_id = db.Column(db.Integer, db.ForeignKey('activity_template.id'), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    creator = db.relationship('Cleaner', foreign_keys=[created_by])
    participations = db.relationship('ActivityParticipation', backref='activity', lazy=True, cascade='all, delete-orphan')
    photos = db.relationship('ActivityPhoto', backref='activity', lazy=True, cascade='all, delete-orphan')


class ActivityParticipation(db.Model):
    """Records a resident's invitation and participation in an activity."""
    __tablename__ = 'activity_participation'
    id = db.Column(db.Integer, primary_key=True)
    activity_id = db.Column(db.Integer, db.ForeignKey('activity.id'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    invited = db.Column(db.Boolean, default=True)
    engagement = db.Column(db.String(20), nullable=True)
    confirmed_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    confirmed_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    resident = db.relationship('Resident', backref=db.backref('activity_participations', lazy=True))
    confirmer = db.relationship('Cleaner', foreign_keys=[confirmed_by])

    __table_args__ = (db.UniqueConstraint('activity_id', 'resident_id', name='uq_activity_resident'),)


class ActivityPhoto(db.Model):
    """Photo taken during an activity."""
    __tablename__ = 'activity_photo'
    id = db.Column(db.Integer, primary_key=True)
    activity_id = db.Column(db.Integer, db.ForeignKey('activity.id'), nullable=False, index=True)
    photo_path = db.Column(db.String(255), nullable=False)
    caption = db.Column(db.Text, nullable=True)
    uploaded_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    uploaded_at = db.Column(db.DateTime, default=datetime.now)

    uploader = db.relationship('Cleaner', foreign_keys=[uploaded_by])


# ── ESTADO DE ÁNIMO ──────────────────────────────────────────────────────────

class MoodRecord(db.Model):
    """Mood/behavior check-in for a resident."""
    __tablename__ = 'mood_record'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    worker_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    mood_score = db.Column(db.Integer, nullable=False)  # 1-5
    behavior_flags = db.Column(db.Text, nullable=True)  # JSON array
    notes = db.Column(db.Text, nullable=True)
    recorded_at = db.Column(db.DateTime, default=datetime.now, index=True)

    resident = db.relationship('Resident', backref=db.backref('mood_records', lazy=True))
    worker = db.relationship('Cleaner', foreign_keys=[worker_id])


# ── MEDICACIÓN ────────────────────────────────────────────────────────────────

class MedicationPrescription(db.Model):
    """Active medication prescription for a resident."""
    __tablename__ = 'medication_prescription'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    drug_name = db.Column(db.String(150), nullable=False)
    dose = db.Column(db.String(100), nullable=False)
    route = db.Column(db.String(50), default='oral')
    frequency = db.Column(db.String(50), nullable=False)
    schedule_times = db.Column(db.String(200))
    instructions = db.Column(db.Text, nullable=True)
    active = db.Column(db.Boolean, default=True, index=True)
    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)
    prescribed_by = db.Column(db.String(100), nullable=True)
    barcode = db.Column(db.String(100), nullable=True)  # EAN/UPC barcode for verification
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    resident = db.relationship('Resident', backref=db.backref('prescriptions', lazy=True))
    creator = db.relationship('Cleaner', foreign_keys=[created_by])
    administrations = db.relationship('MedicationAdministration', backref='prescription', lazy=True)


class MedicationAdministration(db.Model):
    """Record of a medication being administered to a resident."""
    __tablename__ = 'medication_administration'
    id = db.Column(db.Integer, primary_key=True)
    prescription_id = db.Column(db.Integer, db.ForeignKey('medication_prescription.id'), nullable=False, index=True)
    administered_at = db.Column(db.DateTime, default=datetime.now, index=True)
    administered_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    scheduled_time = db.Column(db.String(5), nullable=True)
    status = db.Column(db.String(20), default='given')
    notes = db.Column(db.Text, nullable=True)

    worker = db.relationship('Cleaner', foreign_keys=[administered_by])


# ── VALORACIONES CLÍNICAS ─────────────────────────────────────────────────────

class AssessmentRecord(db.Model):
    """A single clinical assessment (Barthel, Norton, etc.) for a resident."""
    __tablename__ = 'assessment_record'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    scale_type = db.Column(db.String(20), nullable=False, index=True)
    score = db.Column(db.Integer, nullable=False)
    interpretation = db.Column(db.String(50))
    answers_json = db.Column(db.Text)
    notes = db.Column(db.Text, nullable=True)
    assessed_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    assessed_at = db.Column(db.DateTime, default=datetime.now, index=True)

    resident = db.relationship('Resident', backref=db.backref('assessments', lazy=True))
    assessor = db.relationship('Cleaner', foreign_keys=[assessed_by])


# ── INCIDENTES ───────────────────────────────────────────────────────────────

class IncidentType(db.Model):
    __tablename__ = 'incident_type'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    icon = db.Column(db.String(50), nullable=True)
    color = db.Column(db.String(20), nullable=True)
    severity = db.Column(db.String(20), nullable=False, default='medium')
    active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)


class Incident(db.Model):
    __tablename__ = 'incident'
    id = db.Column(db.Integer, primary_key=True)
    incident_type_id = db.Column(db.Integer, db.ForeignKey('incident_type.id'), nullable=True, index=True)
    reported_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=True, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    location = db.Column(db.String(100), nullable=True)
    severity = db.Column(db.String(20), nullable=False, default='medium')
    status = db.Column(db.String(20), nullable=False, default='open')
    occurred_at = db.Column(db.DateTime, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    resolved_at = db.Column(db.DateTime, nullable=True)
    resolved_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    resolution_notes = db.Column(db.Text, nullable=True)

    incident_type = db.relationship('IncidentType', backref=db.backref('incidents', lazy=True))
    reporter = db.relationship('Cleaner', foreign_keys=[reported_by],
                               backref=db.backref('reported_incidents', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('incidents', lazy=True))
    resolver = db.relationship('Cleaner', foreign_keys=[resolved_by])
    is_fall = db.Column(db.Boolean, default=False)
    fall_record = db.relationship('FallRecord', backref='incident', uselist=False, cascade='all, delete-orphan')


class FallRecord(db.Model):
    """Structured fall data linked to an incident."""
    __tablename__ = 'fall_record'
    id = db.Column(db.Integer, primary_key=True)
    incident_id = db.Column(db.Integer, db.ForeignKey('incident.id'), nullable=False, unique=True)
    fall_location = db.Column(db.String(100), nullable=True)
    activity_at_time = db.Column(db.String(100), nullable=True)  # walking, sleeping, transferring...
    footwear = db.Column(db.String(50), nullable=True)  # barefoot, slippers, shoes
    witnesses = db.Column(db.Text, nullable=True)
    injuries = db.Column(db.Text, nullable=True)  # description of injuries
    injury_severity = db.Column(db.String(20), nullable=True)  # none, minor, moderate, severe
    measures_taken = db.Column(db.Text, nullable=True)
    contributing_factors = db.Column(db.Text, nullable=True)  # medication, wet floor, etc
    post_fall_vitals = db.Column(db.Text, nullable=True)


# ── PLANS D'ATENCIÓ ─────────────────────────────────────────────────────────

class CarePlan(db.Model):
    """Individualized care plan (PAI) for a resident."""
    __tablename__ = 'care_plan'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    objectives = db.Column(db.Text, nullable=True)  # JSON array
    interventions = db.Column(db.Text, nullable=True)  # JSON array
    html_content = db.Column(db.Text, nullable=True)  # Full AI-generated PAI
    review_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), default='active')  # active, reviewed, archived
    ai_review = db.Column(db.Text, nullable=True)  # Latest AI review of progress
    ai_review_date = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    created_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    updated_at = db.Column(db.DateTime, nullable=True)

    resident = db.relationship('Resident', backref=db.backref('care_plans', lazy=True))
    creator = db.relationship('Cleaner', foreign_keys=[created_by])


# ── RESUMS DIARIS ───────────────────────────────────────────────────────────

class DailyDigest(db.Model):
    """AI-generated daily summary for a resident."""
    __tablename__ = 'daily_digest'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    html_content = db.Column(db.Text, nullable=False)
    highlights = db.Column(db.Text, nullable=True)  # JSON: key takeaways
    has_alerts = db.Column(db.Boolean, default=False)
    generated_at = db.Column(db.DateTime, default=datetime.now)

    resident = db.relationship('Resident', backref=db.backref('daily_digests', lazy=True))

    __table_args__ = (db.UniqueConstraint('resident_id', 'date', name='uq_daily_digest'),)


# ── REGISTRE NUTRICIONAL ────────────────────────────────────────────────────

class MealRecord(db.Model):
    """Meal/fluid intake record for a resident."""
    __tablename__ = 'meal_record'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    meal_type = db.Column(db.String(20), nullable=False)  # breakfast, lunch, snack, dinner
    intake_pct = db.Column(db.Integer, nullable=False)  # 0-100
    fluid_ml = db.Column(db.Integer, nullable=True)
    texture = db.Column(db.String(30), nullable=True)  # normal, soft, puree, liquid
    notes = db.Column(db.Text, nullable=True)
    recorded_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    recorded_at = db.Column(db.DateTime, default=datetime.now)

    resident = db.relationship('Resident', backref=db.backref('meal_records', lazy=True))
    worker = db.relationship('Cleaner', foreign_keys=[recorded_by])

    __table_args__ = (db.UniqueConstraint('resident_id', 'date', 'meal_type', name='uq_meal_record'),)


# ── NOTIFICACIONES ──────────────────────────────────────────────────────────

class Notification(db.Model):
    __tablename__ = 'notification'
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.String(30), nullable=False)  # vital_alert, incident, document_pending, stale_session, coverage_gap
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=True)
    severity = db.Column(db.String(20), default='info')  # critical, warning, info
    link = db.Column(db.String(500), nullable=True)
    read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)
    # Optional references
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=True)
    worker_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)

    resident = db.relationship('Resident')
    worker = db.relationship('Cleaner')


class PushSubscription(db.Model):
    """Web Push API subscription for a worker's browser."""
    __tablename__ = 'push_subscription'
    id = db.Column(db.Integer, primary_key=True)
    worker_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=False)
    endpoint = db.Column(db.Text, nullable=False, unique=True)
    keys_json = db.Column(db.Text, nullable=False)  # JSON: {p256dh, auth}
    created_at = db.Column(db.DateTime, default=datetime.now)

    worker = db.relationship('Cleaner')


class WorkerDevice(db.Model):
    """Un movil concreto desde el que se entra en la webapp de trabajadoras.

    Se identifica por `device_uid`, un identificador que genera el navegador la
    primera vez y que sobrevive al cierre de sesion. Es lo unico que distingue dos
    telefonos del mismo modelo: en la residencia hay varios moviles iguales y su
    User-Agent es identico, asi que sin esto no habria manera de separarlos. La IP
    tampoco sirve, porque la red va por DHCP.
    """
    __tablename__ = 'worker_device'
    id = db.Column(db.Integer, primary_key=True)
    device_uid = db.Column(db.String(64), unique=True, nullable=False, index=True)
    # Nombre que le pone coordinacion ("Movil planta 1"). NULL = sin nombre todavia.
    label = db.Column(db.String(60), nullable=True)
    # El User-Agent crudo se guarda ademas de lo ya interpretado: si el parser se
    # queda corto con un movil nuevo, aqui esta el dato original para mirarlo.
    user_agent = db.Column(db.String(500), nullable=True)
    model = db.Column(db.String(80), nullable=True)     # "Samsung Galaxy A54"
    os_name = db.Column(db.String(40), nullable=True)   # "Android 14"
    browser = db.Column(db.String(40), nullable=True)   # "Chrome 128"
    first_seen = db.Column(db.DateTime, nullable=False, default=datetime.now)
    last_seen = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)

    usos = db.relationship('WorkerDeviceUse', back_populates='device',
                           cascade='all, delete-orphan', lazy=True)

    @property
    def nombre_visible(self) -> str:
        """Lo que se ensena en el panel. Sin nombre puesto, el modelo mas los
        ultimos caracteres del identificador, que es lo unico que permite senalar
        un movil concreto cuando hay cinco iguales."""
        if self.label:
            return self.label
        base = self.model or 'Dispositivo desconocido'
        return '%s #%s' % (base, (self.device_uid or '')[-6:])

    @property
    def descripcion_tecnica(self) -> str:
        """Modelo, sistema y navegador en una linea, para la columna de Empleados."""
        partes = [p for p in (self.model, self.os_name, self.browser) if p]
        return ' · '.join(partes) if partes else 'Dispositivo desconocido'

    # Misma ventana que "Conectados ahora" del panel principal: si no se ha visto
    # en 10 minutos, se da por soltado. Los telefonos se dejan en la mesa sin
    # cerrar sesion, asi que el ultimo movimiento es la mejor senal que hay.
    MINUTOS_EN_USO = 10

    def quien_lo_lleva(self):
        """La `WorkerDeviceUse` mas reciente, o None si no lo ha cogido nadie."""
        if not self.usos:
            return None
        return max(self.usos, key=lambda u: u.last_used)

    @property
    def en_uso(self) -> bool:
        return bool(self.last_seen and
                    (datetime.now() - self.last_seen).total_seconds() < self.MINUTOS_EN_USO * 60)

    @property
    def dias_parado(self) -> int:
        """Dias desde la ultima vez que se uso. Sirve para dar con los que se
        han perdido o se han quedado en un cajon estropeados."""
        if not self.last_seen:
            return 0
        return (datetime.now() - self.last_seen).days


class WorkerDeviceUse(db.Model):
    """Una trabajadora en un movil: el resumen de quien usa que.

    Una fila por pareja (movil, trabajadora), actualizada en su sitio. Los
    telefonos no son de nadie —cada una coge el que esta libre—, asi que un movil
    acaba teniendo tantas filas como personas han trabajado con el, y la mas
    reciente es quien lo lleva ahora.

    El historial completo esta en `WorkerDeviceLogin`; esta tabla es el estado
    actual, que es lo que leen las pantallas en cada carga.
    """
    __tablename__ = 'worker_device_use'
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer,
                          db.ForeignKey('worker_device.id', name='fk_wdu_device',
                                        ondelete='CASCADE'),
                          nullable=False, index=True)
    worker_id = db.Column(db.Integer,
                          db.ForeignKey('cleaner.id', name='fk_wdu_cleaner'),
                          nullable=False, index=True)
    # Ultima vez que esta persona hizo algo con este movil. Se refresca en cada
    # peticion, no solo al entrar: con los telefonos rotando, "quien lo lleva
    # ahora" es justo el maximo de esta columna por dispositivo.
    last_used = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    login_count = db.Column(db.Integer, nullable=False, default=1)

    device = db.relationship('WorkerDevice', back_populates='usos')
    worker = db.relationship('Cleaner')

    __table_args__ = (
        db.UniqueConstraint('device_id', 'worker_id', name='uq_wdu_device_worker'),
    )


class WorkerDeviceLogin(db.Model):
    """Cada vez que alguien entra en la webapp desde un movil.

    Tabla de solo anadir. Con los telefonos rotando entre turnos, el resumen de
    `WorkerDeviceUse` no basta para reconstruir quien llevaba que la semana
    pasada, y esa es justo la pregunta cuando hay que revisar algo de hace dias.

    Crece poco: un punado de entradas por persona y dia.
    """
    __tablename__ = 'worker_device_login'
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer,
                          db.ForeignKey('worker_device.id', name='fk_wdl_device',
                                        ondelete='CASCADE'),
                          nullable=False, index=True)
    worker_id = db.Column(db.Integer,
                          db.ForeignKey('cleaner.id', name='fk_wdl_cleaner'),
                          nullable=False, index=True)
    at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)

    device = db.relationship('WorkerDevice')
    worker = db.relationship('Cleaner')


class WoundRecord(db.Model):
    """Track wounds/injuries on a resident's body map."""
    __tablename__ = 'wound_record'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('resident.id'), nullable=False, index=True)
    body_zone = db.Column(db.String(50), nullable=False)  # e.g. 'head', 'torso_front', 'left_arm', 'sacrum'
    body_x = db.Column(db.Float, nullable=True)  # % position on SVG (0-100)
    body_y = db.Column(db.Float, nullable=True)
    wound_type = db.Column(db.String(30), nullable=False)  # ulcer, bruise, cut, burn, rash, other
    description = db.Column(db.Text, nullable=True)
    size_cm = db.Column(db.String(20), nullable=True)  # e.g. '2x3'
    severity = db.Column(db.String(20), default='moderate')  # mild, moderate, severe
    status = db.Column(db.String(20), default='active')  # active, healing, healed, worsening
    photo_path = db.Column(db.String(255), nullable=True)
    reported_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, nullable=True)
    healed_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    resident = db.relationship('Resident', backref=db.backref('wounds', lazy=True))
    reporter = db.relationship('Cleaner', foreign_keys=[reported_by])


class WoundUpdate(db.Model):
    """Un parte de seguimiento de una cura: como esta hoy esa herida.

    La herida es el episodio y dura lo que tarde en curar; cada parte es una
    visita. El historial de la cura son sus partes, del mas reciente al mas
    antiguo, incluido el de apertura: al dar de alta una herida se crea tambien
    su primer parte, para que no haya dos sitios donde mirar.
    """
    __tablename__ = 'wound_update'
    id = db.Column(db.Integer, primary_key=True)
    wound_id = db.Column(db.Integer, db.ForeignKey('wound_record.id'), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False)  # active, healing, healed, worsening
    size_cm = db.Column(db.String(20), nullable=True)
    description = db.Column(db.Text, nullable=True)
    # Columna antigua de una sola foto. Las fotos de verdad son `photos`: una
    # cura se retrata desde varios angulos y en una sola no cabe.
    photo_path = db.Column(db.String(255), nullable=True)
    # En que atencion se hizo este parte. NULL cuando se anade desde el panel,
    # que no pasa por ninguna atencion. Es lo que permite responder "que curas
    # se hicieron en esta visita".
    care_record_id = db.Column(db.Integer,
                               db.ForeignKey('care_record.id',
                                             name='fk_wound_update_care_record',
                                             ondelete='SET NULL'),
                               nullable=True, index=True)
    updated_by = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    wound = db.relationship('WoundRecord', backref=db.backref('updates', lazy=True, order_by='WoundUpdate.created_at.desc()'))
    updater = db.relationship('Cleaner', foreign_keys=[updated_by])
    care_record = db.relationship('CareRecord',
                                  backref=db.backref('wound_updates', lazy=True))


class WoundPhoto(db.Model):
    """Una foto de un parte de seguimiento.

    Cuelga del parte y no de la herida porque una foto de una cura solo
    significa algo con su fecha y su estado al lado, y eso es justo lo que es un
    parte. Mismo planteamiento que `BelongingPhoto` con las pertenencias.
    """
    __tablename__ = 'wound_photo'
    id = db.Column(db.Integer, primary_key=True)
    wound_update_id = db.Column(db.Integer,
                                db.ForeignKey('wound_update.id',
                                              name='fk_wound_photo_update'),
                                nullable=False, index=True)
    photo_path = db.Column(db.String(255), nullable=False)   # relativo a UPLOAD_FOLDER
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    update = db.relationship('WoundUpdate',
                             backref=db.backref('photos', lazy=True,
                                                order_by='WoundPhoto.sort_order',
                                                cascade='all, delete-orphan'))


# ── AUDIT TRAIL ─────────────────────────────────────────────────────────────

class AuditLog(db.Model):
    """Records changes to important data for compliance."""
    __tablename__ = 'audit_log'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('cleaner.id'), nullable=True)
    action = db.Column(db.String(20), nullable=False)  # create, update, delete
    table_name = db.Column(db.String(50), nullable=False)
    record_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)  # JSON: changed fields
    ip_address = db.Column(db.String(45), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    user = db.relationship('Cleaner', foreign_keys=[user_id])


# ── MENSAJERIA ──────────────────────────────────────────────────────────────
#
# Todo el calculo de "no leidos" y de "visto" se apoya en comparar `message.id`
# contra unas marcas de agua enteras guardadas en `ConversationMember`. Eso
# evita la tabla de leidos por mensaje y por usuario, que en un chat crece sin
# control, pero da por hecho que **`message.id` es monotonamente creciente**:
# cierto tanto en SQLite (rowid) como en PostgreSQL (secuencia). No sustituir la
# clave primaria por un UUID ni reordenar ids sin rehacer estos calculos.

class Conversation(db.Model):
    __tablename__ = 'conversation'
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(10), nullable=False, default='direct')  # 'direct' | 'group'
    title = db.Column(db.String(100), nullable=True)                   # solo grupos
    # Clave canonica de la conversacion 1-a-1: 'menor-mayor'. Con la restriccion
    # unica impide que A y B acaben con dos conversaciones abiertas por haber
    # pulsado a la vez. Los grupos la dejan a NULL, y los dos motores admiten
    # varios NULL en una columna unica, asi que no hace falta indice parcial.
    dm_key = db.Column(db.String(32), nullable=True, unique=True)
    created_by = db.Column(db.Integer,
                           db.ForeignKey('cleaner.id', name='fk_conversation_created_by'),
                           nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    # Denormalizado para pintar la lista de conversaciones sin una consulta por
    # fila. `last_message_id` no lleva ForeignKey a proposito: la crearia
    # circular con `message.conversation_id` y complica los DROP de Alembic.
    last_message_at = db.Column(db.DateTime, nullable=True, index=True)
    last_message_preview = db.Column(db.String(140), nullable=True)
    last_message_id = db.Column(db.Integer, nullable=True, index=True)

    creator = db.relationship('Cleaner', foreign_keys=[created_by])
    members = db.relationship('ConversationMember', back_populates='conversation',
                              lazy=True, cascade='all, delete-orphan')

    @staticmethod
    def direct_key(a_id: int, b_id: int) -> str:
        return '%d-%d' % (min(a_id, b_id), max(a_id, b_id))


class ConversationMember(db.Model):
    """Estado de una persona dentro de una conversacion.

    No es una tabla de union pura como `cleaner_groups`: aqui vive lo que hace
    que el chat funcione sin filas por mensaje (marcas de lectura, corte al
    salir del grupo, vaciado propio, silencio y control de avisos).
    """
    __tablename__ = 'conversation_member'
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey('conversation.id', name='fk_convmember_conversation'),
        nullable=False, index=True)
    cleaner_id = db.Column(db.Integer,
                           db.ForeignKey('cleaner.id', name='fk_convmember_cleaner'),
                           nullable=False, index=True)
    role = db.Column(db.String(10), nullable=False, default='member')  # 'owner' | 'member'
    joined_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    # Salida de un grupo: deja de recibir avisos y su lectura queda congelada en
    # `left_at_message_id`. Se usa el id y no la fecha para no depender de
    # empates de datetime, igual que el resto de marcas.
    left_at = db.Column(db.DateTime, nullable=True, index=True)
    left_at_message_id = db.Column(db.Integer, nullable=False, default=0)

    last_read_message_id = db.Column(db.Integer, nullable=False, default=0, index=True)
    last_read_at = db.Column(db.DateTime, nullable=True)
    cleared_before_id = db.Column(db.Integer, nullable=False, default=0)  # "vaciar para mi"

    muted_until = db.Column(db.DateTime, nullable=True)
    archived = db.Column(db.Boolean, nullable=False, default=False)
    last_push_at = db.Column(db.DateTime, nullable=True)  # agrupa avisos, ver blueprint

    conversation = db.relationship('Conversation', back_populates='members')
    cleaner = db.relationship('Cleaner', foreign_keys=[cleaner_id])

    __table_args__ = (
        db.UniqueConstraint('conversation_id', 'cleaner_id', name='uq_conversation_member'),
        db.Index('ix_convmember_cleaner_archived', 'cleaner_id', 'archived'),
    )


class Message(db.Model):
    __tablename__ = 'message'
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey('conversation.id', name='fk_message_conversation'),
        nullable=False, index=True)
    sender_id = db.Column(db.Integer,
                          db.ForeignKey('cleaner.id', name='fk_message_sender'),
                          nullable=False, index=True)
    # 'text' | 'image' | 'audio' | 'video' | 'system'
    kind = db.Column(db.String(10), nullable=False, default='text')
    body = db.Column(db.Text, nullable=True)
    # Lo genera el movil antes de enviar: si la wifi se cae y la trabajadora
    # reintenta, el servidor reconoce el reenvio en vez de duplicar el mensaje.
    client_uuid = db.Column(db.String(36), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    edited_at = db.Column(db.DateTime, nullable=True)

    # Borrado "para todos": se conserva la fila como lapida para no abrir huecos
    # en la paginacion por id, que es como avanza el historial.
    deleted_at = db.Column(db.DateTime, nullable=True, index=True)
    deleted_by_id = db.Column(db.Integer,
                              db.ForeignKey('cleaner.id', name='fk_message_deleted_by'),
                              nullable=True)

    conversation = db.relationship('Conversation', foreign_keys=[conversation_id])
    sender = db.relationship('Cleaner', foreign_keys=[sender_id])
    attachments = db.relationship('MessageAttachment', back_populates='message',
                                  lazy=True, cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('sender_id', 'client_uuid', name='uq_message_client_uuid'),
        db.Index('ix_message_conversation_id_id', 'conversation_id', 'id'),
        db.Index('ix_message_conversation_created', 'conversation_id', 'created_at'),
    )


class MessageAttachment(db.Model):
    __tablename__ = 'message_attachment'
    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(db.Integer,
                           db.ForeignKey('message.id', name='fk_attachment_message'),
                           nullable=False, index=True)
    media_type = db.Column(db.String(10), nullable=False)  # 'image' | 'audio' | 'video'
    file_path = db.Column(db.String(255), nullable=False)  # relativo a UPLOAD_FOLDER
    thumb_path = db.Column(db.String(255), nullable=True)
    # De la lista blanca del servidor, nunca el Content-Type que declara el
    # cliente: es lo que se devuelve al servir el fichero.
    mime_type = db.Column(db.String(50), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    duration_seconds = db.Column(db.Integer, nullable=True)
    width = db.Column(db.Integer, nullable=True)
    height = db.Column(db.Integer, nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)  # solo para mostrar
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    message = db.relationship('Message', back_populates='attachments')


class ResidentBelonging(db.Model):
    """Pertenencia personal de un residente: sus fotos y una descripcion.

    Ropa, maquinillas, panuelos, peines, cinturones. Cuando una prenda se pierde
    nadie puede decir si llego o no, asi que aqui queda la foto, quien la
    registro y cuando.

    Las fotos viven en `BelongingPhoto`, una fila por foto: un jersey se
    reconoce mejor con el conjunto, la etiqueta de la talla y el remiendo del
    puno que con una sola imagen de frente.
    """
    __tablename__ = 'resident_belonging'
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer,
                            db.ForeignKey('resident.id', name='fk_belonging_resident_id'),
                            nullable=False, index=True)
    category = db.Column(db.String(20), nullable=True, index=True)
    description = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer,
                           db.ForeignKey('cleaner.id', name='fk_belonging_cleaner_id'),
                           nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now, index=True)
    updated_at = db.Column(db.DateTime, nullable=True)
    # Orden manual dentro del inventario de su residente. Cero es "sin ordenar
    # a mano", y entonces manda la fecha: lo ultimo registrado, arriba. Al
    # reordenar desde el panel se reescriben todos los objetos del residente
    # con 1..N, asi que no conviven los dos criterios en la misma persona.
    sort_order = db.Column(db.Integer, nullable=False, default=0, index=True)

    # Dar de baja a un residente no puede dejar filas huerfanas. Los ficheros
    # del disco se borran en la ruta de delete, que es donde se sabe la ruta.
    resident = db.relationship('Resident', backref=db.backref(
        'belongings', lazy=True, cascade='all, delete-orphan'))
    creator = db.relationship('Cleaner', foreign_keys=[created_by])
    photos = db.relationship('BelongingPhoto', back_populates='belonging', lazy=True,
                             cascade='all, delete-orphan',
                             order_by='BelongingPhoto.sort_order, BelongingPhoto.id')

    @property
    def cover(self):
        """La primera foto, la que representa al objeto en las cuadriculas.

        La primera segun `sort_order`, que la gestora fija arrastrando: la
        portada es una decision, no la casualidad de que foto se hizo antes.
        """
        return self.photos[0] if self.photos else None


class BelongingPhoto(db.Model):
    """Una foto de una pertenencia, con los descriptores para identificarla.

    Los descriptores van por foto y no por objeto porque cada toma se compara
    por separado: al buscar un objeto perdido gana la mejor de sus fotos, que
    es lo que hace que anadir angulos mejore el acierto.
    """
    __tablename__ = 'belonging_photo'
    id = db.Column(db.Integer, primary_key=True)
    belonging_id = db.Column(db.Integer,
                             db.ForeignKey('resident_belonging.id',
                                           name='fk_photo_belonging_id'),
                             nullable=False, index=True)
    photo_path = db.Column(db.String(255), nullable=False)  # relativo a UPLOAD_FOLDER
    # LargeBinary es BYTEA en PostgreSQL y BLOB en SQLite: sin tipos propios de
    # un motor. `descriptor_version` permite recalcular solo lo que quede viejo
    # si cambia la forma de describir la imagen.
    embedding = db.Column(db.LargeBinary, nullable=True)
    color_hist = db.Column(db.LargeBinary, nullable=True)
    descriptor_version = db.Column(db.String(40), nullable=True, index=True)
    # Nombre del color dominante ('azul', 'marron'...), para filtrar el
    # inventario. Va en la foto y no en el objeto: asi un jersey retratado a
    # contraluz sigue encontrandose por el color de sus otras tomas.
    color = db.Column(db.String(12), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    # Posicion dentro del objeto, empezando en 1. La primera es la portada.
    # Las fotos nuevas entran al final (max+1), nunca con un 0 que las colaria
    # delante de las que ya habia.
    sort_order = db.Column(db.Integer, nullable=False, default=0, index=True)

    belonging = db.relationship('ResidentBelonging', back_populates='photos')


# ── REGISTRO DEL ASISTENTE ───────────────────────────────────────────────────

class ChatbotQuery(db.Model):
    """Una pregunta al asistente y como le fue.

    El asistente fallaba a menudo con preguntas que si sabia responder, y no
    habia forma de saber cuales: `/api/chat` no guardaba nada. Sin esto, mejorar
    el asistente es adivinar; con esto se mira que herramientas eligio, cuantas
    vueltas dio y cuales acabaron sin respuesta.

    **Es dato de salud.** Las preguntas llevan nombres de residentes ("como esta
    Maria"), asi que esta tabla solo se mira desde el panel con `admin_required`,
    no sale por ninguna API, no se escribe nunca en `app.logger` y se borra sola
    a los 90 dias con `flask purge-messages`.
    """
    __tablename__ = 'chatbot_query'
    id = db.Column(db.Integer, primary_key=True)
    # Nullable y sin cascada: dar de baja a una trabajadora no puede borrar el
    # diagnostico, y la fila sigue valiendo sin saber de quien era.
    cleaner_id = db.Column(db.Integer,
                           db.ForeignKey('cleaner.id', name='fk_chatbot_query_cleaner'),
                           nullable=True, index=True)
    # Desde donde se pregunto: 'panel' o 'webapp'. Las dos superficies no se
    # usan igual y conviene no mezclarlas al leer el registro.
    origen = db.Column(db.String(10), nullable=False, default='panel')
    pregunta = db.Column(db.Text, nullable=False)
    respuesta = db.Column(db.Text, nullable=True)
    # Los nombres de las herramientas llamadas, en orden y separados por coma.
    # Texto plano y no JSON: se lee de un vistazo en la pantalla y se filtra con
    # un LIKE en los dos motores.
    herramientas = db.Column(db.Text, nullable=True)
    vueltas = db.Column(db.Integer, nullable=True)
    segundos = db.Column(db.Float, nullable=True)
    # Si sale 0 en peticiones seguidas, algo esta invalidando el prefijo que se
    # cachea. Es la unica forma de vigilarlo sin mirar la factura.
    tokens_cache_leidos = db.Column(db.Integer, nullable=True)
    # La pregunta acabo sin respuesta. Es el filtro por el que se entra a este
    # registro: son las que hay que arreglar.
    sin_datos = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now,
                           index=True)

    cleaner = db.relationship('Cleaner')
