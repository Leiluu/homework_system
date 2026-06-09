from app import create_app, db

app = create_app()


@app.shell_context_processor
def make_shell_context():
    """flask shell 里可以直接用 db 和模型"""
    from app.models import User, ClassInfo, Course, CourseClass, Assignment, Submission, Grading, OperationLog
    return {
        'db': db,
        'User': User,
        'ClassInfo': ClassInfo,
        'Course': Course,
        'CourseClass': CourseClass,
        'Assignment': Assignment,
        'Submission': Submission,
        'Grading': Grading,
        'OperationLog': OperationLog,
    }


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
