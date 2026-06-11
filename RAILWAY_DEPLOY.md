# Railway 部署指南 - 安阳市天气预警监控

## 已准备好的文件
- `Dockerfile`: 使用 Python 3.12 官方镜像，完全绕过 Railway 默认构建的 mise 问题。
- `runtime.txt`: 备用 Python 版本锁定（Dockerfile 优先）。
- `.dockerignore`: 加速构建。
- `Procfile`: 可用于非 Docker 部署（worker 模式）。
- `requirements.txt`: 依赖。
- `weather/weather_monitor.py`: 主程序，支持 `--loop` 持续运行。
- `telegram_push.py`: 已支持 `TELEGRAM_BOT_TOKEN` 和 `TELEGRAM_CHAT_ID` 环境变量。

## 部署步骤

1. **确保代码已推送到 GitHub**
   - 你的仓库：https://github.com/zws875-star/zws875-grokbuild-weather.git
   - 包含 Dockerfile、requirements.txt、Procfile、weather/ 目录等。

2. **在 Railway 创建/更新项目**
   - 登录 https://railway.app
   - New Project → Deploy from GitHub Repo
   - 选择 `zws875-grokbuild-weather`
   - Railway 会自动检测 Dockerfile 并使用它构建（推荐）。

3. **设置环境变量**（必须，Settings → Variables）
   添加以下变量（点击 "Add Variable"）：

   - `GMAIL_USER` = 你的完整 Gmail 地址（例如 user@gmail.com）
   - `GMAIL_APP_PASSWORD` = 16 位应用专用密码（从 https://myaccount.google.com/apppasswords 生成，必须开启两步验证）
   - `GMAIL_TO` = 接收预警的邮箱地址
   - `TELEGRAM_BOT_TOKEN` = 你的 Telegram Bot Token（从 @BotFather 获取）
   - `TELEGRAM_CHAT_ID` = 1223715177（或你的 chat_id，可从 bot 回复中获取）
   - `GMAIL_FROM_NAME` = 安阳天气预警监控（可选）

   **提示**：这些变量会覆盖脚本中的默认值和任何本地 config.json。

4. **添加持久化 Volume**（强烈推荐，避免重复通知）
   - 在服务页面点击 "Volumes" → "Add Volume"
   - Mount Path: `/root/.grok`
   - 这会持久化 `state.json`（去重已发送的预警记录）和日志。
   - 脚本默认使用 `GROK_HOME=/root/.grok`（已在 Dockerfile 中设置）。

5. **服务类型**
   - 在服务设置中，将类型设置为 **Worker**（Background Worker）。
   - 不要设置为 Web Service（因为这是后台循环任务，不是 HTTP 服务）。
   - 启动命令会自动使用 Dockerfile 中的 CMD：`python -u weather/weather_monitor.py --loop`

6. **部署**
   - 保存变量和 Volume 后，点击 "Deploy" 或等待自动触发。
   - 构建应该使用 Dockerfile，绕过之前的 mise Python 安装错误。
   - 部署成功后，服务状态应显示 "在线的" 或 Running。

7. **查看日志和验证**
   - 在 Railway 面板点击服务 → "Logs" 查看实时输出。
   - 预期日志：
     - `weather_monitor 启动 --loop`
     - `进入持续循环模式...`
     - 抓取结果："无新增橙色/红色安阳预警" 或检测到预警时的通知日志。
   - 测试：
     - 使用 Railway 的 "Exec" 或终端功能运行：
       `python weather/weather_monitor.py --test-email`
     - 检查是否收到测试邮件和 Telegram 消息（双通道）。

8. **监控和维护**
   - 日志全在 Railway 面板。
   - 状态文件持久化在 Volume 中。
   - 如需更新代码：推送 GitHub → Railway 自动 redeploy。
   - 停止：暂停服务或删 Volume（谨慎）。
   - 本地测试仍可用原来的 launchd 或 `python weather/weather_monitor.py --once --dry-run`。

## 常见问题排查

- **构建失败（类似之前 mise 错误）**：确保使用 Dockerfile（Railway 应自动检测）。如果仍用 buildpack，手动在服务设置中指定 "Dockerfile" 作为构建方式。
- **Gmail 535 错误**：检查 `GMAIL_APP_PASSWORD` 是否正确（必须是应用专用密码，不是登录密码），并确认开启了两步验证。
- **重复发送预警**：确认 Volume 已正确挂载到 `/root/.grok`，state.json 持久化。
- **没有 TG 推送**：检查 `TELEGRAM_BOT_TOKEN` 和 `TELEGRAM_CHAT_ID` 是否正确设置。
- **脚本未循环**：确认服务是 Worker 类型，且使用的是 Dockerfile CMD（不是 Procfile 中的 --once）。
- **权限/路径问题**：Dockerfile 已创建 /root/.grok 目录。

## 与原本地部署的区别

- 原本地使用 launchd + ~/.grok 目录。
- Railway 使用容器 + Volume + 环境变量，完全云端运行。
- 功能完全一致：按图片规则增强监测、双通道通知（Gmail + TG）、去重等。
- 优势：无需一直开本地电脑，24/7 运行。

## 进一步扩展

- 如果想通过 Telegram 远程控制这个监控（例如手动触发检查），可以结合主 bridge 项目（grok-telegram-bridge）的 MCP 或 bot 功能。
- 生成图片/视频等其他任务：主 bridge 仍建议本地运行（或单独部署），因为涉及完整 Grok 工具链和本地文件系统。天气监控独立后，主 bridge 可以专注交互任务。
- 监控 Railway 用量：免费额度有限，注意 CPU/内存（此脚本很轻量）。

如果部署后有新错误，贴日志或截图，我继续帮你调试。

祝部署顺利！天气预警现在应该在云端稳定跑了。