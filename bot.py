# bot.py
"""
Jstart 机器人主入口。

使用 Application 类管理完整启动生命周期（框架初始化、服务初始化、配置校验、
事件处理器绑定、WebUI/微信桥接挂载等，各阶段详见 core/application.py）。

运行方式：
    python bot.py
"""

from core.application import Application

app = Application()

if __name__ == "__main__":
    app.run()


# 系统服务文件备份
# ===================== jstart-chromadb.service =====================
# 存放位置: /etc/systemd/system/jstart-chromadb.service
# 状态: 使用 memory_backend="chromadb" 时需启动此服务
# 保留作为 systemd 配置参考
"""
[Unit]
Description=ChromaDB Docker Container for Jstart
Requires=docker.service
After=docker.service network.target

[Service]
Type=oneshot
RemainAfterExit=true
WorkingDirectory=/home/ecs-user/chromadb-docker
ExecStart=/usr/bin/docker compose up -d
ExecStop=/usr/bin/docker compose down
ExecStartPost=/bin/bash -c 'for i in $(seq 1 30); do curl -sf http://localhost:8000/api/v2/heartbeat && exit 0; sleep 2; done; exit 1'
User=ecs-user
Group=ecs-user

[Install]
WantedBy=multi-user.target
"""

# ===================== jstart.service =====================
# 存放位置: /etc/systemd/system/jstart.service
# 独立运行，无外部服务依赖。使用 chromadb 后端时需同时启动 jstart-chromadb.service。
"""
[Unit]
Description=Jstart QQ Bot (NoneBot2 + OneBot V11)
After=network.target
Wants=docker.service

[Service]
User=ecs-user
Group=ecs-user
WorkingDirectory=/home/ecs-user/jstart
Environment="PATH=/home/ecs-user/jstart/venv/bin:$PATH"
ExecStartPre=/bin/mkdir -p /home/ecs-user/jstart/logs
ExecStart=/home/ecs-user/jstart/venv/bin/python bot.py
Restart=always
RestartSec=5
StandardError=append:/home/ecs-user/jstart/logs/console.error.log

[Install]
WantedBy=multi-user.target
"""
