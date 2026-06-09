from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from app import db
from app.models import User, ClassInfo, Course, CourseClass, Assignment, Submission, Grading, Announcement, Notification, CourseStats, Discussion, CommentTemplate, AssignmentTemplate, Semester, Enrollment, GradeAppeal, PeerReviewAssignment, PeerReview
from app.utils import login_required, role_required, notify_student, notify_course_students
import logging

logger = logging.getLogger(__name__)
from datetime import datetime, timedelta
from sqlalchemy import func
from werkzeug.utils import secure_filename
import os

bp = Blueprint('teacher', __name__)

def _my_course_ids(teacher_id):
    return [c[0] for c in db.session.query(Course.id).filter_by(
        teacher_id=teacher_id, status=1
    ).all()]


def _call_calc_final_score(submission_id):
    """调用存储过程 calc_final_score 计算最终成绩（含迟交扣分）"""
    conn = None
    cursor = None
    try:
        conn = db.engine.raw_connection()
        cursor = conn.cursor()
        cursor.callproc('calc_final_score', [submission_id, 0, 0, ''])
        result = cursor.fetchone()
        if result:
            return {'final_score': float(result[0]) if result[0] else 0,
                    'penalty': float(result[1]) if result[1] else 0,
                    'message': result[2] or ''}
    except Exception:
        logger.warning(f"calc_final_score failed for submission {submission_id}", exc_info=True)
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
    return None


def _refresh_course_stats():
    """刷新 course_stats 表（课程统计汇总）"""
    courses = Course.query.filter_by(status=1).all()
    for c in courses:
        total_assignments = Assignment.query.filter_by(course_id=c.id, status='published').count()
        subs = Submission.query.join(Assignment).filter(Assignment.course_id == c.id).all()
        total_submissions = len(subs)
        sub_ids = [s.id for s in subs]
        graded = Grading.query.filter(
            Grading.submission_id.in_(sub_ids),
            Grading.status == 'published'
        ).all() if sub_ids else []
        graded_count = len(graded)
        avg_score = round(sum(float(g.total_score) for g in graded) / len(graded), 2) if graded else None
        max_score = round(max(float(g.total_score) for g in graded), 2) if graded else None
        min_score = round(min(float(g.total_score) for g in graded), 2) if graded else None
        late_count = sum(1 for s in subs if s.is_late)
        submission_rate = round(total_submissions / (total_assignments or 1) * 100, 2) if total_assignments else 0
        late_rate = round(late_count / (total_submissions or 1) * 100, 2) if total_submissions else 0

        stats = CourseStats.query.filter_by(course_id=c.id).first()
        if stats:
            stats.total_assignments = total_assignments
            stats.total_submissions = total_submissions
            stats.graded_count = graded_count
            stats.avg_score = avg_score
            stats.max_score = max_score
            stats.min_score = min_score
            stats.submission_rate = submission_rate
            stats.late_rate = late_rate
        else:
            db.session.add(CourseStats(
                course_id=c.id,
                total_assignments=total_assignments,
                total_submissions=total_submissions,
                graded_count=graded_count,
                avg_score=avg_score,
                max_score=max_score,
                min_score=min_score,
                submission_rate=submission_rate,
                late_rate=late_rate
            ))
    db.session.commit()


@bp.route('/dashboard')
@login_required
@role_required('teacher')
def dashboard():
    teacher_id = session['user_id']
    now = datetime.now()
    week_end = now + timedelta(days=7)

    course_count = Course.query.filter_by(teacher_id=teacher_id, status=1).count()
    my_course_ids = _my_course_ids(teacher_id)

    my_assignments = Assignment.query.filter(
        Assignment.course_id.in_(my_course_ids),
        Assignment.status.in_(['published', 'draft'])
    ).all()
    my_assignment_ids = [a.id for a in my_assignments]
    published_assignments = [a for a in my_assignments if a.status == 'published']

    pending_grade_count = 0
    if my_assignment_ids:
        graded_sub_ids = [g[0] for g in db.session.query(Grading.submission_id).filter(
            Grading.submission_id.in_(
                db.session.query(Submission.id).filter(
                    Submission.assignment_id.in_(my_assignment_ids)
                )
            )
        ).all()]
        pending_grade_count = Submission.query.filter(
            Submission.assignment_id.in_(my_assignment_ids),
            ~Submission.id.in_(graded_sub_ids) if graded_sub_ids else True
        ).count()

    upcoming_count = Assignment.query.filter(
        Assignment.course_id.in_(my_course_ids),
        Assignment.status == 'published',
        Assignment.deadline >= now,
        Assignment.deadline <= week_end
    ).count()

    # 批量加载：一次查询所有已发布作业的提交和批改
    pub_assignment_ids = [a.id for a in published_assignments]
    all_subs = Submission.query.filter(
        Submission.assignment_id.in_(pub_assignment_ids)
    ).all() if pub_assignment_ids else []

    # 按作业分组
    subs_by_assignment = {}
    for s in all_subs:
        subs_by_assignment.setdefault(s.assignment_id, []).append(s)

    # 批量加载批改
    all_sub_ids = [s.id for s in all_subs]
    all_gradings = Grading.query.filter(
        Grading.submission_id.in_(all_sub_ids)
    ).all() if all_sub_ids else []
    graded_sub_ids = {g.submission_id for g in all_gradings}

    assignment_stats = []
    for a in published_assignments:
        subs = subs_by_assignment.get(a.id, [])
        total_subs = len(subs)
        graded_subs = sum(1 for s in subs if s.id in graded_sub_ids)
        assignment_stats.append({
            'id': a.id,
            'title': a.title,
            'course_name': a.course.course_name,
            'deadline': a.deadline,
            'total_score': float(a.total_score),
            'submit_count': total_subs,
            'graded_count': graded_subs,
            'pending_count': total_subs - graded_subs,
            'past': a.deadline < now,
        })

    recent_subs = Submission.query.filter(
        Submission.assignment_id.in_(my_assignment_ids)
    ).order_by(Submission.submit_time.desc()).limit(10).all()

    # 批量加载最近提交的批改
    recent_sub_ids = [s.id for s in recent_subs]
    recent_gradings = {}
    if recent_sub_ids:
        for g in Grading.query.filter(Grading.submission_id.in_(recent_sub_ids)).all():
            recent_gradings[g.submission_id] = g

    recent_data = []
    for s in recent_subs:
        recent_data.append({
            'id': s.id,
            'student_name': s.student.real_name,
            'assignment_title': s.assignment.title,
            'course_name': s.assignment.course.course_name,
            'submit_time': s.submit_time,
            'is_late': s.is_late,
            'graded': s.id in recent_gradings,
        })

    # 近7日提交量
    last_7_days = []
    for i in range(6, -1, -1):
        day = now - timedelta(days=i)
        day_start = day.replace(hour=0, minute=0, second=0)
        day_end = day.replace(hour=23, minute=59, second=59)
        cnt = Submission.query.filter(
            Submission.assignment_id.in_(my_assignment_ids),
            Submission.submit_time >= day_start,
            Submission.submit_time <= day_end
        ).count() if my_assignment_ids else 0
        last_7_days.append({'label': day.strftime('%m/%d'), 'count': cnt})

    # 提交状态分布
    total_subs_for_status = sum(len(v) for v in subs_by_assignment.values())
    graded_total = sum(1 for s in all_subs if s.id in graded_sub_ids)
    late_total = sum(1 for s in all_subs if s.is_late)
    status_distribution = {
        'graded': graded_total,
        'pending': total_subs_for_status - graded_total,
        'late': late_total
    }

    return render_template('teacher/dashboard.html',
        course_count=course_count,
        pending_grade_count=pending_grade_count,
        upcoming_count=upcoming_count,
        assignment_stats=assignment_stats,
        recent_subs=recent_data,
        last_7_days=last_7_days,
        status_distribution=status_distribution,
        now=datetime.now())


@bp.route('/publish', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def publish():
    teacher_id = session['user_id']
    courses = Course.query.filter_by(teacher_id=teacher_id, status=1).all()

    if request.method == 'POST':
        course_id = request.form.get('course_id', type=int)
        title = request.form.get('title', '').strip()
        requirement = request.form.get('requirement', '').strip()
        total_score = request.form.get('total_score', type=float, default=100.0)
        weight = request.form.get('weight', type=float, default=0)
        start_time_str = request.form.get('start_time', '')
        deadline_str = request.form.get('deadline', '')
        late_policy = request.form.get('late_policy', 'allow')
        late_penalty = request.form.get('late_penalty', type=float, default=0)
        action = request.form.get('action', 'publish')  # publish / draft

        errors = []
        if not title:
            errors.append('请输入作业标题')
        if not course_id:
            errors.append('请选择课程')
        if not deadline_str:
            errors.append('请设置截止时间')
        if total_score <= 0:
            errors.append('总分必须大于0')

        start_time = datetime.now()
        deadline = datetime.now()
        try:
            if start_time_str:
                start_time = datetime.strptime(start_time_str, '%Y-%m-%dT%H:%M')
            if deadline_str:
                deadline = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            errors.append('日期格式错误')

        if action == 'publish' and deadline <= datetime.now():
            errors.append('截止时间必须在当前时间之后')

        # 草稿可以有过去的截止时间（编辑后再发布）
        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('teacher/publish.html', courses=courses)

        assignment = Assignment(
            course_id=course_id,
            publisher_id=teacher_id,
            title=title,
            requirement=requirement,
            total_score=total_score,
            start_time=start_time,
            deadline=deadline,
            late_policy=late_policy,
            late_penalty=late_penalty if late_policy == 'penalty' else None,
            weight=weight if weight > 0 else 0,
            status=action
        )
        db.session.add(assignment)
        db.session.commit()

        if action == 'publish':
            cnt = notify_course_students(course_id,
                f'新作业：{title}',
                f'课程「{assignment.course.course_name}」发布了新作业，截止时间：{deadline.strftime("%m月%d日 %H:%M")}',
                link=url_for('student.submit', assignment_id=assignment.id))
            flash(f'作业「{title}」发布成功！已通知{cnt}位学生', 'success')
        else:
            flash(f'作业「{title}」已保存为草稿', 'info')
        return redirect(url_for('teacher.dashboard'))

    return render_template('teacher/publish.html', courses=courses)


@bp.route('/publish/<int:assignment_id>', methods=['POST'])
@login_required
@role_required('teacher')
def publish_draft(assignment_id):
    """将草稿作业发布"""
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.dashboard'))
    if assignment.status != 'draft':
        flash('该作业不是草稿状态', 'warning')
        return redirect(url_for('teacher.dashboard'))

    assignment.status = 'published'
    assignment.updated_at = datetime.now()

    cnt = notify_course_students(assignment.course_id,
        f'新作业：{assignment.title}',
        f'课程「{assignment.course.course_name}」发布了新作业，截止时间：{assignment.deadline.strftime("%m月%d日 %H:%M")}',
        link=url_for('student.submit', assignment_id=assignment.id))
    db.session.commit()

    flash(f'草稿已发布！已通知{cnt}位学生', 'success')
    return redirect(url_for('teacher.dashboard'))


@bp.route('/grade/<int:assignment_id>', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def grade(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)

    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    if request.method == 'POST':
        action = request.form.get('action', 'save')

        # 批量操作：一键全部草稿或全部发布
        if action in ('save_all', 'publish_all'):
            submission_ids = request.form.getlist('submission_ids')
            for sid_str in submission_ids:
                sid = int(sid_str)
                sub = Submission.query.get(sid)
                if not sub or sub.assignment_id != assignment_id:
                    continue
                score_key = f'score_{sid}'
                comment_key = f'comment_{sid}'
                score_str = request.form.get(score_key)
                if not score_str or score_str.strip() == '':
                    continue
                try:
                    score = float(score_str)
                except (ValueError, TypeError):
                    continue
                comment = request.form.get(comment_key, '').strip()

                grading = Grading.query.filter_by(submission_id=sub.id).first()
                if grading:
                    grading.total_score = score
                    grading.comment = comment
                    if action == 'publish_all':
                        grading.status = 'published'
                        grading.graded_at = datetime.now()
                        notify_student(sub.student_id,
                            f'作业「{assignment.title}」已批改',
                            f'得分：{score}/{float(assignment.total_score)}。{comment}',
                            link=url_for('student.submit', assignment_id=assignment.id))
                    grading.updated_at = datetime.now()
                else:
                    grading = Grading(
                        submission_id=sub.id,
                        grader_id=session['user_id'],
                        total_score=score,
                        comment=comment,
                        status='published' if action == 'publish_all' else 'draft',
                        graded_at=datetime.now() if action == 'publish_all' else None
                    )
                    db.session.add(grading)
                    if action == 'publish_all':
                        notify_student(sub.student_id,
                            f'作业「{assignment.title}」已批改',
                            f'得分：{score}/{float(assignment.total_score)}。{comment}',
                            link=url_for('student.submit', assignment_id=assignment.id))
            db.session.commit()
            if action == 'publish_all':
                for sid_str in submission_ids:
                    sid = int(sid_str)
                    sub = Submission.query.get(sid)
                    if sub:
                        _call_calc_final_score(sid)
                _refresh_course_stats()
            flash('批量保存成功' if action == 'save_all' else '全部发布成功', 'success')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))

        # 批量统一设分
        if action == 'batch_score':
            batch_score_val = request.form.get('batch_score', type=float)
            if batch_score_val is None or batch_score_val < 0:
                flash('请输入有效的分数', 'danger')
                return redirect(url_for('teacher.grade', assignment_id=assignment_id))
            submission_ids = request.form.getlist('submission_ids')
            for sid_str in submission_ids:
                sid = int(sid_str)
                sub = Submission.query.get(sid)
                if not sub or sub.assignment_id != assignment_id:
                    continue
                grading = Grading.query.filter_by(submission_id=sid).first()
                if grading:
                    grading.total_score = batch_score_val
                    grading.updated_at = datetime.now()
                else:
                    grading = Grading(submission_id=sid, grader_id=session['user_id'],
                                      total_score=batch_score_val, status='draft')
                    db.session.add(grading)
            db.session.commit()
            flash(f'已为{len(submission_ids)}份提交统一设为{batch_score_val}分', 'success')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))

        # 批量追加评语
        if action == 'batch_comment':
            batch_comment_text = request.form.get('batch_comment', '').strip()
            if not batch_comment_text:
                flash('请输入评语内容', 'danger')
                return redirect(url_for('teacher.grade', assignment_id=assignment_id))
            submission_ids = request.form.getlist('submission_ids')
            for sid_str in submission_ids:
                sid = int(sid_str)
                sub = Submission.query.get(sid)
                if not sub or sub.assignment_id != assignment_id:
                    continue
                grading = Grading.query.filter_by(submission_id=sid).first()
                if grading:
                    old = grading.comment or ''
                    grading.comment = (old + '\n' + batch_comment_text).strip()
                    grading.updated_at = datetime.now()
                else:
                    grading = Grading(submission_id=sid, grader_id=session['user_id'],
                                      comment=batch_comment_text, status='draft')
                    db.session.add(grading)
            db.session.commit()
            flash(f'已为{len(submission_ids)}份提交追加评语', 'success')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))

        # 批量退回未批改
        if action == 'batch_return':
            submission_ids = request.form.getlist('submission_ids')
            count = 0
            for sid_str in submission_ids:
                sid = int(sid_str)
                sub = Submission.query.get(sid)
                if not sub or sub.assignment_id != assignment_id:
                    continue
                grading = Grading.query.filter_by(submission_id=sid).first()
                if not grading or grading.status != 'published':
                    sub.status = 'returned'
                    if grading:
                        db.session.delete(grading)
                    notify_student(sub.student_id,
                        f'作业「{assignment.title}」已退回',
                        '请查看作业要求并重新提交',
                        link=url_for('student.submit', assignment_id=assignment.id))
                    count += 1
            db.session.commit()
            flash(f'已退回{count}份未批改提交', 'info')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))

        # 退回作业
        if action == 'return':
            submission_id = request.form.get('submission_id', type=int)
            sub = Submission.query.get_or_404(submission_id)
            if sub.assignment_id != assignment_id:
                flash('提交记录不匹配', 'danger')
                return redirect(url_for('teacher.grade', assignment_id=assignment_id))
            sub.status = 'returned'
            # 删除已有评分（如果存在）
            grading = Grading.query.filter_by(submission_id=sub.id).first()
            if grading:
                db.session.delete(grading)
            db.session.commit()
            notify_student(sub.student_id,
                f'作业「{assignment.title}」已被退回',
                '请根据老师意见修改后重新提交',
                link=url_for('student.submit', assignment_id=assignment.id))
            flash('作业已退回，学生可重新提交', 'info')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))

        # 单条操作
        submission_id = request.form.get('submission_id', type=int)
        try:
            score = float(request.form.get('score', ''))
        except (ValueError, TypeError):
            flash('请输入有效的分数', 'danger')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))
        comment = request.form.get('comment', '').strip()

        sub = Submission.query.get_or_404(submission_id)
        if sub.assignment_id != assignment_id:
            flash('提交记录不匹配', 'danger')
            return redirect(url_for('teacher.grade', assignment_id=assignment_id))

        grading = Grading.query.filter_by(submission_id=sub.id).first()
        if grading:
            grading.total_score = score
            grading.comment = comment
            if action == 'publish':
                grading.status = 'published'
                grading.graded_at = datetime.now()
                notify_student(sub.student_id,
                    f'作业「{assignment.title}」已批改',
                    f'得分：{score}/{float(assignment.total_score)}。{comment}',
                    link=url_for('student.submit', assignment_id=assignment.id))
            grading.updated_at = datetime.now()
        else:
            grading = Grading(
                submission_id=sub.id,
                grader_id=session['user_id'],
                total_score=score,
                comment=comment,
                status='published' if action == 'publish' else 'draft',
                graded_at=datetime.now() if action == 'publish' else None
            )
            db.session.add(grading)
            if action == 'publish':
                notify_student(sub.student_id,
                    f'作业「{assignment.title}」已批改',
                    f'得分：{score}/{float(assignment.total_score)}。{comment}',
                    link=url_for('student.submit', assignment_id=assignment.id))
        db.session.commit()

        if action == 'publish':
            sp_result = _call_calc_final_score(sub.id)
            _refresh_course_stats()
            if sp_result and sp_result['penalty'] > 0:
                flash(f'评分已发布（迟交扣分 {sp_result["penalty"]} 分，最终 {sp_result["final_score"]} 分），已通知学生', 'success')
            else:
                flash('评分已发布，已通知学生', 'success')
        else:
            flash('评分已保存（草稿）', 'info')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    # GET — 批量加载批改信息（分页）
    page = request.args.get('page', 1, type=int)
    per_page = 10

    submissions_query = Submission.query.filter_by(
        assignment_id=assignment_id
    ).order_by(Submission.submit_time.asc())
    total_submissions = submissions_query.count()
    total_pages = max(1, (total_submissions + per_page - 1) // per_page)
    submissions = submissions_query.offset((page - 1) * per_page).limit(per_page).all()

    sub_ids = [s.id for s in submissions]
    grading_map = {}
    if sub_ids:
        for g in Grading.query.filter(Grading.submission_id.in_(sub_ids)).all():
            grading_map[g.submission_id] = g

    sub_data = []
    for s in submissions:
        g = grading_map.get(s.id)
        overdue_days = 0
        if s.is_late and s.submit_time:
            overdue_days = max(0, (s.submit_time - assignment.deadline).days)
        sub_data.append({
            'id': s.id,
            'student_id': s.student_id,
            'student_name': s.student.real_name,
            'student_username': s.student.username,
            'version_no': s.version_no,
            'submit_type': s.submit_type,
            'text_content': s.text_content,
            'file_name': s.file_name,
            'file_path': s.file_path,
            'submit_note': s.submit_note,
            'submit_time': s.submit_time,
            'is_late': s.is_late,
            'submission_status': s.status,
            'score': float(g.total_score) if g else None,
            'comment': g.comment if g else '',
            'grading_status': g.status if g else None,
            'graded_at': g.graded_at if g else None,
            'overdue_days': overdue_days,
        })

    class_ids = [c[0] for c in db.session.query(CourseClass.class_id).filter_by(
        course_id=assignment.course_id
    ).all()]
    total_students = User.query.filter(
        User.role == 'student',
        User.class_id.in_(class_ids),
        User.status == 1
    ).count() if class_ids else 0

    # 预计算模板内统计
    graded_count = sum(1 for s in sub_data if s['grading_status'] == 'published')
    pending_count = sum(1 for s in sub_data if s['score'] is None)
    late_count = sum(1 for s in sub_data if s['is_late'])

    return render_template('teacher/grade.html',
        assignment=assignment,
        submissions=sub_data,
        submitted_count=total_submissions,
        unsubmitted_count=max(0, total_students - total_submissions),
        graded_count=graded_count,
        pending_count=pending_count,
        late_count=late_count,
        deadline_past=assignment.deadline < datetime.now(),
        page=page, total_pages=total_pages, total=total_submissions)


@bp.route('/stats')
@login_required
@role_required('teacher')
def stats():
    teacher_id = session['user_id']

    course_sql = db.text("""
        SELECT c.id, c.course_name, c.course_code,
               COUNT(DISTINCT a.id) AS assignment_count,
               COUNT(DISTINCT s.id) AS submission_count,
               COUNT(DISTINCT g.id) AS graded_count,
               ROUND(AVG(g.total_score), 1) AS avg_score,
               ROUND(MAX(g.total_score), 1) AS max_score,
               ROUND(MIN(g.total_score), 1) AS min_score
        FROM course c
        LEFT JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
        LEFT JOIN submission s ON s.assignment_id = a.id
        LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
        WHERE c.teacher_id = :tid AND c.status = 1
        GROUP BY c.id, c.course_name, c.course_code
        ORDER BY c.course_name
    """)
    course_stats = db.session.execute(course_sql, {'tid': teacher_id}).fetchall()

    assignment_sql = db.text("""
        SELECT a.id, a.title, a.total_score, a.deadline,
               c.course_name,
               COUNT(s.id) AS submit_count,
               COUNT(g.id) AS grade_count,
               ROUND(AVG(g.total_score), 1) AS avg_score,
               ROUND(MAX(g.total_score), 1) AS max_score,
               ROUND(MIN(g.total_score), 1) AS min_score,
               SUM(s.is_late) AS late_count
        FROM assignment a
        JOIN course c ON a.course_id = c.id
        LEFT JOIN submission s ON s.assignment_id = a.id
        LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
        WHERE c.teacher_id = :tid AND a.status = 'published'
        GROUP BY a.id, a.title, a.total_score, a.deadline, c.course_name
        ORDER BY a.deadline DESC
    """)
    assignment_stats = db.session.execute(assignment_sql, {'tid': teacher_id}).fetchall()

    student_sql = db.text("""
        SELECT u.id, u.real_name, u.username,
               cls.class_name,
               COUNT(DISTINCT a.id) AS total_assignments,
               COUNT(DISTINCT s.id) AS submitted_count,
               COUNT(DISTINCT g.id) AS graded_count,
               ROUND(AVG(g.total_score), 1) AS avg_score,
               ROUND(SUM(g.total_score), 1) AS total_score_sum
        FROM user u
        JOIN class_info cls ON u.class_id = cls.id
        JOIN course_class cc ON cc.class_id = cls.id
        JOIN course c ON c.id = cc.course_id
        LEFT JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
        LEFT JOIN submission s ON s.assignment_id = a.id AND s.student_id = u.id
        LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
        WHERE c.teacher_id = :tid AND u.role = 'student' AND u.status = 1
        GROUP BY u.id, u.real_name, u.username, cls.class_name
        ORDER BY avg_score IS NULL, avg_score DESC
    """)
    student_stats = db.session.execute(student_sql, {'tid': teacher_id}).fetchall()

    return render_template('teacher/stats.html',
        course_stats=course_stats,
        assignment_stats=assignment_stats,
        student_stats=student_stats)


@bp.route('/stats/export')
@login_required
@role_required('teacher')
def export_stats():
    import io
    from openpyxl import Workbook
    from flask import send_file

    teacher_id = session['user_id']
    wb = Workbook()

    # Sheet 1: 课程统计
    ws1 = wb.active
    ws1.title = '课程统计'
    ws1.append(['课程名称', '课程代码', '作业数', '提交数', '已批改数', '平均分', '最高分', '最低分'])
    course_sql = db.text("""
        SELECT c.course_name, c.course_code,
               COUNT(DISTINCT a.id), COUNT(DISTINCT s.id), COUNT(DISTINCT g.id),
               ROUND(AVG(g.total_score), 1), ROUND(MAX(g.total_score), 1), ROUND(MIN(g.total_score), 1)
        FROM course c
        LEFT JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
        LEFT JOIN submission s ON s.assignment_id = a.id
        LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
        WHERE c.teacher_id = :tid AND c.status = 1
        GROUP BY c.id
    """)
    for row in db.session.execute(course_sql, {'tid': teacher_id}).fetchall():
        ws1.append(list(row))

    # Sheet 2: 学生统计
    ws2 = wb.create_sheet('学生统计')
    ws2.append(['姓名', '学号', '班级', '总作业数', '提交数', '已批改数', '平均分', '总分'])
    student_sql = db.text("""
        SELECT u.real_name, u.username, cls.class_name,
               COUNT(DISTINCT a.id), COUNT(DISTINCT s.id), COUNT(DISTINCT g.id),
               ROUND(AVG(g.total_score), 1), ROUND(SUM(g.total_score), 1)
        FROM user u
        JOIN class_info cls ON u.class_id = cls.id
        JOIN course_class cc ON cc.class_id = cls.id
        JOIN course c ON c.id = cc.course_id
        LEFT JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
        LEFT JOIN submission s ON s.assignment_id = a.id AND s.student_id = u.id
        LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
        WHERE c.teacher_id = :tid AND u.role = 'student' AND u.status = 1
        GROUP BY u.id
    """)
    for row in db.session.execute(student_sql, {'tid': teacher_id}).fetchall():
        ws2.append(list(row))

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=f'成绩统计_{datetime.now().strftime("%Y%m%d")}.xlsx')


@bp.route('/announcements', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def announcements():
    teacher_id = session['user_id']
    courses = Course.query.filter_by(teacher_id=teacher_id, status=1).all()
    course_ids = [c.id for c in courses]

    if request.method == 'POST':
        course_id = request.form.get('course_id', type=int)
        title = request.form.get('title', '').strip()
        content = request.form.get('content', '').strip()
        is_pinned = request.form.get('is_pinned', type=int, default=0)

        if not title or not course_id:
            flash('标题和课程为必填项', 'danger')
            return redirect(url_for('teacher.announcements'))

        ann = Announcement(
            course_id=course_id,
            publisher_id=teacher_id,
            title=title,
            content=content,
            is_pinned=is_pinned
        )
        db.session.add(ann)

        cnt = notify_course_students(course_id,
            f'公告：{title}', content or '(无内容)',
            link=url_for('student.dashboard'))

        db.session.commit()
        flash(f'公告发布成功，已通知{cnt}位学生', 'success')
        return redirect(url_for('teacher.announcements'))

    announcements = Announcement.query.filter(
        Announcement.course_id.in_(course_ids)
    ).order_by(Announcement.is_pinned.desc(), Announcement.created_at.desc()).all() if course_ids else []

    return render_template('teacher/announcements.html',
        announcements=announcements, courses=courses)


@bp.route('/announcements/edit/<int:ann_id>', methods=['POST'])
@login_required
@role_required('teacher')
def edit_announcement(ann_id):
    ann = Announcement.query.get_or_404(ann_id)
    if ann.publisher_id != session['user_id']:
        flash('无权编辑', 'danger')
        return redirect(url_for('teacher.announcements'))

    ann.title = request.form.get('title', '').strip()
    ann.content = request.form.get('content', '').strip()
    ann.is_pinned = request.form.get('is_pinned', type=int, default=0)
    ann.updated_at = datetime.now()
    db.session.commit()
    flash('公告已更新', 'success')
    return redirect(url_for('teacher.announcements'))


@bp.route('/announcements/delete/<int:ann_id>', methods=['POST'])
@login_required
@role_required('teacher')
def delete_announcement(ann_id):
    ann = Announcement.query.get_or_404(ann_id)
    if ann.publisher_id != session['user_id']:
        flash('无权删除', 'danger')
        return redirect(url_for('teacher.announcements'))
    db.session.delete(ann)
    db.session.commit()
    flash('公告已删除', 'info')
    return redirect(url_for('teacher.announcements'))


@bp.route('/export-grades/<int:assignment_id>')
@login_required
@role_required('teacher')
def export_grades(assignment_id):
    import io
    from openpyxl import Workbook
    from flask import send_file

    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    submissions = Submission.query.filter_by(assignment_id=assignment_id).order_by(Submission.submit_time.asc()).all()

    sub_ids = [s.id for s in submissions]
    grading_map = {}
    if sub_ids:
        for g in Grading.query.filter(Grading.submission_id.in_(sub_ids)).all():
            grading_map[g.submission_id] = g

    wb = Workbook()
    ws = wb.active
    ws.title = '成绩表'
    ws.append(['学号', '姓名', '提交时间', '版本', '是否迟交', '得分', '评语', '批改状态'])

    for s in submissions:
        g = grading_map.get(s.id)
        ws.append([
            s.student.username,
            s.student.real_name,
            s.submit_time.strftime('%Y-%m-%d %H:%M:%S') if s.submit_time else '',
            s.version_no,
            '是' if s.is_late else '否',
            float(g.total_score) if g else '',
            g.comment if g else '',
            g.status if g else ''
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f'{assignment.title}_成绩_{datetime.now().strftime("%Y%m%d")}.xlsx'
    return send_file(output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=filename)


@bp.route('/student/<int:student_id>')
@login_required
@role_required('teacher')
def view_student(student_id):
    student = User.query.get_or_404(student_id)
    if student.role != 'student':
        flash('该用户不是学生', 'warning')
        return redirect(url_for('teacher.dashboard'))

    teacher_id = session['user_id']
    my_course_ids = [c[0] for c in db.session.query(Course.id).filter_by(teacher_id=teacher_id).all()]

    submissions = Submission.query.join(Assignment).filter(
        Assignment.course_id.in_(my_course_ids),
        Submission.student_id == student_id
    ).order_by(Submission.submit_time.desc()).all()

    sub_ids = [s.id for s in submissions]
    grading_map = {}
    if sub_ids:
        for g in Grading.query.filter(Grading.submission_id.in_(sub_ids)).all():
            grading_map[g.submission_id] = g

    sub_data = []
    for s in submissions:
        g = grading_map.get(s.id)
        sub_data.append({
            'assignment_title': s.assignment.title,
            'course_name': s.assignment.course.course_name,
            'deadline': s.assignment.deadline,
            'total_score': float(s.assignment.total_score),
            'submit_time': s.submit_time,
            'is_late': s.is_late,
            'version_no': s.version_no,
            'score': float(g.total_score) if g else None,
            'grading_status': g.status if g else None,
        })

    return render_template('teacher/student_detail.html',
        student=student, submissions=sub_data)


@bp.route('/remind/<int:assignment_id>', methods=['POST'])
@login_required
@role_required('teacher')
def remind(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.dashboard'))

    class_ids = [c[0] for c in db.session.query(CourseClass.class_id).filter_by(
        course_id=assignment.course_id
    ).all()]
    all_students = User.query.filter(
        User.role == 'student', User.class_id.in_(class_ids), User.status == 1
    ).all()
    submitted_ids = [s[0] for s in db.session.query(Submission.student_id).filter_by(
        assignment_id=assignment_id
    ).all()]
    unsubmitted = [s for s in all_students if s.id not in submitted_ids]

    for student in unsubmitted:
        ann = Announcement(
            course_id=assignment.course_id,
            publisher_id=session['user_id'],
            title=f'催交提醒：{assignment.title}',
            content=f'{student.real_name} 同学，请尽快提交作业「{assignment.title}」，截止时间：{assignment.deadline.strftime("%m月%d日 %H:%M")}。',
            is_pinned=0
        )
        db.session.add(ann)
        notify_student(student.id,
            f'催交提醒：{assignment.title}',
            f'请尽快提交作业「{assignment.title}」，截止时间：{assignment.deadline.strftime("%m月%d日 %H:%M")}。',
            link=url_for('student.submit', assignment_id=assignment.id))
    db.session.commit()
    flash(f'已向 {len(unsubmitted)} 位未提交学生发送催交通知', 'success')
    return redirect(url_for('teacher.grade', assignment_id=assignment_id))


@bp.route('/extend-deadline/<int:assignment_id>', methods=['POST'])
@login_required
@role_required('teacher')
def extend_deadline(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.dashboard'))

    new_deadline_str = request.form.get('new_deadline', '')
    try:
        new_deadline = datetime.strptime(new_deadline_str, '%Y-%m-%dT%H:%M')
    except ValueError:
        flash('日期格式错误', 'danger')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    if new_deadline <= datetime.now():
        flash('新截止时间必须在当前时间之后', 'danger')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    old = assignment.deadline
    assignment.deadline = new_deadline
    assignment.updated_at = datetime.now()
    db.session.commit()

    notify_course_students(assignment.course_id,
        f'截止时间变更：{assignment.title}',
        f'截止时间已从 {old.strftime("%m-%d %H:%M")} 延长至 {new_deadline.strftime("%m-%d %H:%M")}',
        link=url_for('student.submit', assignment_id=assignment.id))
    db.session.commit()

    flash(f'截止时间已从 {old.strftime("%m-%d %H:%M")} 延长至 {new_deadline.strftime("%m-%d %H:%M")}，已通知学生', 'success')
    return redirect(url_for('teacher.grade', assignment_id=assignment_id))


@bp.route('/download/<filename>')
@login_required
@role_required('teacher')
def download_file(filename):
    from flask import send_from_directory, current_app
    filename = secure_filename(filename)
    upload_dir = current_app.config['UPLOAD_FOLDER']
    file_path = os.path.join(upload_dir, filename)
    if not os.path.exists(file_path):
        flash('文件不存在', 'danger')
        return redirect(url_for('teacher.dashboard'))

    # 验证文件属于该教师的课程
    teacher_id = session['user_id']
    my_course_ids = [c[0] for c in db.session.query(Course.id).filter_by(teacher_id=teacher_id).all()]
    sub = Submission.query.filter(
        Submission.file_path == filename,
        Submission.assignment_id.in_(
            db.session.query(Assignment.id).filter(Assignment.course_id.in_(my_course_ids))
        )
    ).first()
    if not sub:
        flash('无权下载该文件', 'danger')
        return redirect(url_for('teacher.dashboard'))

    return send_from_directory(upload_dir, filename, as_attachment=True)


@bp.route('/download-all/<int:assignment_id>')
@login_required
@role_required('teacher')
def download_all_files(assignment_id):
    import io
    import zipfile
    from flask import send_file, current_app

    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    submissions = Submission.query.filter(
        Submission.assignment_id == assignment_id,
        Submission.file_name.isnot(None),
        Submission.file_path.isnot(None)
    ).all()

    if not submissions:
        flash('没有可下载的附件', 'warning')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    upload_dir = current_app.config['UPLOAD_FOLDER']
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for s in submissions:
            file_path = os.path.join(upload_dir, s.file_path)
            if os.path.exists(file_path):
                arcname = f'{s.student.username}_{s.student.real_name}_{s.file_name}'
                zf.write(file_path, arcname)

    buf.seek(0)
    zip_name = f'{assignment.title}_附件_{datetime.now().strftime("%Y%m%d")}.zip'
    return send_file(buf,
        mimetype='application/zip',
        as_attachment=True,
        download_name=zip_name)


# 班级管理

@bp.route('/classes')
@login_required
@role_required('teacher')
def class_list():
    teacher_id = session['user_id']
    my_courses = Course.query.filter_by(teacher_id=teacher_id, status=1).all()
    my_course_ids = [c.id for c in my_courses]

    # 已有所有班级
    all_classes = ClassInfo.query.order_by(ClassInfo.grade_year.desc(), ClassInfo.class_name).all()

    # 已有的课程-班级关联
    links = {}
    if my_course_ids:
        for cc in CourseClass.query.filter(CourseClass.course_id.in_(my_course_ids)).all():
            if cc.class_id not in links:
                links[cc.class_id] = []
            links[cc.class_id].append(cc.course_id)

    return render_template('teacher/classes.html',
        classes=all_classes, my_courses=my_courses, links=links)


@bp.route('/classes/add', methods=['POST'])
@login_required
@role_required('teacher')
def add_class():
    code = request.form.get('class_code', '').strip()
    name = request.form.get('class_name', '').strip()
    year = request.form.get('grade_year', type=int)
    major = request.form.get('major', '').strip()

    if not code or not name:
        flash('班级编号和名称为必填', 'danger')
    elif ClassInfo.query.filter_by(class_code=code).first():
        flash('班级编号已存在', 'danger')
    else:
        db.session.add(ClassInfo(
            class_code=code, class_name=name,
            grade_year=year or 2025, major=major))
        db.session.commit()
        flash(f'班级 {name} 添加成功', 'success')
    return redirect(url_for('teacher.class_list'))


@bp.route('/classes/edit/<int:class_id>', methods=['POST'])
@login_required
@role_required('teacher')
def edit_class(class_id):
    cls = ClassInfo.query.get_or_404(class_id)
    cls.class_name = request.form.get('class_name', cls.class_name).strip()
    cls.grade_year = request.form.get('grade_year', type=int, default=cls.grade_year)
    cls.major = request.form.get('major', cls.major).strip()
    db.session.commit()
    flash(f'班级 {cls.class_name} 更新成功', 'success')
    return redirect(url_for('teacher.class_list'))


@bp.route('/classes/link', methods=['POST'])
@login_required
@role_required('teacher')
def link_class_course():
    class_id = request.form.get('class_id', type=int)
    course_id = request.form.get('course_id', type=int)
    action = request.form.get('action', 'add')

    # 仅允许操作自己的课程
    course = Course.query.get_or_404(course_id)
    if course.teacher_id != session['user_id']:
        flash('无权操作该课程', 'danger')
        return redirect(url_for('teacher.class_list'))

    if action == 'add':
        exists = CourseClass.query.filter_by(class_id=class_id, course_id=course_id).first()
        if not exists:
            db.session.add(CourseClass(class_id=class_id, course_id=course_id))
            db.session.commit()
            flash(f'已将 {course.course_name} 关联到该班级', 'success')
    elif action == 'remove':
        CourseClass.query.filter_by(class_id=class_id, course_id=course_id).delete()
        db.session.commit()
        flash(f'已取消 {course.course_name} 与该班级的关联', 'info')
    return redirect(url_for('teacher.class_list'))


@bp.route('/assignment/<int:assignment_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def edit_assignment(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.dashboard'))

    courses = Course.query.filter_by(teacher_id=session['user_id'], status=1).all()

    if request.method == 'POST':
        assignment.course_id = request.form.get('course_id', type=int, default=assignment.course_id)
        assignment.title = request.form.get('title', '').strip()
        assignment.requirement = request.form.get('requirement', '').strip()
        total_score = request.form.get('total_score', type=float, default=0)
        if total_score <= 0:
            flash('总分必须大于0', 'danger')
            return render_template('teacher/edit_assignment.html', assignment=assignment, courses=courses)

        assignment.total_score = total_score
        assignment.weight = request.form.get('weight', type=float, default=0)
        assignment.late_policy = request.form.get('late_policy', 'allow')
        late_penalty = request.form.get('late_penalty', type=float, default=0)
        assignment.late_penalty = late_penalty if assignment.late_policy == 'penalty' else None

        deadline_str = request.form.get('deadline', '')
        try:
            assignment.deadline = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
        except ValueError:
            flash('日期格式错误', 'danger')
            return render_template('teacher/edit_assignment.html', assignment=assignment, courses=courses)

        assignment.updated_at = datetime.now()
        db.session.commit()
        flash(f'作业「{assignment.title}」已更新', 'success')
        return redirect(url_for('teacher.grade', assignment_id=assignment.id))

    return render_template('teacher/edit_assignment.html', assignment=assignment, courses=courses)


@bp.route('/assignment/<int:assignment_id>/delete', methods=['POST'])
@login_required
@role_required('teacher')
def delete_assignment(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.dashboard'))

    sub_count = Submission.query.filter_by(assignment_id=assignment_id).count()
    if sub_count > 0:
        flash('该作业已有学生提交，无法删除', 'danger')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    title = assignment.title
    db.session.delete(assignment)
    db.session.commit()
    flash(f'作业「{title}」已删除', 'info')
    return redirect(url_for('teacher.dashboard'))


# 复制作业

@bp.route('/assignment/<int:assignment_id>/copy', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def copy_assignment(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.dashboard'))

    courses = Course.query.filter_by(teacher_id=session['user_id'], status=1).all()

    if request.method == 'POST':
        target_course_id = request.form.get('course_id', type=int)
        if not target_course_id:
            flash('请选择目标课程', 'danger')
            return redirect(url_for('teacher.copy_assignment', assignment_id=assignment_id))

        new_a = Assignment(
            course_id=target_course_id,
            publisher_id=session['user_id'],
            title=assignment.title + ' (副本)',
            requirement=assignment.requirement,
            total_score=assignment.total_score,
            start_time=datetime.now(),
            deadline=datetime.now() + timedelta(days=7),
            late_policy=assignment.late_policy,
            late_penalty=assignment.late_penalty,
            weight=assignment.weight,
            status='draft'
        )
        db.session.add(new_a)
        db.session.commit()
        flash(f'作业已复制到「{new_a.course.course_name}」（草稿状态）', 'success')
        return redirect(url_for('teacher.edit_assignment', assignment_id=new_a.id))

    return render_template('teacher/copy_assignment.html', assignment=assignment, courses=courses)


# 评语模板

@bp.route('/comment-templates', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def comment_templates():
    teacher_id = session['user_id']

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        content = request.form.get('content', '').strip()
        if title and content:
            db.session.add(CommentTemplate(teacher_id=teacher_id, title=title, content=content))
            db.session.commit()
            flash('评语模板已保存', 'success')
        return redirect(url_for('teacher.comment_templates'))

    templates = CommentTemplate.query.filter_by(teacher_id=teacher_id)\
        .order_by(CommentTemplate.created_at.desc()).all()
    return render_template('teacher/comment_templates.html', templates=templates)


@bp.route('/comment-templates-list')
@login_required
@role_required('teacher')
def comment_templates_list():
    """返回评语模板 JSON（供 AJAX 加载）"""
    templates = CommentTemplate.query.filter_by(teacher_id=session['user_id'])\
        .order_by(CommentTemplate.created_at.desc()).all()
    return jsonify([{'id': t.id, 'title': t.title, 'content': t.content} for t in templates])


@bp.route('/comment-templates/delete/<int:template_id>', methods=['POST'])
@login_required
@role_required('teacher')
def delete_comment_template(template_id):
    t = CommentTemplate.query.get_or_404(template_id)
    if t.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.comment_templates'))
    db.session.delete(t)
    db.session.commit()
    flash('模板已删除', 'info')
    return redirect(url_for('teacher.comment_templates'))


# 作业模板

@bp.route('/templates')
@login_required
@role_required('teacher')
def assignment_templates():
    templates = AssignmentTemplate.query.filter_by(teacher_id=session['user_id'])\
        .order_by(AssignmentTemplate.created_at.desc()).all()
    return jsonify([{
        'id': t.id, 'title': t.title, 'requirement': t.requirement,
        'total_score': float(t.total_score), 'late_policy': t.late_policy,
        'late_penalty': float(t.late_penalty) if t.late_penalty else None,
        'weight': float(t.weight) if t.weight else 0
    } for t in templates])


@bp.route('/templates/save', methods=['POST'])
@login_required
@role_required('teacher')
def save_assignment_template():
    title = request.form.get('title', '').strip()
    requirement = request.form.get('requirement', '').strip()
    if not title:
        flash('模板标题不能为空', 'danger')
        return redirect(request.referrer or url_for('teacher.publish'))
    t = AssignmentTemplate(
        teacher_id=session['user_id'],
        title=title,
        requirement=requirement,
        total_score=float(request.form.get('total_score', 100)),
        late_policy=request.form.get('late_policy', 'allow'),
        late_penalty=float(request.form.get('late_penalty')) if request.form.get('late_penalty') else None,
        weight=float(request.form.get('weight', 0))
    )
    db.session.add(t)
    db.session.commit()
    flash('已保存为作业模板', 'success')
    return redirect(request.referrer or url_for('teacher.publish'))


@bp.route('/templates/delete/<int:template_id>', methods=['POST'])
@login_required
@role_required('teacher')
def delete_assignment_template(template_id):
    t = AssignmentTemplate.query.get_or_404(template_id)
    if t.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.publish'))
    db.session.delete(t)
    db.session.commit()
    flash('模板已删除', 'info')
    return redirect(url_for('teacher.publish'))


# 选择性下载

@bp.route('/download-selected/<int:assignment_id>', methods=['POST'])
@login_required
@role_required('teacher')
def download_selected(assignment_id):
    import io, zipfile
    from flask import send_file, current_app

    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    ids_str = request.form.get('selected_ids', '')
    selected_ids = [int(x.strip()) for x in ids_str.split(',') if x.strip()] if ids_str else []
    if not selected_ids:
        flash('请选择要下载的文件', 'warning')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    submissions = Submission.query.filter(
        Submission.id.in_(selected_ids),
        Submission.assignment_id == assignment_id,
        Submission.file_name.isnot(None)
    ).all()

    if not submissions:
        flash('所选提交没有附件', 'warning')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))

    upload_dir = current_app.config['UPLOAD_FOLDER']
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for s in submissions:
            file_path = os.path.join(upload_dir, s.file_path)
            if os.path.exists(file_path):
                arcname = f'{s.student.username}_{s.student.real_name}_{s.file_name}'
                zf.write(file_path, arcname)

    buf.seek(0)
    return send_file(buf, mimetype='application/zip', as_attachment=True,
        download_name=f'{assignment.title}_选中附件_{datetime.now().strftime("%Y%m%d")}.zip')


# 作业讨论

@bp.route('/assignment/<int:assignment_id>/discussion', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def discussion(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    if request.method == 'POST':
        content = request.form.get('content', '').strip()
        if content:
            db.session.add(Discussion(
                assignment_id=assignment_id,
                user_id=session['user_id'],
                content=content
            ))
            db.session.commit()
            flash('回复已发表', 'success')
        return redirect(url_for('teacher.discussion', assignment_id=assignment_id))

    # 加载讨论（包含回复）
    discussions = Discussion.query.filter_by(
        assignment_id=assignment_id, parent_id=None
    ).order_by(Discussion.created_at.desc()).all()

    return render_template('teacher/discussion.html',
        assignment=assignment, discussions=discussions)


# 课程总评

@bp.route('/course-grades/<int:course_id>')
@login_required
@role_required('teacher')
def course_grades(course_id):
    course = Course.query.get_or_404(course_id)
    if course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    # 该课程所有已发布的作业
    assignments = Assignment.query.filter_by(
        course_id=course_id, status='published'
    ).order_by(Assignment.deadline.asc()).all()

    # 该课程关联班级的所有学生
    class_ids = [c[0] for c in db.session.query(CourseClass.class_id).filter_by(course_id=course_id).all()]
    students = User.query.filter(
        User.role == 'student', User.class_id.in_(class_ids), User.status == 1
    ).order_by(User.username).all() if class_ids else []

    assignment_ids = [a.id for a in assignments]
    total_weight = sum(float(a.weight or 0) for a in assignments)

    # 批量加载提交和评分
    all_subs = Submission.query.filter(
        Submission.assignment_id.in_(assignment_ids),
        Submission.student_id.in_([s.id for s in students])
    ).all() if assignment_ids and students else []
    sub_map = {}
    for s in all_subs:
        sub_map[(s.student_id, s.assignment_id)] = s

    all_sub_ids = [s.id for s in all_subs]
    grading_map = {}
    if all_sub_ids:
        for g in Grading.query.filter(
            Grading.submission_id.in_(all_sub_ids),
            Grading.status == 'published'
        ).all():
            grading_map[g.submission_id] = g

    # 构建成绩矩阵
    grade_matrix = []
    for stu in students:
        row = {'student': stu, 'scores': [], 'weighted_total': 0}
        has_scores = False
        for a in assignments:
            sub = sub_map.get((stu.id, a.id))
            g = grading_map.get(sub.id) if sub else None
            score = float(g.total_score) if g else None
            if score is not None:
                has_scores = True
            row['scores'].append({
                'assignment': a,
                'submission': sub,
                'score': score,
            })
        if total_weight > 0 and has_scores:
            # 加权计算
            weighted_sum = 0
            active_weight = 0
            for i, a in enumerate(assignments):
                w = float(a.weight or 0)
                s = row['scores'][i]['score']
                if w > 0 and s is not None:
                    weighted_sum += s / float(a.total_score) * 100 * w
                    active_weight += w
            if active_weight > 0:
                row['weighted_total'] = round(weighted_sum / active_weight, 1)
        grade_matrix.append(row)

    return render_template('teacher/course_grades.html',
        course=course, assignments=assignments,
        grade_matrix=grade_matrix, total_weight=total_weight)


@bp.route('/calendar')
@login_required
@role_required('teacher')
def calendar():
    teacher_id = session['user_id']
    my_course_ids = [c[0] for c in db.session.query(Course.id).filter_by(teacher_id=teacher_id).all()]
    assignments = Assignment.query.filter(
        Assignment.course_id.in_(my_course_ids),
        Assignment.status == 'published'
    ).order_by(Assignment.deadline.asc()).all()
    events = [{
        'id': a.id, 'title': a.title, 'course': a.course.course_name,
        'deadline': a.deadline.isoformat(), 'total_score': float(a.total_score)
    } for a in assignments]
    return render_template('teacher/calendar.html', events=events)


# 选课审批

@bp.route('/enrollments')
@login_required
@role_required('teacher')
def enrollment_list():
    teacher_id = session['user_id']
    my_course_ids = _my_course_ids(teacher_id)
    enrollments = Enrollment.query.filter(
        Enrollment.course_id.in_(my_course_ids)
    ).order_by(Enrollment.status.asc(), Enrollment.created_at.desc()).all()
    return render_template('teacher/enrollments.html', enrollments=enrollments)


@bp.route('/enrollments/<int:enrollment_id>/approve', methods=['POST'])
@login_required
@role_required('teacher')
def approve_enrollment(enrollment_id):
    e = Enrollment.query.get_or_404(enrollment_id)
    if e.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.enrollment_list'))
    e.status = 'approved'
    e.updated_at = datetime.now()
    # 自动创建班级关联
    student = User.query.get(e.student_id)
    if student and student.class_id:
        existing = CourseClass.query.filter_by(course_id=e.course_id, class_id=student.class_id).first()
        if not existing:
            db.session.add(CourseClass(course_id=e.course_id, class_id=student.class_id))
    notify_student(e.student_id, f'选课申请已通过',
                    f'你已成功加入课程「{e.course.course_name}」')
    db.session.commit()
    flash('已批准选课申请', 'success')
    return redirect(url_for('teacher.enrollment_list'))


@bp.route('/enrollments/<int:enrollment_id>/reject', methods=['POST'])
@login_required
@role_required('teacher')
def reject_enrollment(enrollment_id):
    e = Enrollment.query.get_or_404(enrollment_id)
    if e.course.teacher_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.enrollment_list'))
    e.status = 'rejected'
    e.updated_at = datetime.now()
    notify_student(e.student_id, f'选课申请未通过',
                    f'你申请加入课程「{e.course.course_name}」未通过审核')
    db.session.commit()
    flash('已拒绝选课申请', 'info')
    return redirect(url_for('teacher.enrollment_list'))


# 成绩申诉处理

@bp.route('/appeals')
@login_required
@role_required('teacher')
def appeal_list():
    teacher_id = session['user_id']
    my_course_ids = _my_course_ids(teacher_id)
    assignment_ids = [a.id for a in Assignment.query.filter(
        Assignment.course_id.in_(my_course_ids)).all()]
    appeals = GradeAppeal.query.filter(
        GradeAppeal.submission_id.in_(
            db.session.query(Submission.id).filter(
                Submission.assignment_id.in_(assignment_ids)
            )
        )
    ).order_by(GradeAppeal.status.asc(), GradeAppeal.created_at.desc()).all()
    return render_template('teacher/appeals.html', appeals=appeals)


@bp.route('/appeals/<int:appeal_id>/accept', methods=['POST'])
@login_required
@role_required('teacher')
def accept_appeal(appeal_id):
    appeal = GradeAppeal.query.get_or_404(appeal_id)
    if appeal.grader_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.appeal_list'))
    response = request.form.get('response', '').strip()
    appeal.status = 'accepted'
    appeal.response = response
    appeal.resolved_at = datetime.now()
    notify_student(appeal.student_id, '申诉已受理',
                    f'你对作业「{appeal.submission.assignment.title}」的成绩申诉已被受理。{response}')
    db.session.commit()
    flash('已受理申诉', 'success')
    return redirect(url_for('teacher.appeal_list'))


@bp.route('/appeals/<int:appeal_id>/reject', methods=['POST'])
@login_required
@role_required('teacher')
def reject_appeal(appeal_id):
    appeal = GradeAppeal.query.get_or_404(appeal_id)
    if appeal.grader_id != session['user_id']:
        flash('无权操作', 'danger')
        return redirect(url_for('teacher.appeal_list'))
    response = request.form.get('response', '').strip()
    appeal.status = 'rejected'
    appeal.response = response
    appeal.resolved_at = datetime.now()
    notify_student(appeal.student_id, '申诉结果',
                    f'你对作业「{appeal.submission.assignment.title}」的成绩申诉未被采纳。{response}')
    db.session.commit()
    flash('已驳回申诉', 'info')
    return redirect(url_for('teacher.appeal_list'))


# 同伴互评

@bp.route('/assignment/<int:assignment_id>/peer-review-setup', methods=['GET', 'POST'])
@login_required
@role_required('teacher')
def peer_review_setup(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))

    existing = PeerReviewAssignment.query.filter_by(assignment_id=assignment_id).first()

    if request.method == 'POST':
        reviewer_count = request.form.get('reviewer_count', 3, type=int)
        due_date_str = request.form.get('due_date', '')
        anonymous = request.form.get('anonymous', '1') == '1'
        rubric = request.form.get('rubric', '').strip()

        try:
            due_date = datetime.strptime(due_date_str, '%Y-%m-%dT%H:%M')
        except (ValueError, TypeError):
            flash('请选择有效的截止日期', 'danger')
            return redirect(url_for('teacher.peer_review_setup', assignment_id=assignment_id))

        if existing:
            existing.reviewer_count = reviewer_count
            existing.due_date = due_date
            existing.anonymous = 1 if anonymous else 0
            existing.rubric = rubric
        else:
            existing = PeerReviewAssignment(
                assignment_id=assignment_id,
                reviewer_count=reviewer_count,
                due_date=due_date,
                anonymous=1 if anonymous else 0,
                rubric=rubric
            )
            db.session.add(existing)
        db.session.commit()

        # 自动分配评阅人
        _auto_assign_reviewers(assignment_id, reviewer_count)
        flash('同伴互评设置已保存，已自动分配评阅任务', 'success')
        return redirect(url_for('teacher.peer_review_setup', assignment_id=assignment_id))

    reviews = PeerReview.query.filter_by(
        peer_review_assignment_id=existing.id if existing else None
    ).all() if existing else []

    return render_template('teacher/peer_review_setup.html',
                           assignment=assignment, pra=existing, reviews=reviews)


def _auto_assign_reviewers(assignment_id, reviewer_count):
    """随机分配同伴互评评阅人"""
    import random
    pra = PeerReviewAssignment.query.filter_by(assignment_id=assignment_id).first()
    if not pra:
        return 0

    subs = Submission.query.filter_by(assignment_id=assignment_id).all()
    if len(subs) < 2:
        return 0

    # 清除旧分配
    PeerReview.query.filter_by(peer_review_assignment_id=pra.id).delete()
    db.session.flush()

    students = [s.student_id for s in subs]
    assigned = 0
    for sub in subs:
        candidates = [s for s in students if s != sub.student_id]
        reviewers = random.sample(candidates, min(reviewer_count, len(candidates)))
        for r in reviewers:
            pr = PeerReview(
                peer_review_assignment_id=pra.id,
                reviewer_id=r,
                submission_id=sub.id,
                status='assigned'
            )
            db.session.add(pr)
            assigned += 1
            # 通知评阅人
            notify_student(r,
                f'同伴互评任务',
                f'你有新的同伴互评任务：评阅「{sub.assignment.title}」中的一份提交',
                link=url_for('student.peer_reviews'))

    db.session.flush()
    return assigned


@bp.route('/assignment/<int:assignment_id>/peer-reviews')
@login_required
@role_required('teacher')
def view_peer_reviews(assignment_id):
    assignment = Assignment.query.get_or_404(assignment_id)
    if assignment.course.teacher_id != session['user_id']:
        flash('无权访问', 'danger')
        return redirect(url_for('teacher.dashboard'))
    pra = PeerReviewAssignment.query.filter_by(assignment_id=assignment_id).first()
    if not pra:
        flash('该作业未设置同伴互评', 'warning')
        return redirect(url_for('teacher.grade', assignment_id=assignment_id))
    reviews = PeerReview.query.filter_by(
        peer_review_assignment_id=pra.id
    ).order_by(PeerReview.status.asc()).all()
    return render_template('teacher/view_peer_reviews.html',
                           assignment=assignment, pra=pra, reviews=reviews)


@bp.route('/peer-review/<int:assignment_id>/close', methods=['POST'])
@login_required
@role_required('teacher')
def close_peer_review(assignment_id):
    pra = PeerReviewAssignment.query.filter_by(assignment_id=assignment_id).first()
    if not pra:
        flash('未找到互评设置', 'danger')
        return redirect(url_for('teacher.dashboard'))
    pra.status = 'closed'
    db.session.commit()
    flash('同伴互评已关闭', 'info')
    return redirect(url_for('teacher.peer_review_setup', assignment_id=assignment_id))
