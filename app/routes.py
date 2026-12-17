from __future__ import annotations
from . import app, db
from .models import (Cleaner, CleaningRecord, CareRecord, CareType,
                      ShiftType, AbsenceType)
from .utils import validar_contrasena
from datetime import datetime, time as dt_time
import click


@app.teardown_appcontext
def shutdown_session(exception=None):
    if exception:
        db.session.rollback()


# ── CLI ───────────────────────────────────────────────────────────────────────

@app.cli.command('create-admin')
@click.argument('username')
def create_admin(username: str) -> None:
    """Otorga permisos de administrador a un usuario existente.

    Uso: flask create-admin <username>
    """
    cleaner = Cleaner.query.filter_by(username=username).first()
    if not cleaner:
        print(f'Usuario "{username}" no encontrado.')
        return
    cleaner.is_admin = True
    db.session.commit()
    print(f'"{username}" ahora es administrador.')


@app.cli.command('init-admin')
@click.argument('username')
@click.argument('password')
@click.option('--name', default=None, help='Nombre visible del administrador')
def init_admin(username: str, password: str, name: str | None) -> None:
    """Crea un usuario administrador. Si ya existe, actualiza su contraseña y permisos.

    Uso: flask init-admin <username> <password>
    """
    fallo = validar_contrasena(password, username)
    if fallo:
        print(f'No se ha creado nada: {fallo}')
        return

    cleaner = Cleaner.query.filter_by(username=username).first()
    if cleaner:
        cleaner.set_password(password)
        cleaner.is_admin = True
        db.session.commit()
        print(f'Usuario "{username}" actualizado como administrador.')
    else:
        cleaner = Cleaner(username=username, name=name or username, is_admin=True)
        cleaner.set_password(password)
        db.session.add(cleaner)
        db.session.commit()
        print(f'Administrador "{username}" creado correctamente.')


@app.cli.command('close-orphan-sessions')
@click.option('--before', default=None, help='Fecha límite YYYY-MM-DD (cierra sesiones anteriores a esta fecha)')
@click.option('--dry-run', is_flag=True, help='Solo mostrar, no modificar')
def close_orphan_sessions(before: str | None, dry_run: bool) -> None:
    """Cierra sesiones de limpieza sin finalizar (end_time=None).

    Uso: flask close-orphan-sessions --before 2026-04-25
         flask close-orphan-sessions --dry-run
    """
    query = CleaningRecord.query.filter(CleaningRecord.end_time.is_(None))
    if before:
        cutoff = datetime.strptime(before, '%Y-%m-%d')
        query = query.filter(CleaningRecord.start_time < cutoff)
    records = query.all()
    print(f'Sesiones abiertas encontradas: {len(records)}')
    if dry_run:
        for r in records:
            print(f'  id={r.id} cleaner_id={r.cleaner_id} start={r.start_time}')
        return
    for r in records:
        db.session.delete(r)
    db.session.commit()
    print(f'{len(records)} sesiones eliminadas.')


@app.cli.command('seed-care-types')
def seed_care_types() -> None:
    """Crea los tipos de atención por defecto.

    Uso: flask seed-care-types
    """
    defaults = [
        'Aseo e higiene', 'Medicación', 'Fisioterapia',
        'Comida', 'Compañía', 'Cambio de postura', 'Cura / Heridas', 'Otro',
    ]
    created = 0
    for name in defaults:
        if not CareType.query.filter_by(name=name).first():
            db.session.add(CareType(name=name))
            created += 1
    db.session.commit()
    print(f'{created} tipo(s) de atención creados.')


@app.cli.command('auto-assign-roles')
def auto_assign_roles():
    """Assign worker roles (limpieza/atenciones/mixto) based on historical data."""
    workers = Cleaner.query.filter_by(active=True).all()
    stats = {'limpieza': 0, 'atenciones': 0, 'mixto': 0, 'sin_actividad': 0}
    for w in workers:
        cleanings = CleaningRecord.query.filter_by(cleaner_id=w.id).count()
        cares = CareRecord.query.filter_by(worker_id=w.id).count()
        if cleanings > 0 and cares > 0:
            w.role = 'mixto'
            stats['mixto'] += 1
        elif cleanings > 0:
            w.role = 'limpieza'
            stats['limpieza'] += 1
        elif cares > 0:
            w.role = 'atenciones'
            stats['atenciones'] += 1
        else:
            stats['sin_actividad'] += 1
        print(f'  {w.name:<30} limp={cleanings:<6} aten={cares:<6} -> {w.role}')
    db.session.commit()
    print(f'\nResultado: {stats}')


# ── TURNOS / CUADRANTES ─────────────────────────────────────────────────────

@app.cli.command('seed-shift-types')
def seed_shift_types():
    """Create default shift types (Mañana, Tarde, Noche)."""
    defaults = [
        {'name': 'Mañana', 'short_name': 'M', 'color': '#0d6efd', 'start_time': dt_time(7, 0), 'end_time': dt_time(15, 0), 'breaks_minutes': 30, 'sort_order': 1},
        {'name': 'Tarde', 'short_name': 'T', 'color': '#fd7e14', 'start_time': dt_time(15, 0), 'end_time': dt_time(22, 0), 'breaks_minutes': 30, 'sort_order': 2},
        {'name': 'Noche', 'short_name': 'N', 'color': '#6f42c1', 'start_time': dt_time(22, 0), 'end_time': dt_time(7, 0), 'breaks_minutes': 30, 'sort_order': 3},
    ]
    for d in defaults:
        if not ShiftType.query.filter_by(name=d['name']).first():
            db.session.add(ShiftType(**d))
            print(f'  Created: {d["name"]}')
        else:
            print(f'  Exists: {d["name"]}')
    db.session.commit()
    print('Done.')


# ─── Phase 2 & 3: Rotation Patterns, Absences, Validation ─────────────────────

@app.cli.command('seed-absence-types')
def seed_absence_types():
    defaults = [
        {'name': 'Vacaciones', 'short_name': 'VAC', 'color': '#198754', 'counts_as_worked': False},
        {'name': 'Baja médica', 'short_name': 'BAJ', 'color': '#dc3545', 'counts_as_worked': False},
        {'name': 'Asuntos propios', 'short_name': 'AP', 'color': '#ffc107', 'counts_as_worked': False},
        {'name': 'Permiso retribuido', 'short_name': 'PR', 'color': '#0dcaf0', 'counts_as_worked': True},
        {'name': 'Festivo', 'short_name': 'FES', 'color': '#6c757d', 'counts_as_worked': False},
    ]
    for d in defaults:
        if not AbsenceType.query.filter_by(name=d['name']).first():
            db.session.add(AbsenceType(**d))
            print(f'  Created: {d["name"]}')
        else:
            print(f'  Exists: {d["name"]}')
    db.session.commit()
    print('Done.')


@app.cli.command('purge-messages')
@click.option('--dry-run', is_flag=True, help='Solo mostrar lo que se borraria')
def purge_messages(dry_run: bool) -> None:
    """Aplica la politica de conservacion de la mensajeria y del asistente.

    Uso: flask purge-messages [--dry-run]

    Borra tambien el registro de consultas al asistente (`chatbot_query`) pasado
    su plazo. Va aqui y no en una tarea aparte porque este comando ya corre una
    vez por semana en el Task Scheduler del NAS: una tarea nueva es una tarea
    que alguien tiene que acordarse de crear.

    Borra filas **y ficheros**: por eso es un comando y no un DELETE en SQL, que
    dejaria el disco lleno de adjuntos huerfanos.

    Las retenciones se leen de AppSetting y se pueden cambiar sin desplegar. Los
    adjuntos duran menos que el texto porque son casi todo el volumen: una foto
    ocupa lo que diez mil mensajes.

    Pensado para el Task Scheduler del NAS, una vez por semana:
        docker exec <CONTENEDOR> flask purge-messages
    No un planificador dentro de la aplicacion: con dos workers se ejecutaria
    dos veces.
    """
    import os
    from datetime import timedelta
    from app.models import AppSetting, ChatbotQuery, Message, MessageAttachment

    dias_texto = int(AppSetting.get('messaging_retention_text_days', '365'))
    dias_media = int(AppSetting.get('messaging_retention_media_days', '180'))
    # Las preguntas al asistente llevan nombres de residentes, asi que el plazo
    # es corto: lo justo para ver con que falla y arreglarlo.
    dias_chatbot = int(AppSetting.get('chatbot_retention_days', '90'))
    ahora = datetime.now()
    corte_texto = ahora - timedelta(days=dias_texto)
    corte_media = ahora - timedelta(days=dias_media)
    corte_chatbot = ahora - timedelta(days=dias_chatbot)
    carpeta_base = os.path.join(app.config['UPLOAD_FOLDER'], 'messaging')

    print(f'Conservacion: texto {dias_texto} dias, adjuntos {dias_media} dias, '
          f'consultas al asistente {dias_chatbot} dias')
    if dry_run:
        print('(simulacion: no se borra nada)')

    # 1. Adjuntos caducados: se sueltan del mensaje, que se queda como lapida.
    liberados = 0
    caducados = (MessageAttachment.query
                 .join(Message, Message.id == MessageAttachment.message_id)
                 .filter(Message.created_at < corte_media).all())
    for adj in caducados:
        for rel in (adj.file_path, adj.thumb_path):
            if not rel:
                continue
            ruta = os.path.join(app.config['UPLOAD_FOLDER'], rel)
            if os.path.exists(ruta):
                liberados += os.path.getsize(ruta)
                if not dry_run:
                    try:
                        os.remove(ruta)
                    except OSError as e:
                        print(f'  no se pudo borrar {rel}: {e}')
        if not dry_run:
            msg = db.session.get(Message, adj.message_id)
            if msg and not msg.deleted_at:
                msg.deleted_at = ahora
                msg.body = None
            db.session.delete(adj)
    print(f'Adjuntos caducados: {len(caducados)} ({liberados / 1048576:.1f} MB)')

    # 2. Mensajes caducados. Las marcas de lectura son enteros: que apunten a un
    #    id que ya no existe es inocuo, no hay nada que recalcular.
    viejos = Message.query.filter(Message.created_at < corte_texto).all()
    if not dry_run and viejos:
        ids = [m.id for m in viejos]
        MessageAttachment.query.filter(
            MessageAttachment.message_id.in_(ids)).delete(synchronize_session=False)
        Message.query.filter(Message.id.in_(ids)).delete(synchronize_session=False)
    print(f'Mensajes caducados: {len(viejos)}')

    # 3. Consultas al asistente caducadas. Sin ficheros que soltar: es una
    #    tabla sola, asi que basta un DELETE por fecha.
    consultas = ChatbotQuery.query.filter(ChatbotQuery.created_at < corte_chatbot)
    cuantas = consultas.count()
    if not dry_run and cuantas:
        consultas.delete(synchronize_session=False)
    print(f'Consultas al asistente caducadas: {cuantas}')

    if not dry_run:
        db.session.commit()
        # 4. Carpetas de meses que se han quedado vacias.
        for raiz, dirs, ficheros in os.walk(carpeta_base, topdown=False):
            if not dirs and not ficheros and raiz != carpeta_base:
                try:
                    os.rmdir(raiz)
                except OSError:
                    pass
        print('Hecho.')


@app.cli.command('backfill-descriptores')
@click.option('--todos', is_flag=True,
              help='Recalcula tambien las que ya tienen descriptor de otra version.')
def backfill_descriptores(todos: bool) -> None:
    """Calcula los descriptores de imagen de las fotos que no los tengan.

    Hace falta despues del primer despliegue (las fotos ya registradas no los
    tienen) y cada vez que cambie DESCRIPTOR_VERSION en `image_match.py`.
    """
    import os
    from .models import BelongingPhoto
    from .image_match import DESCRIPTOR_VERSION, describe, model_available, to_bytes
    from .utils import _open_image_oriented

    if not model_available():
        click.echo('No esta el modelo de imagen. Nada que hacer.')
        return

    q = BelongingPhoto.query
    if not todos:
        q = q.filter(db.or_(
            BelongingPhoto.descriptor_version.is_(None),
            BelongingPhoto.descriptor_version != DESCRIPTOR_VERSION))
    pendientes = q.all()
    click.echo(f'Fotos por describir: {len(pendientes)}')

    hechas = fallos = 0
    for foto in pendientes:
        ruta = os.path.join(app.config['UPLOAD_FOLDER'], foto.photo_path)
        try:
            with _open_image_oriented(ruta) as img:
                emb, hist = describe(img)
            if emb is None:
                raise ValueError('el modelo no devolvio vector')
            foto.embedding = to_bytes(emb)
            foto.color_hist = to_bytes(hist)
            foto.descriptor_version = DESCRIPTOR_VERSION
            hechas += 1
        except Exception as e:                   # noqa: BLE001
            fallos += 1
            click.echo(f'  [!] {foto.photo_path}: {e}')
        if hechas and hechas % 50 == 0:
            db.session.commit()
            click.echo(f'  ...{hechas}')

    db.session.commit()
    click.echo(f'Listo. Descritas {hechas}, fallidas {fallos}.')


@app.cli.command('backfill-colores')
@click.option('--todos', is_flag=True,
              help='Recalcula tambien las fotos que ya tengan color.')
def backfill_colores(todos: bool) -> None:
    """Deduce el color dominante de las fotos de pertenencias que no lo tengan.

    Hace falta despues del despliegue que estrena la columna: las fotos ya
    registradas no traen color y sin el no saldrian en el filtro. A diferencia
    de `backfill-descriptores`, esto no necesita el modelo de imagen.
    """
    import os
    from .models import BelongingPhoto
    from .image_match import color_dominante
    from .utils import _open_image_oriented

    q = BelongingPhoto.query
    if not todos:
        q = q.filter(BelongingPhoto.color.is_(None))
    pendientes = q.all()
    click.echo(f'Fotos sin color: {len(pendientes)}')

    hechas = fallos = 0
    for foto in pendientes:
        ruta = os.path.join(app.config['UPLOAD_FOLDER'], foto.photo_path)
        try:
            with _open_image_oriented(ruta) as img:
                foto.color = color_dominante(img)
            hechas += 1
        except Exception as e:                   # noqa: BLE001
            fallos += 1
            click.echo(f'  [!] {foto.photo_path}: {e}')
        if hechas and hechas % 50 == 0:
            db.session.commit()
            click.echo(f'  ...{hechas}')

    db.session.commit()
    click.echo(f'Listo. Con color {hechas}, fallidas {fallos}.')


@app.cli.command('migrar-fotos-inventario')
def migrar_fotos_inventario() -> None:
    """Pasa las fotos de pertenencias de la tabla vieja a `belonging_photo`.

    Cuando una pertenencia solo podia tener una foto, esta vivia en columnas de
    `resident_belonging`. En el NAS `db.create_all()` crea la tabla nueva pero no
    mueve nada, asi que este comando hace la copia. Es idempotente: se puede
    ejecutar las veces que haga falta sin duplicar.

    Las columnas viejas no se borran aqui. Cuando todo este comprobado se
    quitan a mano; ver .claude/rules/06-deploy-nas.md.
    """
    from sqlalchemy import inspect, text
    from .models import BelongingPhoto

    columnas = {c['name'] for c in inspect(db.engine).get_columns('resident_belonging')}
    if 'photo_path' not in columnas:
        click.echo('No hay columnas viejas de foto: no hay nada que migrar.')
        return

    filas = db.session.execute(text(
        'SELECT id, photo_path, embedding, color_hist, descriptor_version, created_at '
        'FROM resident_belonging WHERE photo_path IS NOT NULL'
    )).fetchall()

    def _fecha(valor):
        """SQLite devuelve texto con SQL crudo; PostgreSQL, un datetime."""
        if isinstance(valor, datetime):
            return valor
        if isinstance(valor, str):
            try:
                return datetime.fromisoformat(valor)
            except ValueError:
                pass
        return datetime.now()

    ya_tienen = {p.belonging_id for p in BelongingPhoto.query.all()}
    movidas = 0
    for fila in filas:
        if fila.id in ya_tienen:
            continue                              # ya migrada en una pasada anterior
        db.session.add(BelongingPhoto(
            belonging_id=fila.id,
            photo_path=fila.photo_path,
            embedding=fila.embedding,
            color_hist=fila.color_hist,
            descriptor_version=fila.descriptor_version,
            created_at=_fecha(fila.created_at),
        ))
        movidas += 1

    db.session.commit()
    click.echo(f'Fotos movidas: {movidas} (de {len(filas)} filas con foto).')
    if movidas:
        click.echo('Comprueba el inventario en el panel antes de borrar las '
                   'columnas viejas de resident_belonging.')


@app.cli.command('arreglar-jornadas-mal-cerradas')
@click.option('--aplicar', is_flag=True,
              help='Escribe los cambios. Sin esto solo los ensena.')
def arreglar_jornadas_mal_cerradas(aplicar: bool) -> None:
    """Recalcula la hora de las jornadas que el cierre automatico cerro mal.

    Uso: flask arreglar-jornadas-mal-cerradas [--aplicar]

    La primera version del cierre automatico buscaba el ultimo trabajo
    terminado con cota inferior pero **sin cota superior**, asi que cogia la
    hora de cualquier dia posterior y dejo escritas jornadas de 49 y de 77
    horas. El codigo ya esta arreglado, pero esas filas siguen en la base de
    datos y son un documento laboral: hay que repararlas.

    **No reabre ninguna fila.** Dejar `check_out` vacio para que el cierre
    automatico las recierre seria lo natural, y es justo lo que no se puede
    hacer: si dentro de la ventana no hay trabajo terminado la jornada se
    quedaria abierta, y una jornada abierta **impide a esa trabajadora fichar
    la entrada de hoy**. Se arreglaria la nomina de diciembre rompiendole el
    fichaje de manana.

    Por eso, las que no tienen ninguna hora real dentro de la ventana se dejan
    cerradas como estan, con la nota reescrita para que coordinacion vea en el
    panel y en el Excel que esa hora no vale y hay que corregirla a mano.

    Sin `--aplicar` no escribe nada: ensena lo que haria, fila por fila.
    """
    from datetime import timedelta
    from .models import AttendanceRecord
    from .utils import (JORNADA_MAXIMA_HORAS, _safe_commit, log_audit,
                        _ultima_hora_trabajando, _format_duration)

    ventana = timedelta(hours=JORNADA_MAXIMA_HORAS)
    # Solo las que cerro el sistema: `corrected_by` con valor es la hora que
    # escribio una persona, y esa manda sobre cualquier calculo.
    candidatas = (AttendanceRecord.query
                  .filter(AttendanceRecord.check_out.isnot(None),
                          AttendanceRecord.corrected_at.isnot(None),
                          AttendanceRecord.corrected_by.is_(None))
                  .order_by(AttendanceRecord.check_in)
                  .all())
    # La duracion se filtra en Python y no en el WHERE: restar dos fechas no se
    # escribe igual en SQLite y en PostgreSQL, y el proyecto corre sobre los dos.
    malas = [j for j in candidatas if j.check_out - j.check_in > ventana]

    if not malas:
        click.echo('No hay ninguna jornada mal cerrada. Nada que hacer.')
        return

    click.echo(f'Jornadas cerradas con una hora de otro dia: {len(malas)}')
    recalculadas = sin_hora = 0
    for j in malas:
        nombre = j.cleaner.name if j.cleaner else f'#{j.cleaner_id}'
        antes = j.check_out
        ultima = _ultima_hora_trabajando(j.cleaner_id, j.check_in,
                                         j.check_in + ventana)
        cabecera = (f'  {nombre}: entro el {j.check_in:%d/%m/%Y %H:%M}, '
                    f'consta salida {antes:%d/%m/%Y %H:%M} '
                    f'({_format_duration(j.check_in, antes)})')
        if ultima:
            click.echo(f'{cabecera}\n      queda en {ultima:%d/%m/%Y %H:%M} '
                       f'({_format_duration(j.check_in, ultima)})')
            recalculadas += 1
            if aplicar:
                j.check_out = ultima
                j.corrected_at = datetime.now()
                j.notes = ('Cierre automático (hora recalculada): la jornada '
                           'pasó de 24 h sin fichar la salida. Se usa la última '
                           'hora en que consta trabajando dentro de esas 24 h '
                           f'({ultima.strftime("%d/%m/%Y %H:%M")}). La hora que '
                           f'constaba antes ({antes.strftime("%d/%m/%Y %H:%M")}) '
                           'era de otro día. Conviene comprobarla.')
                log_audit('update', 'attendance_record', j.id,
                          {'hora_recalculada': True,
                           'salida_antes': antes.strftime('%d/%m/%Y %H:%M'),
                           'salida_ahora': ultima.strftime('%d/%m/%Y %H:%M')})
        else:
            click.echo(f'{cabecera}\n      sin ninguna hora de trabajo dentro '
                       'de las 24 h: se queda como está, para corregirla a mano')
            sin_hora += 1
            if aplicar:
                j.notes = ('Cierre automático: la jornada pasó de 24 h sin '
                           'fichar la salida. La hora que consta '
                           f'({antes.strftime("%d/%m/%Y %H:%M")}) es de otro '
                           'día y NO es fiable: dentro de las 24 h de la '
                           'entrada no hay ningún trabajo terminado del que '
                           'tirar. Hay que corregirla a mano con la hora real.')
                log_audit('update', 'attendance_record', j.id,
                          {'hora_no_fiable': True,
                           'salida_que_consta': antes.strftime('%d/%m/%Y %H:%M')})

    if not aplicar:
        click.echo(f'\nSimulacion: {recalculadas} con hora nueva, {sin_hora} a '
                   'mano. NO se ha escrito nada.')
        click.echo('Repite con --aplicar cuando hayas revisado la lista.')
        return

    ok, error = _safe_commit('Error al arreglar las jornadas mal cerradas')
    if not ok:
        click.echo(f'[!] No se ha guardado nada: {error}')
        return
    click.echo(f'\nListo. {recalculadas} con hora recalculada, {sin_hora} '
               'marcadas para corregir a mano en el panel.')
