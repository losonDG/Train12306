# Train12306

基于 Python 和 PySide6 的非官方铁路查票与购票任务管理工具。支持官网验证登录、车次多选、起售时间显示、订单状态核对以及星空和海洋主题。

本项目基于 [jeremielwang/12306-ticket-booking](https://github.com/jeremielwang/12306-ticket-booking) 修改，保留原项目的许可说明。请遵守铁路 12306 的使用规则。余票、订单与支付状态以官方平台为准。

## 安装与启动

下载并解压本仓库的 ZIP，进入含有 main.py 的目录。建议使用 Python 3.12。以下命令适用于 macOS。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Apple Silicon Mac 可在安装 ARM64 Python 3.11 或更新版本后运行 `bash rebuild_app.sh` 构建桌面应用。

首次使用请在程序内登录自己的账号。可选通知配置见 `.env.example`，复制为 `.env` 后仅在本机填写。请勿上传登录信息、任务、订单、日志或未脱敏截图。仅查票时无需启动任务。启用自动下单并启动任务可能产生真实订单。

## 📖 使用流程

1. **登录** — 在程序登录页输入账号，点击“在 12306 官网登录”，在弹出的官网页面中自行完成验证
2. **查票** — 选择日期、出发/到达站，查看可用车次
3. **创建任务** — 在"任务"页面新建抢票任务，配置：
   - 出发站、到达站、日期范围
   - 将日期范围设为同一天，点击“查询所选日期全部车次”，在列表中勾选目标车次（包括尚未起售或无票车次）；保存后只监控勾选的车次
   - 对尚未起售的目标车次，程序按 12306 返回的起售时间定期复查，并尽量对齐起售秒发起查询；12306 确认所选席别可订后立即尝试下单。网络延迟、限流和排队会影响实际结果
   - 也可手动填写车次过滤 (如 `G550` 或 `G*,D*`)
   - 席别偏好 (按优先级排列)
   - 乘客选择
   - 是否自动下单
   - 查询间隔最短可设为 0.2 秒；实际频率还受 `rate_limit.requests_per_second`（默认每秒 3 次）和请求耗时限制
4. **启动抢票** — 点击"开始抢票"，程序自动轮询 + 下单
5. **等待通知** — 抢票成功/失败后自动通知

提交响应不明确时，程序会保存一条不含乘客证件或登录凭据的待核对记录，阻止同一
账号再次自动提交。重启后点击“开始抢票”仍会要求先在 12306 官网或 App 核实
未完成订单；只有确认没有待支付或排队订单后，才应在弹窗中同意继续。确认下单
成功后，其他任务也会等待该订单处理完毕。

## 🏗 项目结构

```
Train12306/
├── main.py                     # 应用入口 (GUI / CLI)
├── config/                     # 配置管理
│   ├── settings.py             # SettingsManager 单例
│   ├── config.yaml             # 非敏感配置
│   └── stations.json           # 站名缓存
├── core/                       # 核心业务逻辑
│   ├── api_client.py           # 12306 API 端点封装
│   ├── session_manager.py      # Session 生命周期管理
│   ├── crypto/                 # 旧版密码加密代码
│   ├── captcha/                # 旧版图形验证码代码
│   ├── booking/                # 查票 / 下单引擎
│   ├── monitor/                # 限流器 / 任务监控
│   └── notification/           # 邮件 / 微信通知
├── gui/                        # PySide6 GUI
│   ├── main_window.py          # 主窗口
│   ├── login_page.py           # 登录页
│   ├── official_login_dialog.py # 官方网页登录窗口
│   ├── query_page.py           # 查票页
│   ├── task_page.py            # 任务管理页
│   └── widgets/                # 自定义控件
├── utils/                      # 工具模块
└── tests/                      # 单元测试
```

## ⚠️ 声明

- 本工具仅供**学习研究**使用，请勿用于商业用途
- 使用本工具产生的任何法律后果由使用者自行承担
- 请合理使用，不要对 12306 服务器造成过大压力
- 默认查询间隔 1 秒；实际频率仍受限流与网络响应时间影响

## 🔧 开发

```bash
# 运行测试
python -m pytest tests/ -v

# Apple Silicon macOS：一键重新打包
./rebuild_app.sh
```

在 Finder 中也可双击 `rebuild_app.command` 重新打包。完成后的独立应用位于
`dist/Train12306.app`，双击即可启动，无需保留终端窗口。脚本使用项目上级目录的
`.venv-12306-ticket-booking` 环境，不会在项目内创建 `.venv`。

打包时会将现有 `.env`、配置、车站缓存、登录 Cookie 和旧日志复制到当前用户的
macOS 可写目录；已有目标文件不会被覆盖。应用运行时使用以下路径：

- 配置和登录信息：`~/Library/Application Support/Train12306/`
- 日志：`~/Library/Logs/Train12306/`
- 订单待核对记录：`~/Library/Application Support/Train12306/order_intents/`

新保存的任务位于 `~/Library/Application Support/Train12306/tasks.json`；重开应用后
会恢复任务选择，但不会自动启动抢票。应用启动时会向 12306 核验已保存的 Cookie，
只有会话仍有效才恢复登录状态。密码和 Cookie 不会放进 `.app`，复制应用到另一台
Mac 后需要在新设备上登录。

## 📄 License

MIT License — 仅供学习使用
