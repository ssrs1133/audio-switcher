# 音频设备切换器

Windows 上的小工具：在笔记本自带的**扬声器 / 耳机**、**自带麦克风 / 耳机麦克风**之间一键切换，
并且可以**单独调节耳机的音量**——按系统音量的百分比来调，系统音量条一动不动，退出程序时自动还原。

![界面截图](docs/screenshot.png)

## 功能

- **一键切换输出 / 输入**：把对应设备设为系统默认（控制台、多媒体、通信三种用途一起设置），微信、QQ、会议软件的通话也会跟着切换。
- **插拔自动切换**：插入耳机自动切到耳机输出和耳机麦克风，拔出自动切回扬声器和自带麦克风（每 1 秒检查一次）。
- **耳机音量（占系统音量的百分比）**：系统音量 10%、滑块 60% → 实际音量 6%。只改耳机设备上各应用的音量，不碰系统音量条；界面会写出算式，支持两位小数（0.37%），也可以直接在输入框里键入。
- **托盘常驻**：右下角图标右键可直接切换扬声器 / 耳机，窗口收起后仍可切换。
- **关闭行为可选**：「每次询问 / 收进托盘 / 彻底退出」，随时可改，不会一次选定就被固定。
- **开机自启动**、**启动时默认输出**（扬声器 / 耳机）可设置。
- **全局快捷键**：可自定义「切换输出」「切换输入」的组合键（如 `Ctrl+Space`、`Ctrl+Alt+O`），程序在后台也生效。
- **设备对应关系**可手动指定并记住，识别不准时可手动修正。

## 运行

需要 Windows 10 / 11（不需要管理员权限）。

### 直接使用打包好的 exe

`dist/音频切换器.exe` 是单文件程序，双击即可运行。**注意**：exe 需要用本机重新打包（见下），仓库里一般不放二进制文件。

### 从源码运行

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run_app.py
```

需要 Python 3.10+（自带 tkinter）。

### 打包成 exe

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pyinstaller --noconfirm --clean --onefile --noconsole ^
    --name 音频切换器 --paths . --distpath dist --workpath build/pyi ^
    --specpath build run_app.py
```

### 测试

```bat
.venv\Scripts\python -m pytest -q
```

## 配置与日志

- 配置：`%APPDATA%\AudioSwitcher\config.json`
- 日志：`%APPDATA%\AudioSwitcher\app.log`

## 实现说明

- 界面用 tkinter；音频操作通过 [pycaw](https://github.com/AndreMiras/pycaw) / comtypes 调用 Windows 音频接口。
- 「耳机音量」只改耳机设备上各应用的**应用音量**（音量合成器里的那一项），它乘在设备主音量之上，所以系统音量条不动，退出时把改过的应用恢复到原值。
- 设置快捷键时**轮询系统的实时按键状态**（`GetAsyncKeyState`）来识别组合键：中文输入法会把 `Ctrl+Space` 当成自己的中英文切换键截走，窗口的键盘事件靠不住。
- 更详细的设计与取舍见 [DESIGN.md](DESIGN.md)，任务拆解见 [TASK.md](TASK.md)。

## 已知限制

- 「耳机音量」对独占模式（WASAPI exclusive）的应用不生效；新打开的应用约 0.2 秒后才被调到设定值。
- 百分比最高等于系统音量本身（100% 即「与系统音量相同」）。
- 设置 `Ctrl+Space` 为快捷键后，程序运行期间它就是切换设备，不再是输入法的中英文切换。
- 蓝牙耳机通话时系统会临时改用它的「免提」输出，程序仍视为正在使用耳机。

## 许可证

[MIT](LICENSE)