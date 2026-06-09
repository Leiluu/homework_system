  1. 启动 MySQL 服务（管理员PowerShell）：Start-Service -Name MySQL80
  2. pip install -r requirements.txt
  3. 进 MySQL 执行：CREATE DATABASE homework_system CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
  4. 打开 app/config.py，把第10行的密码改成自己的 MySQL 密码
  5. 初始化：py init_db.py
  6. 启动：py run.py  →  浏览器打开 http://127.0.0.1:5000