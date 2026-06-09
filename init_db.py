import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app, db
from app.models import User, ClassInfo, Course, CourseClass, Assignment, Submission, Grading, Announcement, OperationLog, CourseStats, Discussion, CommentTemplate, Semester, SystemConfig, AssignmentTemplate, Enrollment, GradeAppeal, PeerReviewAssignment, PeerReview
from werkzeug.security import generate_password_hash

app = create_app()


def refresh_course_stats():
    """刷新课程统计汇总表"""
    from sqlalchemy import text

    # 清空旧数据
    db.session.execute(text("DELETE FROM course_stats"))

    # 重新计算所有课程统计
    courses = Course.query.filter_by(status=1).all()
    for c in courses:
        total_assignments = Assignment.query.filter_by(course_id=c.id, status='published').count()
        assignment_ids = [a.id for a in Assignment.query.filter_by(course_id=c.id, status='published').all()]

        total_submissions = 0
        graded_count = 0
        scores = []
        late_count = 0
        student_submissions = set()

        if assignment_ids:
            subs = Submission.query.filter(Submission.assignment_id.in_(assignment_ids)).all()
            total_submissions = len(subs)
            late_count = sum(1 for s in subs if s.is_late)

            sub_ids = [s.id for s in subs]
            for s in subs:
                student_submissions.add(s.student_id)

            if sub_ids:
                gradings = Grading.query.filter(
                    Grading.submission_id.in_(sub_ids),
                    Grading.status == 'published'
                ).all()
                graded_count = len(gradings)
                scores = [float(g.total_score) for g in gradings]

        # 计算提交率：提交了作业的学生/该课程总学生数
        total_students = 0
        class_ids = [cc.class_id for cc in CourseClass.query.filter_by(course_id=c.id).all()]
        if class_ids:
            total_students = User.query.filter(
                User.role == 'student', User.class_id.in_(class_ids), User.status == 1
            ).count()

        cs = CourseStats(
            course_id=c.id,
            total_assignments=total_assignments,
            total_submissions=total_submissions,
            graded_count=graded_count,
            avg_score=round(sum(scores) / len(scores), 2) if scores else None,
            max_score=round(max(scores), 2) if scores else None,
            min_score=round(min(scores), 2) if scores else None,
            submission_rate=round(len(student_submissions) / total_students * 100, 2) if total_students > 0 else 0,
            late_rate=round(late_count / total_submissions * 100, 2) if total_submissions > 0 else 0,
        )
        db.session.add(cs)
    db.session.commit()


def init_database():
    with app.app_context():
        print("正在创建数据库表...")
        db.drop_all()
        db.create_all()
        print("表创建完成。")

        if User.query.first():
            print("数据库已有数据，跳过测试数据插入。")
            return

        print("正在插入测试数据...")

        # 1. 创建班级
        cls1 = ClassInfo(
            class_code='CS2024A',
            class_name='计算机科学与技术2024A班',
            grade_year=2024,
            major='计算机科学与技术'
        )
        cls2 = ClassInfo(
            class_code='CS2024B',
            class_name='计算机科学与技术2024B班',
            grade_year=2024,
            major='计算机科学与技术'
        )
        db.session.add_all([cls1, cls2])
        db.session.flush()

        # 2. 创建测试用户
        admin = User(
            username='admin',
            password_hash=generate_password_hash('admin123'),
            real_name='管理员',
            role='admin',
            email='admin@school.edu'
        )
        teacher = User(
            username='teacher1',
            password_hash=generate_password_hash('teacher123'),
            real_name='张老师',
            role='teacher',
            email='teacher@school.edu'
        )
        student1 = User(
            username='2024001',
            password_hash=generate_password_hash('student123'),
            real_name='李四',
            role='student',
            email='stu1@school.edu',
            class_id=cls1.id
        )
        student2 = User(
            username='2024002',
            password_hash=generate_password_hash('student123'),
            real_name='王五',
            role='student',
            email='stu2@school.edu',
            class_id=cls1.id
        )
        student3 = User(
            username='2024003',
            password_hash=generate_password_hash('student123'),
            real_name='赵六',
            role='student',
            email='stu3@school.edu',
            class_id=cls2.id
        )
        db.session.add_all([admin, teacher, student1, student2, student3])
        db.session.flush()

        # 3. 创建课程
        course1 = Course(
            course_code='DB202401',
            course_name='数据库系统原理',
            semester='2025-2026-1',
            teacher_id=teacher.id,
            status=1
        )
        course2 = Course(
            course_code='SE202401',
            course_name='软件工程',
            semester='2025-2026-1',
            teacher_id=teacher.id,
            status=1
        )
        db.session.add_all([course1, course2])
        db.session.flush()

        # 4. 关联课程与班级
        db.session.add_all([
            CourseClass(course_id=course1.id, class_id=cls1.id),  # 数据库 → A班
            CourseClass(course_id=course1.id, class_id=cls2.id),  # 数据库 → B班
            CourseClass(course_id=course2.id, class_id=cls1.id),  # 软件工程 → A班
        ])
        db.session.flush()

        # 5. 创建作业
        from datetime import datetime, timedelta

        now = datetime.now()
        assignment1 = Assignment(
            course_id=course1.id,
            publisher_id=teacher.id,
            title='实验一：ER图设计',
            requirement='根据给定的业务场景，设计ER图并转换为关系模式。\n\n要求：\n1. 实体不少于5个\n2. 关系清晰，标注基数\n3. 标注主键和外键\n4. 满足3NF范式',
            total_score=100.00,
            start_time=now - timedelta(days=14),
            deadline=now + timedelta(days=3),
            late_policy='penalty',
            late_penalty=10.00,
            status='published'
        )
        assignment2 = Assignment(
            course_id=course1.id,
            publisher_id=teacher.id,
            title='实验二：SQL查询练习',
            requirement='完成以下SQL查询：\n\n1. 多表连接查询学生成绩\n2. 使用GROUP BY统计各科平均分\n3. 使用子查询找出最高分学生\n4. 创建视图汇总成绩\n\n提交.sql文件和查询结果截图。',
            total_score=100.00,
            start_time=now - timedelta(days=3),
            deadline=now + timedelta(days=10),
            late_policy='allow',
            status='published'
        )
        assignment3 = Assignment(
            course_id=course1.id,
            publisher_id=teacher.id,
            title='实验三：存储过程与触发器',
            requirement='1. 编写存储过程实现成绩统计\n2. 编写触发器自动记录成绩修改日志\n3. 编写触发器防止删除已提交作业\n4. 测试并提交.sql文件',
            total_score=100.00,
            start_time=now - timedelta(days=30),
            deadline=now - timedelta(days=2),  # 已过期
            late_policy='penalty',
            late_penalty=20.00,
            status='published'
        )
        assignment4 = Assignment(
            course_id=course2.id,
            publisher_id=teacher.id,
            title='需求分析文档',
            requirement='选择一个实际系统（如图书馆管理系统），完成需求分析文档。\n\n内容包括：\n1. 项目背景与目标\n2. 功能需求（用例图）\n3. 非功能需求\n4. 数据流图',
            total_score=100.00,
            start_time=now - timedelta(days=7),
            deadline=now + timedelta(days=14),
            late_policy='allow',
            status='published'
        )
        db.session.add_all([assignment1, assignment2, assignment3, assignment4])
        db.session.flush()

        # 6. 创建部分提交记录（让数据更真实）
        sub1 = Submission(
            assignment_id=assignment1.id,
            student_id=student1.id,
            version_no=1,
            submit_type='text',
            text_content='实体：学生(学号,姓名,年龄,班级)\n课程(课程号,课程名,学分)\n教师(工号,姓名,职称)\n选课(学号,课程号,成绩)\n授课(工号,课程号)',
            submit_time=now - timedelta(days=10),
            is_late=0,
            status='submitted'
        )
        sub2 = Submission(
            assignment_id=assignment1.id,
            student_id=student2.id,
            version_no=1,
            submit_type='text',
            text_content='我的ER图包含了5个实体：Student、Course、Teacher、Enrollment、Teaching...',
            submit_time=now - timedelta(days=8),
            is_late=0,
            status='submitted'
        )
        sub3 = Submission(
            assignment_id=assignment3.id,
            student_id=student1.id,
            version_no=1,
            submit_type='text',
            text_content='DELIMITER $$\nCREATE PROCEDURE calc_grade_stats()\nBEGIN\n  SELECT AVG(score)...\nEND$$\nDELIMITER ;',
            submit_time=now - timedelta(days=3),
            is_late=1,  # 迟交
            status='submitted'
        )
        db.session.add_all([sub1, sub2, sub3])
        db.session.flush()

        # 7. 对已提交的作业打分
        grading1 = Grading(
            submission_id=sub1.id,
            grader_id=teacher.id,
            total_score=88.00,
            comment='ER图设计基本正确，实体划分合理。建议：关系基数标注可以更清晰。',
            status='published',
            graded_at=now - timedelta(days=5)
        )
        grading2 = Grading(
            submission_id=sub2.id,
            grader_id=teacher.id,
            total_score=75.00,
            comment='实体设计有遗漏，缺少弱实体概念。范式分析不完整。',
            status='published',
            graded_at=now - timedelta(days=4)
        )
        db.session.add_all([grading1, grading2])

        # 8. 测试公告
        ann1 = Announcement(
            course_id=course1.id,
            publisher_id=teacher.id,
            title='实验一提交提醒',
            content='请各位同学在截止日期前完成实验一：ER图设计的提交。迟交将扣除10%分数，请务必按时完成。',
            is_pinned=1
        )
        ann2 = Announcement(
            course_id=course1.id,
            publisher_id=teacher.id,
            title='实验三参考答案已发布',
            content='实验三的参考答案和常见问题已在课程资源中发布，请大家对照检查自己的提交。',
            is_pinned=0
        )
        db.session.add_all([ann1, ann2])

        db.session.commit()
        print("测试数据插入完成。")

        # 创建视图（纯 SQL，不含触发器）
        print("\n正在创建数据库视图...")
        view_sqls = [
            # 视图1: 学生成绩总览
            """
            CREATE OR REPLACE VIEW v_student_grade_summary AS
            SELECT
                u.id AS student_id,
                u.real_name AS student_name,
                u.username AS student_no,
                cls.class_name,
                c.course_name,
                c.semester,
                a.id AS assignment_id,
                a.title AS assignment_title,
                a.total_score AS full_score,
                a.deadline,
                s.submit_time,
                s.is_late,
                s.version_no,
                g.total_score AS score,
                g.comment,
                g.graded_at,
                g.status AS grading_status,
                CASE
                    WHEN s.id IS NULL THEN '未提交'
                    WHEN g.status = 'published' THEN '已批改'
                    WHEN s.is_late = 1 THEN '迟交未批'
                    ELSE '已提交未批'
                END AS status_desc
            FROM user u
            JOIN class_info cls ON u.class_id = cls.id
            JOIN course_class cc ON cc.class_id = cls.id
            JOIN course c ON c.id = cc.course_id
            JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
            LEFT JOIN submission s ON s.assignment_id = a.id AND s.student_id = u.id
            LEFT JOIN grading g ON g.submission_id = s.id
            WHERE u.role = 'student' AND u.status = 1
            ORDER BY u.id, a.deadline
            """,
            # 视图2: 课程成绩统计
            """
            CREATE OR REPLACE VIEW v_course_stats AS
            SELECT
                c.id AS course_id,
                c.course_name,
                c.semester,
                COUNT(DISTINCT a.id) AS total_assignments,
                COUNT(DISTINCT s.id) AS total_submissions,
                COUNT(DISTINCT g.id) AS total_graded,
                ROUND(AVG(g.total_score), 1) AS avg_score,
                ROUND(MAX(g.total_score), 1) AS max_score,
                ROUND(MIN(g.total_score), 1) AS min_score
            FROM course c
            LEFT JOIN assignment a ON a.course_id = c.id AND a.status = 'published'
            LEFT JOIN submission s ON s.assignment_id = a.id
            LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
            WHERE c.status = 1
            GROUP BY c.id, c.course_name, c.semester
            """
        ]
        for sql in view_sqls:
            try:
                db.session.execute(db.text(sql))
            except Exception as e:
                print(f"  视图创建异常: {e}")
        db.session.commit()
        print("视图创建完成。")

        # 创建触发器（每个触发器单独执行）
        print("正在创建触发器...")
        triggers = [
            """DROP TRIGGER IF EXISTS trg_submission_before_insert""",
            """CREATE TRIGGER trg_submission_before_insert
               BEFORE INSERT ON submission
               FOR EACH ROW
               BEGIN
                   DECLARE v_deadline DATETIME;
                   SELECT deadline INTO v_deadline FROM assignment WHERE id = NEW.assignment_id;
                   IF NEW.submit_time > v_deadline THEN
                       SET NEW.is_late = 1;
                   END IF;
               END""",
            """DROP TRIGGER IF EXISTS trg_grading_after_update""",
            """CREATE TRIGGER trg_grading_after_update
               AFTER UPDATE ON grading
               FOR EACH ROW
               BEGIN
                   INSERT INTO operation_log (operator_id, action, target_type, target_id, detail, created_at)
                   VALUES (
                       NEW.grader_id,
                       'update_grade',
                       'grading',
                       NEW.id,
                       CONCAT('成绩从 ', OLD.total_score, ' 修改为 ', NEW.total_score),
                       NOW()
                   );
               END""",
            """DROP TRIGGER IF EXISTS trg_submission_before_delete""",
            """CREATE TRIGGER trg_submission_before_delete
               BEFORE DELETE ON submission
               FOR EACH ROW
               BEGIN
                   DECLARE grade_count INT;
                   SELECT COUNT(*) INTO grade_count FROM grading WHERE submission_id = OLD.id;
                   IF grade_count > 0 THEN
                       SIGNAL SQLSTATE '45000'
                       SET MESSAGE_TEXT = '无法删除已批改的提交记录';
                   END IF;
               END""",
            """DROP TRIGGER IF EXISTS trg_assignment_before_delete""",
            """CREATE TRIGGER trg_assignment_before_delete
               BEFORE DELETE ON assignment
               FOR EACH ROW
               BEGIN
                   DECLARE sub_count INT;
                   SELECT COUNT(*) INTO sub_count FROM submission WHERE assignment_id = OLD.id;
                   IF sub_count > 0 THEN
                       SIGNAL SQLSTATE '45000'
                       SET MESSAGE_TEXT = '该作业已有学生提交，无法删除。请先删除所有提交记录';
                   END IF;
               END""",
        ]
        try:
            conn = db.engine.raw_connection()
            cursor = conn.cursor()
            for t in triggers:
                cursor.execute(t)
            conn.commit()
            cursor.close()
            conn.close()
            print("触发器创建完成。")

            # 创建存储过程
            print("正在创建存储过程...")
            procedures = [
                # 存储过程1: 计算最终成绩（含迟交扣分）
                """DROP PROCEDURE IF EXISTS calc_final_score""",
                """CREATE PROCEDURE calc_final_score(
                    IN p_submission_id BIGINT,
                    OUT p_final_score DECIMAL(5,2),
                    OUT p_penalty DECIMAL(5,2),
                    OUT p_message VARCHAR(200)
                )
                BEGIN
                    DECLARE v_raw_score DECIMAL(5,2);
                    DECLARE v_is_late INT;
                    DECLARE v_late_policy VARCHAR(20);
                    DECLARE v_late_penalty DECIMAL(5,2);
                    DECLARE v_total_score DECIMAL(5,2);

                    SELECT g.total_score, s.is_late, a.late_policy, a.late_penalty, a.total_score
                    INTO v_raw_score, v_is_late, v_late_policy, v_late_penalty, v_total_score
                    FROM submission s
                    JOIN assignment a ON s.assignment_id = a.id
                    LEFT JOIN grading g ON g.submission_id = s.id
                    WHERE s.id = p_submission_id;

                    IF v_raw_score IS NULL THEN
                        SET p_final_score = 0;
                        SET p_penalty = 0;
                        SET p_message = '尚未评分';
                    ELSEIF v_is_late = 1 AND v_late_policy = 'penalty' AND v_late_penalty > 0 THEN
                        SET p_penalty = ROUND(v_raw_score * v_late_penalty / 100, 2);
                        SET p_final_score = v_raw_score - p_penalty;
                        IF p_final_score < 0 THEN
                            SET p_final_score = 0;
                        END IF;
                        SET p_message = CONCAT('迟交扣分 ', p_penalty, ' 分');
                    ELSEIF v_is_late = 1 AND v_late_policy = 'deny' THEN
                        SET p_final_score = 0;
                        SET p_penalty = v_raw_score;
                        SET p_message = '不允许迟交，成绩为0';
                    ELSE
                        SET p_final_score = v_raw_score;
                        SET p_penalty = 0;
                        SET p_message = '正常成绩';
                    END IF;
                END""",

                # 存储过程2: 统计课程提交情况
                """DROP PROCEDURE IF EXISTS get_course_stats""",
                """CREATE PROCEDURE get_course_stats(IN p_course_id BIGINT)
                BEGIN
                    SELECT
                        COUNT(DISTINCT a.id) AS total_assignments,
                        COUNT(DISTINCT s.id) AS total_submissions,
                        COUNT(DISTINCT g.id) AS total_graded,
                        ROUND(AVG(g.total_score), 1) AS avg_score,
                        ROUND(MAX(g.total_score), 1) AS max_score,
                        ROUND(MIN(g.total_score), 1) AS min_score,
                        ROUND(SUM(s.is_late) / NULLIF(COUNT(s.id), 0) * 100, 1) AS late_rate
                    FROM assignment a
                    LEFT JOIN submission s ON s.assignment_id = a.id
                    LEFT JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
                    WHERE a.course_id = p_course_id AND a.status = 'published';
                END""",
                """DROP PROCEDURE IF EXISTS rank_students_by_course""",
                """CREATE PROCEDURE rank_students_by_course(IN p_course_id BIGINT)
                BEGIN
                    DECLARE done INT DEFAULT FALSE;
                    DECLARE v_student_id BIGINT;
                    DECLARE v_student_name VARCHAR(50);
                    DECLARE v_username VARCHAR(50);
                    DECLARE v_class_name VARCHAR(100);
                    DECLARE v_avg_score DECIMAL(5,2);
                    DECLARE v_rank INT DEFAULT 0;
                    DECLARE v_prev_score DECIMAL(5,2) DEFAULT -1;
                    DECLARE cur CURSOR FOR
                        SELECT u.id, u.real_name, u.username, cls.class_name,
                               ROUND(AVG(g.total_score), 1) AS avg_score
                        FROM user u
                        JOIN class_info cls ON u.class_id = cls.id
                        JOIN course_class cc ON cc.class_id = cls.id
                        JOIN assignment a ON a.course_id = cc.course_id AND a.status = 'published'
                        JOIN submission s ON s.assignment_id = a.id AND s.student_id = u.id
                        JOIN grading g ON g.submission_id = s.id AND g.status = 'published'
                        WHERE cc.course_id = p_course_id AND u.role = 'student' AND u.status = 1
                        GROUP BY u.id, u.real_name, u.username, cls.class_name
                        ORDER BY avg_score DESC;
                    DECLARE CONTINUE HANDLER FOR NOT FOUND SET done = TRUE;

                    DROP TEMPORARY TABLE IF EXISTS tmp_course_rank;
                    CREATE TEMPORARY TABLE tmp_course_rank (
                        student_name VARCHAR(50),
                        username VARCHAR(50),
                        class_name VARCHAR(100),
                        avg_score DECIMAL(5,2),
                        rank_no INT
                    );

                    OPEN cur;
                    read_loop: LOOP
                        FETCH cur INTO v_student_id, v_student_name, v_username, v_class_name, v_avg_score;
                        IF done THEN
                            LEAVE read_loop;
                        END IF;
                        IF v_avg_score != v_prev_score THEN
                            SET v_rank = v_rank + 1;
                        END IF;
                        INSERT INTO tmp_course_rank VALUES (v_student_name, v_username, v_class_name, v_avg_score, v_rank);
                        SET v_prev_score = v_avg_score;
                    END LOOP;
                    CLOSE cur;

                    SELECT * FROM tmp_course_rank ORDER BY rank_no;
                    DROP TEMPORARY TABLE tmp_course_rank;
                END""",
            ]
            conn = db.engine.raw_connection()
            cursor = conn.cursor()
            for p in procedures:
                cursor.execute(p)
            conn.commit()
            cursor.close()
            conn.close()
            print("存储过程创建完成。")

            # 刷新课程统计汇总表
            print("\n正在刷新课程统计汇总表...")
            refresh_course_stats()
            print("课程统计汇总表刷新完成。")
        except Exception as e:
            print(f"  触发器/存储过程异常: {e}")
        print("\n测试账号：")
        print("  管理员：admin / admin123")
        print("  教师：  teacher1 / teacher123（张老师，教 数据库系统原理 + 软件工程）")
        print("  学生：  2024001 / student123（李四，CS2024A班）")
        print("         2024002 / student123（王五，CS2024A班）")
        print("         2024003 / student123（赵六，CS2024B班）")
        print("\n  作业1（ER图）- 进行中，李四王五已提交")
        print("  作业2（SQL查询）- 进行中，无人提交")
        print("  作业3（存储过程）- 已过期，李四迟交")
        print("  作业4（需求分析）- 进行中（软件工程课）")


if __name__ == '__main__':
    init_database()
