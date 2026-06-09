from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from werkzeug.security import check_password_hash, generate_password_hash
from app import db
from app.models import User
from app.utils import login_required
from datetime import datetime, timedelta

bp = Blueprint('auth', __name__)


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if not username or not password:
            flash('请输入账号和密码', 'warning')
            return redirect(url_for('auth.login'))

        user = User.query.filter_by(username=username, status=1).first()

        if not user:
            flash('账号或密码错误', 'danger')
            return redirect(url_for('auth.login'))

        # 检查是否被临时锁定
        if user.locked_until and user.locked_until > datetime.now():
            remain = int((user.locked_until - datetime.now()).total_seconds() // 60) + 1
            flash(f'账号已被临时锁定，请等待{remain}分钟后再试', 'danger')
            return redirect(url_for('auth.login'))

        if check_password_hash(user.password_hash, password):
            # 登录成功，重置失败计数
            user.login_failed_count = 0
            user.locked_until = None
            user.last_login_at = db.func.now()
            db.session.commit()

            session['user_id'] = user.id
            session['username'] = user.username
            session['real_name'] = user.real_name
            session['role'] = user.role

            flash(f'欢迎回来，{user.real_name}', 'success')
            if user.role == 'student':
                return redirect(url_for('student.dashboard'))
            elif user.role == 'teacher':
                return redirect(url_for('teacher.dashboard'))
            else:
                return redirect(url_for('admin.user_list'))
        else:
            # 登录失败计数
            user.login_failed_count = (user.login_failed_count or 0) + 1
            if user.login_failed_count >= 5:
                user.locked_until = datetime.now() + timedelta(minutes=15)
                db.session.commit()
                flash('密码连续错误5次，账号已锁定15分钟', 'danger')
            else:
                db.session.commit()
                remain = 5 - user.login_failed_count
                flash(f'账号或密码错误，还剩{remain}次尝试机会', 'danger')
            return redirect(url_for('auth.login'))

    return render_template('login.html')


@bp.route('/logout')
def logout():
    session.clear()
    flash('已退出登录', 'info')
    return redirect(url_for('auth.login'))


@bp.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = User.query.get(session['user_id'])
    if request.method == 'POST':
        action = request.form.get('action', '')
        if action == 'update_info':
            real_name = request.form.get('real_name', '').strip()
            email = request.form.get('email', '').strip()
            if not real_name:
                flash('姓名不能为空', 'warning')
            else:
                user.real_name = real_name
                user.email = email or None
                session['real_name'] = real_name
                db.session.commit()
                flash('个人信息已更新', 'success')
                return redirect(url_for('auth.profile'))
        elif action == 'change_password':
            old_password = request.form.get('old_password', '')
            new_password = request.form.get('new_password', '')
            confirm_password = request.form.get('confirm_password', '')
            if not check_password_hash(user.password_hash, old_password):
                flash('原密码错误', 'danger')
            elif len(new_password) < 6:
                flash('新密码至少6位', 'warning')
            elif new_password != confirm_password:
                flash('两次密码不一致', 'warning')
            else:
                user.password_hash = generate_password_hash(new_password)
                db.session.commit()
                flash('密码修改成功', 'success')
                return redirect(url_for('auth.profile'))

    return render_template('profile.html', user=user)
