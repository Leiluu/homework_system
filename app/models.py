from app import db
from datetime import datetime


class User(db.Model):
    __tablename__ = 'user'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    real_name = db.Column(db.String(50), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)  # student/teacher/admin
    email = db.Column(db.String(100))
    class_id = db.Column(db.BigInteger, db.ForeignKey('class_info.id'), nullable=True)
    status = db.Column(db.SmallInteger, default=1, nullable=False)  # 1启用 0禁用
    login_failed_count = db.Column(db.Integer, default=0)
    locked_until = db.Column(db.DateTime)
    last_login_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    # 关系
    student_class = db.relationship('ClassInfo', foreign_keys=[class_id])
    courses = db.relationship('Course', backref='teacher', lazy='dynamic',
                               foreign_keys='Course.teacher_id')
    submissions = db.relationship('Submission', backref='student', lazy='dynamic',
                                   foreign_keys='Submission.student_id')
    gradings = db.relationship('Grading', backref='grader', lazy='dynamic',
                                foreign_keys='Grading.grader_id')

    def __repr__(self):
        return f'<User {self.username}>'


class ClassInfo(db.Model):
    __tablename__ = 'class_info'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    class_code = db.Column(db.String(30), unique=True, nullable=False)
    class_name = db.Column(db.String(100), nullable=False)
    grade_year = db.Column(db.Integer, nullable=False)
    major = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def __repr__(self):
        return f'<Class {self.class_name}>'


class Course(db.Model):
    __tablename__ = 'course'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    course_code = db.Column(db.String(30), unique=True, nullable=False)
    course_name = db.Column(db.String(100), nullable=False)
    semester = db.Column(db.String(20), nullable=False)
    teacher_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    status = db.Column(db.SmallInteger, default=1, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    assignments = db.relationship('Assignment', backref='course', lazy='dynamic')
    course_classes = db.relationship('CourseClass', backref='course', lazy='dynamic')

    def __repr__(self):
        return f'<Course {self.course_name}>'


class CourseClass(db.Model):
    __tablename__ = 'course_class'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    course_id = db.Column(db.BigInteger, db.ForeignKey('course.id'), nullable=False, index=True)
    class_id = db.Column(db.BigInteger, db.ForeignKey('class_info.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    # 联合唯一，防止重复关联
    __table_args__ = (
        db.UniqueConstraint('course_id', 'class_id', name='uix_course_class'),
    )


class Assignment(db.Model):
    __tablename__ = 'assignment'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    course_id = db.Column(db.BigInteger, db.ForeignKey('course.id'), nullable=False, index=True)
    publisher_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    requirement = db.Column(db.Text)
    total_score = db.Column(db.Numeric(5, 2), default=100.00, nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    deadline = db.Column(db.DateTime, nullable=False, index=True)
    late_policy = db.Column(db.String(20), nullable=False, default='allow')  # allow/deny/penalty
    late_penalty = db.Column(db.Numeric(5, 2))  # 迟交扣分比例，如 10 表示扣 10%
    weight = db.Column(db.Numeric(5, 2), default=0)  # 课程总评权重百分比
    status = db.Column(db.String(20), nullable=False, default='draft')  # draft/published/closed
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    publisher = db.relationship('User', foreign_keys=[publisher_id])
    submissions = db.relationship('Submission', backref='assignment', lazy='dynamic')

    def __repr__(self):
        return f'<Assignment {self.title}>'


class Submission(db.Model):
    __tablename__ = 'submission'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    assignment_id = db.Column(db.BigInteger, db.ForeignKey('assignment.id'), nullable=False, index=True)
    student_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    version_no = db.Column(db.Integer, nullable=False, default=1)
    submit_type = db.Column(db.String(20), nullable=False, default='file')  # file/text/link
    text_content = db.Column(db.Text)
    file_name = db.Column(db.String(255))
    file_path = db.Column(db.String(500))
    file_hash = db.Column(db.String(64))
    submit_note = db.Column(db.String(500))
    submit_time = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)
    is_late = db.Column(db.SmallInteger, default=0, nullable=False)  # 0准时 1迟交
    status = db.Column(db.String(20), nullable=False, default='submitted')  # submitted/returned

    # 联合索引：学生查"我的提交"最高频
    __table_args__ = (
        db.Index('ix_submission_student_assignment', 'student_id', 'assignment_id'),
    )

    grading = db.relationship('Grading', backref='submission', uselist=False)

    def __repr__(self):
        return f'<Submission {self.id}>'


class Grading(db.Model):
    __tablename__ = 'grading'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    submission_id = db.Column(db.BigInteger, db.ForeignKey('submission.id'), nullable=False, unique=True)
    grader_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    total_score = db.Column(db.Numeric(5, 2), nullable=False)
    comment = db.Column(db.String(2000))
    status = db.Column(db.String(20), nullable=False, default='draft')  # draft/published
    graded_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    def __repr__(self):
        return f'<Grading {self.id}>'


class Announcement(db.Model):
    __tablename__ = 'announcement'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    course_id = db.Column(db.BigInteger, db.ForeignKey('course.id'), nullable=False, index=True)
    publisher_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text)
    is_pinned = db.Column(db.SmallInteger, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    course = db.relationship('Course', backref='announcements')
    publisher = db.relationship('User', foreign_keys=[publisher_id])

    __table_args__ = (
        db.Index('ix_ann_course_pinned_time', 'course_id', 'is_pinned', 'created_at'),
    )

    def __repr__(self):
        return f'<Announcement {self.title}>'


class OperationLog(db.Model):
    __tablename__ = 'operation_log'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    operator_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    action = db.Column(db.String(50), nullable=False)
    target_type = db.Column(db.String(50))
    target_id = db.Column(db.BigInteger)
    detail = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, index=True)

    __table_args__ = (
        db.Index('ix_oplog_operator_time', 'operator_id', 'created_at'),
    )

    operator = db.relationship('User', foreign_keys=[operator_id])

    def __repr__(self):
        return f'<Log {self.action}>'


class Notification(db.Model):
    __tablename__ = 'notification'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text)
    link = db.Column(db.String(500))
    is_read = db.Column(db.SmallInteger, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    __table_args__ = (
        db.Index('ix_notif_user_read', 'user_id', 'is_read', 'created_at'),
    )

    user = db.relationship('User', foreign_keys=[user_id])

    def __repr__(self):
        return f'<Notification {self.title}>'


class Discussion(db.Model):
    """作业讨论"""
    __tablename__ = 'discussion'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    assignment_id = db.Column(db.BigInteger, db.ForeignKey('assignment.id'), nullable=False, index=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    parent_id = db.Column(db.BigInteger, db.ForeignKey('discussion.id'), nullable=True)  # 回复的父留言
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    assignment = db.relationship('Assignment', backref='discussions')
    user = db.relationship('User', foreign_keys=[user_id])
    replies = db.relationship('Discussion', backref=db.backref('parent', remote_side=[id]))

    __table_args__ = (
        db.Index('ix_disc_assignment_time', 'assignment_id', 'created_at'),
    )


class CommentTemplate(db.Model):
    """评语模板"""
    __tablename__ = 'comment_template'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    teacher_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    title = db.Column(db.String(100), nullable=False)
    content = db.Column(db.String(2000), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    teacher = db.relationship('User', foreign_keys=[teacher_id])


class AssignmentTemplate(db.Model):
    """作业模板"""
    __tablename__ = 'assignment_template'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    teacher_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    requirement = db.Column(db.Text)
    total_score = db.Column(db.Numeric(5, 2), default=100.00, nullable=False)
    late_policy = db.Column(db.String(20), nullable=False, default='allow')
    late_penalty = db.Column(db.Numeric(5, 2))
    weight = db.Column(db.Numeric(5, 2), default=0)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    teacher = db.relationship('User', foreign_keys=[teacher_id])

    def __repr__(self):
        return f'<AssignmentTemplate {self.title}>'


class Semester(db.Model):
    """学期表"""
    __tablename__ = 'semester'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    name = db.Column(db.String(50), unique=True, nullable=False)  # 如 2025-2026-1
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    is_current = db.Column(db.SmallInteger, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)


class SystemConfig(db.Model):
    """系统配置"""
    __tablename__ = 'system_config'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    config_key = db.Column(db.String(100), unique=True, nullable=False)
    config_value = db.Column(db.String(500), nullable=False)
    description = db.Column(db.String(200))
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class CourseStats(db.Model):
    """课程统计汇总表"""
    __tablename__ = 'course_stats'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    course_id = db.Column(db.BigInteger, db.ForeignKey('course.id'), nullable=False, unique=True)
    total_assignments = db.Column(db.Integer, default=0)
    total_submissions = db.Column(db.Integer, default=0)
    graded_count = db.Column(db.Integer, default=0)
    avg_score = db.Column(db.Numeric(5, 2))
    max_score = db.Column(db.Numeric(5, 2))
    min_score = db.Column(db.Numeric(5, 2))
    submission_rate = db.Column(db.Numeric(5, 2))  # 提交率百分比
    late_rate = db.Column(db.Numeric(5, 2))  # 迟交率百分比
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    course = db.relationship('Course', backref='stats')

    def __repr__(self):
        return f'<CourseStats course_id={self.course_id}>'


class Enrollment(db.Model):
    """学生选课"""
    __tablename__ = 'enrollment'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    student_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    course_id = db.Column(db.BigInteger, db.ForeignKey('course.id'), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default='pending')  # pending/approved/rejected
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (db.UniqueConstraint('student_id', 'course_id', name='uix_student_course'),)

    student = db.relationship('User', foreign_keys=[student_id])
    course = db.relationship('Course', foreign_keys=[course_id])

    def __repr__(self):
        return f'<Enrollment student={self.student_id} course={self.course_id} {self.status}>'


class GradeAppeal(db.Model):
    """成绩申诉"""
    __tablename__ = 'grade_appeal'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    submission_id = db.Column(db.BigInteger, db.ForeignKey('submission.id'), nullable=False, unique=True)
    student_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    grader_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default='pending')  # pending/accepted/rejected
    response = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    resolved_at = db.Column(db.DateTime)

    submission = db.relationship('Submission', foreign_keys=[submission_id])
    student = db.relationship('User', foreign_keys=[student_id])
    grader = db.relationship('User', foreign_keys=[grader_id])

    def __repr__(self):
        return f'<GradeAppeal submission={self.submission_id} {self.status}>'


class PeerReviewAssignment(db.Model):
    """同伴互评设置"""
    __tablename__ = 'peer_review_assignment'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    assignment_id = db.Column(db.BigInteger, db.ForeignKey('assignment.id'), nullable=False, unique=True)
    reviewer_count = db.Column(db.Integer, nullable=False, default=3)
    due_date = db.Column(db.DateTime, nullable=False)
    anonymous = db.Column(db.SmallInteger, default=1)
    rubric = db.Column(db.Text)
    status = db.Column(db.String(20), default='active')  # active/closed
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    assignment = db.relationship('Assignment', backref='peer_review_setup')

    def __repr__(self):
        return f'<PeerReviewAssignment assignment={self.assignment_id}>'


class PeerReview(db.Model):
    """同伴互评记录"""
    __tablename__ = 'peer_review'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    peer_review_assignment_id = db.Column(db.BigInteger, db.ForeignKey('peer_review_assignment.id'), nullable=False, index=True)
    reviewer_id = db.Column(db.BigInteger, db.ForeignKey('user.id'), nullable=False, index=True)
    submission_id = db.Column(db.BigInteger, db.ForeignKey('submission.id'), nullable=False)
    score = db.Column(db.Numeric(5, 2))
    comment = db.Column(db.Text)
    submitted_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='assigned')  # assigned/submitted

    __table_args__ = (db.UniqueConstraint('peer_review_assignment_id', 'reviewer_id', 'submission_id', name='uix_peer_review'),)

    pra = db.relationship('PeerReviewAssignment', foreign_keys=[peer_review_assignment_id])
    reviewer = db.relationship('User', foreign_keys=[reviewer_id])
    submission = db.relationship('Submission', foreign_keys=[submission_id])

    def __repr__(self):
        return f'<PeerReview reviewer={self.reviewer_id} submission={self.submission_id}>'
