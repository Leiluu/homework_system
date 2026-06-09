from functools import wraps
from flask import session, redirect, url_for, flash, request, current_app
from flask_mail import Message
from app import db
import os
import uuid
import threading
import logging

logger = logging.getLogger(__name__)


def login_required(f):
    """要求登录的装饰器"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('请先登录', 'warning')
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function


def role_required(*roles):
    """角色权限校验装饰器，可指定一个或多个角色"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash('请先登录', 'warning')
                return redirect(url_for('auth.login'))
            if session.get('role') not in roles:
                flash('权限不足', 'danger')
                return redirect(url_for('auth.login'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def generate_csrf_token():
    """为 session 生成 CSRF token"""
    if '_csrf_token' not in session:
        session['_csrf_token'] = uuid.uuid4().hex
    return session['_csrf_token']


def csrf_protect(f):
    """CSRF 保护装饰器，仅用于 POST/PUT/DELETE 路由"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if request.method in ('POST', 'PUT', 'DELETE'):
            token = request.form.get('_csrf_token') or request.headers.get('X-CSRF-Token')
            if not token or token != session.get('_csrf_token'):
                flash('请求无效（CSRF验证失败），请刷新页面重试', 'danger')
                return redirect(request.referrer or url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function


def allowed_file(filename):
    """检查文件后缀是否允许"""
    return '.' in filename and \
        filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']


def send_email_async(app, msg):
    with app.app_context():
        from app import mail
        mail.send(msg)


def send_email(subject, recipients, body, html=None):
    """异步发送邮件"""
    msg = Message(subject, recipients=recipients if isinstance(recipients, list) else [recipients],
                  body=body, html=html)
    thread = threading.Thread(
        target=send_email_async,
        args=(current_app._get_current_object(), msg)
    )
    thread.start()


def save_uploaded_file(file):
    """保存上传的文件，返回相对路径"""
    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
    new_name = f"{uuid.uuid4().hex}.{ext}" if ext else uuid.uuid4().hex
    save_path = os.path.join(current_app.config['UPLOAD_FOLDER'], new_name)
    file.save(save_path)
    return new_name


def notify_student(student_id, title, content, link=None):
    """通知单个学生（站内通知 + 邮件）"""
    from app.models import Notification, User
    n = Notification(user_id=student_id, title=title, content=content, link=link)
    db.session.add(n)
    try:
        student = User.query.get(student_id)
        if student and student.email:
            html_body = f"<h3>{title}</h3><p>{content}</p>"
            if link:
                html_body += f'<p><a href="{link}">点击查看详情</a></p>'
            send_email(title, student.email, content, html=html_body)
    except Exception:
        logger.warning(f"邮件发送失败: student_id={student_id}", exc_info=True)


def notify_course_students(course_id, title, content, link=None):
    """通知课程关联的所有学生"""
    from app.models import CourseClass, User
    class_ids = [c[0] for c in db.session.query(CourseClass.class_id).filter_by(
        course_id=course_id
    ).all()]
    if not class_ids:
        return 0
    students = User.query.filter(
        User.role == 'student', User.class_id.in_(class_ids), User.status == 1
    ).all()
    for stu in students:
        notify_student(stu.id, title, content, link)
    return len(students)
