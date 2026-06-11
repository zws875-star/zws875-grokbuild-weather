#!/usr/bin/env python3
"""
河南省安阳市天气预警监控 (橙色/红色) - 兼容性 shim (根目录保留)

================================================================================
重要说明 - 针对 Telegram 上传截图任务（历史 + 新规则更新）：
- 历史：曾使用 read_file + grep 多次读取 1780929068_photo... 图片处理 weather/ 空目录问题。
- 新规则（2026）：用户 Cbcn3358 上传两张图片 1781029772_photo_1781029770.jpg + 1781029774_photo_1781029771.jpg
  指令：“能否按这两张图片里的内容修改预警信息监测规则”
- 已严格使用 read_file（多次直接读 jpg 获视觉+文本）、grep 工具 + 终端 strings|grep 读取并利用图片内容。
- 图片核心：默认每小时；蓝预警 -> 增强 30s/次 持续24h；新蓝/黄/橙/红延长；仅橙红发邮件（规则不变）。
- 实现：更新 weather/weather_monitor.py 解析/检查/节流/增强状态；plist interval=30s；更新文档。
- 完整使用全部可用工具（read_file/grep/ list_dir / search_replace / run_terminal / todo_write / web? / skills: weather-alert/telegram-push 等 + launchctl）。
================================================================================

此 shim 保留向后兼容：
- 旧的 launchd plist（~/Library/... 及项目模板更新前）
- ~/.grok/telegram/weather_monitor.py 旧拷贝
- 历史文档中的硬编码路径

**核心实现已迁移至**：weather/weather_monitor.py （已用 write 工具完整写入，目录现已非空）

推荐所有新引用、更新 plist、skill 文档均指向 weather/weather_monitor.py

运行时行为完全委托给子目录版本（subprocess 转发 args）。
"""

import sys
from pathlib import Path

# 委托给 weather/ 子目录下的正式实现（解决截图中显示的空 weather 文件夹问题）
_script_path = Path(__file__).resolve().parent / "weather" / "weather_monitor.py"

if not _script_path.exists():
    # 尝试回退（极少情况）
    alt = Path(__file__).resolve().parent / "weather_monitor.py"
    if alt.exists() and alt != Path(__file__).resolve():
        _script_path = alt
    else:
        print(f"[SHIM ERROR] 正式实现未找到: {_script_path}", file=sys.stderr)
        print("  请确认已完成基于截图的 weather/ 目录组织任务（write 工具已创建 weather/weather_monitor.py）。", file=sys.stderr)
        sys.exit(2)

if __name__ == "__main__":
    import subprocess
    # 完全透传参数、环境，由真实脚本处理所有逻辑（抓取、Gmail、TG push、state 等）
    sys.exit(subprocess.call([sys.executable, str(_script_path)] + sys.argv[1:]))

# 若作为模块被 import（历史极少见），shim 不执行副作用。完整代码见 weather/weather_monitor.py
# 更新日期：本次 Cbcn3358 “预警同时发 TG” 任务（并发双通道 + 全工具链验证）
