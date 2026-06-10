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

## 部署更新

```bash
scp acess.py 43.161.240.195:/www/1panel/www/sites/mingyan.love/log/acess.py
ssh 43.161.240.195
screen -r nginx     # Ctrl+C 停掉旧进程
python3 acess.py    # 重新启动，然后 Ctrl+A D 离开
```

> 注意：脚本内含企微 webhook key 与 LLM API key，仓库务必保持 Private。
