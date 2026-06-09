from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from app import db
from app.models import User, ClassInfo, Course, CourseClass, Assignment, Submission, Grading, OperationLog, CourseStats, Semester, SystemConfig, Notification
from app.utils import login_required, role_required
from werkzeug.security import generate_password_hash
from datetime import datetime
from sqlalchemy import func

bp = Blueprint('admin', __name__)

@bp.route('/users')
@login_required
@role_required('admin')
def user_list():
    role_filter = request.args.get('role', '')
    search = request.args.get('search', '').strip()

    page = request.args.get('page', 1, type=int)
    per_page = 15

    query = User.query
    if role_filter:
        query = query.filter_by(role=role_filter)
    if search:
        query = query.filter(
            db.or_(
                User.username.contains(search),
                User.real_name.contains(search),
                User.email.contains(search)
            )
        )
    pagination = query.order_by(User.role, User.username).paginate(
        page=page, per_page=per_page, error_out=False
    )
    users = pagination.items

    classes = {c.id: c.class_name for c in ClassInfo.query.all()}
    return render_template('admin/user_list.html', users=users,
        classes=classes, role_filter=role_filter, search=search,
        page=page, total_pages=pagination.pages, total=pagination.total)


@bp.route('/users/add', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def add_user():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        real_name = request.form.get('real_name', '').strip()
        password = request.form.get('password', '')
        role = request.form.get('role', 'student')
        email = request.form.get('email', '').strip()
        class_id = request.form.get('class_id', type=int)

        errors = []
        if not username or not real_name or not password:
            errors.append('账号、姓名、密码为必填项')
        if User.query.filter_by(username=username).first():
            errors.append('账号已存在')

        if errors:
            for e in errors:
                flash(e, 'danger')
            return redirect(url_for('admin.add_user'))

        user = User(
            username=username,
            password_hash=generate_password_hash(password),
            real_name=real_name,
            role=role,
            email=email or None,
            class_id=class_id if role == 'student' else None,
            status=1
        )
        db.session.add(user)
        db.session.commit()
        flash(f'用户 {real_name} 创建成功', 'success')
        return redirect(url_for('admin.user_list'))

    classes = ClassInfo.query.all()
    return render_template('admin/user_form.html', user=None, classes=classes)


@bp.route('/users/edit/<int:user_id>', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def edit_user(user_id):
    user = User.query.get_or_404(user_id)

    if request.method == 'POST':
        user.real_name = request.form.get('real_name', '').strip()
        user.role = request.form.get('role', user.role)
        user.email = request.form.get('email', '').strip() or None
        password = request.form.get('password', '')

        if user.role == 'student':
            user.class_id = request.form.get('class_id', type=int) or None
        else:
            user.class_id = None

        if password:
            user.password_hash = generate_password_hash(password)
        user.updated_at = datetime.now()
        db.session.commit()
        flash(f'用户 {user.real_name} 更新成功', 'success')
        return redirect(url_for('admin.user_list'))

    classes = ClassInfo.query.all()
    return render_template('admin/user_form.html', user=user, classes=classes)


@bp.route('/users/toggle/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def toggle_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == session['user_id']:
        flash('不能禁用自己', 'danger')
        return redirect(url_for('admin.user_list'))

    user.status = 0 if user.status == 1 else 1
    user.updated_at = datetime.now()
    db.session.commit()
    action = '启用' if user.status == 1 else '禁用'
    flash(f'用户 {user.real_name} 已{action}', 'info')
    return redirect(url_for('admin.user_list'))


@bp.route('/users/delete/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == session['user_id']:
        flash('不能删除自己', 'danger')
        return redirect(url_for('admin.user_list'))
    if user.username == 'admin':
        flash('不能删除内置管理员', 'danger')
        return redirect(url_for('admin.user_list'))

    # 删除该用户的所有关联数据
    from app.models import Announcement, Discussion, CommentTemplate, AssignmentTemplate, Enrollment, GradeAppeal, PeerReview
    Submission.query.filter_by(student_id=user.id).delete()
    Grading.query.filter_by(grader_id=user.id).delete()
    Notification.query.filter_by(user_id=user.id).delete()
    OperationLog.query.filter_by(operator_id=user.id).delete()
    Announcement.query.filter_by(publisher_id=user.id).delete()
    Discussion.query.filter_by(user_id=user.id).delete()
    CommentTemplate.query.filter_by(teacher_id=user.id).delete()
    AssignmentTemplate.query.filter_by(teacher_id=user.id).delete()
    Enrollment.query.filter_by(student_id=user.id).delete()
    GradeAppeal.query.filter_by(student_id=user.id).delete()
    GradeAppeal.query.filter_by(grader_id=user.id).delete()
    PeerReview.query.filter_by(reviewer_id=user.id).delete()
    if user.role == 'teacher':
        for course in Course.query.filter_by(teacher_id=user.id).all():
            course.teacher_id = None
    db.session.delete(user)
    db.session.commit()
    flash(f'用户 {user.real_name} 已删除', 'info')
    return redirect(url_for('admin.user_list'))


@bp.route('/users/reset-password/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def reset_password(user_id):
    user = User.query.get_or_404(user_id)
    user.password_hash = generate_password_hash('123456')
    user.updated_at = datetime.now()
    db.session.commit()
    flash(f'用户 {user.real_name} 的密码已重置为 123456', 'success')
    return redirect(url_for('admin.user_list'))


@bp.route('/users/import', methods=['POST'])
@login_required
@role_required('admin')
def import_users():
    file = request.files.get('file')
    if not file or file.filename == '':
        flash('请选择文件', 'warning')
        return redirect(url_for('admin.user_list'))

    try:
        from openpyxl import load_workbook
        wb = load_workbook(file)
        ws = wb.active
    except Exception:
        flash('文件格式错误，请上传 .xlsx 文件', 'danger')
        return redirect(url_for('admin.user_list'))

    rows = list(ws.iter_rows(min_row=2, values_only=True))
    if not rows:
        flash('文件中没有数据', 'warning')
        return redirect(url_for('admin.user_list'))

    count = 0
    errors = []
    for i, row in enumerate(rows, start=2):
        if not row[0]:
            continue
        username = str(row[0]).strip()
        real_name = str(row[1]).strip() if len(row) > 1 and row[1] else ''
        role = str(row[2]).strip() if len(row) > 2 and row[2] else 'student'
        class_code = str(row[3]).strip() if len(row) > 3 and row[3] else ''
        email = str(row[4]).strip() if len(row) > 4 and row[4] else ''

        if User.query.filter_by(username=username).first():
            errors.append(f'第{i}行：账号 {username} 已存在')
            continue
        if role not in ('student', 'teacher', 'admin'):
            errors.append(f'第{i}行：角色无效')
            continue

        class_id = None
        if class_code and role == 'student':
            cls = ClassInfo.query.filter_by(class_code=class_code).first()
            if cls:
                class_id = cls.id

        user = User(
            username=username,
            password_hash=generate_password_hash('123456'),
            real_name=real_name or username,
            role=role,
            email=email or None,
            class_id=class_id,
            status=1
        )
        db.session.add(user)
        count += 1

    db.session.commit()
    flash(f'成功导入 {count} 位用户', 'success')
    if errors:
        for e in errors[:5]:
            flash(e, 'warning')
        if len(errors) > 5:
            flash(f'...还有 {len(errors)-5} 条错误', 'warning')
    return redirect(url_for('admin.user_list'))


# 课程管理

@bp.route('/courses')
@login_required
@role_required('admin')
def course_list():
    courses = Course.query.order_by(Course.semester.desc(), Course.course_name).all()
    teachers = {t.id: t.real_name for t in User.query.filter_by(role='teacher', status=1).all()}
    return render_template('admin/course_list.html', courses=courses, teachers=teachers)


@bp.route('/courses/add', methods=['POST'])
@login_required
@role_required('admin')
def add_course():
    code = request.form.get('course_code', '').strip()
    name = request.form.get('course_name', '').strip()
    semester = request.form.get('semester', '').strip()
    teacher_id = request.form.get('teacher_id', type=int)

    if not code or not name:
        flash('课程编号和名称为必填', 'danger')
    elif Course.query.filter_by(course_code=code).first():
        flash('课程编号已存在', 'danger')
    else:
        db.session.add(Course(course_code=code, course_name=name, semester=semester,
                              teacher_id=teacher_id if teacher_id else None, status=1))
        db.session.commit()
        flash(f'课程 {name} 添加成功', 'success')
    return redirect(url_for('admin.course_list'))


@bp.route('/courses/edit/<int:course_id>', methods=['POST'])
@login_required
@role_required('admin')
def edit_course(course_id):
    c = Course.query.get_or_404(course_id)
    c.course_name = request.form.get('course_name', c.course_name).strip()
    c.semester = request.form.get('semester', c.semester).strip()
    c.teacher_id = request.form.get('teacher_id', type=int) or None
    c.status = request.form.get('status', type=int, default=1)
    c.updated_at = datetime.now()
    db.session.commit()
    flash(f'课程 {c.course_name} 更新成功', 'success')
    return redirect(url_for('admin.course_list'))


@bp.route('/courses/delete/<int:course_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_course(course_id):
    c = Course.query.get_or_404(course_id)
    if c.assignments.count() > 0:
        flash('该课程下有作业，无法删除', 'danger')
    else:
        CourseClass.query.filter_by(course_id=course_id).delete()
        db.session.delete(c)
        db.session.commit()
        flash('课程已删除', 'info')
    return redirect(url_for('admin.course_list'))


# 班级管理

@bp.route('/classes')
@login_required
@role_required('admin')
def class_list():
    classes = ClassInfo.query.order_by(ClassInfo.grade_year.desc(), ClassInfo.class_name).all()
    all_courses = Course.query.filter_by(status=1).order_by(Course.course_name).all()
    # 已有关联
    links = {}
    for cc in CourseClass.query.all():
        if cc.class_id not in links:
            links[cc.class_id] = []
        links[cc.class_id].append(cc.course_id)
    return render_template('admin/class_list.html', classes=classes, all_courses=all_courses, links=links)


@bp.route('/classes/add', methods=['POST'])
@login_required
@role_required('admin')
def add_class():
    code = request.form.get('class_code', '').strip()
    name = request.form.get('class_name', '').strip()
    year = request.form.get('grade_year', type=int)
    major = request.form.get('major', '').strip()

    if not code or not name:
        flash('班级编号和名称为必填', 'danger')
    else:
        db.session.add(ClassInfo(class_code=code, class_name=name, grade_year=year or 2025, major=major))
        db.session.commit()
        flash(f'班级 {name} 添加成功', 'success')
    return redirect(url_for('admin.class_list'))


@bp.route('/classes/edit/<int:class_id>', methods=['POST'])
@login_required
@role_required('admin')
def edit_class(class_id):
    c = ClassInfo.query.get_or_404(class_id)
    c.class_name = request.form.get('class_name', c.class_name).strip()
    c.grade_year = request.form.get('grade_year', type=int, default=c.grade_year)
    c.major = request.form.get('major', c.major).strip()
    db.session.commit()
    flash(f'班级 {c.class_name} 更新成功', 'success')
    return redirect(url_for('admin.class_list'))


@bp.route('/classes/delete/<int:class_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_class(class_id):
    cls = ClassInfo.query.get_or_404(class_id)
    student_count = User.query.filter_by(class_id=class_id, status=1).count()
    if student_count > 0:
        flash(f'班级 {cls.class_name} 下有 {student_count} 名学生，无法删除', 'danger')
        return redirect(url_for('admin.class_list'))
    CourseClass.query.filter_by(class_id=class_id).delete()
    db.session.delete(cls)
    db.session.commit()
    flash(f'班级 {cls.class_name} 已删除', 'info')
    return redirect(url_for('admin.class_list'))


@bp.route('/classes/link', methods=['POST'])
@login_required
@role_required('admin')
def link_class_course():
    class_id = request.form.get('class_id', type=int)
    course_id = request.form.get('course_id', type=int)
    action = request.form.get('action', 'add')

    course = Course.query.get_or_404(course_id)
    cls = ClassInfo.query.get_or_404(class_id)

    if action == 'add':
        exists = CourseClass.query.filter_by(class_id=class_id, course_id=course_id).first()
        if not exists:
            db.session.add(CourseClass(class_id=class_id, course_id=course_id))
            db.session.commit()
            flash(f'已将 {course.course_name} 关联到 {cls.class_name}', 'success')
        else:
            flash('该课程已关联到此班级', 'info')
    elif action == 'remove':
        CourseClass.query.filter_by(class_id=class_id, course_id=course_id).delete()
        db.session.commit()
        flash(f'已取消 {course.course_name} 与 {cls.class_name} 的关联', 'info')
    return redirect(url_for('admin.class_list'))


# 操作日志

@bp.route('/logs')
@login_required
@role_required('admin')
def operation_logs():
    page = request.args.get('page', 1, type=int)
    per_page = 20
    action_filter = request.args.get('action', '')

    query = OperationLog.query
    if action_filter:
        query = query.filter_by(action=action_filter)

    pagination = query.order_by(OperationLog.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )

    # 所有操作类型
    all_actions = [r[0] for r in db.session.query(OperationLog.action).distinct().all()]

    return render_template('admin/logs.html',
        logs=pagination.items, all_actions=all_actions,
        action_filter=action_filter,
        page=page, total_pages=pagination.pages, total=pagination.total)


# 管理概览

@bp.route('/overview')
@login_required
@role_required('admin')
def overview():
    # 系统概况
    total_students = User.query.filter_by(role='student', status=1).count()
    total_teachers = User.query.filter_by(role='teacher', status=1).count()
    total_courses = Course.query.filter_by(status=1).count()
    total_classes = ClassInfo.query.count()
    total_assignments = Assignment.query.filter_by(status='published').count()
    total_submissions = Submission.query.count()

    # 批改进度
    graded_count = Grading.query.filter_by(status='published').count()
    pending_count = Submission.query.count() - Grading.query.count()

    # 各课程概况 — 优先从 CourseStats 读取
    course_overview = []
    courses = Course.query.filter_by(status=1).all()
    stats_map = {s.course_id: s for s in CourseStats.query.all()}
    for c in courses:
        s = stats_map.get(c.id)
        if s and s.total_assignments > 0:
            course_overview.append({
                'id': c.id,
                'name': c.course_name,
                'teacher': c.teacher.real_name if c.teacher else '-',
                'assignments': s.total_assignments,
                'submissions': s.total_submissions,
                'graded': s.graded_count,
                'rate': round(s.graded_count / s.total_submissions * 100, 1) if s.total_submissions > 0 else 0,
            })
        else:
            assignment_count = Assignment.query.filter_by(course_id=c.id, status='published').count()
            sub_count = Submission.query.join(Assignment).filter(
                Assignment.course_id == c.id
            ).count()
            grade_count = Grading.query.join(Submission).join(Assignment).filter(
                Assignment.course_id == c.id, Grading.status == 'published'
            ).count()
            course_overview.append({
                'id': c.id,
                'name': c.course_name,
                'teacher': c.teacher.real_name if c.teacher else '-',
                'assignments': assignment_count,
                'submissions': sub_count,
                'graded': grade_count,
                'rate': round(grade_count / sub_count * 100, 1) if sub_count > 0 else 0,
            })

    total_admins = User.query.filter_by(role='admin', status=1).count()

    return render_template('admin/overview.html',
        total_students=total_students,
        total_teachers=total_teachers,
        total_admins=total_admins,
        total_courses=total_courses,
        total_classes=total_classes,
        total_assignments=total_assignments,
        total_submissions=total_submissions,
        graded_count=graded_count,
        pending_count=pending_count,
        course_overview=course_overview,
        now=datetime.now())


# 学期管理

@bp.route('/semesters')
@login_required
@role_required('admin')
def semester_list():
    semesters = Semester.query.order_by(Semester.start_date.desc()).all()
    return render_template('admin/semester_list.html', semesters=semesters)


@bp.route('/semesters/add', methods=['POST'])
@login_required
@role_required('admin')
def add_semester():
    name = request.form.get('name', '').strip()
    start_date = request.form.get('start_date', '').strip()
    end_date = request.form.get('end_date', '').strip()

    if not name or not start_date or not end_date:
        flash('学期名称、起止日期为必填项', 'danger')
    elif Semester.query.filter_by(name=name).first():
        flash('学期名称已存在', 'danger')
    else:
        try:
            db.session.add(Semester(
                name=name,
                start_date=datetime.strptime(start_date, '%Y-%m-%d').date(),
                end_date=datetime.strptime(end_date, '%Y-%m-%d').date(),
                is_current=0
            ))
            db.session.commit()
            flash(f'学期 {name} 添加成功', 'success')
        except ValueError:
            flash('日期格式无效', 'danger')
    return redirect(url_for('admin.semester_list'))


@bp.route('/semesters/edit/<int:semester_id>', methods=['POST'])
@login_required
@role_required('admin')
def edit_semester(semester_id):
    s = Semester.query.get_or_404(semester_id)
    s.name = request.form.get('name', s.name).strip()
    start_date = request.form.get('start_date', '').strip()
    end_date = request.form.get('end_date', '').strip()
    try:
        if start_date:
            s.start_date = datetime.strptime(start_date, '%Y-%m-%d').date()
        if end_date:
            s.end_date = datetime.strptime(end_date, '%Y-%m-%d').date()
    except ValueError:
        flash('日期格式无效', 'danger')
        return redirect(url_for('admin.semester_list'))
    db.session.commit()
    flash(f'学期 {s.name} 更新成功', 'success')
    return redirect(url_for('admin.semester_list'))


@bp.route('/semesters/set-current/<int:semester_id>', methods=['POST'])
@login_required
@role_required('admin')
def set_current_semester(semester_id):
    Semester.query.update({'is_current': 0})
    s = Semester.query.get_or_404(semester_id)
    s.is_current = 1
    db.session.commit()
    flash(f'已将 {s.name} 设为当前学期', 'success')
    return redirect(url_for('admin.semester_list'))


@bp.route('/semesters/delete/<int:semester_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_semester(semester_id):
    s = Semester.query.get_or_404(semester_id)
    if s.is_current:
        flash('不能删除当前学期', 'danger')
    else:
        db.session.delete(s)
        db.session.commit()
        flash(f'学期 {s.name} 已删除', 'info')
    return redirect(url_for('admin.semester_list'))


# 系统设置

@bp.route('/settings')
@login_required
@role_required('admin')
def system_settings():
    configs = SystemConfig.query.order_by(SystemConfig.config_key).all()
    return render_template('admin/system_settings.html', configs=configs)


@bp.route('/settings/save', methods=['POST'])
@login_required
@role_required('admin')
def save_settings():
    for key in request.form:
        if key.startswith('config_'):
            config_key = key[7:]  # remove 'config_' prefix
            value = request.form.get(key, '').strip()
            if value:
                cfg = SystemConfig.query.filter_by(config_key=config_key).first()
                if cfg:
                    cfg.config_value = value
                    cfg.updated_at = datetime.now()
                else:
                    db.session.add(SystemConfig(config_key=config_key, config_value=value))
    db.session.commit()
    flash('系统设置已保存', 'success')
    return redirect(url_for('admin.system_settings'))


# 数据导出

@bp.route('/data-export')
@login_required
@role_required('admin')
def data_export():
    """导出系统数据为 Excel"""
    import io
    from openpyxl import Workbook
    from flask import send_file

    export_type = request.args.get('type', 'all')

    wb = Workbook()

    def write_users_sheet(ws):
        ws.title = '用户列表'
        ws.append(['ID', '用户名', '姓名', '角色', '邮箱', '班级', '状态', '创建时间'])
        for u in User.query.order_by(User.role, User.username).all():
            ws.append([u.id, u.username, u.real_name, u.role, u.email or '',
                       u.student_class.class_name if u.student_class else '',
                       '启用' if u.status else '禁用',
                       u.created_at.strftime('%Y-%m-%d %H:%M') if u.created_at else ''])

    def write_courses_sheet(ws):
        ws.title = '课程列表'
        ws.append(['ID', '课程编号', '课程名称', '学期', '教师', '状态', '创建时间'])
        for c in Course.query.order_by(Course.semester.desc(), Course.course_name).all():
            ws.append([c.id, c.course_code, c.course_name, c.semester,
                       c.teacher.real_name if c.teacher else '', '启用' if c.status else '禁用',
                       c.created_at.strftime('%Y-%m-%d %H:%M') if c.created_at else ''])

    def write_grades_sheet(ws):
        ws.title = '成绩汇总'
        ws.append(['学生用户名', '姓名', '班级', '课程', '作业标题', '满分', '得分', '提交时间', '是否迟交', '批改时间'])
        gradings = Grading.query.join(Submission).join(Assignment).join(Course).order_by(
            Course.course_name, Assignment.title
        ).all()
        for g in gradings:
            s = g.submission
            a = s.assignment
            ws.append([
                s.student.username, s.student.real_name,
                s.student.student_class.class_name if s.student.student_class else '',
                a.course.course_name, a.title, float(a.total_score), float(g.total_score),
                s.submit_time.strftime('%Y-%m-%d %H:%M') if s.submit_time else '',
                '是' if s.is_late else '否',
                g.graded_at.strftime('%Y-%m-%d %H:%M') if g.graded_at else ''
            ])

    def write_classes_sheet(ws):
        ws.title = '班级列表'
        ws.append(['ID', '班级编号', '班级名称', '年级', '专业', '学生数', '创建时间'])
        for cls in ClassInfo.query.order_by(ClassInfo.grade_year.desc(), ClassInfo.class_name).all():
            student_count = User.query.filter_by(class_id=cls.id, role='student', status=1).count()
            ws.append([cls.id, cls.class_code, cls.class_name, cls.grade_year, cls.major,
                       student_count, cls.created_at.strftime('%Y-%m-%d') if cls.created_at else ''])

    if export_type in ('all', 'users'):
        write_users_sheet(wb.active)
    if export_type in ('all', 'courses'):
        write_courses_sheet(wb.create_sheet() if wb.active.title else wb.active)
    if export_type in ('all', 'grades'):
        write_grades_sheet(wb.create_sheet())
    if export_type in ('all', 'classes'):
        write_classes_sheet(wb.create_sheet())

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True, download_name=f'系统数据导出_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx')
