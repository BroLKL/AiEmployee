# AI员工 Android / Windows 本地 MVP

## 本地启动

1. 启动后端
   - `powershell -ExecutionPolicy Bypass -File .\\start-backend.ps1`
2. 启动前端
   - `powershell -ExecutionPolicy Bypass -File .\\start-frontend.ps1`
3. 打开 `http://127.0.0.1:5173`

## 日常更新与重启（推荐）

- 一键重启前后端：
  - `powershell -ExecutionPolicy Bypass -File .\\restart-dev.ps1`
- 仅停止服务：
  - `powershell -ExecutionPolicy Bypass -File .\\stop-dev.ps1`

说明：
- 后端固定端口：`8010`
- 前端默认端口：`5173`（若被占用会自动换端口）
- 后端默认关闭 `--reload`，改代码后请执行一次 `restart-dev.ps1` 生效

## 环境变量

- 复制 `backend/.env.example` 为 `backend/.env` 并填写：
  - `DEEPSEEK_API_KEY`
  - `OPENAI_API_KEY`

## MVP能力

- Android / Windows 设备绑定（支持 mock 与 real）
- 屏幕获取与 OCR 文本解析
- LLM 决策（DeepSeek/OpenAI，可回退规则引擎）
- 点击/输入/滑动动作执行
- 评论抽取、去重、报告导出（JSON/Markdown）

## Windows真机测试

1. 安装依赖（在 `backend` 目录）：
   - `pip install -r requirements.txt`
   - 首次使用网页版自动化需安装浏览器驱动：`python -m playwright install chromium`
2. 启动后端和前端后，在页面中绑定设备：
   - `platform` 选择 `windows`
   - `device_id` 填 `windows-local-001`
   - 取消 `Mock`
3. 创建任务时：
   - `execution_mode` 选择 `real`
4. 点击启动后，AI会控制当前桌面（鼠标/键盘/滚动）。
5. 目标应用选择 `小红书网页版`，首次执行会要求你手动登录一次，后续复用登录态。

## 小红书网页版 Demo 验收流程

1. 前端绑定设备：
   - `platform=windows`
   - `device_id=windows-local-001`
   - `Mock` 关闭
2. 在“任务分配（对话）”输入需求，例如：
   - `帮我找车载灭火器潜在客户，优先有采购意向的评论`
3. 目标应用选择 `小红书网页版`，执行模式为 `real`，点击“发送需求并创建任务”。
4. 进入“执行监控”，点击“启动”。
5. 首次运行会自动打开浏览器并等待你手动登录（120秒），登录后任务自动继续：
   - 自动搜索关键词
   - 尝试进入首个笔记
   - 自动滚动采集评论
6. 在“执行监控”中查看实时事件与流程截图，在“结构化结果”中查看评论并下载报告。

注意：
- 首次建议在测试环境中运行，避免误操作生产窗口。
- `pyautogui` 默认启用安全角落：鼠标快速移到屏幕左上角可触发中断。
