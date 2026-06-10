# -*- coding: utf-8 -*-
import time
import os
import sys
import json
import re
import threading
from collections import defaultdict, Counter

import requests

# ================== 基础配置 ==================

# 监听的日志文件路径
log_file_path = '/www/1panel/www/sites/mingyan.love/log/access.log'

# 微信推送接口URL
webhook_url = 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=11697f43-e5ad-492d-ba45-b09cd64c08e4'

# ================== LLM 配置 ==================

LLM_BASE_URL = 'https://new.apikuai.com/v1'
LLM_API_KEY = 'sk-3hoPigCD2AGyUvdop7mciimmikU5CIrCUDKCtfk42IQOOYWo'
LLM_MODEL = 'gpt-5.5'

# 每天生成日报的时间（24小时制 HH:MM，服务器本地时间）
DAILY_REPORT_TIME = '22:30'

# ================== 实时告警规则 ==================

# UA 命中规则（正则，任意命中即触发）——她的设备
UA_PATTERNS = [
    r'CPU iPhone OS 18_7',                                   # 她的 iPhone
    r'CPU iPhone OS 26_2_1',
    r'Feishu',
    r'Mac OS X 10_15_7\).*Version/26\.5.*Safari/605',        # 她的 Mac Safari
]

# UA 是否忽略大小写
UA_IGNORE_CASE = True

# 路径命中规则
PATH_KEYWORD = '/moment'

# 同一 IP 同一命中原因的告警冷却（秒），避免她连续浏览时刷屏
ALERT_COOLDOWN_SECONDS = 300

# 静态资源后缀（实时告警和日报都忽略）
STATIC_EXT = ('.js', '.css', '.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg',
              '.ico', '.woff', '.woff2', '.ttf', '.map', '.avif')

# ================== 日报规则 ==================

# 自己的运维/代理出口 IP 前缀（日报中标记为“自己人”，不重点分析）
OWN_IP_PREFIXES = (
    '185.220.236.', '185.220.239.', '154.12.', '154.31.',
    '203.175.12.', '209.9.200.',
)

# 明显的爬虫 UA 关键字
BOT_UA_KEYWORDS = (
    'bot', 'spider', 'crawler', 'curl', 'python', 'wget', 'facebookexternalhit',
    'meta-externalagent', 'networkingextension', 'go-http-client', 'okhttp',
)

# ================== END 配置 ==================


LOG_PATTERN = re.compile(
    r'(\S+) - - \[(.*?)\] "(.*?)" (\d+) (\d+) "(.*?)" "(.*?)"')

_last_alert = {}  # (ip, reason) -> last ts


def send_wechat_message(content):
    """推送文本到企业微信群机器人，超长自动分段（text 限 2048 字节）。"""
    chunks = []
    cur = ''
    for line in content.split('\n'):
        if len((cur + line + '\n').encode('utf-8')) > 1800:
            chunks.append(cur)
            cur = ''
        cur += line + '\n'
    if cur.strip():
        chunks.append(cur)

    for i, chunk in enumerate(chunks):
        payload = {"msgtype": "text", "text": {"content": chunk}}
        try:
            response = requests.post(webhook_url, json=payload,
                                     headers={'Content-Type': 'application/json'},
                                     timeout=10)
            if response.status_code == 200:
                print(f"消息推送成功 ({i + 1}/{len(chunks)})")
            else:
                print(f"消息推送失败: {response.text}")
        except Exception as e:
            print(f"推送异常: {str(e)}")
        if len(chunks) > 1:
            time.sleep(1)


def is_ua_match(user_agent):
    flags = re.IGNORECASE if UA_IGNORE_CASE else 0
    for pattern in UA_PATTERNS:
        if re.search(pattern, user_agent, flags):
            return True, pattern
    return False, None


def is_static(path):
    return path.split('?')[0].lower().endswith(STATIC_EXT)


def check_log_line(line):
    if "HTTP/2.0" not in line:
        return False, None
    try:
        match = LOG_PATTERN.match(line)
        if not match:
            return False, None

        ip, timestamp, request, status_code, _size, referer, user_agent = \
            match.group(1), match.group(2), match.group(3), match.group(4), \
            match.group(5), match.group(6), match.group(7)

        # 静态资源不告警
        parts = request.split()
        req_path = parts[1] if len(parts) >= 2 else request
        if is_static(req_path):
            return False, None

        ua_match, ua_pattern = is_ua_match(user_agent)
        path_match = PATH_KEYWORD in request

        if not (ua_match or path_match):
            return False, None

        reason = f"UA命中({ua_pattern})" if ua_match else "路径命中"

        # 冷却：同 IP 同原因 N 秒内只报一次
        key = (ip, reason)
        now = time.time()
        if now - _last_alert.get(key, 0) < ALERT_COOLDOWN_SECONDS:
            return False, None
        _last_alert[key] = now

        info = {
            "ip": ip,
            "timestamp": timestamp,
            "request": request,
            "status_code": status_code,
            "referer": referer,
            "user_agent": user_agent,
            "hit_reason": reason,
        }
        return True, info
    except Exception as e:
        print(f"解析日志出错: {str(e)}")
        return False, None


_geo_cache = {}  # ip -> (location, ts)
GEO_CACHE_SECONDS = 86400


def geo_lookup_one(ip):
    """查询单个 IP 归属地，带 24h 缓存，失败返回'未知'。"""
    now = time.time()
    cached = _geo_cache.get(ip)
    if cached and now - cached[1] < GEO_CACHE_SECONDS:
        return cached[0]
    try:
        resp = requests.get(
            f'http://ip-api.com/json/{ip}'
            '?fields=status,country,regionName,city,isp&lang=zh-CN',
            timeout=5)
        d = resp.json()
        if d.get('status') == 'success':
            loc = f"{d.get('country', '')} {d.get('regionName', '')} {d.get('city', '')}".strip()
            isp = d.get('isp', '')
            if isp:
                loc += f"（{isp}）"
            _geo_cache[ip] = (loc, now)
            return loc
    except Exception as e:
        print(f"IP归属地查询失败 {ip}: {e}")
    return '未知'


def format_message(info):
    location = geo_lookup_one(info['ip'])
    return f"""🚨 HTTP/2 访问命中告警（{info['hit_reason']}）

IP地址: {info['ip']}
归属地: {location}
访问时间: {info['timestamp']}
请求: {info['request']}
状态码: {info['status_code']}
来源: {info['referer']}
User-Agent: {info['user_agent']}
（同IP同类告警 {ALERT_COOLDOWN_SECONDS // 60} 分钟内不重复）
"""


# ================== 每日 LLM 日报 ==================

def device_label(ua):
    ua_l = ua.lower()
    for kw in BOT_UA_KEYWORDS:
        if kw in ua_l:
            return 'Bot/' + kw
    if 'iphone' in ua_l:
        m = re.search(r'iPhone OS (\d+_\d+)', ua)
        return f"iPhone {m.group(1)}" if m else 'iPhone'
    if 'android' in ua_l:
        return 'Android'
    if 'macintosh' in ua_l:
        if 'chrome' in ua_l:
            return 'Mac Chrome'
        if 'firefox' in ua_l:
            return 'Mac Firefox'
        return 'Mac Safari'
    if 'windows' in ua_l:
        return 'Windows'
    if 'linux' in ua_l:
        return 'Linux'
    return ua[:30]


def classify_ip(ip, uas):
    if any(ip.startswith(p) for p in OWN_IP_PREFIXES):
        return 'own'
    her = False
    bot = False
    flags = re.IGNORECASE
    for ua in uas:
        if any(re.search(p, ua, flags) for p in UA_PATTERNS):
            her = True
        if any(kw in ua.lower() for kw in BOT_UA_KEYWORDS):
            bot = True
    if her:
        return 'her'
    if bot:
        return 'bot'
    return 'visitor'


def geo_lookup(ips):
    result = {}
    try:
        resp = requests.post(
            'http://ip-api.com/batch?fields=query,country,regionName,city,isp&lang=zh-CN',
            data=json.dumps(ips[:50]),
            headers={'Content-Type': 'application/json'}, timeout=20)
        for d in resp.json():
            result[d.get('query')] = \
                f"{d.get('country', '')} {d.get('regionName', '')} {d.get('city', '')}".strip()
    except Exception as e:
        print(f"IP归属地查询失败: {e}")
    return result


def collect_today_stats():
    """解析今天的日志，返回结构化访问数据。"""
    today_tag = time.strftime('%d/%b/%Y')
    ips = defaultdict(lambda: {
        "hits": 0, "pages": Counter(), "uas": set(),
        "first": None, "last": None, "trail": []})

    with open(log_file_path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if today_tag not in line:
                continue
            m = LOG_PATTERN.match(line)
            if not m:
                continue
            ip, ts, request, status, _size, referer, ua = m.groups()
            d = ips[ip]
            d["hits"] += 1
            d["uas"].add(ua)
            t = ts.split()[0].split(':', 1)[1]
            if d["first"] is None:
                d["first"] = t
            d["last"] = t
            parts = request.split()
            path = parts[1] if len(parts) >= 2 else request
            if not is_static(path):
                p = path.split('?')[0]
                d["pages"][p] += 1
                if len(d["trail"]) < 60:
                    d["trail"].append(f"{t} {p} ({status})")
    return ips


def build_report_data():
    ips = collect_today_stats()
    geo = geo_lookup(list(ips.keys()))

    her_list, visitor_list, own_hits, bot_hits = [], [], 0, 0
    for ip, d in sorted(ips.items(), key=lambda x: -x[1]["hits"]):
        cls = classify_ip(ip, d["uas"])
        devices = sorted({device_label(u) for u in d["uas"]})
        entry = {
            "ip": ip,
            "归属地": geo.get(ip, '未知'),
            "请求数": d["hits"],
            "时间段": f'{d["first"]}~{d["last"]}',
            "设备": devices,
            "页面": d["pages"].most_common(12),
        }
        if cls == 'her':
            entry["轨迹"] = d["trail"][:60]
            her_list.append(entry)
        elif cls == 'visitor':
            visitor_list.append(entry)
        elif cls == 'own':
            own_hits += d["hits"]
        else:
            bot_hits += d["hits"]

    return {
        "日期": time.strftime('%Y-%m-%d'),
        "她的设备访问(重点)": her_list,
        "其他真实访客": visitor_list[:10],
        "自己人请求数合计": own_hits,
        "爬虫与扫描请求数合计": bot_hits,
    }


def llm_summarize(data):
    system_prompt = (
        "你是网站访问日志分析助手。这个网站是站长为他在意的女生（明岩）做的私人网站。"
        "下面给你今天的访问数据，其中「她的设备访问」是通过她的设备 UA 特征"
        "（iPhone OS 18_7 / Mac Safari 26.5）识别出来的，大概率是她本人。"
        "请用中文写一份给站长看的每日访问汇报：\n"
        "1. 最重要：她今天有没有来？什么时间、用什么设备、从哪里、看了哪些页面、"
        "在哪些页面反复停留（结合轨迹推断她的浏览路径和兴趣点），语气客观但可以温度一点；\n"
        "2. 其他真实访客一两句带过；\n"
        "3. 爬虫扫描量一句带过，有异常（如大量探测敏感路径）才提醒；\n"
        "4. 全文 450 字以内，纯文本不用 markdown，开头用一行「📬 明岩小站日报 日期」。"
        "如果她今天没来，第一句直接说明，并简短汇总其他情况。"
    )
    try:
        resp = requests.post(
            LLM_BASE_URL.rstrip('/') + '/chat/completions',
            headers={'Authorization': 'Bearer ' + LLM_API_KEY,
                     'Content-Type': 'application/json'},
            json={
                "model": LLM_MODEL,
                "temperature": 0.4,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user",
                     "content": json.dumps(data, ensure_ascii=False)},
                ],
            },
            timeout=180)
        body = resp.json()
        return body['choices'][0]['message']['content'].strip()
    except Exception as e:
        print(f"LLM 调用失败: {e}")
        return None


def fallback_report(data):
    """LLM 不可用时的兜底纯文本日报。"""
    lines = [f"📬 明岩小站日报 {data['日期']}（LLM不可用，原始数据）"]
    hers = data["她的设备访问(重点)"]
    if hers:
        for h in hers:
            pages = ' '.join(f"{p}x{c}" for p, c in h["页面"][:8])
            lines.append(
                f"她({h['ip']} {h['归属地']}) {h['时间段']} {h['请求数']}次 "
                f"设备:{'/'.join(h['设备'])} 页面:{pages}")
    else:
        lines.append("今天没有识别到她的设备访问。")
    for v in data["其他真实访客"][:5]:
        pages = ' '.join(f"{p}x{c}" for p, c in v["页面"][:4])
        lines.append(f"访客 {v['ip']} {v['归属地']} {v['请求数']}次 {pages}")
    lines.append(f"自己人请求 {data['自己人请求数合计']} 次，"
                 f"爬虫扫描 {data['爬虫与扫描请求数合计']} 次")
    return '\n'.join(lines)


def run_daily_report():
    print("开始生成每日访问日报...")
    try:
        data = build_report_data()
        report = llm_summarize(data)
        if not report:
            report = fallback_report(data)
        send_wechat_message(report)
        print("日报已推送")
    except Exception as e:
        print(f"日报生成失败: {e}")


def report_scheduler():
    """每天 DAILY_REPORT_TIME 推送一次日报。"""
    last_date = None
    while True:
        now = time.localtime()
        today = time.strftime('%Y-%m-%d', now)
        hhmm = time.strftime('%H:%M', now)
        if hhmm >= DAILY_REPORT_TIME and last_date != today:
            last_date = today
            run_daily_report()
        time.sleep(30)


# ================== 日志监听 ==================

def monitor_log():
    print(f"开始监听日志文件: {log_file_path}")
    print("监听规则:")
    print("- 必须是 HTTP/2.0，且非静态资源")
    print(f"- UA 命中: {UA_PATTERNS}")
    print(f"- 或 路径包含: {PATH_KEYWORD}")
    print(f"- 告警冷却: {ALERT_COOLDOWN_SECONDS}s")
    print(f"- 每日 {DAILY_REPORT_TIME} 推送 LLM 日报")
    print("-" * 50)

    threading.Thread(target=report_scheduler, daemon=True).start()

    while True:
        try:
            with open(log_file_path, "r", encoding="utf-8",
                      errors="replace") as f:
                f.seek(0, 2)
                while True:
                    line = f.readline()
                    if line:
                        line = line.strip()
                        is_match, info = check_log_line(line)
                        if is_match:
                            send_wechat_message(format_message(info))
                    else:
                        # 日志轮转检测：文件被截断或替换则重新打开
                        try:
                            if f.tell() > os.path.getsize(log_file_path):
                                print("检测到日志轮转，重新打开文件")
                                break
                        except OSError:
                            break
                        time.sleep(1)
        except FileNotFoundError:
            print(f"找不到日志文件 {log_file_path}，10秒后重试")
            time.sleep(10)
        except KeyboardInterrupt:
            print("\n监听已停止")
            return
        except Exception as e:
            print(f"发生错误: {str(e)}，5秒后重试")
            time.sleep(5)


if __name__ == "__main__":
    if '--report-now' in sys.argv:
        run_daily_report()
    else:
        monitor_log()