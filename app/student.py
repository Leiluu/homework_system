from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify, current_app
from app import db
from app.models import User, Course, CourseClass, Assignment, Submission, Grading, Announcement, Notification, Enrollment, SystemConfig, GradeAppeal, PeerReview, PeerReviewAssignment
from app.utils import login_required, role_required, save_uploaded_file, allowed_file, notify_student
from datetime import datetime, timedelta
import os
import hashlib

bp = Blueprint('student', __name__)

@bp.route('/dashboard')
@login_required
@role_required('student')
def dashboard():
    student = User.query.get(session['user_id'])
    if not student.class_id:
        flash('你还未分配到班级，请联系管理员', 'warning')
        return render_template('student/dashboard.html', assignments=[], announcements=[])

    course_ids = db.session.query(CourseClass.course_id).filter(
        CourseClass.class_id == student.class_id
    ).all()
    course_ids = [c[0] for c in course_ids]

    # 课程筛选
    filter_course = request.args.get('course_id', type=int)
    if filter_course and filter_course in course_ids:
        query_course_ids = [filter_course]
    else:
        query_course_ids = course_ids

    # 状态筛选
    filter_status = request.args.get('status', '')

    assignments = Assignment.query.filter(
        Assignment.course_id.in_(query_course_ids),
        Assignment.status == 'published'
    ).order_by(Assignment.deadline.asc()).all()

    submitted = {
        s.assignment_id: s
        for s in Submission.query.filter(
            Submission.student_id == student.id,
            Submission.assignment_id.in_([a.id for a in assignments])
        ).all()
    }

    sub_ids = [s.id for s in submitted.values()]
    gradings = {}
    if sub_ids:
        for g in Grading.query.filter(Grading.submission_id.in_(sub_ids)).all():
            gradings[g.submission_id] = g

    now = datetime.now()
    soon = now + timedelta(hours=24)

    assignment_data = []
    for a in assignments:
        sub = submitted.get(a.id)
        status = 'pending'
        if sub:
            if sub.status == 'returned':
                status = 'returned'
            elif sub.is_late:
                status = 'late'
            elif sub.id in gradings:
                g = gradings[sub.id]
                status = 'graded' if g.status == 'published' else 'submitted'
            else:
                status = 'submitted'
        elif a.deadline < now:
            status = 'overdue'

        overdue_days = max(0, (now - a.deadline).days) if a.deadline < now else 0
        assignment_data.append({
            'id': a.id,
            'title': a.title,
            'course_name': a.course.course_name,
            'course_id': a.course_id,
            'total_score': float(a.total_score),
            'deadline': a.deadline,
            'start_time': a.start_time,
            'late_policy': a.late_policy,
            'status': status,
            'submit_time': sub.submit_time if sub else None,
            'score': float(gradings[sub.id].total_score) if sub and sub.id in gradings and gradings[sub.id].status == 'published' else None,
            'comment': gradings[sub.id].comment if sub and sub.id in gradings else None,
            'urgent': a.deadline > now and a.deadline < soon,
            'past': a.deadline < now,
            'overdue_days': overdue_days,
        })

    # 筛选状态
    if filter_status:
        assignment_data = [a for a in assignment_data if a['status'] == filter_status]

    # 课程列表（用于筛选下拉）
    courses = Course.query.filter(Course.id.in_(course_ids)).all()

    # 公告
    announcements = Announcement.query.filter(
        Announcement.course_id.in_(course_ids)
    ).order_by(Announcement.is_pinned.desc(), Announcement.created_at.desc()).limit(5).all() if course_ids else []

    # 未读通知数
    unread_count = Notification.query.filter_by(
        user_id=student.id, is_read=0
    ).count()

    # 分页
    page = request.args.get('page', 1, type=int)
    per_page = 10
    total = len(assignment_data)
    total_pages = max(1, (total + per_page - 1) // per_page)
    start = (page - 1) * per_page
    paged_assignments = assignment_data[start:start + per_page]

    # 基于全量数据（非分页）计算统计
    pending_count = sum(1 for a in assignment_data if a['status'] == 'pending')
    submitted_count = sum(1 for a in assignment_data if a['status'] in ('submitted', 'graded'))
    graded_count = sum(1 for a in assignment_data if a['status'] == 'graded')
    overdue_count = sum(1 for a in assignment_data if a['status'] == 'overdue')

    # 最近成绩用于图表
    recent_scores = []
    for a in assignment_data:
        if a['status'] == 'graded' and a['score'] is not None:
            recent_scores.append({
                'title': a['title'][:15],
                'score': float(a['score']),
                'total_score': float(a['total_score'])
            })
    recent_scores.reverse()  # 按时间升序
    recent_scores = recent_scores[:10]

    # 同伴互评待办计数
    peer_review_count = PeerReview.query.filter_by(
        reviewer_id=session['user_id'], status='assigned'
    ).filter(PeerReview.peer_review_assignment_id.in_(
        db.session.query(PeerReviewAssignment.id).filter_by(status='active')
    )).count()

    return render_template('student/dashboard.html',
        assignments=paged_assignments, announcements=announcements,
        courses=courses, filter_course=filter_course, filter_status=filter_status,
        unread_count=unread_count, peer_review_count=peer_review_count,
        page=page, total_pages=total_pages, total=total,
        pending_count=pending_count, submitted_count=submitted_count,
        graded_count=graded_count, overdue_count=overdue_count,
        recent_scores=recent_scores,
        now=datetime.now())


@bp.route('/notifications')
@login_required
@role_required('student')
def notifications():
    student_id = session['user_id']
    page = request.args.get('page', 1, type=int)
    per_page = 20
    pagination = Notification.query.filter_by(user_id=student_id)\
        .order_by(Notification.is_read.asc(), Notification.created_at.desc())\
        .paginate(page=page, per_page=per_page, error_out=False)
    return render_template('student/notifications.html',
                           notifications=pagination.items,
                           page=page, total_pages=pagination.pages)


@bp.route('/notification/<int:nid>/read', methods=['POST'])
@login_required
@role_required('student')
def mark_notification_read(nid):
    n = Notification.query.get_or_404(nid)
    if n.user_id == session['user_id']:
        n.is_read = 1
        db.session.commit()
    return {'ok': True}


@bp.route('/notifications/read-all', methods=['POST'])
@login_required
@role_required('student')
def mark_all_read():
    student_id = session['user_id']
    unread = Notification.query.filter_by(user_id=student_id, is_read=0).all()
    for n in unread:
        n.is_read = 1
    if unread:
        db.session.commit()
    return {'ok': True, 'count': len(unread)}


@bp.route('/notifications/count')
@login_required
@role_required('student')
def notification_count():
    count = Notification.query.filter_by(
        user_id=session['user_id'], is_read=0
    ).count()
    return jsonify({'count': count})


@bp.route('/submit/<int:assignment_id>', methods=['GET', 'POST'])
@login_required
@role_required('student')
def submit(assignment_id):
    student = User.query.get(session['user_id'])
    assignment = Assignment.query.get_or_404(assignment_id)

    if student.class_id:
        link = CourseClass.query.filter_by(
            course_id=assignment.course_id,
            class_id=student.class_id
        ).first()
    else:
        link = None

    if not link:
        flash('你无权访问该作业', 'danger')
        return redirect(url_for('student.dashboard'))

    if assignment.status != 'published':
        flash('该作业当前不可提交', 'warning')
        return redirect(url_for('student.dashboard'))

    existing_sub = Submission.query.filter_by(
        assignment_id=assignment.id,
        student_id=student.id
    ).first()

    existing_grading = Grading.query.filter_by(
        submission_id=existing_sub.id
    ).first() if existing_sub else None

    # 已批改且已发布，且没有被退回，才锁定
    if existing_grading and existing_grading.status == 'published' and existing_sub.status != 'returned':
        flash('作业已批改，无法修改提交', 'warning')
        return redirect(url_for('student.submit', assignment_id=assignment_id))

    if request.method == 'POST':

        text_content = request.form.get('text_content', '').strip()
        submit_note = request.form.get('submit_note', '').strip()
        file = request.files.get('file')

        if not text_content and (not file or file.filename == ''):
            flash('请填写文本内容或上传文件', 'warning')
            return redirect(url_for('student.submit', assignment_id=assignment_id))

        now = datetime.now()
        is_late = 1 if now > assignment.deadline else 0

        file_name = None
        file_path = None
        file_hash = None
        saved_file = None
        if file and file.filename and allowed_file(file.filename):
            saved_file = save_uploaded_file(file)
            file_name = file.filename
            file_path = saved_file
            # 计算文件 SHA-256 哈希（用于去重和完整性校验）
            try:
                upload_dir = current_app.config['UPLOAD_FOLDER']
                full_path = os.path.join(upload_dir, saved_file)
                sha = hashlib.sha256()
                with open(full_path, 'rb') as f:
                    for chunk in iter(lambda: f.read(8192), b''):
                        sha.update(chunk)
                file_hash = sha.hexdigest()
            except Exception:
                file_hash = None
        elif file and file.filename and not allowed_file(file.filename):
            flash('不支持的文件类型', 'warning')
            return redirect(url_for('student.submit', assignment_id=assignment_id))

        try:
            if existing_sub:
                existing_sub.text_content = text_content or existing_sub.text_content
                existing_sub.submit_note = submit_note
                existing_sub.version_no += 1
                existing_sub.submit_time = now
                existing_sub.is_late = is_late
                existing_sub.status = 'submitted'
                if file_name:
                    existing_sub.file_name = file_name
                    existing_sub.file_path = file_path
                    if file_hash:
                        existing_sub.file_hash = file_hash
                if existing_grading:
                    db.session.delete(existing_grading)
                db.session.commit()
                flash('作业已更新提交成功！', 'success')
            else:
                sub = Submission(
                    assignment_id=assignment.id,
                    student_id=student.id,
                    version_no=1,
                    submit_type='file' if file_name else 'text',
                    text_content=text_content or None,
                    file_name=file_name,
                    file_path=file_path,
                    file_hash=file_hash,
                    submit_note=submit_note,
                    submit_time=now,
                    is_late=is_late,
                    status='submitted'
                )
                db.session.add(sub)
                db.session.commit()
                flash('作业提交成功！', 'success')
        except Exception:
            db.session.rollback()
            if saved_file:
                try:
                    upload_dir = current_app.config['UPLOAD_FOLDER']
                    os.remove(os.path.join(upload_dir, saved_file))
                except Exception:
                    pass
            flash('提交失败，请重试', 'danger')
            return redirect(url_for('student.submit', assignment_id=assignment_id))

        if is_late:
            flash('注意：本次提交已超过截止时间，标记为迟交', 'warning')

        return redirect(url_for('student.submit', assignment_id=assignment_id))

    return render_template('student/submit.html',
        assignment=assignment,
        existing_sub=existing_sub,
        existing_grading=existing_grading,
        now=datetime.now())


@bp.route('/auto-save/<int:assignment_id>', methods=['POST'])
@login_required
@role_required('student')
def auto_save(assignment_id):
    """服务端自动保存草稿"""
    data = request.get_json()
    if not data:
        return jsonify({'ok': False, 'error': '无效数据'}), 400

    text_content = (data.get('text') or '').strip()
    submit_note = (data.get('note') or '').strip()
    student_id = session['user_id']

    if not text_content and not submit_note:
        return jsonify({'ok': True, 'saved': False})

    sub = Submission.query.filter_by(
        assignment_id=assignment_id, student_id=student_id
    ).first()

    now = datetime.now()
    if sub:
        # 已有提交记录：仅更新文本内容（不改变状态/版本号）
        sub.text_content = text_content or sub.text_content
        sub.submit_note = submit_note or sub.submit_note
        sub.updated_at = now
    else:
        # 创建草稿提交记录
        sub = Submission(
            assignment_id=assignment_id,
            student_id=student_id,
            version_no=0,  # v0 表示草稿
            submit_type='text',
            text_content=text_content or None,
            submit_note=submit_note or None,
            submit_time=now,
            is_late=0,
            status='draft'
        )
        db.session.add(sub)
    db.session.commit()

    return jsonify({'ok': True, 'saved': True, 'time': now.strftime('%H:%M:%S')})


@bp.route('/my-grades')
@login_required
@role_required('student')
def my_grades():
    student = User.query.get(session['user_id'])

    grades_sql = db.text("""
        SELECT a.title AS assignment_title,
               c.course_name,
               a.total_score AS full_score,
               a.deadline,
               s.submit_time,
               s.is_late,
               s.version_no,
               s.status AS submission_status,
               g.total_score AS score,
               g.comment,
               g.status AS grading_status,
               g.graded_at
        FROM assignment a
        JOIN course c ON a.course_id = c.id
        JOIN course_class cc ON cc.course_id = c.id
        LEFT JOIN submission s ON s.assignment_id = a.id AND s.student_id = :sid
        LEFT JOIN grading g ON g.submission_id = s.id
        WHERE cc.class_id = :class_id AND a.status = 'published'
        ORDER BY a.deadline DESC
    """)
    grades = db.session.execute(grades_sql, {
        'sid': student.id,
        'class_id': student.class_id
    }).fetchall() if student.class_id else []

    graded = [g for g in grades if g.score is not None]
    total_assignments = len(grades)
    submitted_count = len([g for g in grades if g.submit_time is not None])
    graded_count = len(graded)
    avg_score = round(sum(float(g.score) for g in graded) / len(graded), 1) if graded else None

    # 分页
    page = request.args.get('page', 1, type=int)
    per_page = 10
    total_pages = max(1, (len(grades) + per_page - 1) // per_page)
    start = (page - 1) * per_page
    paged_grades = grades[start:start + per_page]

    # 班级排名
    rank = None
    total_classmates = 0
    if student.class_id and avg_score:
        rank_sql = db.text("""
            SELECT COUNT(*) + 1 FROM (
                SELECT u.id, ROUND(AVG(g.total_score), 1) AS avg_s
                FROM user u
                JOIN course_class cc ON cc.class_id = u.class_id
                JOIN course c ON c.id = cc.course_id
                JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
                LEFT JOIN submission s ON s.assignment_id = a.id AND s.student_id = u.id
                LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
                WHERE u.class_id = :cid AND u.role = 'student' AND u.status = 1
                GROUP BY u.id
                HAVING avg_s > :my_avg
            ) ranked
        """)
        result = db.session.execute(rank_sql, {'cid': student.class_id, 'my_avg': avg_score}).fetchone()
        if result:
            rank = result[0]
        total_classmates = User.query.filter_by(class_id=student.class_id, role='student', status=1).count()

    # 成绩趋势数据（用于图表）
    trend_data = []
    for g in grades:
        if g.score is not None and g.graded_at:
            trend_data.append({
                'title': g.assignment_title,
                'course': g.course_name,
                'deadline': g.deadline.isoformat() if g.deadline else None,
                'score': float(g.score),
                'full_score': float(g.full_score),
            })
    # 按时序排列
    trend_data.sort(key=lambda x: x.get('deadline') or '')

    return render_template('student/my_grades.html',
        grades=paged_grades,
        total_assignments=total_assignments,
        submitted_count=submitted_count,
        graded_count=graded_count,
        avg_score=avg_score,
        rank=rank,
        total_classmates=total_classmates,
        trend_data=trend_data,
        page=page, total_pages=total_pages, total=len(grades))


@bp.route('/calendar')
@login_required
@role_required('student')
def calendar():
    student = User.query.get(session['user_id'])
    if not student.class_id:
        return render_template('student/calendar.html', events=[])

    course_ids = [c[0] for c in db.session.query(CourseClass.course_id).filter_by(
        class_id=student.class_id
    ).all()]
    assignments = Assignment.query.filter(
        Assignment.course_id.in_(course_ids),
        Assignment.status == 'published'
    ).order_by(Assignment.deadline.asc()).all()

    submitted_ids = set(
        s[0] for s in db.session.query(Submission.assignment_id).filter_by(student_id=student.id).all()
    )
    events = [{
        'id': a.id, 'title': a.title, 'course': a.course.course_name,
        'deadline': a.deadline.isoformat(), 'total_score': float(a.total_score),
        'submitted': a.id in submitted_ids
    } for a in assignments]
    return render_template('student/calendar.html', events=events)


# 选课相关

@bp.route('/courses')
@login_required
@role_required('student')
def browse_courses():
    """浏览可选课程"""
    student_id = session['user_id']

    # 检查是否允许自主选课
    allow_self = SystemConfig.query.filter_by(config_key='allow_self_enrollment').first()
    if allow_self and allow_self.config_value != '1':
        flash('当前不允许自主选课', 'warning')
        return redirect(url_for('student.dashboard'))

    courses = Course.query.filter_by(status=1).order_by(Course.course_name).all()

    # 已有班级关联的课程ID
    existing_course_ids = set()
    if session.get('class_id'):
        links = CourseClass.query.filter_by(class_id=session['class_id']).all()
        existing_course_ids = {l.course_id for l in links}

    # 选课申请记录
    enrollments = Enrollment.query.filter_by(student_id=student_id).all()
    enrollment_map = {e.course_id: e for e in enrollments}

    return render_template('student/courses.html', courses=courses,
                           existing_course_ids=existing_course_ids,
                           enrollment_map=enrollment_map)


@bp.route('/enroll/<int:course_id>', methods=['POST'])
@login_required
@role_required('student')
def enroll_course(course_id):
    course = Course.query.get_or_404(course_id)
    student_id = session['user_id']

    # 检查是否已有班级关联
    if session.get('class_id'):
        link = CourseClass.query.filter_by(course_id=course_id, class_id=session['class_id']).first()
        if link:
            flash('你已在课程班级中', 'info')
            return redirect(url_for('student.browse_courses'))

    # 检查是否已有申请
    existing = Enrollment.query.filter_by(student_id=student_id, course_id=course_id).first()
    if existing:
        flash('已申请过该课程' if existing.status == 'pending' else
              ('已通过该课程' if existing.status == 'approved' else '该课程申请已被拒绝'), 'info')
        return redirect(url_for('student.browse_courses'))

    enrollment = Enrollment(student_id=student_id, course_id=course_id, status='pending')
    db.session.add(enrollment)
    db.session.commit()

    flash(f'已申请加入课程「{course.course_name}」，请等待教师审批', 'success')
    return redirect(url_for('student.browse_courses'))


# 成绩申诉

@bp.route('/appeals')
@login_required
@role_required('student')
def my_appeals():
    appeals = GradeAppeal.query.filter_by(student_id=session['user_id'])\
        .order_by(GradeAppeal.created_at.desc()).all()
    return render_template('student/appeals.html', appeals=appeals)


@bp.route('/appeal/<int:submission_id>', methods=['POST'])
@login_required
@role_required('student')
def submit_appeal(submission_id):
    sub = Submission.query.get_or_404(submission_id)
    if sub.student_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('student.dashboard'))

    grading = Grading.query.filter_by(submission_id=sub.id, status='published').first()
    if not grading:
        flash('该提交尚未批改或未发布成绩', 'warning')
        return redirect(url_for('student.submit', assignment_id=sub.assignment_id))

    existing = GradeAppeal.query.filter_by(submission_id=sub.id).first()
    if existing:
        flash('已提交过申诉', 'warning')
        return redirect(url_for('student.appeals'))

    reason = request.form.get('reason', '').strip()
    if not reason:
        flash('请填写申诉理由', 'danger')
        return redirect(url_for('student.submit', assignment_id=sub.assignment_id))

    appeal = GradeAppeal(
        submission_id=sub.id,
        student_id=session['user_id'],
        grader_id=grading.grader_id,
        reason=reason,
        status='pending'
    )
    db.session.add(appeal)

    # 通知教师
    notify_student(grading.grader_id,
        f'成绩申诉：{sub.student.real_name}',
        f'学生对作业「{sub.assignment.title}」的成绩提出申诉',
        link=f'/teacher/grade/{sub.assignment_id}')

    db.session.commit()
    flash('申诉已提交，请等待教师处理', 'success')
    return redirect(url_for('student.appeals'))


# 同伴互评

@bp.route('/peer-reviews')
@login_required
@role_required('student')
def peer_reviews():
    student_id = session['user_id']
    reviews = PeerReview.query.filter_by(reviewer_id=student_id)\
        .order_by(PeerReview.status.asc(), PeerReview.submitted_at.desc()).all()
    return render_template('student/peer_reviews.html', reviews=reviews)


@bp.route('/peer-review/<int:review_id>', methods=['GET', 'POST'])
@login_required
@role_required('student')
def do_peer_review(review_id):
    review = PeerReview.query.get_or_404(review_id)
    if review.reviewer_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('student.peer_reviews'))

    if review.pra.status == 'closed':
        flash('该互评已结束', 'warning')
        return redirect(url_for('student.peer_reviews'))

    if request.method == 'POST':
        score = request.form.get('score', type=float)
        comment = request.form.get('comment', '').strip()
        if score is None:
            flash('请输入评分', 'danger')
            return redirect(url_for('student.do_peer_review', review_id=review_id))

        review.score = score
        review.comment = comment
        review.submitted_at = datetime.now()
        review.status = 'submitted'
        db.session.commit()
        flash('互评已提交', 'success')
        return redirect(url_for('student.peer_reviews'))

    submission = review.submission
    return render_template('student/peer_review.html', review=review,
                           submission=submission, pra=review.pra)
