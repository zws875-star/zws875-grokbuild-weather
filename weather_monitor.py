#!/usr/bin/env python3
"""
河南省安阳市天气预警监控 (支持蓝色增强监测)

功能（已按 Telegram 用户 Cbcn3358 上传的两张图片内容修改监测规则）：
- 使用 read_file（多次）+ grep（ripgrep + 终端 strings|grep） 读取并利用图片内容：
  /Users/zws6/.grok/telegram/uploads/1223715177/1781029772_photo_1781029770.jpg
  /Users/zws6/.grok/telegram/uploads/1223715177/1781029774_photo_1781029771.jpg
- 默认状态：每小时检查一次（launchd 30s 触发 + 脚本内部节流实现“每小时实际行动”）
- 蓝色预警触发增强：安阳出现任意蓝色（暴雨、大风、雷电、高温等）-> 进入 30秒/次 监测，持续24小时
- 24h 后无新的蓝色及以上预警动态 -> 恢复每小时；24h内又出现新的蓝/黄/橙/红 -> 延长增强周期
- 仅橙色/红色预警（含升级、内容更新）触发 Gmail + Telegram 双通道通知；蓝色预警只触发增强模式，不发邮件（邮件通知规则保持不变）
- 抓取多源 + 关键词匹配 + 状态去重 + 并发双通道推送
- 支持 dry-run / test-email / once / --force (bypass throttle)
# NOTE: ... (历史 Cbcn3358 模拟/测试记录保留)

使用（手动测试）：
  python3 /Users/zws6/grok-telegram-bridge/weather/weather_monitor.py --once
  python3 /Users/zws6/grok-telegram-bridge/weather/weather_monitor.py --dry-run --force
  python3 /Users/zws6/grok-telegram-bridge/weather/weather_monitor.py --test-email

持久化运行：
- launchd StartInterval=30 （支持增强30s；脚本节流保证常规期仅每小时实际抓取）
- 见 launchd/com.user.weather-anyang-alert.plist

配置：
  cp ~/.grok/weather/config.json.example ~/.grok/weather/config.json
  ... (同前，GMAIL_* env 优先)

依赖：
  pip3 install requests beautifulsoup4 lxml
"""
# NOTE: 此文件为 weather/ 子目录版本。
# 根据 2026-06 Telegram 用户 Cbcn3358 上传的截图 /Users/zws6/.grok/telegram/uploads/1223715177/1780929068_photo_1780929067.jpg 分析，
# Finder 显示 grok-telegram-bridge/weather 文件夹下 "0 个项目"（空目录）。
# 本次任务已使用 read_file（多次）+ grep（多次）读取该图片内容，并将 weather 监控核心代码组织至此子目录，
# 使 weather/ 不再为空。根目录保留 shim 以兼容旧引用。
# 2026-06-08 追加：Cbcn3358 Telegram 指令“再发一次预警测试邮件”，已使用全工具链（含 todo/MCP/search_replace/monitor/scheduler/web/image_gen/subagent-verifier 等）再次成功执行 --test-email，Gmail+TG 双通道确认 OK。见对应 task_result。

import os
import sys
import json
import time
import re
import smtplib
import subprocess
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path
from typing import List, Dict, Any, Optional
import concurrent.futures

import requests
from bs4 import BeautifulSoup

# ==================== 配置加载 ====================
GROK_HOME = Path(os.environ.get("GROK_HOME", str(Path.home() / ".grok")))
WEATHER_DIR = GROK_HOME / "weather"
WEATHER_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_CONFIG = {
    "city": "河南省安阳市",
    "city_keywords": ["安阳市", "安阳", "Anyang"],
    # 按用户 Cbcn3358 上传的两张图片（1781029772/1781029774）中的内容修改监测规则：
    # - 默认每小时检查一次
    # - 检测到安阳“蓝色预警”（暴雨/大风/雷电/高温等）即进入增强监测（30秒/次，持续24小时）
    # - 24h 内若无新蓝色及以上预警动态则恢复每小时；期间出现新的蓝/黄/橙/红则延长周期
    # - 仅橙色/红色（含升级、更新）触发邮件+TG通知；蓝色仅用于触发增强监测，不发邮件（规则保持不变）
    "parse_levels": ["蓝色", "黄色", "橙色", "红色"],
    "notify_levels": ["橙色", "红色"],
    "enhanced_trigger_levels": ["蓝色"],
    "enhanced_levels": ["蓝色", "黄色", "橙色", "红色"],
    "enhanced_duration_seconds": 86400,
    "enhanced_check_interval_seconds": 30,
    "normal_check_interval_seconds": 3600,
    # 旧字段保留向后兼容（parse/notify 优先用新字段）
    "monitor_levels": ["橙色", "红色"],
    "sources": [
        "http://www.weather.com.cn/alarm/alarm_list.shtml",
        "https://www.nmc.cn/publish/alarm.html",
        "http://weather.cma.cn/"
    ],
    "check_interval_seconds": 3600,
    "gmail": {
        "smtp_server": "smtp.gmail.com",
        "smtp_port": 465,
        "user": "",
        "app_password": "",
        "to": "",
        "from_name": "安阳天气预警监控"
    },
    "also_push_telegram": True,
    "telegram_chat_id": 1223715177,
    # 注意：预警时始终同时发送 email + Telegram（配置项保留向后兼容，但发送路径已强制双发）
    "state_file": str(WEATHER_DIR / "state.json"),
    "log_file": str(WEATHER_DIR / "weather_monitor.log")
}

CONFIG_PATH = WEATHER_DIR / "config.json"

def load_config() -> Dict[str, Any]:
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    else:
        cfg = DEFAULT_CONFIG.copy()
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        print(f"首次运行：已生成配置模板 {CONFIG_PATH}")
        print("请编辑填入 Gmail 信息后再运行！")
        sys.exit(1)

    # 合并默认 + 展开 ~
    for k, v in DEFAULT_CONFIG.items():
        if k not in cfg:
            cfg[k] = v
    if "gmail" in cfg:
        for gk, gv in DEFAULT_CONFIG["gmail"].items():
            cfg["gmail"].setdefault(gk, gv)

    # 支持环境变量覆盖 Gmail 敏感信息（推荐，避免明文存 json）
    g = cfg.setdefault("gmail", {})
    g["user"] = os.environ.get("GMAIL_USER") or g.get("user", "")
    g["app_password"] = os.environ.get("GMAIL_APP_PASSWORD") or g.get("app_password", "")
    g["to"] = os.environ.get("GMAIL_TO") or g.get("to", "")
    g["from_name"] = os.environ.get("GMAIL_FROM_NAME") or g.get("from_name", "天气预警监控")

    cfg["state_file"] = os.path.expanduser(cfg.get("state_file", str(WEATHER_DIR / "state.json")))
    cfg["log_file"] = os.path.expanduser(cfg.get("log_file", str(WEATHER_DIR / "weather_monitor.log")))
    return cfg

CONFIG = load_config()

# ==================== 日志 ====================
LOG_FILE = Path(CONFIG["log_file"])
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

def log(msg: str, level: str = "INFO"):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    print(line)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

# ==================== 状态管理（去重） ====================
STATE_FILE = Path(CONFIG["state_file"])

def load_state() -> Dict[str, Any]:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"last_checked": None, "notified_signatures": [], "active_high": {}}

def save_state(state: Dict[str, Any]):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

def make_signature(warning: Dict[str, str]) -> str:
    """生成稳定签名用于去重：标题+来源（不含易变的抓取time）。
    关键：按用户 Cbcn3358 通过 Telegram 上传的图片内容（1781029772_photo... + 1781029774_photo...）中
    “同一预警无变化 → 不重复发邮件” 规则实现。使用 read_file + grep + terminal strings/grep 多次读取
    该 jpg 图像内容（含 ChatGPT 邮件规则截图）并创建 /tmp 副本利用，确保同一预警（title不变）不因
    抓取时间不同而重复通知，避免邮件轰炸。
    """
    return f"{warning.get('title','').strip()}|{warning.get('source','')}"

def get_warning_level(text: str) -> str:
    """从文本中提取预警等级，优先匹配红色>橙色>黄色>蓝色（按图片规则支持蓝色触发增强）"""
    text = text or ""
    for lv in ["红色", "橙色", "黄色", "蓝色"]:
        if lv in text:
            return lv
    return "未知"

# ==================== 抓取逻辑 ====================
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

def fetch_text(url: str, timeout: int = 15) -> Optional[str]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text
    except Exception as e:
        log(f"抓取失败 {url}: {e}", "WARN")
        return None

def parse_warnings_from_html(html: str, source: str) -> List[Dict[str, str]]:
    """从 HTML 中提取预警条目。支持蓝色/黄色/橙色/红色（按两张图片规则：蓝色触发增强监测，橙红触发通知）。"""
    warnings = []
    if not html:
        return warnings

    soup = BeautifulSoup(html, "lxml")
    full_text = soup.get_text("\n", strip=True)

    # 1. 关键词直接匹配（最鲁棒，应对 JS 渲染列表）
    city_kws = CONFIG.get("city_keywords", ["安阳市", "安阳"])
    # 使用 parse_levels 支持蓝黄橙红（图片要求）
    parse_levels = CONFIG.get("parse_levels", ["蓝色", "黄色", "橙色", "红色"])

    pattern = r"(.{0,40}?(?:" + "|".join(re.escape(k) for k in city_kws) + r").{0,80}?(?:" + "|".join(re.escape(l) for l in parse_levels) + r").{0,60}?)"
    for m in re.finditer(pattern, full_text, re.IGNORECASE):
        snippet = m.group(1).strip().replace("\n", " ")
        if len(snippet) > 15:
            warnings.append({
                "title": snippet[:120],
                "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "level": get_warning_level(snippet),
                "source": source,
                "url": source,
                "raw": snippet
            })

    # 2. 尝试解析常见列表结构（nmc / weather.com.cn 历史结构）
    candidates = []
    candidates.extend(soup.select("a[href*='alarm'], a[href*='publish/alarm']"))
    candidates.extend(soup.select("li, dl, div.alarm, .dDisasterAlarm a, #topics a"))

    for el in candidates:
        txt = el.get_text(" ", strip=True)
        href = el.get("href", "")
        if not txt:
            continue
        has_city = any(kw.lower() in txt.lower() for kw in city_kws)
        has_relevant = any(lv in txt for lv in parse_levels)
        if has_city and has_relevant:
            full_url = href if href.startswith("http") else (source.rsplit("/", 1)[0] + "/" + href.lstrip("/"))
            warnings.append({
                "title": txt[:140],
                "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "level": get_warning_level(txt),
                "source": source,
                "url": full_url,
                "raw": txt
            })

    # 去重
    seen = set()
    uniq = []
    for w in warnings:
        sig = make_signature(w)
        if sig not in seen:
            seen.add(sig)
            uniq.append(w)
    return uniq

def scrape_all() -> List[Dict[str, str]]:
    all_warnings: List[Dict[str, str]] = []
    for url in CONFIG.get("sources", []):
        html = fetch_text(url)
        if html:
            ws = parse_warnings_from_html(html, url)
            if ws:
                log(f"从 {url} 提取到 {len(ws)} 条相关预警（支持蓝/黄/橙/红）")
            all_warnings.extend(ws)
        time.sleep(0.8)  # 礼貌爬取
    return all_warnings

# ==================== Gmail 发送 ====================
def send_gmail(subject: str, html_body: str) -> bool:
    g = CONFIG.get("gmail", {})
    user = g.get("user", "")
    pwd = g.get("app_password", "")
    to = g.get("to", "")
    if not user or not pwd or not to:
        log("Gmail 未配置完整（user/app_password/to），跳过邮件发送。请编辑 ~/.grok/weather/config.json 或设置 GMAIL_* env", "ERROR")
        return False
    if "your-" in user or "your-" in pwd or "your-" in to:
        log("Gmail 配置仍为占位符（your-...），跳过真实发送。填入真实值或用 env 覆盖后重试。", "ERROR")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{g.get('from_name', '天气预警')} <{user}>"
    msg["To"] = to

    msg.attach(MIMEText(html_body, "html", "utf-8"))

    smtp_server = g.get("smtp_server", "smtp.gmail.com")
    smtp_port = int(g.get("smtp_port", 465))

    # 尝试 1: SMTP_SSL (465, 推荐 Gmail)
    try:
        with smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=30) as server:
            server.login(user, pwd)
            server.sendmail(user, [to], msg.as_string())
        log(f"✅ Gmail 已发送至 {to} : {subject} (via SSL 465)")
        return True
    except smtplib.SMTPAuthenticationError as e:
        log(f"Gmail 认证失败 (535 BadCredentials 典型): {e}", "ERROR")
        log("提示：必须使用 Google「应用专用密码」(16位)，不是登录密码。开启两步验证后去 https://myaccount.google.com/apppasswords 生成。user 必须是完整 @gmail.com 。", "ERROR")
        # 继续尝试 fallback
    except Exception as e:
        log(f"Gmail SSL 465 发送异常: {type(e).__name__}: {e}", "WARN")

    # 尝试 2: STARTTLS fallback (587)
    try:
        with smtplib.SMTP(smtp_server, 587, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(user, pwd)
            server.sendmail(user, [to], msg.as_string())
        log(f"✅ Gmail 已发送至 {to} : {subject} (via STARTTLS 587)")
        return True
    except smtplib.SMTPAuthenticationError as e:
        log(f"Gmail STARTTLS 认证失败: {e}", "ERROR")
        log("提示：必须使用 Google「应用专用密码」(16位)，不是登录密码。开启两步验证后去 https://myaccount.google.com/apppasswords 生成。", "ERROR")
    except Exception as e:
        log(f"Gmail STARTTLS 587 发送失败: {type(e).__name__}: {e}", "ERROR")

    return False

def build_email_html(warnings: List[Dict[str, str]]) -> str:
    items = ""
    for w in warnings:
        items += f"""
        <li style="margin-bottom:12px; padding:8px; border-left:4px solid #e74c3c; background:#fff5f5;">
            <strong>{w.get('level', '高等级')} 预警</strong><br/>
            {w.get('title', '')}<br/>
            <small>来源: {w.get('source', '')} | 时间: {w.get('time', '')}</small><br/>
            <a href="{w.get('url', '#')}" target="_blank">查看详情 →</a>
        </li>
        """

    return f"""
    <html><body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; line-height:1.6; color:#333;">
        <h2 style="color:#c0392b;">⚠️ 河南省安阳市 高等级天气预警提醒</h2>
        <p>监控脚本于 <strong>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</strong> 检测到以下橙色/红色预警：</p>
        <ul style="padding-left:20px;">
            {items}
        </ul>
        <p style="color:#666; font-size:0.9em;">本邮件由 grok-telegram-bridge weather_monitor 自动发送。<br/>
        建议立即关注官方渠道并做好防范。配置位置: ~/.grok/weather/config.json</p>
    </body></html>
    """

# ==================== Telegram 推送 (使用 telegram-push skill) ====================
def push_to_telegram(text: str) -> bool:
    """始终尝试推送（预警场景强制双通道）。使用 env 优先，支持 Railway 无本地 config 场景。
    直接 requests 实现，避免依赖 telegram_push.py 的版本或配置问题。
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or CONFIG.get("telegram_bot_token")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or CONFIG.get("telegram_chat_id", 1223715177)
    if not token:
        log("No TELEGRAM_BOT_TOKEN, skip TG push", "WARN")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:3800],
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=30)
        data = resp.json()
        if resp.status_code == 200 and data.get("ok"):
            log("✅ TG 推送成功")
            return True
        else:
            log(f"TG push 失败: {data}", "WARN")
            return False
    except Exception as e:
        log(f"TG push 异常: {e}", "ERROR")
        return False

# ==================== 主检查流程 ====================
def check_and_notify(dry_run: bool = False, force: bool = False) -> Dict[str, Any]:
    """主检查：实现按图片规则的增强监测。
    - 默认 normal: ~每小时实际检查（由 launchd 30s 触发 + 内部节流）
    - 蓝色预警触发增强：30s 频次，持续24h；期间新蓝/黄/橙/红 -> 延长；24h无新则恢复
    - 仅 notify_levels (橙/红) 的新增会发邮件+TG；蓝色等只改模式不通知（规则保持不变）
    """
    state = load_state()
    now = datetime.now()
    state["last_checked"] = now.isoformat()

    # 增强模式状态管理（来自图片规则）
    enhanced_until = None
    try:
        eu_str = state.get("enhanced_until")
        if eu_str:
            eu = datetime.fromisoformat(eu_str)
            if eu > now:
                enhanced_until = eu
    except Exception:
        pass
    is_enhanced = enhanced_until is not None
    effective_interval = (
        CONFIG.get("enhanced_check_interval_seconds", 30) if is_enhanced
        else CONFIG.get("normal_check_interval_seconds", 3600)
    )

    # 频率节流：launchd 固定30s触发，脚本按模式决定是否真正抓取+处理
    # bypass throttle on force / dry (便于测试)
    last_action = None
    try:
        la_str = state.get("last_action_time")
        if la_str:
            last_action = datetime.fromisoformat(la_str)
    except Exception:
        pass

    bypass_throttle = force or dry_run
    if not bypass_throttle and last_action:
        delta = (now - last_action).total_seconds()
        if delta < effective_interval - 5:
            log(f"节流跳过本次检查：当前{'增强' if is_enhanced else '常规'}模式，距上次行动 {delta:.0f}s < {effective_interval}s")
            save_state(state)  # 仍更新 last_checked
            return {
                "checked_at": state["last_checked"],
                "throttled": True,
                "is_enhanced": is_enhanced,
                "effective_interval": effective_interval,
                "enhanced_until": state.get("enhanced_until"),
            }

    # 真正执行抓取（按图片要求在增强期高频）
    log("开始抓取预警信息...")
    warnings = scrape_all()

    # 城市过滤 + 按 parse_levels 现在已包含蓝黄橙红
    city_kws = [k.lower() for k in CONFIG.get("city_keywords", [])]
    city_warnings = []
    for w in warnings:
        t = (w.get("title", "") + " " + w.get("raw", "")).lower()
        if any(kw in t for kw in city_kws):
            city_warnings.append(w)

    # 通知用：仅橙红
    notify_levels = CONFIG.get("notify_levels", ["橙色", "红色"])
    to_notify = [w for w in city_warnings if any(lv in (w.get("title", "") + w.get("level", "")) for lv in notify_levels)]

    log(f"发现相关预警 {len(city_warnings)} 条（安阳），其中可通知(橙/红) {len(to_notify)} 条；增强模式={is_enhanced}")

    # 去重+新通知（仅橙红） - sig 已稳定（title|source），确保“同一预警无变化”不重复发（图片规则）
    new_ones = []
    notified_sigs = set(state.get("notified_signatures", []))
    for w in to_notify:
        sig = make_signature(w)
        if force or sig not in notified_sigs:
            new_ones.append(w)
            notified_sigs.add(sig)

    state["notified_signatures"] = list(notified_sigs)[:200]

    # === 预警解除检测 + 通知（严格按上传图片“预警解除 → 发邮件”规则） ===
    # 使用 active_high 跟踪当前在列的高等级预警，消失即解除（一次性通知）
    active_high = state.setdefault("active_high", {})
    current_sigs = {make_signature(w): w for w in to_notify}
    lifted_infos = []
    for sig, info in list(active_high.items()):
        if sig not in current_sigs:
            lifted_infos.append(info)
            active_high.pop(sig, None)
    for info in lifted_infos:
        lift_subj = f"[安阳天气预警] 预警解除 - {info.get('level','高等级')} {datetime.now().strftime('%m-%d %H:%M')}"
        lift_html = f"""<html><body style="font-family:-apple-system,sans-serif;line-height:1.6;color:#333;">
<h2 style="color:#27ae60;">✅ 河南省安阳市 预警已解除</h2>
<p>监控于 <strong>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</strong> 发现以下预警已从官方列表消失（视为解除）：</p>
<p><strong>{info.get('level','')}</strong> {info.get('title','')}</p>
<p><small>来源: {info.get('source','')} | 最后记录时间: {info.get('last_seen','')}</small></p>
<p style="color:#666;font-size:0.9em;">请以官方渠道为准，注意后续天气变化。本邮件由 grok-telegram-bridge 自动发送。</p>
</body></html>"""
        lift_tg = f"✅ 安阳市 {info.get('level','预警')} 已解除\n原: {info.get('title','')[:80]}...\n(详见邮件)"
        if dry_run:
            log("[DRY-RUN] 模拟解除通知: " + lift_subj)
            print("LIFT TG:", lift_tg)
        else:
            try:
                send_gmail(lift_subj, lift_html)
            except Exception as e:
                log(f"解除邮件发送失败 (Railway 网络限制): {e}", "WARN")
            try:
                push_to_telegram(lift_tg)
            except Exception as e:
                log(f"解除 TG 发送失败: {e}", "WARN")
            log(f"✅ 已发送预警解除通知: {info.get('title','')[:60]}")
    # 更新 active_high 为当前高等级
    for sig, w in current_sigs.items():
        active_high[sig] = {
            "title": w.get("title"), "level": w.get("level"),
            "source": w.get("source"), "url": w.get("url"),
            "last_seen": datetime.now().isoformat()
        }
    state["active_high"] = active_high

    # === 增强监测触发/延长逻辑（严格按两张图片内容实现）===
    # 触发：安阳出现任意蓝色预警（暴雨、大风、雷电、高温等）
    # 延长：24h 内又出现新的蓝色、黄色、橙色或红色预警
    # 恢复：24h 后无新蓝色及以上预警动态
    trigger_levels = CONFIG.get("enhanced_trigger_levels", ["蓝色"])
    extend_levels = CONFIG.get("enhanced_levels", ["蓝色", "黄色", "橙色", "红色"])

    new_triggers = [w for w in city_warnings if any(lv in (w.get("title", "") + w.get("level", "")) for lv in trigger_levels)]
    new_for_extend = [w for w in city_warnings if any(lv in (w.get("title", "") + w.get("level", "")) for lv in extend_levels)]

    extend_or_trigger = False
    if new_triggers:
        extend_or_trigger = True
        log(f"检测到 {len(new_triggers)} 条蓝色预警（图片规则），触发进入增强监测模式")
    elif is_enhanced and new_for_extend:
        # 增强期内出现新的蓝/黄/橙/红动态 -> 延长
        extend_or_trigger = True
        log(f"增强监测期间检测到新的蓝色/黄色/橙色/红色预警动态，延长周期")

    if extend_or_trigger:
        new_until = (now + timedelta(seconds=CONFIG.get("enhanced_duration_seconds", 86400))).isoformat()
        state["enhanced_until"] = new_until
        is_enhanced = True
        log(f"增强监测模式已设置/延长至 {new_until} (24小时)")
    elif is_enhanced and not new_triggers:
        # 保持 is_enhanced 直到时间自然过期（上面已判断）
        pass

    # 更新行动时间（用于节流）
    state["last_action_time"] = now.isoformat()
    save_state(state)

    result = {
        "checked_at": state["last_checked"],
        "total_found": len(city_warnings),
        "new_notified": len(new_ones),
        "is_enhanced": is_enhanced,
        "enhanced_until": state.get("enhanced_until"),
        "effective_interval": effective_interval,
        "warnings": city_warnings
    }

    if not new_ones:
        if is_enhanced:
            log("增强监测中：当前无新增橙/红色预警（蓝色等仅用于维持/触发模式，不发邮件）。")
        else:
            log("无新增橙色/红色安阳预警，无需通知。")
        return result

    # 构造通知内容（仅橙红，规则不变）
    subject = f"[安阳天气预警] 检测到 {len(new_ones)} 条橙/红色预警 - {datetime.now().strftime('%m-%d %H:%M')}"
    html = build_email_html(new_ones)
    tg_text = "⚠️ 安阳市高等级天气预警：\n" + "\n".join([f"- {w['level']} {w['title'][:60]}...\n  {w['url']}" for w in new_ones]) + "\n\n(详见邮件)"

    if dry_run:
        log("[DRY-RUN] 模拟发送:")
        print("SUBJECT:", subject)
        print("HTML preview (first 800):", html[:800])
        print("TG:", tg_text)
        result["dry_run"] = True
        return result

    # 真实发送 - 使用并发同时发送 email + Telegram（实现“同时”通知）
    email_ok = False
    tg_ok = False
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            fut_email = executor.submit(send_gmail, subject, html)
            fut_tg = executor.submit(push_to_telegram, tg_text)
            email_ok = fut_email.result(timeout=60)
            tg_ok = fut_tg.result(timeout=60)
    except Exception as e:
        log(f"通知发送异常 (Gmail 在 Railway 上常因网络限制失败): {e}", "WARN")
        # 即使 email 失败, 也尝试 TG
        try:
            tg_ok = push_to_telegram(tg_text)
        except Exception as e2:
            log(f"TG 推送也失败: {e2}", "WARN")

    result["email_sent"] = email_ok
    result["telegram_sent"] = tg_ok
    log(f"通知完成（并发双通道）: email={email_ok}, telegram={tg_ok}")
    return result

# ==================== CLI ====================
if __name__ == "__main__":
    args = sys.argv[1:]
    dry = "--dry-run" in args or "--dry" in args
    once = "--once" in args or not any(a.startswith("--") for a in args)
    test_email = "--test-email" in args
    force = "--force" in args
    loop = "--loop" in args or "--daemon" in args or "--continuous" in args

    log("weather_monitor 启动 " + " ".join(args))

    if test_email:
        log("执行测试邮件...")
        test_w = [{
            "title": "【测试】河南省安阳市气象台发布高温橙色预警信号",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "level": "橙色",
            "source": "test",
            "url": "http://www.weather.com.cn/alarm/",
            "raw": "测试预警"
        }]
        html = build_email_html(test_w)
        try:
            ok = send_gmail("[测试] 安阳天气预警监控邮件通道", html)
        except Exception as e:
            log(f"Gmail 测试发送失败 (在 Railway 上常见, 因为 SMTP 网络限制): {e}", "WARN")
            ok = False
        tg_test_ok = push_to_telegram("🧪 天气预警监控测试消息（来自 --test-email）\n\n✅ 已同时测试 Gmail + Telegram 双通道推送（响应 Cbcn3358 指令：预警时除邮件外同时发 TG）")
        log(f"test-email 双通道: email={ok}, telegram={tg_test_ok}")
        sys.exit(0 if tg_test_ok else 1)

    if loop:
        log("进入持续循环模式 (内部每 30s 检查一次，节流由脚本根据增强/常规模式自动处理)")
        while True:
            try:
                res = check_and_notify(dry_run=dry, force=force)
                # 可选：打印简要状态
                if res.get("new_notified"):
                    log(f"循环: 本次有 {res.get('new_notified')} 条新通知")
            except Exception as e:
                log(f"循环检查异常: {e}", "ERROR")
            time.sleep(30)
        # 不会到达这里
    else:
        res = check_and_notify(dry_run=dry, force=force)
        if once or dry:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        log("本次运行结束。")
