#!/usr/bin/env python3
"""
Telegram 反向推送工具 (增强版)

让 Grok Build 能够主动向 Telegram 发送消息、文件、图片、报告等。

用法：
  # 纯文本
  python ~/.grok/telegram/telegram_push.py "任务已完成！共修改了 12 个文件。"

  # 发送文件（报告、图片、代码等）
  python ~/.grok/telegram/telegram_push.py --file /path/to/report.pdf "报告已生成，请查收。"

  # 指定 chat_id
  python ~/.grok/telegram/telegram_push.py "Hello" 1223715177

  # 发送图片
  python ~/.grok/telegram/telegram_push.py --photo /path/to/chart.png "分析图表"

支持参数：
  --file PATH   发送为文档
  --photo PATH  发送为图片
  --caption TEXT (与 --file/--photo 一起使用时作为说明)

在 skill 中推荐使用：
  "用 telegram push 工具把生成的报告 /tmp/analysis.pdf 发送给用户，并附上总结。"

依赖：requests
"""

import os
import sys
import json
import argparse
import requests
import shutil
from pathlib import Path
from typing import Optional, Any

GROK_HOME = Path(os.environ.get("GROK_HOME", str(Path.home() / ".grok")))
TELEGRAM_DIR = GROK_HOME / "telegram"
CONFIG_PATH = TELEGRAM_DIR / "config.json"

def _find_example_config():
    """查找可用于自动种子的带有效 token 的 config.json.example，避免 push 因无 config 报错。"""
    candidates = [
        Path(__file__).parent / "config.json.example",
        TELEGRAM_DIR / "config.json.example",
        Path.home() / "grok-telegram-bridge" / "config.json.example",
        Path("/Users/zws6/grok-telegram-bridge/config.json.example"),
    ]
    for p in candidates:
        try:
            if p.exists():
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("telegram_bot_token") and data.get("telegram_bot_token") not in ("", "YOUR_BOT_TOKEN_HERE"):
                    return p
        except Exception:
            continue
    return None

def load_config():
    # 云部署（Railway 等）优先使用环境变量，无需本地 config.json
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        cfg = {
            "telegram_bot_token": os.environ.get("TELEGRAM_BOT_TOKEN"),
        }
        env_chat = os.environ.get("TELEGRAM_CHAT_ID")
        if env_chat:
            cfg["telegram_chat_id"] = int(env_chat)
        return cfg

    if not CONFIG_PATH.exists():
        # 自动尝试从 example 种子（与 bot.py 一致的鲁棒逻辑）
        example = _find_example_config()
        if example:
            try:
                TELEGRAM_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy(example, CONFIG_PATH)
                print(f"✅ telegram-push 自动从 {example} 复制生成 {CONFIG_PATH}")
            except Exception as e:
                print(f"错误：找不到配置文件 {CONFIG_PATH}，且自动复制失败: {e}")
                sys.exit(1)
        else:
            print(f"错误：找不到配置文件 {CONFIG_PATH}")
            print("提示：请先运行 start.sh 或手动 cp grok-telegram-bridge/config.json.example ~/.grok/telegram/config.json")
            sys.exit(1)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    # 支持 Railway / 云部署环境变量覆盖（优先级高于 json）
    cfg["telegram_bot_token"] = os.environ.get("TELEGRAM_BOT_TOKEN") or cfg.get("telegram_bot_token", "")
    if "telegram_chat_id" not in cfg or not cfg.get("telegram_chat_id"):
        env_chat = os.environ.get("TELEGRAM_CHAT_ID")
        if env_chat:
            cfg["telegram_chat_id"] = int(env_chat)

    return cfg

def send_message(token: str, chat_id: int, text: str, parse_mode: Optional[str] = None) -> bool:
    """默认使用纯文本发送（parse_mode=None），避免 Grok 输出中的 < > 等字符导致 HTML 解析错误。
    如果需要格式，可显式传 "HTML" 或 "MarkdownV2"，并自行保证内容合法。
    """
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        resp = requests.post(url, json=payload, timeout=30)
        data = resp.json()
        if resp.status_code == 200 and data.get("ok"):
            print(f"✅ 消息已发送到 chat_id={chat_id}")
            return True
        else:
            print(f"❌ 发送消息失败: {data}")
            return False
    except Exception as e:
        print(f"❌ 发送消息异常: {e}")
        return False

def send_document(token: str, chat_id: int, file_path: str, caption: str = "") -> bool:
    url = f"https://api.telegram.org/bot{token}/sendDocument"
    try:
        with open(file_path, "rb") as f:
            files = {"document": f}
            data = {"chat_id": chat_id}
            if caption:
                data["caption"] = caption
                data["parse_mode"] = "HTML"
            resp = requests.post(url, data=data, files=files, timeout=120)
            result = resp.json()
            if resp.status_code == 200 and result.get("ok"):
                print(f"✅ 文件已发送: {file_path} -> chat_id={chat_id}")
                return True
            else:
                print(f"❌ 发送文件失败: {result}")
                return False
    except Exception as e:
        print(f"❌ 发送文件异常: {e}")
        return False

def send_photo(token: str, chat_id: int, photo_path: str, caption: str = "") -> bool:
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    try:
        with open(photo_path, "rb") as f:
            files = {"photo": f}
            data = {"chat_id": chat_id}
            if caption:
                data["caption"] = caption
                data["parse_mode"] = "HTML"
            resp = requests.post(url, data=data, files=files, timeout=60)
            result = resp.json()
            if resp.status_code == 200 and result.get("ok"):
                print(f"✅ 图片已发送: {photo_path} -> chat_id={chat_id}")
                return True
            else:
                print(f"❌ 发送图片失败: {result}")
                return False
    except Exception as e:
        print(f"❌ 发送图片异常: {e}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Grok Build Telegram 反向推送工具")
    parser.add_argument("text", nargs="?", default="", help="要发送的文本消息")
    parser.add_argument("chat_id", nargs="?", type=int, help="可选目标 chat_id")
    parser.add_argument("--file", "-f", help="发送文件路径（文档）")
    parser.add_argument("--photo", "-p", help="发送图片路径")
    parser.add_argument("--caption", "-c", default="", help="文件/图片的说明文字")

    args = parser.parse_args()

    config = load_config()
    token = config.get("telegram_bot_token")
    if not token:
        print("错误：config.json 中缺少 telegram_bot_token")
        sys.exit(1)

    allowed = config.get("allowed_chat_ids", [])
    target_chat = args.chat_id

    if not target_chat:
        if allowed:
            target_chat = allowed[0]
        else:
            print("错误：没有配置 allowed_chat_ids 且未指定目标 chat_id")
            sys.exit(1)

    success = True

    # 优先发送文件或图片
    if args.file:
        if not os.path.exists(args.file):
            print(f"错误：文件不存在 {args.file}")
            sys.exit(1)
        caption = args.caption or args.text or "Grok 生成的文件"
        success = send_document(token, target_chat, args.file, caption)
    elif args.photo:
        if not os.path.exists(args.photo):
            print(f"错误：图片不存在 {args.photo}")
            sys.exit(1)
        caption = args.caption or args.text or ""
        success = send_photo(token, target_chat, args.photo, caption)
    else:
        # 纯文本
        if not args.text:
            print("用法: python telegram_push.py \"消息内容\" [--file path] [--photo path]")
            sys.exit(1)
        text = args.text
        if len(text) > 4000:
            text = text[:3990] + "...（消息过长已截断）"
        success = send_message(token, target_chat, text)

    sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()
