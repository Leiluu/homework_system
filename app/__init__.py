from flask import Flask, render_template, request, session, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_mail import Mail

db = SQLAlchemy()
mail = Mail()


def create_app(config_name=None):
    app = Flask(__name__)
    app.config.from_object('app.config.Config')

    db.init_app(app)
    mail.init_app(app)

    # 从 SystemConfig 表加载配置到 Flask config
    with app.app_context():
        try:
            from app.models import SystemConfig
            configs = SystemConfig.query.all()
            config_map = {
                'smtp_host': 'MAIL_SERVER',
                'smtp_port': 'MAIL_PORT',
                'smtp_username': 'MAIL_USERNAME',
                'smtp_password': 'MAIL_PASSWORD',
            }
            for c in configs:
                if c.config_key in config_map:
                    val = c.config_value
                    if c.config_key == 'smtp_port':
                        val = int(val)
                    app.config[config_map[c.config_key]] = val
                elif c.config_key == 'smtp_username':
                    app.config['MAIL_DEFAULT_SENDER'] = c.config_value
        except Exception:
            import logging
            logging.getLogger(__name__).warning("SystemConfig table not available yet", exc_info=True)

    # 注册蓝图
    from app.auth import bp as auth_bp
    app.register_blueprint(auth_bp, url_prefix='/auth')

    from app.student import bp as student_bp
    app.register_blueprint(student_bp, url_prefix='/student')

    from app.teacher import bp as teacher_bp
    app.register_blueprint(teacher_bp, url_prefix='/teacher')

    from app.admin import bp as admin_bp
    app.register_blueprint(admin_bp, url_prefix='/admin')

    # 错误处理
    @app.errorhandler(404)
    def not_found(e):
        return render_template('404.html'), 404

    @app.errorhandler(500)
    def internal_error(e):
        return render_template('500.html'), 500

    # 根路由重定向到登录页
    @app.route('/')
    def index():
        return redirect(url_for('auth.login'))

    # CSRF 保护：对所有 POST/PUT/DELETE 请求检查 token
    @app.before_request
    def csrf_check():
        if request.method in ('POST', 'PUT', 'DELETE'):
            # 跳过登录页（用户尚未有 session token）
            if request.path == url_for('auth.login'):
                return None
            token = request.form.get('_csrf_token') or request.headers.get('X-CSRF-Token')
            if not token or token != session.get('_csrf_token'):
                flash('请求无效，请刷新页面重试', 'danger')
                referrer = request.referrer or url_for('auth.login')
                return redirect(referrer)

    # 全局上下文注入
    @app.context_processor
    def inject_globals():
        result = {}
        # CSRF token
        from app.utils import generate_csrf_token
        result['csrf_token'] = generate_csrf_token()
        # 学生未读通知数
        if session.get('role') == 'student':
            from app.models import Notification
            count = Notification.query.filter_by(
                user_id=session.get('user_id'), is_read=0
            ).count()
            result['unread_count'] = count
        return result

    return app
