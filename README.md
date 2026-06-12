# server-scripts

mingyan.love 服务器上的运维脚本备份。

## acess.py — Nginx 访问日志监控

- **部署位置**：`43.161.240.195:/www/1panel/www/sites/mingyan.love/log/acess.py`
- **运行方式**：screen 会话 `nginx` 中 `python3 acess.py`（工作目录同上）
- **依赖**：`requests`（目录下有 venv，但实际用系统 python3 运行）

功能：

1. 实时 tail Nginx `access.log`，命中她的设备 UA 或关注路径时发企微告警（带 IP 归属地，同 IP 同原因 5 分钟冷却）
2. 每天 22:30 汇总当天日志，调用 LLM（gpt-5.5）生成日报推送企微群：
   她的访问轨迹单独成段，其余访客/爬虫/自有运维流量归并统计
3. `python3 acess.py --report-now` 可立即生成一次日报用于测试

## miss-cron — 想念定时任务

- **部署位置**：`43.161.240.195:/www/1panel/www/sites/mingyan.love/scripts/miss-cron/`
- **Cron**：每天 **10:00**（Asia/Shanghai）执行 `miss-schedule-daily.sh`，在 **10:00–22:00** 间随机 **两个时刻** 调用想念 API
- **日志**：同目录 `miss-cron.log`
- **凭据**：`miss-cron.env`（chmod 600，勿提交 git）

```bash
# 部署
scp miss-cron/*.sh miss-cron/miss-cron.env.example 43.161.240.195:/www/1panel/www/sites/mingyan.love/scripts/miss-cron/
ssh 43.161.240.195 "chmod +x /www/.../miss-cron/*.sh"

# 手动测试立即想念一次
ssh 43.161.240.195 "/www/1panel/www/sites/mingyan.love/scripts/miss-cron/miss-click.sh"

# 手动测试随机调度（会后台 sleep）
ssh 43.161.240.195 "/www/1panel/www/sites/mingyan.love/scripts/miss-cron/miss-schedule-daily.sh"
```

## 部署更新

```bash
scp acess.py 43.161.240.195:/www/1panel/www/sites/mingyan.love/log/acess.py
ssh 43.161.240.195
screen -r nginx     # Ctrl+C 停掉旧进程
python3 acess.py    # 重新启动，然后 Ctrl+A D 离开
```

> 注意：脚本内含企微 webhook key 与 LLM API key，仓库务必保持 Private。
