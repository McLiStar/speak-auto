# 51Learning 口语练习自动化工具

一套 Windows 环境下的口语练习自动化脚本：自动选择未完成的口语情境，生成英文对话脚本，合成语音，调用讯飞 ISE 进行口语评测并上传音频，完成情景故事、词句积累和 AI 对话实战三关，自动提交并等待平台评分。

> 本仓库只包含技术代码。账号 token、个人信息、日志、生成的音频、参考音色和模型权重均不会提交到仓库。

## 功能

- 自动枚举未完成练习，优先今日专属，再跨分类轮询
- 用大模型生成 4 轮英文情景对话
- 双 TTS 服务：OmniVoice GGUF 原生服务合成克隆音色；情景故事使用 edge-tts（失败时回退到平台 TTS）
- 讯飞 ISE 实时评测，自动上传音频到平台
- 自动完成 `part1` / `part2` / `chat` 三关并轮询评分
- 支持持续循环、指定数量、单批/单练习运行
- 支持 Edge Local Storage 自动抓取最新有效 token
- 支持延迟评分、文本特殊字符导致的评测失败重试

## 环境要求

- Windows（使用 PowerShell 脚本时建议 Windows PowerShell 5.1 或 PowerShell 7）
- Python 3.10+，依赖：
  ```powershell
  pip install -r requirements.txt
  ```
- `ffmpeg` 在 `PATH` 中
- 安装 VoiceStudio，并且能找到其原生 TTS 服务：
  `%LOCALAPPDATA%\Programs\VoiceStudio\resources\bin\tts-server-windows-x86_64.exe`
  - 如安装在其他路径，设置环境变量 `VOICESTUDIO_BIN` 指向 `...\resources\bin`
- Edge（仅 `refresh_token_from_edge.py` 需要）

## 本地准备（这些文件不在仓库中）

### 1. 账号 token

```powershell
Copy-Item config\token.example.txt config\token.txt
```

把有效的 Bearer token 填入 `config\token.txt`。  
Windows 上也可以先登录 Edge 并打开练习页，再运行：

```powershell
python refresh_token_from_edge.py
```

脚本会扫描 Edge Local Storage，按 JWT 的 `created` 时间排序并用 `/user/info` 验证，把最新有效 token 写入 `config\token.txt`。若失败，可在站点页面 F12 Console 中执行：

```js
localStorage.getItem('SOY_token')
```

手动粘贴到 `config\token.txt`。

### 2. 模型

把以下两个 OmniVoice GGUF Q4_K_M 文件放到 `models\`：

- `models\omnivoice-base-Q4_K_M.gguf`
- `models\omnivoice-tokenizer-Q4_K_M.gguf`

模型体积较大，未包含在本仓库中；可从 VoiceStudio / OmniVoice 对应的模型发布处获取。

### 3. 参考音色

克隆音色使用以下两个文件：

- `voice_ref\ref16.wav`：约 16 秒的参考音频
- `voice_ref\ref16.txt`：与音频对应的参考文本

请使用你自己的、有权使用的参考音频和文本。参考音色属于个人素材，已被 `.gitignore` 排除。

### 4. 输出目录

以下目录运行时会自动创建，均已排除在 Git 之外：

- `state\`：驱动状态
- `logs\`：运行日志
- `work\`：生成的中间音频

## 运行

### 持续运行（每批 18 项，自动循环）

```powershell
powershell -ExecutionPolicy Bypass -File .\run_driver.ps1
```

`run_driver.ps1` 会在后台启动 `run_more.py`，自动拉起 8085/8086 两个 TTS 服务，并把 PID 写入 `state\driver.pid`。  
也可以直接运行：

```powershell
python run_more.py
```

停止：

```powershell
powershell -ExecutionPolicy Bypass -File .\stop_all.ps1
```

### 精确运行 N 个练习

```powershell
python run_n.py 20
```

### 运行指定练习

```powershell
python speak_batch20.py 123 456
```

### 查看状态

```powershell
python status.py
```

会显示账号、完成数、总分数量、今日专属和驱动状态。

### 更换账号

先在 Edge 登录目标账号并打开练习页，然后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\switch_account.ps1
```

脚本会停止旧驱动、从 Edge 抓取新 token、清空 `state\driver_state.json`。  
换账号时必须清空驱动状态，否则会沿用旧账号的完成/跳过记录。

### 单独启动 TTS 服务（调试用）

```powershell
powershell -ExecutionPolicy Bypass -File .\start_tts_servers.ps1
```

## 工作流程

1. `run_more.py` / `run_n.py` 选择未完成练习
2. `speak_batch20.py`：
   - 获取练习信息
   - 调用平台下发的 DashScope key，用 `qwen-plus` 生成对话
   - 生成故事、词句、学生对话语音
   - 上传音频并调用讯飞 ISE 评测
   - 提交 `part1` / `part2`
   - 插入对话消息并调用 `completeChat`
   - 轮询 `listChats.graded=1`，确认答案状态
3. 驱动写入状态并继续下一批

关键接口（均在 `https://speak.51learning.com.cn/speakApi` 下）：

- `/sms/practice/queryAllTypes`
- `/sms/practice/queryAllPracticeIds`
- `/sms/practice/getPracticeInfo`
- `/ams/practice/createPracticeAnswer`
- `/ams/practice/updatePracticeAnswer`
- `/ams/practice/completePracticePart1`
- `/ams/practice/completePracticePart2`
- `/cms/chat/insertMessage`
- `/cms/chat/completeChat`
- `/cms/chat/listChats`
- `/minio/upload`
- `/xfei/getAuthUrl`

讯飞 ISE 使用 `read_sentence`、`ent=en_vip`、16 kHz 单声道 PCM WebSocket 协议。

## 目录结构

```text
.
├─ speak_batch20.py          # 核心批处理流水线
├─ run_more.py               # 持续驱动
├─ run_n.py                  # 指定数量运行
├─ fix_chat_continue.py      # 补齐缺失对话轮次
├─ refresh_token_from_edge.py# 从 Edge 提取 token
├─ status.py                 # 状态查询
├─ start_tts_servers.ps1     # 启动 TTS 服务
├─ run_driver.ps1            # 后台启动驱动
├─ stop_all.ps1              # 停止驱动和 TTS
├─ switch_account.ps1        # 换账号并清空状态
├─ config/
│  └─ token.example.txt
├─ requirements.txt
└─ README.md
```

本地运行后生成的 `config\token.txt`、`state\`、`logs\`、`work\`、`voice_ref\`、`models\`、`archive\` 都不进入版本库。

## 技术说明与已知限制

- 班级/账号配置不同，返回字段可能不同。有些账号的 `grade`、`spokenCnt` 长期为 0，但 `complete=1`、三关分数和总分已生成；完成判定应以 `complete=1` 且 `totalScore` 非空为准，对话评分看 `listChats.graded=1`。
- 平台部分对话评分返回较慢，可能超过驱动 4 分钟的轮询窗口；驱动会暂时把练习记为失败，稍后可通过 `status.py` 复核实际状态。
- 讯飞评测可能对下标字符（如 `₂`）或带连字符的数字写法返回错误码 `48195`；`speak_batch20.py` 中已做文本清洗和连字符/ASCII 回退。
- 情景故事语音使用 edge-tts 子进程，失败时回退到平台 `AliModalGeneration`；这样可避免 Windows SAPI 并发崩溃。
- 本机 VoiceStudio 首次初始化可能仍显示 `setup_required`；本工具不依赖其 GUI 后端，只调用其安装目录下的原生 `tts-server` 二进制。
- 平台页面上的“你的专属”通常固定显示 2 项并在完成后刷新，不代表待办数量没有减少。

## 隐私与敏感文件

以下内容已通过 `.gitignore` 排除，不应提交到 GitHub：

- `config/token.txt`：Bearer token
- `voice_ref/`：个人参考音频及文本
- `models/`：大体积模型权重
- `logs/`、`state/`、`work/`、`archive/`：运行日志、状态、生成音频和历史记录
- `__pycache__/`、`*.pyc`：Python 缓存
