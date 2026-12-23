# XGIF · Telegram 动图贴纸机器人

私聊发送公开的 X / Twitter 链接，机器人会提取动图，转成 WebM 视频贴纸并加入个人贴纸包。没有动图时使用视频，也可直接发 MP4、WebM 或 Telegram 动图。

## AI 部署提示词

```text
请在我的 Linux 服务器上用 Docker Compose 部署 https://github.com/LaranjaPeixe/xgif-sticker-bot
按 README 操作，保留已有数据，让我在终端私下输入 Token。检查运行状态，首次部署时只把绑定链接发给我。
```

## 手动部署

准备好 Linux、Docker Compose 和 [@BotFather](https://t.me/BotFather) 创建的机器人 Token。使用 root 或有 Docker 和 sudo 权限的账号。

```bash
git clone https://github.com/LaranjaPeixe/xgif-sticker-bot.git
cd xgif-sticker-bot
bash deploy.sh
docker compose exec -T xgif-sticker-bot python main.py pair
```

首次部署时，打开终端给出的私密链接，点「开始」绑定账号。更新用 `git pull && bash deploy.sh`。

## 常用命令

| 命令 | 功能 |
| --- | --- |
| `/pack` | 查看贴纸包 |
| `/newpack 收藏` | 从下一张贴纸开始新包 |
| `/square` | 切换方形裁剪 |
| `/mode` | 选择画质、均衡、速度或小体积 |
| `/emoji ✨` | 设置贴纸关联的表情 |

## 模块

- [解析](xgif/resolver.py) 提取链接、通过 FxTwitter 获取媒体并下载。
- [转换](xgif/converter.py) 用 FFmpeg 编码无声 VP9 WebM，超过 3 秒时整段加速。
- [机器人](xgif/bot.py) 处理消息、[命令](xgif/commands.py)和[贴纸包](xgif/packs.py)。
- [存储](xgif/store.py) 用 SQLite 保存账号绑定、贴纸包和偏好。

[MIT](LICENSE)
